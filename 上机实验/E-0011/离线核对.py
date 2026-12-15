#!/usr/bin/env python3
"""本机离线核对。只读正式设计、实验清单、实际模块输入，测试参数及判定函数。"""
from pathlib import Path
import sys, json, re, runpy, argparse
from unittest.mock import patch
sys.dont_write_bytecode=True
here=Path(__file__).resolve().parent
base=here.parents[1]
code=base.parent/"worktrees/openwrt-nss-adaptation-workrepo/tmp/p2-communication/compare"
ten=runpy.run_path(str(here.parent/"E-0010/E-0010.py"))
eleven=runpy.run_path(str(here/"E-0011.py"))
plan=eleven["PLAN"]


def require(value,reason):
    if not value:
        raise ValueError(reason)


def must_fail(fn,*args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("错误输入被接受 "+fn.__name__)


def layouts(src):
    text=(base/"各阶段设计/阶段一/4-多环和日常功能.md").read_text().split("## 十一、十四个")[1]
    expected=[r.split("|")[3:6] for r in text.splitlines() if re.match(r"^\| [2-5]（|^\| 5、6",r)]
    require(len(expected)==4,"设计表缺行")
    phy=[int(x) for x in re.findall(r"\d+",re.search(r"physical\[\] = \{([^}]+)",src)[1])]
    low=[list(map(int,re.findall(r"\d+",line))) for line in
         re.findall(r"\{([^}]+)\}",src.split("low[][6] = {")[1].split("};")[0])]
    dev=(code/"ppe_netdev.c").read_text()
    edma=(code/"edma.c").read_text()
    soc=(code/"ppe.c").read_text()
    conf={k:int(v) for k,v in re.findall(r"\.(\w+)\s*=\s*(\d+),",soc)}
    for data,phrases in ((dev,["ring = soc->edma_tx_ring_first;", "tx_ring_base = ring;", "ring += ppe_dev->ports[i]->num_txq;","cpu % port->num_txq == queue"]),
        (src,["int id = port->tx_ring_base + q;","low[layout][2 * (i - 2) + q] : q;",
              "edma->to_cmpl[id] = c;","edma->to_queue[c][i] = q;","ring->id = physical[q];",
              "q = edma->to_queue[cmpl_idx][i];","netdev_get_tx_queue(port->netdev, q);",
              "netdev_tx_completed_queue(txq, pkts[i], bytes[i]);","ring = edma_tx_ring_get(ppe_dev, i, q);",
              "netif_tx_wake_queue(txq);","cmpl_idx = cmpl_ring - edma->txcmpl;"]),
        (edma,["edma->txcmpl[edma->to_cmpl[ring->id]].id << shift",'"txcmpl", "txcmpl", i, edma_tx_irq'])):
        for phrase in phrases:
            require(phrase in data,"取值代码已变，需按实际调用复核 "+phrase)
    results={}
    for layout,name in enumerate(eleven["NAMES"]):
        cpu=plan["中断对应核心"][name]
        require(cpu==([0,1,2,3],[0,1,2,3,0,3],[0,1,2,3,0,1])[layout],"中断核心不符")
        require(phy[:len(cpu)]==plan["硬件环"][name],"中断顺序不符")
        rid=conf["edma_tx_ring_first"]
        origins={}
        actual=[]
        reverse={}
        words=[0,0]
        for port in range(2,7):
            high=port>=conf["first_xgmac_port"]
            n=conf["edma_tx_rings_xgmac" if high else "edma_tx_rings_gmac"]
            design=list(map(int,re.findall(r"\d+",expected[min(port-2,3)][layout])))
            for q in range(n):
                k=q if high else low[layout][2*(port-2)+q]
                row=(port,q,rid,phy[k],k,cpu[k])
                require(phy[k]==design[q] and phy[k] not in (0,2),f"{name} 口、队列、发包环、完成环、中断、核心 {row} 应为完成环 {design[q]}")
                require((k,port) not in reverse,"同一完成环对同一口有两条队列")
                reverse[k,port]=q
                origins[rid]=(port,q)
                words[rid//10-1]|=phy[k]<<(3*(rid%10))
                actual.append(row)
                rid+=1
        decoded=eleven["decode"](words)
        require(decoded==plan["逐发包环"][name],"和实验清单不符")
        for rid,hw in enumerate(decoded,10):
            p,q=origins[rid]
            require(reverse[phy.index(hw),p]==q,"给另一条队列记账或唤醒")
        results[name]=actual
    return results


def traffic(sender,amount,start=100):
    ev=[(start,{"event":"start","data":{"timestamp":{"timemillisecs":start*1000}}})]
    for k in range(30):
        total={"start":k,"end":k+1,"bytes":amount,"sender":sender}
        ev.append((start+k+1.02,{"event":"interval","data":{"sum":total,"streams":[{"sender":sender}]*64}}))
    ev.append((start+30.1,{"event":"end","data":{"sum_sent":{"bytes":amount*30,"retransmits":7},"sum_received":{"bytes":amount*30},"streams":[{}]*64}}))
    return ev


def check_rates():
    send,receive=traffic(True,800),traffic(False,500)
    pair=eleven["flow_pair"]
    for a,b,rev in ((send,receive,False),(receive,send,True)):
        got=pair(a,b,rev)
        require(got["接收"]["秒"][3][2]==500 and got["发送"]["合计"]["retransmits"]==7,"方向错误")
    must_fail(pair,send,send,False)
    must_fail(pair,receive,receive,True)
    must_fail(pair,send,receive[:3]+receive[4:],False)
    zero=pair(send,traffic(False,0),False)
    require(eleven["rate"](zero["接收"]["秒"])==0,"真实零速率被排除")
    a,b={"主机":[107,108],"设备":[9,9.1]},{"主机":[120,121],"设备":[22,22.1]}
    windows=[(100,160),(105,135)]
    eleven["duration"](a,b,windows)
    must_fail(eleven["duration"],dict(a,主机=[99,101]),b,windows)
    must_fail(eleven["duration"],a,dict(b,主机=[136,150]),windows)
    main=pair(traffic(True,100,105),traffic(False,100,105),False)["接收"]
    long={"最早":100,"最晚":100.1,"秒":[[k,k+1,50 if 5<=k<35 else 10000,0] for k in range(60)]}
    aligned=eleven["align"](main,long,60)
    require(all(abs(row["速率"]-.0004)<1e-8 for row in aligned),"并发以外污染")
    must_fail(eleven["align"],main,dict(long,最晚=107),60)
    must_fail(eleven["align"],main,dict(long,秒=long["秒"][:34]),60)


def check_stop():
    fn=ten["stopped"]
    for point in range(1,5):
        events=[]
        if point>1:events.append(("P",56,1,0,156,7,0,11))
        if point>=3:events.append(("C",56,1,0,7,0,12,0))
        events.extend([("W",56,0,0,point,0,0,0),("T",56,point,0,1,1,0,0)])
        if point==4:
            events.append(("Q",56,0,0,4,0,1,0))
        else:
            events.append(("w",56,1,0,*{1:(1,0,0),2:(2,1,1),3:(4,1,0)}[point],0))
            events.append(("D",56,1,0,7,11,0,{1:-19,2:-104,3:0}[point]))
            events.append(("U",11,7,0,8704,4352,8704,{1:-19,2:-104,3:0}[point]))
        events.append(("Z",0,0,0,0,0,0,0))
        events=[(k,k,*e) for k,e in enumerate(events)]
        require(fn(events,point).get("通过"),"正确停点没有通过")
        stale=[(*e[:3],55,*e[4:]) if e[2]=="W" else e for e in events]
        require("通过" not in fn(stale,point),"旧事件冒充新停点")
        expired=[(*e[:4],0,*e[5:]) if e[2]=="T" else e for e in events]
        require("通过" not in fn(expired,point),"条件消失仍然通过")
        fail=[(*e[:-1],-110) if e[2] in ("D","Q") else e for e in events]
        if point==4:fail=[(*e[:7],1,0,0) if e[2]=="Q" else e for e in fail]
        require(fn(fail,point).get("通过")==False,"错误终态被接受")
    s=dict(phase=2,pool=2048,low=1024,high=2048,confirmed=2,loan=2,returned=1,outstanding=1,
           ready_magic=0x4e52522e,ready_irq=1,ready_ns=1,opened_ns=2,first_us=14,query_us=15,syncs=5,sample_ns=20)
    require(not ten["continued"]([s,s]),"旧通知被接受")
    require(ten["continued"]([s,dict(s,syncs=6,sample_ns=21)]),"新通知被拒绝")
    require(not ten["continued"]([s,dict(s,syncs=6,sample_ns=21,opened_ns=10)]),"跨绑定被接受")



def check_trajectory():
    e=ten["trace_check"]
    ok=("7 0\n0 1 P 10 1 1090519040 156 7 0 82\n1 2 R 0 1 1090519040 1 6 0 52\n"
        "2 3 A 0 1 1090519040 0 0 0 0\n3 4 M 52 1 1090519040 156 7 12 0\n"
        "4 5 C 10 1 1090519040 7 0 12 0\n5 6 D 10 1 0 7 82 0 0\n6 7 U 82 7 0 8704 4352 8704 0")
    require(not e(ok,0)["错误"],"合法调用被拒")
    for a,b in (("C 10","C 11"),("M 52","M 39"),("D 10","D 12"),("U 82","U 83"),("156 7 12","156 4 12"),("8704 4352","2048 1024"),("R 0 1","R 0 2")):
        require(e(ok.replace(a,b),0)["错误"],"错配未检出 "+b)
    must_fail(e,ok.replace("7 0\n","7 1\n",1),0)
    snap=("3 0\n0 1 B 0 33 1090519040 0 0 0 0\n1 2 I 0 33 1090519040 0 0 0 0\n2 3 S 1 32 2048 1 0 1 2")
    require(not e(snap,1)["错误"],"正确集合不通过")
    require(e(snap.replace("I 0 33","I 0 34"),1)["错误"],"同数不同块被接受")
    fake=[(0,1,"K",0,1,0,0,127,0,-5),(1,2,"K",0,2,0,0,127,0,0),(2,3,"B",0,128,0,0,0,0,0)]
    require(ten["retry"](fake).get("后续取走有证据"),"未认出重试")
    require("未测成" in ten["retry"](fake[:1]),"提交失败被当成恢复")
    req=[(0,0,"D",1,0,0,10,2,0,-90)]
    require(ten["check_action"]("超长",req,0)["通过"],"正确拒绝未检出")
    require(not ten["check_action"]("超长",req+[(1,1,"P",1,1,0,1,2,0,3)],0)["通过"],"先发布后报错被接受")


def check_measurement():
    reader=eleven["parse_sample"]
    measure=eleven["concurrent"]
    data=[]
    for t in (100,115):
        raw=[str(t)+" 0"]+["cpu%d "%i+" ".join([str(t)]*8) for i in range(4)]
        for k in range(6):
            cpus=[0,0,0,0]
            cpus[[0,1,2,3,0,3][k]]=t
            raw.append("123: "+" ".join(map(str,cpus))+" GIC tx edma_txcmpl"+str(k))
        for name in ("submitted","retired","awoken","polls","finished","wrong","credited","accounted"):
            raw.append(name+" "+",".join([str(t)]*(6 if name in ("polls","finished","wrong") else 24)))
        raw.extend("port "+dev+" "+" ".join([str(t)]*19) for dev in ("wan","lan2","lan3"))
        raw.append(str(t+0.1)+" 0")
        data.append(reader("\n".join(raw),t+5,t+5.3,6))
    flow=eleven["read_end"](traffic(False,10,100),False,30)
    pts=[dict(data[k%2],主机=[t,t+.3]) for k,t in enumerate((102,108,112,118,122,128))]
    _,slices=eleven["slice_stats"](pts,{"wan":{"接收":flow}},flow,[0,1,2,3,0,3])
    require(len(slices)==3 and slices[2]["口"]["wan"]["发出的暂停帧"]==15,"分段暂停帧未计入")
    pts[-1]["主机"]=[130,131]
    must_fail(eleven["slice_stats"],pts,{"wan":{"接收":flow}},flow,[0,1,2,3,0,3])
    result=measure(*data,[(99,159),(101,131)],[0,1,2,3,0,3])
    require(not result["不在指定核心的中断"] and result["原始计数增量"]["polls"]==[15]*6,"同窗口读数有误")
    require(measure(*data,[(99,159),(101,131)],[0,1,2,3,0,1])["不在指定核心的中断"]==[5],"未发现错绑")
    must_fail(measure,*data,[(99,159),(108,138)],[0,1,2,3,0,3])

def check_corrections():
    # 让实际并发判定走两个调用者的四千条命令，只有邮箱返回不同。
    seq=[]
    for turn in range(2000):
        kind=(4,7)[turn%2]
        for slot in (1,2):
            call=turn*2+slot
            seq.append((len(seq),0,"P",call,slot,0,156,kind,0,100+slot))
            seq.append((len(seq),0,"K",0,0,0,1,call%128,0,call%20))
        for slot in (1,2):
            for event in ("R","C","D","U"):
                seq.append((len(seq),0,event,turn*2+slot,slot,0,0,0,0,0))
    action=ten["check_action"]
    require(action("并发",seq,0)["通过"],"非负邮箱编号被当成错误")
    seq[1]=(*seq[1][:-1],-105)
    require(not action("并发",seq,0)["通过"],"邮箱负数漏判")
    seq.pop(1)
    require(not action("并发",seq,0)["通过"],"缺失邮箱事件被接受")
    start=(0,0,"P",1,1,1090519040,156,3,0,89)
    ack=(1,1,"D",1,1,0,3,89,0,0)
    raw=(2,2,"R",0,35,1090521088,0,1,0,0)
    claim=(3,3,"A",0,35,1090521088,0,0,0,0)
    refill=(4,4,"B",0,36,1090523136,2,0,0,0)
    require(action("清池",[start,ack,raw,claim,refill],0)["通过"],"真实空块归还被拒")
    for r in [(*raw[:6],1,6,0,172),(*raw[:6],1,1,0,0),(*raw[:6],0,6,0,0),
              (*raw[:4],36,*raw[5:]),(*raw[:5],1090523136,*raw[6:])]:
        require(not action("清池",[start,ack,r,claim,refill],0)["通过"],"通知、错环或错配被当成清池")
    require(not action("清池",[start,ack,claim,refill],0)["通过"],"无原始归还")
    require(not action("清池",[start,ack,raw,claim],0)["通过"],"没有再补")
    require(not action("清池",[(0,0,"R",*raw[3:]),(1,*start[1:]),ack,claim,refill],0)["通过"],"旧归还被当成本次清池")
    windows=eleven["three_port_windows"]
    rates=eleven["three_rates"]
    flows={}
    for name,shift in (("wan",0),("lan2",1.25),("lan3",-1.5)):
        rows=[[n,n+1,125000 if n+shift>=1.3 and n+1+shift+.05<=28.5 else 125000000,0] for n in range(30)]
        flows[name]={"接收":{"最早":100+shift,"最晚":100+shift+.05,"秒":rows}}
    got=windows(flows)
    require(all(v==[1.0]*3 for v in rates(got).values()),"三口使用了并发以外的流量")
    for g in got:
        for name,part in g["各口"].items():
            rx=flows[name]["接收"]
            require(rx["最早"]+part["纳入秒"][0]>=g["主机时间"][0] and
                    rx["最晚"]+part["纳入秒"][1]<=g["主机时间"][1],"纳入秒越界")
    flows["lan2"]["接收"].update(最早=109.8,最晚=109.85)
    must_fail(windows,flows)
    flows["lan2"]["接收"].update(最早=132,最晚=132.05)
    must_fail(windows,flows)
    for f in flows.values():
        f["接收"].update(最早=100,最晚=100)
    require(all(p["实计时长"]==10 for group in windows(flows) for p in group["各口"].values()),"同步时不应丢秒")


def check_host_session():
    e10,e9,e6=eleven["e10"],eleven["e9"],eleven["e6"]
    directory=Path("/tmp/E-0010/续测-123")
    snap=str(directory/"主机br-lan-开工以前.txt")
    with patch.object(e10.usb,"select"), patch.object(e10.usb,"workdir",return_value=directory), \
         patch.object(e10.lab,"stop_on_signals"), patch.object(Path,"is_file",return_value=True), \
         patch.object(e9.e3,"router_addresses"), patch.object(e9.e4,"firewall_open"), \
         patch.object(e9.e3,"bridge_address_present",return_value=True), \
         patch("os.path.exists",side_effect=lambda name: name==snap) as lookup, \
         patch("builtins.open",side_effect=AssertionError("不许另建旧实验的网桥记录")):
        eleven["use_host_session"]()
        e9.stage_table_setup(None,None,None)
        lookup.assert_called_once_with(snap)
        require(e6.e4.e3.BRIDGE_SNAPSHOT==snap,"取统计的模块没有沿用本次开工")


def check_signals():
    decode=ten["events_of"]
    text="2 0\n1 2 s 0 1 0 0 0 0 0\n"
    require(decode(text,1)[0][0]==1,"接续序号读错")
    must_fail(decode,text,0)
    must_fail(decode,text.replace("2 0\n","2 1\n"),1)
    must_fail(decode,text.replace("1 2 s","2 2 s"),1)
    sample=[(n,n,op,0,0,0,x,y,z,0) for n,(op,x,y,z) in
            enumerate([("X",2,0,0),("F",2,8,0),("J",0,0,1),("E",1,1,0)])]
    judge=ten["failure_record"]
    require(judge(sample[:-1])["通过"] and not judge(sample)["通过"],"失效以后告急线重开没有检出")
    require(not judge(sample[:2])["通过"],"没有关线记录也通过")
    first={"启动号":"a","动作":"补测前","引导":{"状态":1},"各段":[{"名字":"多播"}],"读完":True}
    last=dict(first,动作="补测后")
    ten["check_pair"](first,last,["多播"])
    must_fail(ten["check_pair"],first,dict(last,启动号="b"),["多播"])
    must_fail(ten["check_pair"],first,dict(last,各段=[]),["多播"])
    must_fail(ten["check_pair"],first,last,None)
    proof=ten["probe_evidence"]
    packets=[[i,3] for i in range(2000)]
    require(proof([packets,0],3)["全到"],"完整标签帧误判")
    for data in [[packets[1:],0],[packets,1],[packets[:-1]+[[1999,4]],0]]:
        require(not proof(data,3)["全到"],"漏帧、重复或优先级错误没有检出")
    parse=eleven["parse_ports"]
    lines=["port "+p+" "+" ".join(["1"]*19) for p in ("lan2","lan3","wan")]
    require(parse(lines)["wan"]["硬件出口丢包"]==16,"出口丢包合计不对")
    must_fail(parse,lines[1:])
    must_fail(parse,lines[:2]+[lines[2][:-2]])
    drops=eleven["driver_drops"]
    require(drops({"口自己记的发送丢的":7,"PPE里各条出口队列丢的合计":5})==2,"驱动和硬件重复计入")
    must_fail(drops,{"口自己记的发送丢的":4,"PPE里各条出口队列丢的合计":5})



def check_sampler():
    import os
    import struct
    from unittest.mock import MagicMock
    meter=runpy.run_path(str(here/"采样.py"))
    for nic,expected in [("eno1",True),("eno2",False)]:
        r,w=os.pipe()
        with os.fdopen(r,"r") as pipe,os.fdopen(w,"wb",buffering=0) as sender:
            sender.write(b"tcpdump: verbose output suppressed\nlistening on eno1, link-type EN10MB\n")
            ready,log=eleven["ready_text"](pipe,nic,.1)
            require(ready==expected and "listening" in log,"启动提示漏读或认错网卡")
    sample=eleven["segment_samples"]
    main=eleven["read_end"](traffic(False,500),False,30)
    flows={"wan":{"接收":main},"lan2":{"接收":eleven["read_end"](traffic(False,1,103.7),False,30)},
           "lan3":{"接收":eleven["read_end"](traffic(False,1,104.3),False,30)}}
    rows=[{"主机":[n-.2,n+.2]} for n in range(99,136)]
    picks=sample(rows,flows,main)
    require([round(p["主机"][0]) for p in picks]==[105,109,111,119,121,129],"三口错开后仍包含独跑时段")
    must_fail(sample,rows[:7]+rows[12:],flows,main)
    delayed=traffic(False,50)
    delayed=[(ts+4.4,event) for ts,event in delayed]
    delayed[0][1]["data"]["connected"]=[{"local_port":k+1000} for k in range(64)]
    rx=eleven["read_end"](delayed,False,30)
    flows["lan3"]["接收"]=rx
    must_fail(eleven["three_port_windows"],flows)
    must_fail(eleven["tighten_start"],rx,delayed,[104.39,1000])
    eleven["tighten_start"](rx,delayed,[104.39,5555])
    require(rx["最早"]==104.39 and abs(rx["最晚"]-104.4)<.00001,"起流边界错了")
    require(len(eleven["three_port_windows"](flows))==3,"错开起流的三口没有测到")
    must_fail(meter["attrs"],b"\0\0\0\0")
    pack=struct.pack
    socket=MagicMock()
    # 同时包含统计和上下级队列，只有根队列算一次。
    raw=pack("=IIIII",0,9,0,0xffffffff,0)
    raw+=pack("=HHHHIIIII",28,0x8007,24,3,1,2,19,4,5)
    socket.recv.side_effect=[pack("=IHHII",len(raw)+16,36,2,1,0)+raw,pack("=IHHII",16,3,2,1,0)]
    require(meter["queue_drops"](socket)=={9:19},"排队丢包字段错误")
    answer=pack("=BBHHHHHI",22,1,0,12,0x8001,8,1,9)+pack("=HHHHQ",16,0x8005,12,2,2345)
    socket.recv.side_effect=[pack("=IHHII",16+len(answer),21,0,1,0)+answer]
    require(meter["pause"](socket,21,9)==2345,"暂停计数解析不对")
    info=bytearray(196)
    struct.pack_into("=I",info,180,17)
    names=bytes(32)+b"".join(pack("32s",("ppe_queue%d_drop"%n).encode()) for n in reversed(range(16)))
    with patch.dict(meter["queues"].__globals__,private=MagicMock(side_effect=[info,bytes(12)+names])):
        require(meter["queues"](None,"wan")== (17,list(range(16,0,-1))),"硬件丢包名字和下标不符")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--self-test",action="store_true",required=True)
    parser.parse_args()
    src=(code/"edma_tx.c").read_text()
    actual=layouts(src)
    must_fail(layouts,src.replace("{ 4, 5, 2, 5, 4, 1 }","{ 4, 5, 2, 5, 4, 3 }"))
    must_fail(layouts,src.replace("q = edma->to_queue[cmpl_idx][i];","q = 0;"))
    check_sampler()
    check_host_session()
    check_signals()
    check_corrections()
    check_trajectory()
    check_measurement()
    check_rates()
    check_stop()
    ten["self_test"]()
    eleven["self_test"]()
    print(json.dumps({"实际映射":actual,"离线检查":True},ensure_ascii=False))


