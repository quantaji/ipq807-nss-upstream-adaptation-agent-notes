#!/usr/bin/env python3
"""E-0011。一次只做已选排法的一个负载，不在运行中切换。"""
import argparse
import importlib.util
import json
import re
import select
import os
import statistics
import subprocess
import threading
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("e10", HERE.parent/"E-0010/E-0010.py")
e10 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e10)
e9, lab = e10.e9, e10.lab
e6 = e9.load_script("e6", "E-0006")
e4 = e6.e4
PLAN = json.loads((HERE/"清单.json").read_text())
NAMES = list(PLAN["硬件环"])


def decode(words):
    if len(words)!=2:
        raise ValueError("发送映射不足两个字")
    return [(words[i//10] >> (3*(i%10))) & 7 for i in range(14)]


def counters(port,prompt,folder,tag):
    result = {}
    text = e9.ask(port,prompt,folder,tag,
        "(cd /sys/module/ipq807x_eth/parameters && for k in layout polls finished wrong accounted credited; do echo $k $(cat $k); done)",20)
    for line in text.splitlines():
        name, data = line.split()
        result[name] = list(map(int,data.split(",")))
    for key, size in (("layout",1),("polls",6),("finished",6),("wrong",6),("accounted",24),("credited",24)):
        if len(result[key])!=size:
            raise ValueError("缺计数 "+key)
    return result


def bindings(port,prompt,folder,tag,name,bind):
    expected = PLAN["中断对应核心"][name]
    actual = []
    for idx,cpu in enumerate(expected):
        get = "v=$(awk '/edma_txcmpl"+str(idx)+"$/ {sub(\":\", \"\", $1); print $1}' /proc/interrupts); test -n \"$v\" && "
        cmd = (f"echo {cpu} > /proc/irq/$v/smp_affinity_list && " if bind else "") + "cat /proc/irq/$v/effective_affinity_list"
        actual.append(int(e9.ask(port,prompt,folder,f"{tag}绑核{idx}",get+cmd,15)))
    raw = e9.peek(port,prompt,folder,tag+"发送映射",0x3ab00010,2)
    mapped = decode(raw)
    if actual!=expected or mapped!=PLAN["逐发包环"][name]:
        raise ValueError(f"实际核心 {actual}，完成环 {mapped}，与清单不符")
    return {"核心":actual,"映射":mapped}



def parse_sample(raw, left, right, count):
    rows = {}
    cpu = []
    irq = {}
    ports=[]
    lines = raw.splitlines()
    times = [float(lines[k].split()[0]) for k in (0,-1)]
    for line in lines[1:-1]:
        f = line.split()
        if f[0]=="port":
            ports.append(line)
        elif f[0].startswith("cpu"):
            if f[0] != "cpu"+str(len(cpu)):
                raise ValueError("核心顺序不对")
            cpu.append(list(map(int,f[1:9])))
        elif f[-1].startswith("edma_"):
            irq[f[-1]] = list(map(int,f[1:5]))
        else:
            rows[f[0]] = list(map(int,f[1].split(",")))
    if len(cpu)!=4 or any(len(c)!=8 for c in cpu) or times[0]>times[1]:
        raise ValueError("核心或时间读数不完整")
    if any(len(irq[f"edma_txcmpl{k}"])!=4 for k in range(count)):
        raise ValueError("实际完成中断不全")
    for k,width in {"polls":6,"finished":6,"wrong":6,"submitted":24,"retired":24,
                    "awoken":24,"credited":24,"accounted":24}.items():
        if len(rows[k])!=width:
            raise ValueError("计数不全 "+k)
    return {"主机":[left,right],"设备":times,"计数":rows,"核心":cpu,"中断":irq,"口":parse_ports(ports)}



# 每次取数都在路由器上完成。串口只传计数，时刻包括整次命令往返。
PORT_STATS = (
    "e11ports() { for n in wan lan2 lan3; do "
    "echo port $n $(cat /sys/class/net/$n/statistics/tx_dropped) "
    "$(tc -s qdisc show dev $n | grep -o 'dropped [0-9]*' | head -1 | cut -d' ' -f2) "
    "$(ethtool --json -I -a $n | awk '/\"tx_pause_frames\"/ {gsub(/[^0-9]/,\"\",$2);print $2}') "
    "$(ethtool -S $n | awk '/ppe_queue[0-9]+_drop:/ {print $2}'); done; }"
)


def parse_ports(lines):
    result={}
    for line in lines:
        fields=line.split()
        if len(fields)!=21 or fields[0]!="port" or fields[1] in result:
            raise ValueError("缺发送丢包、排队、暂停或十六条硬件队列计数")
        values=list(map(int,fields[2:]))
        result[fields[1]]={"总发送丢包":values[0],"排队丢包":values[1],"发出的暂停帧":values[2],
                           "硬件出口丢包":sum(values[3:])}
    if set(result)!={"lan2","lan3","wan"}:
        raise ValueError("没有读到三个口")
    return result


def clock_mark(port,prompt,folder,command):
    cmd=f"echo {command} >&7 && IFS= read -r -t 15 v <&8 && printf '%s\\n' \"$v\""
    left=time.time()
    stamp=e9.ask(port,prompt,folder,"对时-"+command,cmd,20)
    return [left,float(stamp),time.time()]


def local_samples(raw,marks,count):
    if len(marks)!=2 or marks[0][1]>=marks[1][1]:
        raise ValueError("缺少取数两头的时钟对应")
    lo=min(a-b for a,b,c in marks)
    hi=max(c-b for a,b,c in marks)
    rows=[]
    prev=marks[0][1]
    for line in raw.splitlines():
        due,nice,cpu,data=json.loads(line)
        start,end=map(float,(data.splitlines()[0],data.splitlines()[-1]))
        if not prev<=start<=end<=marks[1][1] or due>start or cpu<0:
            raise ValueError("板上的采样时刻不连续")
        row=parse_sample(data,start+lo,end+hi,count)
        row.update(目标时刻=due,采样进程优先级=nice,采样处理器秒=cpu)
        rows.append(row)
        prev=end
    return rows


def segment_samples(rows,flows,main):
    # 只按时间选，起止都在共同区间里，首末两次之间的实际时间最长。
    windows=[(f["最晚"],f["最早"]+f["秒"][-1][1]) for pair in flows.values() for f in pair.values() if "最早" in f]
    result=[]
    for group in blocks(main):
        left=max(main["最晚"]+group[0][0],max(a for a,b in windows))
        right=min(main["最早"]+group[-1][1],min(b for a,b in windows))
        eligible=[s for s in rows if left<=s["主机"][0] and s["主机"][1]<=right]
        if len(eligible)<2 or eligible[0]["主机"][1]>=eligible[-1]["主机"][0]:
            raise ValueError("该十秒段内没有两次完整的并发采样")
        result.extend((eligible[0],eligible[-1]))
    return result


def slice_stats(samples,flows,main,cpus):
    windows=[(f["最晚"],f["最早"]+f["秒"][-1][1]) for pair in flows.values() for f in pair.values() if "最早" in f]
    result=[]
    for idx,section in enumerate(blocks(main)):
        left=main["最晚"]+section[0][0]
        right=main["最早"]+section[-1][1]
        a,b=samples[2*idx:2*idx+2]
        row=concurrent(a,b,windows+[(left,right)],cpus)
        row["口"]={}
        for dev,old in a["口"].items():
            diff={k:b["口"][dev][k]-value for k,value in old.items()}
            if min(diff.values())<0:
                raise ValueError("端口计数倒退")
            row["口"][dev]=diff
        result.append(row)
    return windows,result


def driver_drops(row):
    value=row["口自己记的发送丢的"]-row["PPE里各条出口队列丢的合计"]
    if value<0:
        raise ValueError("网口总丢包少于硬件丢包，不能分离驱动丢包")
    return value


def start_meter(port,prompt,folder):
    # 开始发送前经测试口上传，测速时只走串口。两条管道都由当前 shell 持有。
    root=e9.ask(port,prompt,folder,"采样目录","mktemp -d /tmp/e11-XXXXXX",10).strip()
    if not re.fullmatch(r"/tmp/e11-[a-zA-Z0-9]{6}",root):
        raise RuntimeError("未建立内存采样目录")
    prefix,error=lab.ssh_argv("root@192.168.1.1",e4.ENO2_ADDRESS,"eno2")
    if error:
        raise RuntimeError(error)
    source=HERE/"采样.py"
    with source.open("rb") as f:
        sent=lab.run(prefix+[f"cat > {root}/reader.py && sha256sum {root}/reader.py"],30,f)
    if sent.returncode or sent.stdout.split()[0]!=e9.file_digest(source,"sha256"):
        raise RuntimeError("板上采样程序和本机不符")
    command=(f"e11dir={root}; mkfifo $e11dir/in $e11dir/out && exec 7<>$e11dir/in 8<>$e11dir/out")
    e9.ask(port,prompt,folder,"采样管道",command,10)
    e9.ask(port,prompt,folder,"采样启动","python3 -B -u $e11dir/reader.py <&7 >&8 2>$e11dir/log & e11pid=$!",10)
    return root


def stop_meter(port,prompt,folder,root):
    e9.ask(port,prompt,folder,"采样退出",
           f"test \"$e11dir\" = {root} && {{ echo quit >&7; exec 7>&- 8>&-; wait \"$e11pid\"; cat $e11dir/log; }}",20)


def check_meter(port,prompt,folder,count):
    e9.ask(port,prompt,folder,"原工具统计",PORT_STATS,15)
    first=sample(port,prompt,folder,"起流前一",count)
    ref=parse_ports(e9.ask(port,prompt,folder,"原工具读数","e11ports",30).splitlines())
    last=sample(port,prompt,folder,"起流前二",count)
    for name,stats in ref.items():
        for key,value in stats.items():
            if not first["口"][name][key]<=value<=last["口"][name][key]:
                raise ValueError(name+key+"与原工具统计不符")


def sample(port,prompt,folder,tag,count):
    cmd=("echo sample >&7 && IFS= read -r -t 8 v <&8 && printf '%s\\n' \"$v\""
         " || { cat $e11dir/log; false; }")
    left=time.time()
    raw=e9.ask(port,prompt,folder,tag,cmd,12)
    right=time.time()
    return parse_sample(json.loads(raw),left,right,count)


def duration(a,b,windows):
    for start,end in windows:
        if not start<=a["主机"][0]<=a["主机"][1]<b["主机"][0]<=b["主机"][1]<=end:
            raise ValueError("取数有一部分不在共同负载内")
    low = b["设备"][0]-a["设备"][1]
    high = b["设备"][1]-a["设备"][0]
    if low<=0 or high<low:
        raise ValueError("设备时钟不连续")
    return low,high


def difference(x,y):
    if len(x)!=len(y) or any(j<i for i,j in zip(x,y)):
        raise ValueError("计数缺失或倒退")
    return [j-i for i,j in zip(x,y)]


def concurrent(a,b,windows,cpus):
    low,high = duration(a,b,windows)
    delta = {k:difference(v,b["计数"][k]) for k,v in a["计数"].items()}
    interrupts = {k:difference(v,b["中断"][k]) for k,v in a["中断"].items()}
    cpu = [difference(x,y) for x,y in zip(a["核心"],b["核心"])]
    if any(sum(c)<=0 for c in cpu):
        raise ValueError("没有取得核心时间")
    misplaced = [i for i,c in enumerate(cpus) if any(v for k,v in enumerate(interrupts[f"edma_txcmpl{i}"]) if k!=c)]
    return {"主机时间界":[a["主机"],b["主机"]],"设备时间界":[a["设备"],b["设备"]],
            "共同时间秒":[low,high],"原始计数增量":delta,"各核心中断增量":interrupts,
            "计数每秒范围":{k:[[n/high,n/low] for n in arr] for k,arr in delta.items()},
            "各核硬中断百分比":[100*c[5]/sum(c) for c in cpu],
            "各核软中断百分比":[100*c[6]/sum(c) for c in cpu],
            "不在指定核心的中断":misplaced}


def collect(process, events, path):
    with path.open("x") as out:
        for line in process.stdout:
            t = time.time()
            line = e9.masked(line)
            out.write(f"{t:.6f}\t{line}")
            try:
                events.append((t,json.loads(line)))
            except ValueError:
                events.append((t,{"event":"error","data":line}))


def start(cmd,folder,name):
    proc = subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    events = []
    worker = threading.Thread(target=collect,args=(proc,events,folder/(name+".jsonl")))
    worker.start()
    return proc,events,worker


def wait_flow(stream, require_data=False):
    deadline = time.monotonic()+30
    proc,events,_ = stream
    while time.monotonic()<deadline and proc.poll() is None:
        for _,ev in list(events):
            if ev["event"]=="interval" and len(ev["data"]["streams"])==64:
                if not require_data or ev["data"]["sum"]["bytes"]>0:
                    return
        time.sleep(.02)
    raise RuntimeError("没有取得 64 条流同时运行的间隔")


def finish(stream):
    proc,events,worker = stream
    proc.wait(timeout=360)
    worker.join(10)
    if proc.returncode or worker.is_alive() or any(x["event"]=="error" for t,x in events):
        raise RuntimeError("测速退出异常，核原始输出")
    return events


def read_end(events, sender, seconds):
    begin = [ev["data"] for _,ev in events if ev["event"]=="start"]
    end = [ev["data"] for _,ev in events if ev["event"]=="end"]
    if len(begin)!=1 or len(end)!=1 or "error" in end[0]:
        raise ValueError("起止记录不全")
    stamp = begin[0]["timestamp"]
    earliest = stamp["timemillisecs"]/1000 if "timemillisecs" in stamp else stamp["timesecs"]
    rows,latest = [],float("inf")
    for arrived,ev in events:
        if ev["event"]!="interval":
            continue
        line = ev["data"]
        sums = line["sum"]
        start_s,stop = sums["start"],sums["end"]
        if len(line["streams"])!=64 or any(t.get("sender")!=sender for t in line["streams"]):
            raise ValueError("收发角色或流数不符")
        if sums.get("sender",sender)!=sender or stop<=start_s or sums["bytes"]<0:
            raise ValueError("收发合计或时间不对")
        if abs(start_s-(rows[-1][1] if rows else 0))>.01:
            raise ValueError("间隔不连续")
        rows.append([start_s,stop,sums["bytes"],sums.get("retransmits")])
        latest=min(latest,arrived-stop)
    if not rows or rows[-1][1]<seconds-.5 or latest<earliest-.01:
        raise ValueError("时间不足或起点读数矛盾")
    total=end[0]["sum_sent" if sender else "sum_received"]
    if sender and not isinstance(total.get("retransmits"),int):
        raise ValueError("没有发送端重传数")
    return {"最早":earliest,"最晚":max(earliest,latest),"秒":rows,
            "合计":total,"实际流数":len(end[0].get("streams",[]))}


def rate(group):
    span = sum(r[1]-r[0] for r in group)
    if not group or span<=0:
        raise ValueError("没有确定落在该段内的记录")
    return sum(r[2] for r in group)*8/span/1e6


def blocks(flow):
    # 最后一秒偶尔有额外的短尾，按最接近标称边界的实际间隔切。
    rows=flow["秒"]
    out=[]
    first=0
    for k in (10,20,30):
        last=min(range(len(rows)), key=lambda i:abs(rows[i][1]-k))
        if abs(rows[last][1]-k)>.5 or first>last:
            raise ValueError("缺十秒边界")
        out.append(rows[first:last+1])
        first=last+1
    return out


def align(main,side,length):
    if side["最晚"]>main["最早"] or side["最早"]+side["秒"][-1][1]<main["最晚"]+main["秒"][-1][1]:
        raise ValueError("长流没有完整覆盖主负载")
    if side["秒"][-1][1]<length-.5:
        raise ValueError("长流不足规定时长")
    groups=[]
    for section in blocks(main):
        left=main["最晚"]+section[0][0]
        right=main["最早"]+section[-1][1]
        g=[r for r in side["秒"] if side["最早"]+r[0]>=left and side["最晚"]+r[1]<=right]
        groups.append({"速率":rate(g),"纳入秒":[g[0][0],g[-1][1]],"窗口":[left,right],
                       "边界秒":[r for r in side["秒"] if r not in g and side["最早"]+r[0]<right and side["最晚"]+r[1]>left]})
    return groups


def three_port_windows(flows):
    """用 wan 的三段为参照，三口都只累计完整落在共同时间内的接收间隔。"""
    rx={name:flows[name]["接收"] for name in ("wan","lan2","lan3")}
    start=max(f["最晚"] for f in rx.values())
    stop=min(f["最早"]+f["秒"][-1][1] for f in rx.values())
    result=[]
    for section in blocks(rx["wan"]):
        left=max(start,rx["wan"]["最晚"]+section[0][0])
        right=min(stop,rx["wan"]["最早"]+section[-1][1])
        if right<=left:
            raise ValueError("三口没有共同运行的区间")
        group={"主机时间":[left,right],"各口":{}}
        for name,flow in rx.items():
            included=[row for row in flow["秒"]
                      if flow["最早"]+row[0]>=left and flow["最晚"]+row[1]<=right]
            if not included:
                raise ValueError(name+" 在三口共同区间没有完整的逐秒记录")
            group["各口"][name]={"速率":rate(included),"接收字节":sum(r[2] for r in included),
                               "纳入秒":[included[0][0],included[-1][1]],
                               "实计时长":sum(r[1]-r[0] for r in included)}
        result.append(group)
    return result


def three_rates(groups):
    return {name:[g["各口"][name]["速率"] for g in groups] for name in ("wan","lan2","lan3")}


def flow_pair(client,server,reverse):
    rx,tx = (client,server) if reverse else (server,client)
    return {"接收":read_end(rx,False,30),"发送":read_end(tx,True,30)}


def router_flow(events,seconds):
    receiver=read_end(events,False,seconds)
    remote=[ev["data"] for t,ev in events if ev["event"]=="server_output_json"]
    if len(remote)!=1 or "error" in remote[0]:
        raise ValueError("没有路由器发送端的原始记录")
    report=remote[0]
    rows=report["intervals"]
    # 远端时钟不同。仅用主机记录确定共同时间，用发送端自己的秒核是否持续发。
    if not rows or rows[-1]["sum"]["end"]<seconds-1:
        raise ValueError("路由器发送记录不足")
    prev=0
    for row in rows:
        t=row["sum"]
        if abs(t["start"]-prev)>.01 or t["end"]<=t["start"] or len(row["streams"])!=64 or not all(s.get("sender") for s in row["streams"]):
            raise ValueError("发送端记录缺秒或流数不符")
        prev=t["end"]
    total=report["end"]["sum_sent"]
    if not isinstance(total.get("retransmits"),int):
        raise ValueError("未取得重传")
    return {"接收":receiver,"发送":{"合计":total,"秒":[r["sum"] for r in rows]}}


def begin_client(folder,name,target,source,number,seconds,reverse=True,netns=None):
    argv=e4.iperf_argv(target,source,seconds,64,reverse=reverse,server_port=number,interval=1)
    argv=["--json-stream" if a=="-J" else a for a in argv]
    argv.append("--forceflush")
    if netns:
        argv=["sudo","-n","ip","netns","exec",netns,"timeout","-k","5","90"]+argv
    else:
        argv.append("--get-server-output")
    return start(argv,folder,name)



def start_filter(target,source,number):
    # iperf_set_send_state 发送单字节 TEST_START。和 TEST_RUNNING 合并时两个字节分别为 1、2。
    size="ip[2:2] - ((ip[0] & 15) << 2) - ((tcp[12] & 240) >> 2)"
    return (f"ip and tcp and src host {target} and dst host {source} and src port {number} and "
            f"(({size} = 1 and tcp[((tcp[12] & 240) >> 2)] = 1) or "
            f"({size} = 2 and tcp[((tcp[12] & 240) >> 2):2] = 258))")


def ready_text(pipe,nic,timeout):
    until=time.monotonic()+timeout
    raw=b""
    while time.monotonic()<until:
        if not select.select([pipe],[],[],max(0,until-time.monotonic()))[0]:
            break
        chunk=os.read(pipe.fileno(),4096)
        if not chunk:
            break
        raw+=chunk
        if ("listening on "+nic+",").encode() in raw:
            return True,e9.masked(raw.decode(errors="replace"))
    return False,e9.masked(raw.decode(errors="replace"))


def listen_start(name,target,source,number,folder):
    nic=e9.HOST_NIC[name]
    proc=subprocess.Popen(["sudo","-n","timeout","-k","2","45","tcpdump","-p","-n","-tt","-l",
                           "--immediate-mode","-Q","in","-i",nic,"-c","1",start_filter(target,source,number)],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=dict(os.environ,LC_ALL="C"),text=True)
    ready,message=ready_text(proc.stderr,nic,5)
    (folder/(name+"启动监听.txt")).write_text(message)
    if ready:
        return proc
    lab.stop_process(proc,2,5)
    raise RuntimeError("启动时刻的监听未就绪 "+name+" "+message[-300:])


def read_start(proc,source):
    output,log=proc.communicate(timeout=50)
    hit=re.search(r"^(\d+\.\d+) IP \S+ > "+re.escape(source)+r"\.(\d+):",output)
    if proc.returncode or not hit or not re.search(r"(?m)^0 packets dropped by kernel",log):
        return None
    return [float(hit[1]),int(hit[2])]


def tighten_start(flow,events,signal):
    # 控制连接和数据连接不能混用。信号缺失时保留原有较宽的界，绝不猜偏移。
    if not signal:
        return
    received,port=signal
    announced,start=next((t,e["data"]) for t,e in events if e["event"]=="start")
    clients={row["local_port"] for row in start["connected"]}
    if len(clients)!=64 or port in clients or not flow["最早"]<=received<=announced:
        raise ValueError("开始信号与本次控制连接、流数或时刻不符")
    earliest=max(flow["最早"],received)
    latest=min(flow["最晚"],announced)
    if earliest>latest:
        raise ValueError("计时上下界不相交")
    flow["连接时间"]=flow["最早"]
    flow["收到开始信号"]=received
    flow["打印开始记录"]=announced
    flow["最早"],flow["最晚"]=earliest,latest


def measure(port,prompt,args,out):
    folder=args.output
    forwarding=args.load.startswith(("转发","混合"))
    paths=[]
    if not forwarding or args.load.startswith("混合"):
        paths.append(("wan",e4.ROUTER_BRIDGE_SIDE,e4.BRIDGE_ADDRESS,5202 if forwarding else 5201,240 if forwarding else 30))
    if args.load in ("两口","三口"):
        paths.append(("lan2",e4.ROUTER_LAN,e4.ENO2_ADDRESS,5202,60 if args.load=="两口" else 30))
    if args.load=="三口":
        paths.append(("lan3",e4.ROUTER_USB_SIDE,e4.USB_ADDRESS,5203,30))
    e9.stage_table_setup(port,prompt,folder)
    streams={}
    listeners={}
    moved=False
    root=None
    count=len(PLAN["硬件环"][args.layout])
    try:
        root=start_meter(port,prompt,folder)
        check_meter(port,prompt,folder,count)
        e9.ask(port,prompt,folder,"停旧服务","killall iperf3 2>/dev/null; true",15)
        for name,_,_,number,_ in paths:
            e9.ask(port,prompt,folder,"服务-"+name,f"iperf3 -s -D -J -i 1 -p {number}",15)
        if forwarding:
            kind="route-down" if "下行" in args.load else "route-up"
            nic,address,route,_,target,source,reverse,inc,exc,_=e4.FORWARD_KINDS[kind]
            if Path("/run/netns",e4.NETNS).exists():
                raise RuntimeError("网络命名空间已存在，未改")
            moved=True
            e4.nic_into_netns(folder,nic,address,route)
            if not e4.wait_ping(folder,"启动连通",source,target,e4.NETNS):
                raise RuntimeError("转发开始前不可达")
            srv=str(e9.HOST_IPERF_PORT)
            streams["服务端"]=start(["iperf3","-s","-1","--json-stream","--forceflush","-i","1","-B",target,"-p",srv],folder,"服务端")
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                if streams["服务端"][0].poll() is not None:
                    raise RuntimeError("主机服务端启动失败")
                if target+":"+srv in subprocess.check_output(["ss","-H","-ltn","sport = :"+srv],text=True):
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("主机服务端未就绪")
        out["整遍开始"]=time.time()
        before=e4.snapshot(port,prompt,folder,"以前")
        if args.load in ("两口","三口"):
            for name,target_ip,local_ip,number,seconds in paths:
                listeners[name]=listen_start(name,target_ip,local_ip,number,folder)
        first=clock_mark(port,prompt,folder,"record")
        for name,target_ip,local_ip,number,seconds in paths[::-1]:
            streams[name]=begin_client(folder,name,target_ip,local_ip,number,seconds)
            if seconds==60:
                time.sleep(5)
            if seconds==240:
                wait_flow(streams[name],True)
        if forwarding:
            streams["客户"]=begin_client(folder,"客户",target,source,e9.HOST_IPERF_PORT,30,reverse,e4.NETNS)
        raw={key:finish(stream) for key,stream in streams.items()}
        out["对时"]=[first,clock_mark(port,prompt,folder,"end")]
        out["开始信号"]={name:read_start(listeners[name],local_ip) for name,_,local_ip,_,_ in paths if name in listeners}
        after=e4.snapshot(port,prompt,folder,"以后")
        out["整遍结束"]=time.time()
        for snap in (before,after):
            for dev in ("wan","lan2","lan3"):
                if not {"tx_pause","rx_pause","rx_unicast","tx_unicast","rx_multicast","tx_multicast","rx_broadcast","tx_broadcast"}.issubset(snap["口"][dev]):
                    raise ValueError("端口计数缺失，不能按零处理")
                if len([k for k in snap["口"][dev] if k.startswith("ppe_queue")])!=16:
                    raise ValueError("没有取得十六条出口队列的计数")
        delta=e4.snapshot_delta(before,after)
        out["整遍"]=delta
        out["路由器的口"]=delta["路由器的口"]
        for row in out["路由器的口"].values():
            row["驱动发送丢包"]=driver_drops(row)
    finally:
        for listener in listeners.values():
            lab.stop_process(listener,2,5)
        for proc,events,worker in streams.values():
            lab.stop_process(proc,2,5)
            worker.join(10)
        if moved and Path("/run/netns",e4.NETNS).exists():
            e4.nic_out_of_netns(folder,nic,address)
        e9.ask(port,prompt,folder,"停止测速","killall iperf3 2>/dev/null; true",20)
        out["放行残留"]=e4.firewall_close(port,prompt,folder,"台子")
        if root:
            stop_meter(port,prompt,folder,root)
    flows={name:router_flow(raw[name],seconds) for name,_,_,_,seconds in paths}
    for name,signal in out["开始信号"].items():
        tighten_start(flows[name]["接收"],raw[name],signal)
    if forwarding:
        flows["转发"]=flow_pair(raw["客户"],raw["服务端"],reverse)
        if not e4.wait_ping(folder,"网卡复原",address,e4.ROUTER_LAN):
            raise RuntimeError("网卡放回后未恢复")
        ports=out["路由器的口"]
        if min(ports[inc]["MAC收到的帧"],ports[exc]["MAC发出去的帧"])<.9*(flows["转发"]["接收"]["合计"]["bytes"]//1448):
            raise ValueError("转发路径与端口计数不符")
    out["流"]=flows
    main=flows["转发" if forwarding else "wan"]["接收"]
    readings=e9.ask(port,prompt,folder,"板上逐次采样","cat $e11dir/samples",160)
    rows=local_samples(readings,out["对时"],count)
    out["采样处理器秒"]=sum(x["采样处理器秒"] for x in rows)
    out["采样次数"]=len(rows)
    samples=segment_samples(rows,flows,main)
    out["分段原数"]=samples
    cpus=PLAN["中断对应核心"][args.layout]
    windows,out["各段并发计数"]=slice_stats(samples,flows,main,cpus)
    out["共同"]=concurrent(samples[0],samples[-1],windows,cpus)
    out["共同"]["口"]={dev:{k:samples[-1]["口"][dev][k]-v for k,v in first.items()}
                       for dev,first in samples[0]["口"].items()}
    out["速率"]={}
    out["重传"]={}
    for name,pair in flows.items():
        rx=pair["接收"]
        if rx["秒"][-1][1]>31:
            aligned=align(main,rx,240 if forwarding else 60)
            out["长流对应的窗口"]=aligned
            out["速率"][name]=[g["速率"] for g in aligned]
        else:
            out["速率"][name]=[rate(g) for g in blocks(rx)]
        out["重传"][name]=pair["发送"]["合计"]["retransmits"]
    out["起点和终点界"]=windows
    if args.load=="三口":
        out["三口起点最大差"]=max(a for a,b in windows)-min(f["接收"]["最早"] for f in flows.values())
        out["各口原始十秒速率"]=out["速率"]
        out["三口共同窗口"]=three_port_windows(flows)
        out["速率"]=three_rates(out["三口共同窗口"])


def use_host_session():
    # 布置网桥和测量端口分别加载了 E-0003，两份都要指向本次开工。
    e10.session("/tmp/E-0010", e9.e3)
    e6.e3.BRIDGE_SNAPSHOT = e9.e3.BRIDGE_SNAPSHOT
    e6.e3.USB = e4.USB = e9.e3.USB


def run(port,prompt,args,out):
    folder = args.output
    use_host_session()
    e9.define_helpers(port,prompt,folder)
    before = e9.identity(port,prompt,folder,"开始")
    out["身份"] = before
    out["启动号"] = before["引导"]
    e10.check_image(before,PLAN["产物"][args.layout])
    out["引导"]=e10.boot_record(before,"/tmp/E-0010",[PLAN["产物"][args.layout]["sha256"]])
    if not out["启动号"]:
        raise ValueError("启动身份缺失")
    for core in (0,1):
        s = e10.health(port,prompt,folder,"开始核"+str(core),core)
        if not e10.online(s,core) or not s["loan"]:
            raise RuntimeError("通信或补缓冲没有成立")
        out["核"+str(core)] = s
    c0 = counters(port,prompt,folder,"起点")
    if c0["layout"]!=[NAMES.index(args.layout)]:
        raise ValueError("加载的排法不符")
    out["开始"] = bindings(port,prompt,folder,"开始",args.layout,True)
    measure(port,prompt,args,out)
    out["结束"] = bindings(port,prompt,folder,"结束",args.layout,False)
    c1 = counters(port,prompt,folder,"终点")
    delta = {k:[y-x for x,y in zip(c0[k],c1[k])] for k in c1 if k!="layout"}
    out["整遍完成"] = delta
    out["错账"] = any(delta["wrong"]) or bool(out["共同"]["不在指定核心的中断"]) or any(row["环上的账对不上的计数涨的"] for row in out["路由器的口"].values())
    if c1["credited"]!=c1["accounted"]:
        c2 = counters(port,prompt,folder,"再读")
        out["再次核账"] = c2
        out["错账"] |= any(x!=y and a==x and b==y for a,b,x,y in zip(c1["credited"],c1["accounted"],c2["credited"],c2["accounted"]))
        if c2["credited"]!=c2["accounted"] and not out["错账"]:
            raise ValueError("两次计数仍在变化，不判错账")
    end = e9.identity(port,prompt,folder,"结束")
    if end!=before:
        raise RuntimeError("引导或模块身份变了")
    for core in (0,1):
        if not e10.online(e10.health(port,prompt,folder,"结束核"+str(core),core),core):
            out["通信退步"] = True
    if not all(f"edma_txcmpl{n}" in out["共同"]["各核心中断增量"] for n in range(len(PLAN["硬件环"][args.layout]))):
        raise ValueError("发送完成中断没有读全")
    out["读完"] = True


def compare(records):
    keys = [(r["排法"],r["负载"],r["遍"]) for r in records]
    expected = {(k,l,n) for k in NAMES for l in PLAN["每遍"] for n in (1,2,3)}
    for r in records:
        k=r["排法"]
        meta=PLAN["产物"][k]
        if r["引导"]["镜像的sha256"]!=meta["sha256"] or r["开始"]!=r["结束"] or r["开始"]["映射"]!=PLAN["逐发包环"][k] or r["开始"]["核心"]!=PLAN["中断对应核心"][k]:
            raise ValueError("身份、环或中断不符")
        channels={"单口":{"wan"},"两口":{"wan","lan2"},"三口":{"wan","lan2","lan3"}}.get(r["负载"], {"转发","wan"} if "混合" in r["负载"] else {"转发"})
        if set(r["速率"])!=channels or set(r["重传"])!=channels or any(len(group)!=3 for group in r["速率"].values()):
            raise ValueError("口或间隔不全")
    if len(keys)!=len(set(keys)) or set(keys)!=expected or not all(r["读完"] for r in records):
        raise ValueError("缺遍、重复或读数未完成")
    measurements = {}
    for layout in NAMES:
        data = {}
        for row in records:
            if row["排法"]!=layout:
                continue
            load = row["负载"]
            speeds=row["速率"]
            main=row["流"]["转发" if "转发" in row["流"] else "wan"]["接收"]
            _,parts=slice_stats(row["分段原数"],row["流"],main,PLAN["中断对应核心"][layout])
            if row["各段并发计数"]!=parts:
                raise ValueError("并发计数与原始记录不一致")
            for counts in row["路由器的口"].values():
                if driver_drops(counts)!=counts["驱动发送丢包"]:
                    raise ValueError("驱动丢包与端口计数不一致")
            if load=="三口":
                groups=three_port_windows(row["流"])
                speeds=three_rates(groups)
                if groups!=row.get("三口共同窗口") or speeds!=row["速率"]:
                    raise ValueError("三口比较数与原始逐秒记录不符")
            for dev,rates in speeds.items():
                data.setdefault(load+"/"+dev,[]).append(min(rates[1:3]))
            for dev,count in row["重传"].items():
                data.setdefault(load+"/"+dev+"/重传",[]).append(count)
            for dev in ("wan","lan2","lan3"):
                for what in ("发出的暂停帧","PPE里各条出口队列丢的合计","发送队列丢的","驱动发送丢包"):
                    data.setdefault(load+"/"+dev+"/"+what,[]).append(row["路由器的口"][dev][what])
        measurements[layout] = data
    verdict={}
    for layout,data in measurements.items():
        bad=any(r["错账"] or r.get("通信退步") for r in records if r["排法"] in ("四环",layout))
        verdict[layout]=judge(measurements["四环"],data,bad)
    good=sorted((v["主指标"],k) for k,v in verdict.items() if v["符合收益条件"])
    verdict["建议"]=good[-1][1] if good and (len(good)==1 or good[-1][0]>good[-2][0]) else "四环"
    return verdict


def judge(base, data, error):
    primary = ["两口/wan","三口/wan"]
    score = min(statistics.median(data[k]) for k in primary)
    old = min(statistics.median(base[k]) for k in primary)
    improved, worse = [], []
    if set(base)!=set(data):
        raise ValueError("统计字段不一致")
    for key, group in data.items():
        ref = base[key]
        if len(group)!=3 or len(ref)!=3 or min(group+ref)<0:
            raise ValueError("计数缺失或倒退")
        if key.count("/")==1:
            if min(group)>max(ref):
                improved.append(key)
            if max(group)<min(ref):
                worse.append(key)
        elif min(group)>max(ref) or (max(ref)==0 and max(group)>0):
            worse.append(key)
        elif key.startswith("混合") and key.endswith("暂停帧") and max(group)>0:
            worse.append(key)
    limiting = [k for k in primary if statistics.median(base[k])==old]
    return {"主指标":score,"反复提高":improved,"退步":worse,"账或通信异常":error,
            "符合收益条件":score>old and all(k in improved for k in limiting) and not (worse or error),
            "原值":data}


def self_test():
    assert decode([1|(5<<3),0])[:2]==[1,5]
    a = {"两口/wan":[1500]*3,"三口/wan":[700]*3,"三口/wan/重传":[0]*3}
    b = dict(a,**{"三口/wan":[800]*3})
    assert judge(a,b,False)["符合收益条件"] and not judge(a,a,False)["符合收益条件"]
    assert not judge(a,b,True)["符合收益条件"]
    assert not judge(a,dict(b,**{"三口/wan/重传":[0,1,0]}),False)["符合收益条件"]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--layout",choices=NAMES)
    p.add_argument("--load",choices=PLAN["每遍"])
    p.add_argument("--repeat",type=int,choices=(1,2,3))
    p.add_argument("--device",default="/dev/ttyUSB0")
    p.add_argument("--output",type=Path)
    p.add_argument("--compare",nargs="+",type=Path)
    args=p.parse_args()
    if args.self_test:
        self_test()
        print('{"self_test":true}')
        return
    if args.compare:
        result=compare([json.loads(path.read_text()) for path in args.compare])
        if args.output:
            if not args.output.resolve().is_relative_to("/tmp/E-0011"):
                raise ValueError("汇总目录不属于本实验")
            args.output.mkdir(parents=True,exist_ok=False)
            e10.save(args.output/"汇总.json",result)
            print(json.dumps({"汇总":str(args.output/"汇总.json")},ensure_ascii=False))
        else:
            print(json.dumps(result,ensure_ascii=False))
        return
    if not (args.layout and args.load and args.repeat and args.output and args.output.resolve().is_relative_to("/tmp/E-0011")):
        p.error("给排法、负载、遍数和 /tmp/E-0011/ 下的新输出目录")
    args.output.mkdir(parents=True,exist_ok=False)
    out={"排法":args.layout,"负载":args.load,"遍":args.repeat,"读完":False}
    port=lab.open_serial(args.device,115200,str(args.output/"串口.log"))
    port.log=e9.MaskedLog(port.log)
    try:
        if lab.console_is_booting(port,0.5):
            raise RuntimeError("控制台尚在启动")
        prompt=re.compile(lab.LINUX_PROMPT.encode())
        level=e9.ask(port,prompt,args.output,"原级别","cut -f1 /proc/sys/kernel/printk",15)
        try:
            e9.ask(port,prompt,args.output,"暂关输出","dmesg -n 1",15)
            run(port,prompt,args,out)
        finally:
            e9.ask(port,prompt,args.output,"恢复输出",f"dmesg -n {int(level)}",15)
    finally:
        lab.close_serial(port)
        e10.save(args.output/"读数.json",out)
    print(json.dumps({"读完":out["读完"],"目录":str(args.output)},ensure_ascii=False))


if __name__=="__main__":
    main()


