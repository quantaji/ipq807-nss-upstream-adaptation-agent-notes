#!/usr/bin/env python3
"""环比较。预先打开统计接口，收到一次请求才读一次，不参与转发。"""
import array
import fcntl
import json
import os
import select
import socket
import struct
import sys
import time

PORTS=("wan","lan2","lan3")
FIELDS="polls finished wrong submitted retired awoken accounted credited".split()


def attrs(data):
    pos=0
    fields={}
    while pos<len(data):
        size,key=struct.unpack_from("=HH",data,pos)
        if size<4 or pos+size>len(data):
            raise ValueError("统计属性长度不对")
        fields[key&0x3fff]=data[pos+4:pos+size]
        pos+=(size+3)&~3
    return fields


def request(sock,kind,body,dump=False):
    flags=0x301 if dump else 1
    sock.sendto(struct.pack("=IHHII",len(body)+16,kind,flags,1,0)+body,(0,0))
    while True:
        data=sock.recv(131072)
        pos=0
        while pos<len(data):
            size,code,flags,seq,pid=struct.unpack_from("=IHHII",data,pos)
            if size<16 or pos+size>len(data) or seq!=1 or flags&16:
                raise ValueError("统计应答不完整")
            msg=data[pos+16:pos+size]
            pos+=(size+3)&~3
            if code==3:
                return
            if code==2:
                raise RuntimeError("统计错误 "+str(struct.unpack_from("=i",msg)[0]))
            yield msg
            if not dump:
                return


def ethtool_id(sock):
    # 通用网络接口的 CTRL_CMD_GETFAMILY，按名字查 ethtool 的编号。
    body=struct.pack("=BBHHH8s",3,2,0,12,2,b"ethtool\0")
    reply=next(request(sock,16,body))
    return struct.unpack("=H",attrs(reply[4:])[1])[0]


def pause(sock,family,index):
    # ethtool_netlink_generated.h 的 PAUSE_GET 和 HEADER_FLAGS 中的 STATS。
    header=struct.pack("=HHIHHI",8,1,index,8,3,4)
    body=struct.pack("=BBHHH",21,1,0,len(header)+4,0x8001)+header
    answer=attrs(next(request(sock,family,body))[4:])
    if struct.unpack("=I",attrs(answer[1])[1])[0]!=index:
        raise ValueError("暂停计数来自别的口")
    return struct.unpack("=Q",attrs(answer[5])[2])[0]


def queue_drops(sock):
    # 和 tc -s qdisc show 一致，取根队列。只用内核实际给出的丢包数。
    result={}
    for msg in request(sock,38,bytes(20),True):
        index,handle,parent=struct.unpack_from("=III",msg,4)
        if parent!=0xffffffff:
            continue
        fields=attrs(msg[20:])
        stats=attrs(fields.get(7,b""))
        if 3 in stats:
            result[index]=struct.unpack_from("=I",stats[3],8)[0]
        elif 3 in fields:
            result[index]=struct.unpack_from("=I",fields[3],12)[0]
    return result


def private(sock,name,data):
    # 与 ethtool -S 相同的 ioctl。表头后的长度从驱动取得。
    buf=array.array("B",data)
    fcntl.ioctl(sock,0x8946,struct.pack("16sP16x",name.encode(),buf.buffer_info()[0]))
    return buf.tobytes()


def queues(sock,name):
    info=private(sock,name,struct.pack("=I",3)+bytes(192))
    count=struct.unpack_from("=I",info,180)[0]
    if not 16<=count<=4096:
        raise ValueError("没有取得私有统计数目")
    text=private(sock,name,struct.pack("=III",0x1b,1,count)+bytes(32*count))[12:]
    names=[text[i:i+32].split(b"\0")[0].decode() for i in range(0,len(text),32)]
    return count,[names.index("ppe_queue%d_drop"%i) for i in range(16)]


def read_file(path):
    with open(path) as f:
        return f.read().strip()


def sample(ctl,route,genl,family,ports):
    result=[str(time.monotonic())]
    result.extend(line for line in read_file("/proc/stat").splitlines() if line.startswith("cpu") and line[3].isdigit())
    result.extend(line for line in read_file("/proc/interrupts").splitlines() if "edma_" in line)
    for name in FIELDS:
        result.append(name+" "+read_file("/sys/module/ipq807x_eth/parameters/"+name))
    dropped=queue_drops(route)
    for name,(index,count,slots) in ports.items():
        total=read_file("/sys/class/net/"+name+"/statistics/tx_dropped")
        raw=private(ctl,name,struct.pack("=II",0x1d,count)+bytes(8*count))
        values=struct.unpack_from("="+str(count)+"Q",raw,8)
        row=[name,total,dropped[index],pause(genl,family,index)]+[values[k] for k in slots]
        result.append("port "+" ".join(map(str,row)))
    result.append(str(time.monotonic()))
    return "\n".join(result)


def record(ctl,route,genl,family,ports):
    # 只调整本次取统计的进程。每次读完主动睡眠，错过的秒不追补。
    path=os.path.join(os.path.dirname(__file__),"samples")
    with open(path,"x") as out:
        priority=os.nice(-12)
        start=time.monotonic()
        print(start,flush=True)
        due=start
        while due-start<420:
            if select.select([sys.stdin],[],[],max(0,due-time.monotonic()))[0]:
                return
            cpu=time.process_time()
            raw=sample(ctl,route,genl,family,ports)
            out.write(json.dumps([due,priority,time.process_time()-cpu,raw])+"\n")
            due+=1
            while due<=time.monotonic():
                due+=1


def main():
    ctl=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    route=socket.socket(socket.AF_NETLINK,socket.SOCK_RAW,0)
    genl=socket.socket(socket.AF_NETLINK,socket.SOCK_RAW,16)
    for sock in (route,genl):
        sock.settimeout(2)
    family=ethtool_id(genl)
    ports={name:(socket.if_nametoindex(name),*queues(ctl,name)) for name in PORTS}
    # 一行一条回复。进程退出或串口失去联系时不会自己继续取数。
    while select.select([sys.stdin],[],[],450)[0]:
        command=sys.stdin.readline().strip()
        if command=="record":
            record(ctl,route,genl,family,ports)
            continue
        if command=="end":
            print(time.monotonic(),flush=True)
            continue
        if command!="sample":
            break
        print(json.dumps(sample(ctl,route,genl,family,ports)),flush=True)


if __name__=="__main__":
    main()
