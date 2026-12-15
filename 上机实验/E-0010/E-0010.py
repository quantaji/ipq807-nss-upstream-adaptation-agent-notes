#!/usr/bin/env python3
"""E-0010。一次运行采一组读数，只有明确判过的项目才有结论。"""
import argparse
import collections
import contextlib
import select
import shlex
import subprocess
import hashlib
import importlib.util
import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("e9", HERE.parent / "E-0009/E-0009.py")
e9 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e9)
usb_spec = importlib.util.spec_from_file_location("usb10",HERE/"测试网卡.py")
usb = importlib.util.module_from_spec(usb_spec)
usb_spec.loader.exec_module(usb)
lab = e9.lab
POOL = [(8704, 4352, 8704), (2048, 1024, 2048)]
DEBUG = "/sys/kernel/debug"
DRIVER = "/sys/bus/platform/drivers/ipq807x-eth"
ETH = "3a000000.ethernet-switch"


def save(path, obj):
    with path.open("x") as f:
        f.write(e9.masked(json.dumps(obj, ensure_ascii=False, indent=2)) + "\n")


def address_ok(addr):
    return 0x41000000 <= addr <= 0xfffff800


def clock_fields(value):
    return (value >> 8 & 7, value & 31, value >> 12 & 3, value >> 20 & 1)


def clock(port, prompt, folder):
    words = [e9.peek(port, prompt, folder, f"时钟{i}", reg, 2)
             for i, reg in enumerate((0x01868088, 0x01826004))]
    fields = [clock_fields(row[1]) for row in words]
    text = e9.ask(port, prompt, folder, "时钟表",
                  "head -n 3 /sys/kernel/debug/clk/clk_summary; grep -E 'noc|nss|ubi' /sys/kernel/debug/clk/clk_summary", 60)
    extra=e9.ask(port,prompt,folder,"父时钟与约束",
                 "(cd /sys/kernel/debug/clk && for f in nss_noc_bfdcd_clk_src pcnoc_bfdcd_clk_src system_noc_bfdcd_clk_src; do "
                 "for k in clk_parent clk_rate clk_protect_count clk_notifier_count clk_min_rate clk_max_rate; do "
                 "echo $f $k $(cat $f/$k 2>/dev/null || echo unavailable); done; done)",30)
    return {"各项读数":extra,"寄存器": words, "字段": fields, "字段匹配": fields == [(1, 1, 0, 0), (1, 5, 0, 0)],
            "频率及父时钟": text}



def session(work, helpers):
    usb.select(e9)
    helpers.USB=e9.e4.USB
    path=usb.workdir(work)/"主机br-lan-开工以前.txt"
    if not path.is_file():
        raise ValueError("缺本次开工前网桥状态")
    helpers.BRIDGE_SNAPSHOT=str(path)
    lab.stop_on_signals()


def boot_record(identity,work,digests):
    record=e9.read_boot_records(str(usb.workdir(work))).get(identity["引导"])
    if not record or record["镜像的sha256"] not in digests:
        raise ValueError("引导记录或镜像不符")
    return record


def events_of(text,first=0):
    lines=text.splitlines()
    count,lost=map(int,lines[0].split())
    if lost or count-first!=len(lines)-1 or not count:
        raise ValueError("记录不全或溢出")
    events=[]
    for no,line in enumerate(lines[1:],first):
        index,stamp,op,*values=line.split()
        if int(index)!=no or len(values)!=7 or (events and int(stamp)<events[-1][1]):
            raise ValueError("记录长度、序号或时间不对")
        events.append((no,int(stamp),op,*map(int,values)))
    return events


def stopped(events,point):
    ts=[a for a in events if a[2]=="T"]
    if len(ts)!=1 or ts[0][4]!=point or not ts[0][3]:
        return {"条件":"没有在停核时保持本次停点"}
    t=ts[0]
    call=t[3]
    w=[e for e in events if e[2]=="W" and e[3]==call and e[6]==point and e[0]<t[0]]
    if len(w)!=1 or any(e[2]=="L" and e[3]==call for e in events):
        return {"条件":"停点未进入或已过期"}
    after=events[t[0]+1:]
    before=events[:t[0]]
    pubs=[e for e in before if e[2]=="P" and e[3]==call]
    drops=[e for e in before if e[2]=="D" and e[3]==call]
    deliveries=[e for e in before if e[2]=="C" and e[3]==call]
    if point in (1,2,3) and (not t[6] or drops):
        return {"条件":"调用者不在"}
    if point<4:
        state=[e for e in after if e[2]=="w" and e[3]==call]
        expected={1:(1,0,0),2:(2,1,1),3:(4,1,0)}
        if len(state)!=1 or state[0][6:9]!=expected[point] or (point>1 and
                (not pubs or state[0][4:6]!=pubs[0][4:6])):
            return {"条件":"撤入口时名额、调用者或等待状态不符"}
    if point==1 and pubs or point==2 and (len(pubs)!=1 or deliveries) or point==3 and (len(deliveries)!=1 or deliveries[0][-1]):
        return {"条件":"指定的提交或交付状态不成立"}
    if point==4 and not t[7]:
        return {"条件":"回调没有持有引用"}
    done=[e for e in events if e[2]=="D" and e[3]==call]
    z=[e for e in after if e[2]=="Z"]
    ok=len(z)==1 and z[0][6:8]==(0,0) and not any(e[2] in ("P","B","O") for e in after)
    if point==4:
        tail=[e for e in after if e[2]=="Q" and e[3]==call]
        ok=ok and len(tail)==1 and tail[0][6:9]==(4,0,1) and tail[0][0]<z[0][0]
    else:
        ok=ok and len(done)==1 and t[0]<done[0][0]<z[0][0] and done[0][-1]=={1:-19,2:-104,3:0}[point]
    if point!=4 and len(done)==1:
        returned=[e for e in after if e[2]=="U" and e[3]==done[0][7] and e[4]==7]
        ok=ok and len(returned)==1 and done[0][0]<returned[0][0]<z[0][0] and returned[0][-1]==done[0][-1]
        if point==3:
            ok=ok and returned[0][6:9]==POOL[0]
    return {"条件":"在位","调用号":call,"撤入口":t,"退出":done,"释放前":z,"通过":ok}


def trace_check(text,core,events=None):
    if events is None:
        events=events_of(text)
    loan,commands,pending,received,claimed,delivered,ended,by_pid={},{},{},{},{},{},{},{}
    snapshots,errors=[],[]
    items=set()
    pulse=set()
    sync=[]
    assigned=set()
    peak=0
    same=False
    pos={0:0,1:0}
    terminal=False
    for num,stamp,op,who,key,addr,x,y,z,rc in events:
        problem=None
        if op in ("T","F"):
            terminal=True
        if terminal and op in ("P","B","O"):
            problem="关闭后仍然交出或开放"
        if op in ("P","B"):
            if key in loan or addr in assigned or not address_ok(addr) or (op=="P")!=(1<=key<=32):
                problem="重复交出、记录类型或地址范围不对"
            if op=="P":
                if key in pending or who in commands:
                    problem="名额提前复用或调用号重复"
                pending[key]=who
                commands[who]=(key,rc,y,addr,x)
                same |= any(a[0]=="P" and a[4]==y for k,a in loan.items() if k<=32)
                peak=max(peak,len(pending))
            ring=int(op=="P")
            if (z if ring else x)!=pos[ring]:
                problem="写位置不连续"
            pos[ring]=(pos[ring]+1)%128
            loan[key]=(op,addr,who,x,y)
            assigned.add(addr)
        elif op=="K":
            if x not in pos or y!=pos[x]:
                problem="公布位置与提交记录不同"
        elif op=="R":
            if key not in loan or loan[key][1]!=addr or key in received or z+rc>2048:
                problem="原始归还的身份或范围不符"
            received[key]=(addr,x,y,z,rc)
        elif op=="A":
            if key not in received or received[key][0]!=addr or key not in loan:
                problem="认领没有对应的原始描述符"
            else:
                raw=received.pop(key)
                src=loan.pop(key)
                assigned.discard(src[1])
                if src[0]=="P" and src[2] in ended:
                    pending.pop(key,None)
                if raw[1:3]==(1,6):
                    claimed[key]=(raw,src)
                elif src[0]=="P" or raw[1:3]!=(0,1):
                    problem="返回环或种类不符"
        elif op=="M":
            pair=claimed.pop(key,None)
            if not pair or pair[0][0]!=addr or pair[0][4]!=who or who<40:
                problem="消息没有对应的已认领缓冲"
            elif pair[1][0]=="P":
                request=pair[1]
                if (x,y)!=request[3:5] or rc not in range(5) or (not rc and (z+40>who or y==7 and z!=12)):
                    problem="接口、类型或答复格式错误"
                delivered[request[2]]=(key,addr,y,rc,z)
            elif rc!=5 or z+40>who:
                problem="通知格式不符"
        elif op=="C":
            if (pending.get(key)!=who or who in ended or who in pulse or
                delivered.get(who)!=(key,addr,x,y,z) or rc!=(0 if y==0 else -121)):
                problem="交付未对应本次请求及合法消息"
            pulse.add(who)
        elif op=="D":
            if who in ended:
                problem="重复返回"
            ended[who]=rc
            if rc in (0,-121,-74,-110,-104):
                if commands.get(who,())[:3]!=(key,y,x):
                    problem="调用者、名额或类型不符"
                if rc in (0,-121) and (who not in pulse or delivered.get(who,(None,)*5)[3]!=z):
                    problem="没有合法交付却宣称取得答复"
                if key not in loan:
                    pending.pop(key,None)
            elif who in commands:
                problem="已交出却报未送出"
            by_pid[y]=(who,rc,x)
        elif op=="U":
            d=by_pid.pop(who,None)
            if not d or d[1:]!=(rc,7 if key==11 else key):
                problem="调用者实得结果与返回记录不同"
            elif key==7 and not rc and (x,y,z)!=POOL[core]:
                problem="调用者拿到错误水位"
            elif key==11 and (rc!=-121 or addr!=2):
                problem="未得到明确接口拒绝"
        elif op=="N":
            sync.append((stamp,addr,x,y,z))
        elif op=="I":
            if (key,addr) in items:
                problem="快照重复一项"
            items.add((key,addr))
        elif op=="S":
            actual={(k,v[1]) for k,v in loan.items() if v[0]=="B"}
            if items!=actual or len(items)!=who or who!=z or x-y!=z:
                problem="记录表与独立还原的集合不同"
            snapshots.append({"时刻":stamp,"块":z,"交出":x,"归还":y,"未归还字节":z*2048,
                              "记录本体字节":addr+who*key})
            items.clear()
        if problem:
            errors.append((num,problem))
    return {"事件":dict(collections.Counter(e[2] for e in events)),"错误":errors,
            "未归还":len(loan),"同类并发":same,"名额峰值":peak,"快照":snapshots,
            "通知控制消息和池读数":sync,"未见最终返回":sorted(set(commands)-set(ended)), "未认领":sorted(received),
            "待解析":sorted(claimed),"返回值":dict(collections.Counter(ended.values()))}


def observed_query(events,core):
    return any(e[2]=="U" and e[4]==7 and not e[-1] and e[6:9]==POOL[core] for e in events)


def pool_returns(events):
    """只认清池提交后由归还环给出的空块。R 为原描述符，A 为认领。"""
    pending={}
    returned=[]
    submitted=False
    for event in events:
        op,key,addr=event[2],event[4],event[5]
        if op=="P" and event[6:8]==(156,3):
            submitted=True
        elif submitted and op=="R" and key>32:
            pending[key]=event
        elif submitted and op=="A":
            raw=pending.pop(key,None)
            if raw and raw[5]==addr and raw[6:8]==(0,1):
                returned.append((raw[0],event[0],key,addr))
    return returned


def check_action(mode,events,core):
    ops=collections.defaultdict(list)
    for e in events:
        ops[e[2]].append(e)
    ds=collections.Counter(e[-1] for e in ops["D"])
    if mode=="并发":
        live={}
        concurrent=False
        workers=collections.defaultdict(list)
        for e in events:
            if e[2]=="P":
                concurrent |= e[7] in live.values()
                live[e[4]]=e[7]
                workers[e[-1]].append(e[7])
            if e[2]=="R":
                live.pop(e[4],None)
        if not concurrent:
            return {"未测成":"没有同类命令同时在途"}
        ok=(len(workers)==2 and all(v==[4,7]*1000 for v in workers.values())
            and len(ops["C"])==len(ops["U"])==len(ops["P"])==len(ops["D"])==4000 and ds[0]==4000
            and sum(e[6]==1 for e in ops["K"])==len(ops["P"])
            and all(e[-1]>=0 for e in ops["K"]))
        return {"通过":ok,"各调用者提交":[len(v) for v in workers.values()]}
    if mode=="名额":
        if len(ops["P"])!=32 or not ops["D"] or ops["P"][-1][0]>=ops["D"][0][0]:
            return {"未测成":"没有在第一次到期前同时占满 32 个名额"}
        ok=ds=={-110:32,-16:1} and len({e[4] for e in ops["P"]})==32
    elif mode=="超长":
        ok=not ops["P"] and ds=={-90:1}
    elif mode=="拒绝":
        ok=ds=={-121:1} and ops["D"][0][8]==2
    elif mode=="迟到":
        p=ops["P"]
        ok=(len(p)==2 and p[0][4]!=p[1][4] and ds=={-110:1,0:1} and observed_query(events,core)
            and ops["D"][0][0]<p[1][0] and len(ops["C"])==1 and ops["C"][0][3]==p[1][3])
    elif mode=="清池":
        pub=ops["P"]
        ok=ds=={0:1} and len(pub)==1 and pub[0][6:8]==(156,3)
        returned=pool_returns(events)
        ok=ok and bool(returned) and any(e[0]>returned[0][1] for e in ops["B"])
        return {"通过":ok,"清池归还数":len(returned),"首条归还和认领":returned[:1],
                "提交数":len(pub),"返回值":dict(ds)}
    elif mode=="查询":
        ok=ds=={0:1} and observed_query(events,core)
    elif mode=="失效":
        if not ops["X"] or ops["X"][0][-1]<0:
            return {"未测成":"未触发"}
        if not ops["P"] or not ops["F"] or not ops["P"][0][0]<ops["X"][0][0]<ops["F"][0][0]:
            return {"未测成":"未同时确认在途命令、触发和第 7 根中断"}
        ok=ops["F"][0][6]==2 and ds[-104]==1 and ds[-19]==1
    else:
        return {"未测成":"动作未识别"}
    return {"通过":ok,"提交数":len(ops["P"]),"返回值":dict(ds)}


def get_trace(port, prompt, folder, core):
    # 串口只生成一份冻结的数字轨迹。经工具库绑定的测试口读回，逐字核摘要。
    path = f"/tmp/e10-{core}.txt"
    digest = e9.ask(port, prompt, folder, f"轨迹指纹-{core}",
                    f"cat {DEBUG}/e10-{core} > {path} && sha256sum {path}", 60).split()[0]
    prefix, error = lab.ssh_argv("root@192.168.1.1", e9.e3.ENO2_ADDRESS, "eno2")
    if error:
        raise RuntimeError(error)
    result = lab.run(prefix + ["cat " + path], 120, None)
    if result.returncode or hashlib.sha256(result.stdout.encode()).hexdigest() != digest:
        raise RuntimeError("未取回完整轨迹")
    (Path(folder) / f"轨迹-{core}.txt").write_text(result.stdout)
    return trace_check(result.stdout, core),events_of(result.stdout)


def health(port, prompt, folder, tag, core):
    device = "platform/" + e9.CORES[core]
    text = e9.ask(port, prompt, folder, tag,
                  f"devlink -j health diagnose {device} reporter firmware", 30)
    found = extract(json.loads(text))
    if len(found) != 1:
        raise ValueError("无法唯一定位本核的诊断快照")
    return found[0]


def extract(value):
    if isinstance(value, dict):
        if "sent" in value and "outstanding" in value:
            return [value]
        value = list(value.values())
    if isinstance(value, list):
        return [row for v in value for row in extract(v)]
    return []


def online(s, core):
    return (s["phase"] == 2 and s.get("ready_magic")==0x4e52522e and
            0<s.get("ready_ns",0)<=s.get("opened_ns",-1) and s.get("ready_irq",0)>0 and
            "first_us" in s and "query_us" in s and (s["pool"], s["low"], s["high"]) == POOL[core]
            and s["confirmed"] >= 2 and s["loan"] - s["returned"] == s["outstanding"])


def retry(events):
    kicks=[e for e in events if e[2]=="K" and not e[6]]
    if len(kicks)<2:
        return {"未测成":"缺失败或再次通知"}
    first,next_one=kicks[:2]
    if first[-1]>=0 or first[8] or first[7]!=127 or next_one[4]<=first[4]:
        return {"未测成":"未见满环、失败和新告急同时成立"}
    if next_one[8]!=0:
        return {"未测成":"重新通知时原批可能已经取走"}
    if any(e[2]=="B" for e in events[first[0]+1:next_one[0]]) or first[7]!=next_one[7] or next_one[-1]<0:
        return {"通过":False,"原因":"重复提交或没有发出通知"}
    return {"通知未重复提交":True,"后续取走有证据":any(e[2]=="B" for e in events[next_one[0]+1:])}


def held_reply(events):
    sent=[e for e in events if e[2]=="P"]
    pos=[e for e in events if e[2]=="V"]
    if len(sent)!=1 or sent[0][6:8]!=(156,4) or len(pos)!=1 or pos[0][8]!=1:
        return {"未测成":"不是单条启动命令或未确认屏蔽"}
    hits=[e for e in events if e[2]=="Y" and e[4:6]==sent[0][4:6] and e[7]==6 and 40<=e[9]<=2048-e[8]]
    if len(hits)!=1 or pos[0][6]==pos[0][7]:
        return {"未测成":"未看到对应答复描述符，不能推断固件已回复"}
    states=[e for e in events if e[2] in ("D","V","Y","O","T","Z")]
    ok=[e[2] for e in states]==list("DVYTZ") and states[0][3]==sent[0][3] and states[0][-1]==-110
    return {"描述符":hits,"收尾次序":states,"通过":ok}


def failure_record(events):
    trigger=[e for e in events if e[2]=="X" and e[-1]>=0]
    dead=[e for e in events if e[2]=="F"]
    if len(trigger)!=1 or len(dead)!=1 or trigger[0][0]>=dead[0][0]:
        return {"未测成":"未同时看到本次触发和转储完成中断"}
    tail=events[dead[0][0]+1:]
    stop=next((e[0] for e in tail if e[2]=="T"),len(events))
    closed=next((e[0] for e in tail if e[0]<stop and e[2]=="J" and e[6:9]==(0,0,1)),None)
    after=[e[0] for e in tail if e[2] in ("B","P","O") or
           e[2]=="E" or (e[2]=="J" and e[6])]
    return {"中断时阶段":dead[0][6],"关告急线":closed,"异常序号":after,
            "通过":closed is not None and not after}


def split_clock(port,prompt,args,out):
    folder=Path(args.output)
    if "qcom_nss" in out["身份"]["开头"]["加载着"]:
        raise RuntimeError("分核时钟要从未加载开始")
    path=e9.fetch_module(port,prompt,str(folder),args.manifest,"诊断",args.work)
    out["装载前"]=clock(port,prompt,e9.segment_folder(str(folder),"装载前"))
    command=f"(insmod {path} fault=5; echo $? >/tmp/e10-clock-rc) >/tmp/e10-clock-out 2>&1 &"
    e9.ask(port,prompt,folder,"启动分核观察",command,15)
    seen=set()
    for idx in range(2):
        text=e9.ask(port,prompt,folder,f"等待采样{idx}",
            f"for i in $(seq 1 65); do dmesg | grep -q 'e10 clock [01] begin' && test $(dmesg | grep -c 'e10 clock [01] begin') -gt {idx} && break; test -f /tmp/e10-clock-rc && break; sleep 1; done; dmesg | grep 'e10 clock' || true",80)
        active=set(re.findall(r"e10 clock ([01]) begin",text))-seen
        if len(active)!=1 or "missed" in text:
            raise ValueError("取数点缺失或超过观察时间，保留本次日志")
        core=active.pop()
        seen.add(core)
        try:
            out["核"+core]=clock(port,prompt,e9.segment_folder(str(folder),"核"+core))
        finally:
            e9.ask(port,prompt,folder,"已取数"+core,f"echo 15 > {DEBUG}/e10-run{core}",10)
    text=e9.ask(port,prompt,folder,"结束分核观察","for i in $(seq 1 30); do test -f /tmp/e10-clock-rc && break; sleep 1; done; cat /tmp/e10-clock-rc; dmesg | grep 'e10 clock'",40)
    out["采样过程"]=text
    out["取齐"]=text.splitlines()[0]=="0" and "missed" not in text and text.count(" end")==2


def observe(port, prompt, folder, core, diag):
    start = time.monotonic()
    samples = []
    for limit in (0, 60, 600):
        time.sleep(max(0, start + limit - time.monotonic()))
        s = health(port, prompt, folder, f"静默-{limit}", core)
        samples.append(s)
        if limit and s["syncs"] > samples[0]["syncs"]:
            break
    quiet = all(x["sent"] == samples[0]["sent"] and not x["occupied"] and online(x,core) and x["opened_ns"]==samples[0]["opened_ns"] for x in samples)
    notified = samples[-1]["syncs"] > samples[0]["syncs"] and samples[-1].get("sample_ns",-1)>samples[0].get("sample_ns",0)
    stable = []
    already_quiet=samples[0]["sos"]==samples[-1]["sos"]
    while already_quiet or time.monotonic() - start < 600:
        if already_quiet:
            break
        left = health(port, prompt, folder, f"稳定前-{time.monotonic_ns()}", core)
        time.sleep(10)
        right = health(port, prompt, folder, f"稳定后-{time.monotonic_ns()}", core)
        if right["sos"] == left["sos"]:
            break
    else:
        return {"静默": samples, "无命令": quiet, "新通知": notified, "稳定条件": False}
    for n in range(5):
        if n:
            time.sleep(30)
        if diag:
            e9.ask(port, prompt, folder, f"记账{n}", f"echo 12 > {DEBUG}/e10-run{core}", 10)
        stable.append(health(port, prompt, folder, f"快照{n}", core))
    return {"静默": samples, "无命令": quiet, "新通知": notified, "稳定条件": True, "快照": stable,
            "快照对账": all(online(x, core) for x in stable)}


def experiment(port, prompt, args, out):
    folder, core = str(args.output), args.core
    mode = args.action
    ctl = f"{DEBUG}/e10-run{core}"
    if mode=="分段核账":
        pool_audit(port,prompt,args,out)
    elif mode=="分核时钟":
        split_clock(port,prompt,args,out)
    elif mode=="固件环":
        start=time.monotonic()
        samples=[]
        while True:
            sample=[e9.peek(port,prompt,folder,f"{len(samples)}-{tag}",addr,1)[0] for tag,addr in (("填充",0x3ab2b01c),("收包",0x3ab3b018),("发包",0x3ab03010))]
            samples.append([time.monotonic()-start,sample,health(port,prompt,folder,"数量"+str(len(samples)),0)["loan"]])
            if all(x&1 for x in sample) or time.monotonic()-start>=600:
                break
            time.sleep(1)
        out["轮询观察"]=samples
        out["观察到打开"]=all(x&1 for x in sample)
    elif mode in ("基线", "补后","补测前","补测后","自动收发"):
        original_traffic(port, prompt, args, out)
    elif mode == "时钟":
        out.update(clock(port, prompt, folder))
    elif mode == "状态":
        out["内核记录"] = e9.ask(port, prompt, folder, "启动记录", "dmesg | grep -E 'nss|clk|firmware'; devlink health show", 60)
        out["绑定"]=e9.ask(port,prompt,folder,"设备","ls /sys/bus/platform/drivers/qcom-nss",15)
        for c in (0, 1):
            if e9.CORES[c] not in out["绑定"]:
                out[str(c)]={"通信":False,"现象":"未绑定"}
                continue
            s = health(port, prompt, folder, f"通信-{c}", c)
            out[str(c)] = {"快照": s, "通信": online(s, c)}
    elif mode == "准备":
        args.host_work = args.work
        e9.stage_prep(port, prompt, args, out, args.manifest, {})
    elif mode in ("正式加载", "诊断加载"):
        if "qcom_nss" in out["身份"]["开头"]["加载着"]:
            raise RuntimeError("已加载，不重复放开")
        if mode == "诊断加载":
            module = e9.fetch_module(port, prompt, folder, args.manifest, "诊断", args.work)
            command = f"insmod {module} target={core} fault={args.fault}"
        else:
            command = "insmod /lib/modules/$(uname -r)/qcom-nss.ko"
        out["加载"] = e9.ask(port, prompt, folder, "加载", command + "; echo rc=$?; dmesg | grep -E 'nss|firmware'", 60)
        out["加载后"] = e9.identity(port, prompt, folder, "完成")
        if mode=="诊断加载" and "qcom_nss" in out["加载后"]["加载着"]:
            out["实载参数"]=e9.ask(port,prompt,folder,"实载参数",
                "cat /sys/module/qcom_nss/parameters/fault /sys/module/qcom_nss/parameters/target",15)
            if list(map(int,out["实载参数"].split()))!=[args.fault,args.core]:
                raise ValueError("测量开关与要求不同")
    elif mode == "观察":
        out.update(observe(port, prompt, folder, core, args.diag))
        if args.diag:
            out["逐块记录"]="单独用分段核账取数，普通观察只读健康计数"
    elif mode == "轨迹":
        summary, ev = get_trace(port,prompt,folder,core)
        out.update(summary)
        out["启动和终止"]=[e for e in ev if e[2] in ("O","T","F","X","Z","H","L","Q")]
        if out.get("故障")==3 and out.get("故障所在核")==core:
            out["扣住答复"]=held_reply(ev)
        if out.get("故障")==7 and out.get("故障所在核")==core:
            out["失效证据"]=failure_record(ev)
            sequence=[e[2] for e in ev if e[2] in ("C","X","F","O","T","Z")]
            at_end=sequence==list("CCXFTZ") and [e[6:8] for e in ev if e[2]=="C"]==[(4,0),(7,0)]
            out["失效证据"]["启动末尾"]=at_end and out["失效证据"].get("中断时阶段")==1
            if "通过" in out["失效证据"]:
                out["失效证据"]["通过"] &= out["失效证据"]["启动末尾"] and not summary["错误"]
        out["首批通知"]=[e for e in ev if e[2]=="K" and e[6]==0][:4]
        out["抑制结果"]=retry(ev) if out.get("故障")==4 and out.get("故障所在核")==core else None
    elif mode in ("解绑","停点"):
        detach(port,prompt,args,out)
    elif mode=="连通":
        out.update(native(port,prompt,folder))
    else:
        operation(port,prompt,args,out)

def read_after_stop(port,prompt,folder,args,out):
    # 解绑以后仍留着的核 1，单读一次不能区分仍在工作与旧快照。
    current=health(port,prompt,folder,"重绑后核1",1)
    samples=[current]
    for delay in (60,540):
        time.sleep(delay)
        samples.append(health(port,prompt,folder,"继续核1-"+str(delay),1))
        if continued(samples):
            break
    out["核1连续读数"]=samples
    out["核1通知继续"]=continued(samples)
    if args.diag:
        out["核1查询"]=checked_query(port,prompt,folder,1)
    out["原生收发"]=native(port,prompt,folder)


def continued(samples):
    first,last=samples[0],samples[-1]
    return (all(online(s,1) and s["opened_ns"]==first["opened_ns"] for s in samples)
            and last["syncs"]>first["syncs"] and last.get("sample_ns",-1)>first.get("sample_ns",0))


def checked_query(port,prompt,folder,core):
    ctl=f"{DEBUG}/e10-run{core}"
    initial=health(port,prompt,folder,"查询前"+str(core),core)
    e9.ask(port,prompt,folder,"核实查询"+str(core),f"echo 14 > {ctl} && echo 7 > {ctl} && echo 14 > {ctl}",15)
    now=health(port,prompt,folder,"查询后"+str(core),core)
    summary,ev=get_trace(port,prompt,folder,core)
    section=boundary(ev)
    return {"前后":[initial,now],"轨迹核对":summary,
            "通过":not summary["错误"] and check_action("查询",section,core).get("通过")==True
                  and now["confirmed"]==initial["confirmed"]+1 and now["sent"]==initial["sent"]+1}


def boundary(events):
    gates=[k for k,e in enumerate(events) if e[2]=="G"]
    if len(gates)<2:
        raise ValueError("没有本次动作的两端")
    return events[gates[-2]+1:gates[-1]]


def native(port,prompt,folder):
    e9.stage_table_setup(port,prompt,folder)
    try:
        rows=[e9.ping_segment(port,prompt,folder,"恢复-"+where,where) for where in e9.PING_PORTS]
    finally:
        left=e9.e4.firewall_close(port,prompt,folder,"台子")
    return {"各口":rows,"恢复规则":left,"通过":left=="0" and all(
        s["发了"]==s["回了"]==100 and s["收的一端收到"]>=100 and s["两端对得上"] for s in rows)}


def detach(port,prompt,args,out):
    folder=str(args.output)
    out["核1解绑前"]=health(port,prompt,folder,"解绑前核1",1)
    out["核0解绑前"]=health(port,prompt,folder,"解绑前核0",0)
    ctl=f"{DEBUG}/e10-run0"
    if args.action=="停点":
        if args.core or not args.diag:
            raise ValueError("要求在以太网依赖的核 0 上用诊断模块做")
        pause=f"echo 1 > {ctl} || exit 1; " if args.point==2 else ""
        # 用该控制进程发起本次调用。控制端在内核收到停点通知后立即解绑。
        cmd=(f"({pause}(echo {args.point+20} > {ctl}) >/tmp/e10-caller 2>&1 & "
             f"p=$!; echo 13 > {ctl} && echo {ETH} > {DRIVER}/unbind; r=$?; wait $p; exit $r)")
    else:
        cmd=f"echo {ETH} > {DRIVER}/unbind"
    e9.ask(port,prompt,folder,"解绑",cmd,70)
    out["解除后"]=e9.ask(port,prompt,folder,"解除后","devlink health show; dmesg | tail -40",30)
    out["核1解绑后"]=health(port,prompt,folder,"解绑后核1",1)
    out["核0入口撤销"]=e9.ask(port,prompt,folder,"解绑状态","ls /sys/bus/platform/drivers/qcom-nss; devlink dev show",15)
    e9.ask(port,prompt,folder,"重绑",f"echo {ETH} > {DRIVER}/bind",60)
    e9.e3.wait_router_link(port,prompt,folder,"重绑后",e9.LINK_PORTS)
    out["重绑后"]=e9.ask(port,prompt,folder,"重绑状态","ls /sys/bus/platform/drivers/qcom-nss; devlink dev show",15)
    read_after_stop(port,prompt,folder,args,out)
    out["同一核1"]=len({s["opened_ns"] for s in [out["核1解绑前"],out["核1解绑后"]]+out["核1连续读数"]})==1
    out["核0已撤"]=all(e9.CORES[0] not in out[k] for k in ("核0入口撤销","重绑后"))
    if args.action=="停点":
        summary,ev=get_trace(port,prompt,folder,0)
        out["核0轨迹"]=summary
        out["并发停点"]=stopped(ev,args.point)
        if summary["错误"] or not out["核0已撤"]:
            out["并发停点"]["通过"]=False


def pool_progress(port,prompt,folder,core):
    # 只取最后一条动作边界以后的数字记录，等待与最终判断使用同一段配对逻辑。
    path=f"{DEBUG}/e10-{core}"
    prefix,error=lab.ssh_argv("root@192.168.1.1",e9.e3.ENO2_ADDRESS,"eno2")
    if error:
        raise RuntimeError(error)
    result=lab.run(prefix+["cat "+path],60,None)
    if result.returncode!=0:
        raise RuntimeError("无法读取清池进度")
    events=events_of(result.stdout)
    start=max(k for k,e in enumerate(events) if e[2]=="G")
    window=events[start+1:]
    returned=pool_returns(window)
    return bool(returned) and any(e[2]=="B" and e[0]>returned[0][1] for e in window)


def operation(port,prompt,args,out):
    folder,core,mode=str(args.output),args.core,args.action
    ctl=f"{DEBUG}/e10-run{core}"
    run=f"echo 7 > {ctl}"
    actions={
        "并发":f"(f() {{ for i in $(seq 1 1000); do echo 4 > {ctl} && {run} || return 1; done; }}; f & p=$!; f; r=$?; wait $p && test $r = 0)",
        "超长":f"echo 10 > {ctl}","拒绝":f"echo 11 > {ctl}",
        "迟到":f"(echo 1 > {ctl} || exit 1; {run} || exit 1; {run} & p=$!; sleep 1; echo 2 > {ctl} && wait $p)",
        "名额":f"(echo 1 > {ctl} || exit 1; for i in $(seq 1 33); do ({run}) & done; wait; echo 2 > {ctl})",
        "清池":f"echo 3 > {ctl}","查询":run,
        "失效":f"(echo 1 > {ctl} || exit 1; {run} & p=$!; sleep 1; echo 8 > {ctl} && wait $p && {run})",
    }
    out["前"]=health(port,prompt,folder,"前",core)
    cmd=f"echo 14 > {ctl} && "+actions[mode]
    e9.ask(port,prompt,folder,"命令",cmd,600)
    out["后"]=health(port,prompt,folder,"后",core)
    if mode in ("清池","迟到","名额"):
        deadline=time.monotonic()+(600 if mode=="清池" else 10)
        while time.monotonic()<deadline:
            s=out["后"]
            if mode=="清池" and s["returned"]>out["前"]["returned"] and s["loan"]>out["前"]["loan"] and s["sos"]>out["前"]["sos"]:
                if pool_progress(port,prompt,folder,core):
                    break
            if mode!="清池" and not s["occupied"]:
                break
            time.sleep(min(5 if mode=="清池" else 1,max(0,deadline-time.monotonic())))
            out["后"]=health(port,prompt,folder,f"继续-{time.monotonic_ns()}",core)
    if mode!="失效":
        e9.ask(port,prompt,folder,"结束标记",f"echo 14 > {ctl}",15)
    summary,ev=get_trace(port,prompt,folder,core)
    window=boundary(ev) if mode!="失效" else ev[max(k for k,e in enumerate(ev) if e[2]=="G")+1:]
    out["完整轨迹核对"]=summary
    out["位置"]=[e for e in ev if e[2]=="G"][-2:]
    delta={k:out["后"][k]-out["前"][k] for k in ("sent","confirmed","rejected","bad","claim_fail","kick_fail","late","timeout","busy","stopped","too_long","returned","loan","sos")}
    out["计数差"]=delta
    verdict=check_action(mode,window,core)
    if "通过" in verdict:
        verdict["通过"] &= not summary["错误"] and not delta["claim_fail"] and not delta["kick_fail"]
        if mode=="并发":
            verdict["通过"] &= delta["sent"]==delta["confirmed"]==4000 and not (delta["bad"] or delta["late"] or out["后"]["occupied"])
        if mode in ("迟到","名额"):
            expected=1 if mode=="迟到" else 32
            verdict["通过"] &= delta["late"]==delta["timeout"]==expected and not out["后"]["occupied"]
        if mode=="清池":
            verdict["通过"] &= min(delta["sos"],delta["loan"],delta["returned"])>0
        if mode=="失效":
            out["失效证据"]=failure_record(ev)
            verdict["通过"] &= out["失效证据"].get("通过",False) and out["后"]["phase"]==3 and delta["stopped"]==1
            out["另一核"]=checked_query(port,prompt,folder,1-core)
            out["原生收发"]=native(port,prompt,folder)
    out["命令路径"]=verdict



def read_part(folder, core, cursor, serial):
    # 只确认已经落盘、首尾相连的一段。确认以后固件活动仍在继续。
    prefix, error = lab.ssh_argv("root@192.168.1.1", e9.e3.ENO2_ADDRESS, "eno2")
    if error:
        raise RuntimeError(error)
    result = lab.run(prefix + [f"cat {DEBUG}/e10-{core}"], 60)
    path = Path(folder)/f"核{core}-记录{serial:04}.txt"
    with path.open("x") as f:
        f.write(result.stdout)
    if result.returncode != 0:
        raise RuntimeError("分段记录没有取全")
    chunk = events_of(path.read_text(), cursor)
    upto = cursor + len(chunk)
    if chunk:
        ack = lab.run(prefix + [f"echo {(1<<32)+upto} > {DEBUG}/e10-run{core}"], 15)
        if ack.returncode != 0:
            raise RuntimeError("确认记录末尾失败，保留本段")
    return chunk


def drain(folder,core,events,parts):
    chunk=read_part(folder,core,len(events),len(parts))
    if events and chunk and chunk[0][1]<events[-1][1]:
        raise ValueError("核内时间倒退")
    parts.append([len(events),len(chunk)])
    events.extend(chunk)


def pool_wait(folder,core,events,parts,end):
    while time.monotonic()<end:
        time.sleep(max(0,min(8,end-time.monotonic())))
        drain(folder,core,events,parts)


def observe_pool(port,prompt,folder,core,events,parts,label):
    ctl=f"{DEBUG}/e10-run{core}"
    samples=[health(port,prompt,folder,label+"起点",core)]
    start=time.monotonic()
    for limit in (60,600):
        pool_wait(folder,core,events,parts,start+limit)
        samples.append(health(port,prompt,folder,label+str(limit),core))
        if samples[-1]["syncs"]>samples[0]["syncs"]:
            break
    first,last=samples[0],samples[-1]
    active=all(online(s,core) and s["opened_ns"]==first["opened_ns"] for s in samples)
    notified=last["syncs"]>first["syncs"] and last.get("sample_ns",0)>first.get("sample_ns",0)
    shots=[]
    # 五个快照都是在模块中持锁取得。外面的健康读数只供对照。
    for idx in range(5):
        if idx:
            pool_wait(folder,core,events,parts,epoch+30*idx)
        else:
            epoch=time.monotonic()
        e9.ask(port,prompt,folder,label+"记账"+str(idx),f"echo 12 > {ctl}",10)
        shots.append(health(port,prompt,folder,label+"健康"+str(idx),core))
    drain(folder,core,events,parts)
    snaps=[e for e in events if e[2]=="S"][-5:]
    if len(snaps)!=5 or any(b[1]-a[1]<29_000_000_000 for a,b in zip(snaps,snaps[1:])):
        raise ValueError("五次快照或间隔不完整")
    gaps=[(e[1]-max((r[1] for r in events[:e[0]] if r[2] in ("s","O")),default=e[1]))/1e9 for e in snaps]
    return {"静默":samples,"无命令":active and all(not s["occupied"] and s["sent"]==first["sent"] for s in samples),
            "新通知":notified,"快照旁的健康读数":shots,"快照前无告急秒数":gaps,
            "稳定条件":gaps[0]>=10,"快照序号":[e[0] for e in snaps]}


def pool_audit(port,prompt,args,out):
    core,folder=args.core,args.output
    if args.fault not in (0,4) or "qcom_nss" in out["身份"]["开头"]["加载着"]:
        raise ValueError("分段核账从未加载的手动镜像开始")
    args.action="诊断加载"
    try:
        experiment(port,prompt,args,out)
    finally:
        args.action="分段核账"
    if "实载参数" not in out:
        raise RuntimeError("诊断模块未装载")
    events=[]
    parts=out["记录起点和条数"]=[]
    ctl=f"{DEBUG}/e10-run{core}"
    drain(folder,core,events,parts)
    out["初次观察"]=observe_pool(port,prompt,folder,core,events,parts,"初次")
    if args.fault==4:
        out["抑制结果"]=retry(events)
    else:
        out["清池前"]=health(port,prompt,folder,"清池前",core)
        # 清池两侧都留下持锁取的集合；连续补充单独列为对照。
        e9.ask(port,prompt,folder,"清池提交",f"echo 12 > {ctl} && echo 14 > {ctl} && echo 3 > {ctl}",30)
        begin=time.monotonic()
        drain(folder,core,events,parts)
        gate=max(e[0] for e in events if e[2]=="G")
        last_sos=max((e[1] for e in events[:gate] if e[2] in ("s","O")),default=events[gate][1])
        out["清池前无告急秒数"]=(events[gate][1]-last_sos)/1e9
        while True:
            section=events[gate+1:]
            matched=pool_returns(section)
            if matched and any(e[2]=="B" and e[0]>matched[0][1] for e in section):
                break
            if time.monotonic()-begin>=600:
                break
            pool_wait(folder,core,events,parts,min(begin+600,time.monotonic()+5))
        e9.ask(port,prompt,folder,"清池结束",f"echo 14 > {ctl} && echo 12 > {ctl}",15)
        drain(folder,core,events,parts)
        out["命令路径"]=check_action("清池",boundary(events),core)
        out["清池后"]=health(port,prompt,folder,"清池后",core)
        out["再次观察"]=observe_pool(port,prompt,folder,core,events,parts,"再次")
        out["满足原清池前提"]=out["初次观察"]["稳定条件"] and out["清池前无告急秒数"]>=10
        again=next((e[0] for e in events if matched and e[0]>matched[0][1] and e[2]=="s"),len(events))
        out["清池后告急再补"]=any(e[2]=="B" and e[0]>again for e in events)
    summary=trace_check(None,core,events)
    out["逐块核对"]=summary
    out["集合相符"]=not summary["错误"] and len(summary["快照"])==(5 if args.fault else 12)


def check_pair(base,out,subset):
    if (not out["启动号"] or out["启动号"]!=base["启动号"] or base["引导"]!=out["引导"]
            or base["动作"]!=("补测前" if subset else "基线") or not base["读完"]
            or not subset and not base["段完整"]
            or [r["名字"] for r in base["各段"]]!=[r["名字"] for r in out["各段"]]):
        raise ValueError("不是本次引导同一组负载的完整基线")


def original_traffic(port, prompt, args, out):
    folder = args.output
    loaded=args.action in ("补后","补测后","自动收发")
    subset=args.only if args.action in ("补测前","补测后") else None
    if loaded:
        out["补充"]=[health(port,prompt,folder,"起点核"+str(c),c) for c in (0,1)]
        if not all(online(s,k) and s["loan"]>0 for k,s in enumerate(out["补充"])):
            out["未执行"]="未建立通信或未交出空缓冲"
            return
    before = e9.qid2rid(port, prompt, folder, "表-前")
    out["开头的表"] = [f"{n:08x}" for n in before]
    e9.stage_table_setup(port, prompt, folder)
    try:
        for tag in ("前", "后"):
            out["固件环2-" + tag] = [e9.peek(port, prompt, folder, name + tag, reg, 1)[0] for name,reg in (("填充",0x3ab2b01c),("接收",0x3ab3b018),("发送",0x3ab03010))]
            out["内存-"+tag] = e9.ask(port,prompt,folder,"内存-"+tag,"grep -E 'MemAvailable|Slab' /proc/meminfo; cat /proc/uptime",15)
            if tag == "前":
                out["各段"] = traffic(port,prompt,folder,loaded,subset)
    finally:
        out["放行残留"] = e9.e4.firewall_close(port, prompt, folder, "台子")
    after = e9.qid2rid(port, prompt, folder, "表-后")
    out["末尾的表"] = [f"{n:08x}" for n in after]
    out["表稳定"] = before == after
    if subset:
        out["本次补测"]=subset
        if len(subset)!=len(set(subset)) or set(subset)!={s["名字"] for s in out["各段"]}:
            raise ValueError("补测的负载缺少或重复")
    else:
        out["连通"]=e9.connectivity(out["各段"],None)
    out["没有取得有效读数的段"]=[s["名字"] for s in out["各段"] if not s["量成了"]]
    out["段完整"] = [s["名字"] for s in out["各段"]] == e9.QUEUE_SEGMENTS
    out["队列问题"] = [s["名字"] for s in out["各段"] if not s["涨了的队列"]
                     or any(q not in range(16,20) or e9.ring_of(after,q) != q - 4 for q in s["涨了的队列"])]
    out["逐包未齐"]=[s["名字"] for s in out["各段"] if "逐包" in s and not s["逐包"]["全到"]]
    if args.action in ("补后","补测后"):
        base = json.loads(Path(args.before).read_text())
        check_pair(base,out,subset)
        out["前后"] = e9.judge_pair(base, out, "甲")


def traffic(port,prompt,folder,loaded,subset):
    names=[n for n in e9.QUEUE_SEGMENTS if not subset or n in subset]
    result=[]
    tags=[n for n in names if n.startswith("VLAN")]
    for name in names:
        if name.startswith("VLAN"):
            if name==tags[0]:
                with vlan_group(port,prompt,folder):
                    for tag in tags:
                        result.append(measure_segment(port,prompt,folder,loaded,tag))
        else:
            result.append(measure_segment(port,prompt,folder,loaded,name))
    return result


def measure_segment(port,prompt,folder,loaded,name):
    previous = e9.core_module_state(port,prompt,folder,name+"开始")
    if name == "过载":
        segment = e9.flood_segment(port,prompt,folder)
    elif name.startswith("VLAN"):
        segment = watched_probe(port,prompt,folder,name,"vlan",int(name[-1]))
        segment["VLAN探测"]=e9.e4.host_ping(folder,name+"探测",e9.VLAN_HOST,e9.VLAN_ROUTER,3)
    elif name in ("广播","多播"):
        kind = "broadcast" if name == "广播" else "multicast"
        segment = (watched_probe(port,prompt,folder,name,kind,0) if kind=="multicast"
                   else e9.probe_segment(port,prompt,folder,name,kind,0,True,"rx_"+kind))
    else:
        segment, = e9.run_segments(port,prompt,folder,None,[name])
    now = e9.core_module_state(port,prompt,folder,name+"结束")
    segment["核和模块"] = [previous, now]
    actual = set(now.split("|")[0].split())
    segment["核和模块没有变"] = previous == now and actual == (set(e9.CORES) if loaded else set())
    segment.update(e9.segment_measured(segment))
    return segment


# 两端用同一个序号格式。路由器直接读 lan2 上的标签，也处理网卡剥离标签的情况。
# 只输出计数、序号和优先级。
RECEIVER = r"""
import json,socket,struct,sys,time
mode,group,local,device,port,vid,source,destination=sys.argv[1:]
idx=socket.if_nametoindex(device)
port,vid=int(port),int(vid)
if mode=="vlan":
    s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(3))
    s.bind((device,0))
    s.setsockopt(263,8,1)
else:
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    s.setsockopt(socket.IPPROTO_IP,49,0)
    s.setsockopt(socket.IPPROTO_IP,8,1)
    s.bind((group,port))
    s.setsockopt(socket.IPPROTO_IP,socket.IP_ADD_MEMBERSHIP,socket.inet_aton(group)+socket.inet_aton(local))
s.settimeout(.25)
print("ready",flush=True)
end=time.monotonic()+60
got={}
duplicates=0
while time.monotonic()<end:
    try:
        data,info,flags,peer=s.recvmsg(2048,256)
    except socket.timeout:
        continue
    if mode=="vlan":
        if peer[2]==4 or len(data)<42:
            continue
        kind=int.from_bytes(data[12:14],"big")
        if kind==0x8100:
            tag=int.from_bytes(data[14:16],"big")
            kind=int.from_bytes(data[16:18],"big")
            data=data[18:]
        else:
            tag=next((struct.unpack_from("=H",v,16)[0] for l,k,v in info
                      if l==263 and k==8 and len(v)>=18 and struct.unpack_from("=I",v)[0]&16),None)
            data=data[14:]
        if kind!=0x800 or tag is None or tag&4095!=vid or data[9]!=17:
            continue
        if data[12:20]!=socket.inet_aton(source)+socket.inet_aton(destination):
            continue
        h=(data[0]&15)*4
        if int.from_bytes(data[h+2:h+4],"big")!=port:
            continue
        data=data[h+8:]
        prio=tag>>13
    else:
        if peer[0]!=source or not any(l==0 and k==8 and struct.unpack_from("=I",v)[0]==idx for l,k,v in info):
            continue
        prio=-1
    if len(data)!=219 or not data.startswith(b"E-0009 probe ") or not data[13:19].isdigit():
        continue
    n=int(data[13:19])
    duplicates+=int(n in got)
    got[n]=prio
    end=time.monotonic()+2
s.close()
if sys.stdin.readline().strip()!="done":
    sys.exit(1)
print(json.dumps([sorted(got.items()),duplicates]))
"""


def probe_evidence(data,priority):
    rows,duplicates=data
    numbers=[n for n,p in rows if p==priority]
    expected=set(range(e9.PROBE_COUNT))
    return {"实收":len(rows),"符合的序号":len(numbers),"重复":duplicates,
            "缺少":sorted(expected-set(numbers)),"优先级分布":dict(collections.Counter(p for n,p in rows)),
            "全到":len(rows)==len(numbers)==len(expected) and set(numbers)==expected and not duplicates}


def watched_probe(port,prompt,folder,name,kind,priority):
    vlan=kind=="vlan"
    argv=["python3","-B","-u","-c",RECEIVER,kind,e9.e3.MULTICAST,e9.e3.USB_ADDRESS,
          "lan2" if vlan else e9.e4.USB,str(e9.PROBE_PORT),str(e9.VLAN_ID),
          e9.VLAN_HOST if vlan else e9.e4.ENO2_ADDRESS,e9.VLAN_ROUTER]
    if vlan:
        prefix,error=lab.ssh_argv("root@192.168.1.1",e9.e3.ENO2_ADDRESS,"eno2")
        if error:
            raise RuntimeError(error)
        argv=prefix+[shlex.join(argv)]
    err=""
    proc=subprocess.Popen(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,stdin=subprocess.PIPE)
    try:
        if not select.select([proc.stdout],[],[],20)[0] or proc.stdout.readline().strip()!="ready":
            raise RuntimeError("接收程序没有就绪")
        segment=e9.probe_segment(port,prompt,folder,name,kind,priority,True,None if vlan else "rx_multicast")
        result,err=proc.communicate('done\n',timeout=65)
        if proc.returncode:
            raise RuntimeError("接收程序退出异常")
        data=json.loads(result)
        save(Path(folder)/name/"实收序号.json",data)
        segment["逐包"]=probe_evidence(data,priority if vlan else -1)
        return segment
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        message=proc.stderr.read() if not proc.stderr.closed else err
        if message:
            (Path(folder)/(name+"接收错误.txt")).write_text(e9.masked(message))


@contextlib.contextmanager
def vlan_group(port,prompt,folder):
    vid=str(e9.VLAN_ID)
    device="eno2."+vid
    router="lan2."+vid
    if Path("/sys/class/net",device).exists():
        raise RuntimeError("同名接口已存在")
    created=False
    try:
        commands=[["link","add","link","eno2","name",device,"type","vlan","id",vid,"egress-qos-map"]
                  +[f"{n}:{n}" for n in range(8)],
                  ["addr","add",e9.VLAN_HOST+"/24","dev",device],["link","set",device,"up"]]
        for idx,cmd in enumerate(commands):
            if e9.host(["sudo","-n","ip"]+cmd,folder,"VLAN建"+str(idx))[0]:
                raise RuntimeError("主机 VLAN 失败")
            created=True
        e9.ask(port,prompt,folder,"VLAN建",f"ip link add link lan2 name {router} type vlan id {vid}",15)
        try:
            e9.ask(port,prompt,folder,"VLAN地址",f"ip addr add {e9.VLAN_ROUTER}/24 dev {router} && ip link set {router} up",15)
            # 让邻居解析和建接口时产生的流量留在各段计数以前。探测回复另报。
            e9.e4.host_ping(folder,"VLAN预热",e9.VLAN_HOST,e9.VLAN_ROUTER,3)
            yield
        finally:
            e9.ask(port,prompt,folder,"VLAN撤",f"ip link del {router}",15)
    finally:
        if created and e9.host(["sudo","-n","ip","link","del",device],folder,"VLAN恢复")[0]:
            raise RuntimeError("主机 VLAN 未撤销")


def self_test():
    assert [e9.ring_of(e9.EXPECTED_TABLE,q) for q in range(16,20)] == [12,13,14,15]
    assert not address_ok(0x40ffffff) and address_ok(0x41000000) and not address_ok(0xfffff801)
    assert clock_fields(0x101) == (1,1,0,0)
    assert clock_fields(0x100105) == (1,5,0,1)
    test = ("6 0\n0 1 P 12 1 1090519040 156 7 0 23\n1 2 R 0 1 1090519040 1 6 0 52\n"
            "2 3 A 0 1 1090519040 0 0 0 0\n3 4 M 52 1 1090519040 156 7 12 0\n4 5 C 12 1 1090519040 7 0 12 0\n5 6 D 12 1 0 7 23 0 0")
    assert not trace_check(test,0)["错误"]
    assert trace_check(test.replace("D 12","D 13"),0)["错误"]
    assert trace_check(test.replace("A 0 1","A 0 2"),1)["错误"]
    assert trace_check(test.replace("P 12","P 14"),1)["错误"]
    example=events_of("6 0\n0 1 P 1 1 1090519040 156 4 0 3\n1 2 D 1 1 0 4 3 0 -110\n2 3 V 0 0 0 0 1 1 -110\n3 4 Y 0 1 1090519040 0 6 0 44\n4 5 T 0 0 0 0 0 0 0\n5 6 Z 0 0 0 0 0 0 0")
    assert held_reply(example)["通过"]
    assert "未测成" in held_reply(example[:3]+example[4:])
    assert len(e9.QUEUE_SEGMENTS) == 20
    assert not online(dict(phase=2,pool=8704,low=4352,high=8704,confirmed=2,loan=5,returned=2,outstanding=1),0)


def rate_groups(paths):
    # 前三个目录是同一次未加载的连续三遍，其余为二十遍补后读数。追加对照按对给出。
    docs=[json.loads(path.read_text()) for path in paths]
    if len(docs)<23 or (len(docs)-23)%2 or len(docs)>31:
        raise ValueError("三遍未加载、二十遍补后和至多四对追加对照")
    if len({str(path.resolve()) for path in paths})!=len(paths):
        raise ValueError("重复使用同一份读数")
    controls=docs[:3]+docs[23:]
    if any(row["动作"]!="基线" or not row["读完"] for row in controls):
        raise ValueError("对照身份不符")
    pairs=[(docs[0],docs[1]),(docs[1],docs[2])]+list(zip(docs[23::2],docs[24::2]))
    ctrl=[e9.judge_pair(a,b,"甲")["速率"] for a,b in pairs]
    if not all(ctrl):
        raise ValueError("同一对照不能跨启动")
    boots=docs[3:23]
    if any(d.get("未执行") or not d.get("段完整") or not d.get("读完") for d in boots):
        raise ValueError("存在未执行或未测全的引导，保留启动结果，不能就速率判通过")
    if len({b["启动号"] for b in boots})!=20:
        raise ValueError("同一启动重复计入")
    results={}
    for power in (e9.COLD,e9.WARM):
        group=[r for r in boots if r["引导方式核对"][power] is None]
        if len(group)!=10 or any(r["动作"]!="补后" for r in group):
            raise ValueError("冷热引导未各有十遍")
        results[power]={}
        for name in ctrl[0]:
            values=[r.get("前后",{}).get("速率",{}).get(name) if r["读完"] else None for r in group]
            cc=[r.get(name) for r in ctrl]
            if any(not c or c.get("变化") is None for c in cc):
                results[power][name]={"结论":"缺少对照读数"}
            else:
                results[power][name]=e9.group_verdict(values,cc[:2],cc[2:])
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--action",choices="分段核账 补测前 补测后 自动收发 时钟 分核时钟 固件环 准备 基线 正式加载 诊断加载 补后 状态 观察 轨迹 并发 超长 拒绝 迟到 名额 清池 查询 失效 解绑 停点 连通".split())
    parser.add_argument("--core",type=int,choices=(0,1),default=0)
    parser.add_argument("--fault",type=int,default=0,choices=(0,1,2,3,4,7,8))
    parser.add_argument("--point",type=int,choices=range(1,5))
    parser.add_argument("--diag",action="store_true")
    parser.add_argument("--device",default="/dev/ttyUSB0")
    parser.add_argument("--work",default="/tmp/E-0010")
    parser.add_argument("--before")
    parser.add_argument("--only",nargs="+",choices=e9.QUEUE_SEGMENTS)
    parser.add_argument("--rates",nargs="+",type=Path)
    parser.add_argument("--compare-prep",choices=["四环","分散","分离"])
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    if args.rates:
        result=rate_groups(args.rates)
        if args.output:
            if not args.output.resolve().is_relative_to("/tmp/E-0010"):
                raise ValueError("汇总目录不属于本实验")
            args.output.mkdir(parents=True,exist_ok=False)
            save(args.output/"汇总.json",result)
            print(json.dumps({"汇总":str(args.output/"汇总.json")},ensure_ascii=False))
        else:
            print(json.dumps(result,ensure_ascii=False))
        return
    if args.self_test:
        self_test()
        print(json.dumps({"self_test":True}))
        return
    if bool(args.only)!=(args.action in ("补测前","补测后")):
        parser.error("只在补测时列出受影响的负载")
    if not args.action or not args.output or (args.action in ("补后","补测后") and not args.before) or (args.action=="停点" and not args.point):
        parser.error("缺少动作、输出、基线或停点")
    if Path(args.work).resolve()!=Path("/tmp/E-0010") or not args.output.resolve().is_relative_to("/tmp/E-0010"):
        parser.error("原始读数只放本实验临时目录")
    args.manifest = json.loads((HERE/"清单.json").read_text())
    session(args.work,e9.e3)
    args.output.mkdir(parents=True,exist_ok=False)
    port = lab.open_serial(args.device,115200,str(args.output/"串口.log"))
    port.log = e9.MaskedLog(port.log)
    prompt = re.compile(lab.LINUX_PROMPT.encode())
    out = {"动作":args.action,"核":args.core,"故障":args.fault,"停点":args.point,"读完":False}
    try:
        if lab.console_is_booting(port,0.5):
            raise RuntimeError("控制台尚在启动")
        e9.define_helpers(port,prompt,args.output)
        identity = e9.identity(port,prompt,args.output,"开始")
        out.update({"身份":{"开头":identity},"启动号":identity["引导"]})
        if args.compare_prep:
            if args.action != "准备":
                raise ValueError("仅用于环对照准备")
            test = json.loads((HERE.parent/"E-0011/清单.json").read_text())
            meta=test["产物"][args.compare_prep]
            check_image(identity,meta)
            out["引导"]=boot_record(identity,args.work,[meta["sha256"]])
        else:
            check_image(identity,args.manifest)
            out["引导"]=boot_record(identity,args.work,[row["sha256"] for row in args.manifest["镜像"].values()])
            out["引导方式核对"]={kind:e9.power_problem(e9.read_boot_records(str(usb.workdir(args.work))),identity["引导"],kind)
                                  for kind in (e9.COLD,e9.WARM)}
            loaded="qcom_nss" in identity["加载着"].split()
            if args.action in ("基线","补后","补测前","补测后","自动收发","分段核账"):
                image="正式" if args.action=="自动收发" else "manual"
                if out["引导"]["镜像的sha256"]!=args.manifest["镜像"][image]["sha256"]:
                    raise ValueError("手动加载和自动加载镜像不符合指定动作")
            if loaded:
                params=e9.ask(port,prompt,args.output,"实载参数","(cd /sys/module/qcom_nss && if test -e parameters/fault; then cat parameters/fault parameters/target; else echo normal; fi)",15)
                out["实载参数"]=params
                if args.action not in ("准备","时钟","状态") and args.diag!=(params!="normal"):
                    raise ValueError("要求的模块和实际不同")
                if params!="normal":
                    actual,which=map(int,params.split())
                    out["故障"],out["故障所在核"]=actual,which
                    if args.action=="失效" and (actual!=8 or which!=args.core):
                        raise ValueError("没有为指定核启用运行期失效测量")
            if args.action in ("基线","补测前") and loaded:
                raise ValueError("已加载不能作基线")
            if args.action in ("补后","补测后","自动收发") and (not loaded or args.diag):
                raise ValueError("补后验收须用正式驱动")
            if args.action in ("停点","名额","迟到","拒绝","清池","并发","超长","查询","轨迹","失效") and not args.diag:
                raise ValueError("此项需要测量模块")
        level=e9.ask(port,prompt,args.output,"控制台级别","cut -f1 /proc/sys/kernel/printk",15)
        try:
            e9.ask(port,prompt,args.output,"暂关控制台","dmesg -n 1",15)
            experiment(port,prompt,args,out)
        finally:
            e9.ask(port,prompt,args.output,"恢复控制台",f"dmesg -n {int(level)}",15)
        end = e9.identity(port,prompt,args.output,"末尾")
        out["身份"]["末尾"] = end
        out["读完"] = out["启动号"] == end["引导"] and bool(out["启动号"])
    finally:
        lab.close_serial(port)
        save(args.output/"读数.json",out)
    print(json.dumps({"读完":out["读完"],"目录":str(args.output)},ensure_ascii=False))
    if not out["读完"]:
        sys.exit(1)


def check_image(identity,manifest):
    for filename,key in manifest["板上文件"].items():
        if identity.get(filename,"").split(" ")[0] != key:
            raise ValueError("镜像身份不符 "+filename)


if __name__=="__main__":
    main()


