#!/usr/bin/env python3
"""从主机的一块网卡连着发以太网的暂停帧（802.3x），把对面那个口的发送压住，并记下每一步是什么时刻。

用法：发暂停帧记时刻.py 网卡名 秒数          要管理员权限

每 10 毫秒发一帧，每一帧要对面停最长的时间（65535 个单位；千兆时一个单位是 512 个比特的时间，合 33.6 毫秒），
所以帧真的到了对面的话，从头一帧到末一帧以后 33.6 毫秒，对面一直被叫停。
这里记的都是主机这一头的时刻（time.time()，从 1970 年起的秒数，和主机上 iperf3 用的是同一个钟）：
发送调用返回只说明帧交给了网卡，不说明对面在那一刻已经停了；对面什么时候真的停了，要看对面那个口发出来的流量。
帧里的源地址用这块网卡自己的，从内核取，不显示。
做完打印一行 JSON：进程起来的时刻、头一帧发以前和发完的时刻、末一帧发完的时刻、进程结束的时刻、一共发了几帧、每一秒发了几帧、
相邻两帧（发送调用返回的时刻）隔得最久多少秒、隔得超过 33.6 毫秒的每一处（前一帧和后一帧返回的时刻，最多记 1000 处）、
这些处有没有记全。隔得最久的那一次不到 33.6 毫秒，帧又都到了对面的话，对面中间没有被放开过；
超过了的每一处，对面可能被放开过，读数脚本在那里把"发着"的时间断开。
"""
import json
import socket
import sys
import time

# 千兆口上一帧暂停帧让对面停多久（秒）：65535 个单位，每个单位 512 个比特的时间。
PAUSE_LASTS = 65535 * 512 / 1e9


def main():
    began = time.time()
    interface, seconds = sys.argv[1], float(sys.argv[2])
    sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
    sock.bind((interface, 0))
    source = sock.getsockname()[4]
    # 目的地址是标准规定的那一个（暂停帧专用），类型 0x8808，操作码 1，停 0xffff 个单位，后面补零到最短帧长。
    frame = bytes([0x01, 0x80, 0xC2, 0x00, 0x00, 0x01]) + source + bytes([0x88, 0x08, 0x00, 0x01, 0xFF, 0xFF]) + bytes(42)
    end = time.monotonic() + seconds
    first = last = None
    count = 0
    each_second = {}
    widest = 0.0
    breaks = []
    complete = True
    before_first = time.time()
    while time.monotonic() < end:
        sock.send(frame)
        previous, last = last, time.time()
        if first is None:
            first = last
        else:
            widest = max(widest, last - previous)
            if last - previous > PAUSE_LASTS and len(breaks) < 1000:
                breaks.append([previous, last])
            elif last - previous > PAUSE_LASTS:
                complete = False
        count += 1
        each_second[int(last - before_first)] = each_second.get(int(last - before_first), 0) + 1
        time.sleep(0.01)
    print(json.dumps({"进程起来": began, "头一帧发以前": before_first, "头一帧": first, "末一帧": last, "进程结束": time.time(),
                      "帧数": count, "每一秒发了几帧": [each_second.get(second, 0) for second in range(int(seconds) + 1)],
                      "相邻两帧隔得最久多少秒": round(widest, 6), "隔得超过一帧管的时间的各处": breaks, "各处有没有记全": complete,
                      "一帧让对面停多少秒": PAUSE_LASTS}, ensure_ascii=False))


if __name__ == "__main__":
    main()
