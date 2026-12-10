#!/usr/bin/env python3
"""E-0008（阶段一的代码照设计重写以后的完整上机实验）的读数脚本。

要回答的事、量法、判据在同一个文件夹的 报告.md 第 1 节；要做的每一遍、每一份模块的校验值、拿来比的旧读数在 清单.json。
E-0001 到 E-0006 的读数脚本原样拿来用，不改它们。每一遍都经这份脚本做，一遍一个名字，名字就是清单里的那一个：

  python3 E-0008.py --row 名字 --manifest 清单.json --work /tmp/E-0008-重构 --module /tmp/E-0008-重构/正式模块.ko

这一遍做哪个阶段、带什么参数、该加载着哪一份模块，都从清单里这个名字的那一行取。原始输出放 工作文件夹/读数/名字/，
摘要写 工作文件夹/读数/结果-名字.json。重做一遍加 --attempt 2：原始输出放 名字-第2次/，摘要叫 结果-名字-第2次.json，
早先的不盖掉。汇总把每一次都列出来，算数的是最后一次。

阶段（清单里每一行的"阶段"）：
  boot        开机的原样：判据 8-1 到 8-5。只读；读完在路由器的内存盘里记一个"开机时加载的是哪一份模块"的记号。
  late        判据 8-6：先把十二根中断许跑的核心写回默认值，再把驱动卸掉、装上；装上以后不手动绑任何中断。
  switch      判据 8-7：开机脚本的两个开关管不管得住晚加载那条路。
  swap        换模块：换成清单里"换成"写的那一份，可以带加载时的参数。
  visible     判据 8-8、8-9 的一遍读数：先换成"换成"写的那一份，再读它写进硬件的表、用户看得见的名字。
  alone       只有主机往 wan 发 64 条 TCP 流 60 秒。
  three       路由器同时往 wan、lan2、lan3 各发 64 条 TCP 流 30 秒。
  mix         混合负载：路由器一边转发、一边自己往 wan 发 64 条 TCP 流 240 秒；发送端自己每一秒的记录带回主机，
              对着它查三个转发间隔齐不齐、发送任务是不是全程施加（报告第 1.13 节乙）。不设吞吐的门槛。
  jamtwo      判据 8-13：lan2、lan3 发着长帧一起被压住，wan 两个方向各 64 条流；两个口各拿三样证据
              （暂停帧什么时候发、这个口有没有收到、它的数据流什么时候停），只取都有证据的重叠部分（报告第 1.13 节甲）。
这份脚本自己起的每一组流，测速工具的每一行输出连同到主机的时刻存在原始输出的文件夹里（测速-名字.jsonl）。
  mtufail     判据 8-10（诊断模块）：改 MTU 失败以后硬件和 Linux 回没回到改以前。
  fillhealth  判据 8-11（诊断模块）：几个空缓冲区环先后空了时 edma_rxfill 的状态。
  fillorder   判据 8-11 的第二次补测（诊断模块）：后台工作正在处理上一次恢复时另一个环又空了，持续的故障漏不漏
              （报告第 1.13 节丁）。
  hwmsg       判据 8-12（诊断模块）：交给 edma_hw 的那一句话里有没有写明是哪几种错。
  old         原样跑旧读数脚本的一个阶段（清单里写哪一份脚本、什么参数），前后各核一次加载着的是哪一份模块。
不碰路由器的三种用法：
  --row 比前后（阶段 compare）   比 看得见-草稿、看得见-正式 两份摘要：判据 8-8、8-9。
  --row 比旧读数（阶段 against） 新读数和清单里旧双软中断的读数比：判据 8-14。
  --merge 写到哪里                照清单查每一遍，把摘要拢成一个 JSON；缺什么都列出来。
  --self-test                     不要设备：报告第 1.13 节的反例表一行一样，拿实际判定的函数过；早先的反例照旧；
                                  另外核清单：每一遍的阶段、模块、要比的名字，和旧读数脚本的入口收不收这一遍的参数。

路由器上每一次加载模块，命令做成以后紧接着在 /tmp/e8-load 里记一个记号（报告第 1.5 节甲）。
主机这一头做的事和 E-0004、E-0006 的读数脚本一样，做完都放回去。路由器这一头的改动都只在内存里。
地址（MAC）的数值不显示、不写进任何文件。
结果是标准输出最后一行的一个 JSON 对象。退出码 0 表示读完了（不等于每条判据都通过），1 表示没读完，2 表示用法错误。
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import termios
import threading
import time
import urllib.parse
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, folder):
    """把另一个上机实验的读数脚本当成模块读进来。"""
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", folder, folder + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


e6 = load("e0006", "E-0006")
e1 = load("e0001", "E-0001")
e5, e4, e3, lab, ask = e6.e5, e6.e4, e6.e3, e6.lab, e6.ask
OLD_SCRIPTS = {"E-0001": e1, "E-0002": e3.e0002, "E-0003": e3, "E-0004": e4, "E-0005": e5, "E-0006": e6}

RING_KINDS = ("rxdesc", "rxfill", "txcmpl")
PORTS = ("lan1", "lan2", "lan3", "lan4", "wan")
BOUND = " 3 1; 3 2; 3 4; 3 8;"
IMAGE_MODULE = "/lib/modules/$(uname -r)/ipq807x-eth.ko"
PARAMS = "/sys/module/ipq807x_eth/parameters"
# 一次加载以后记的记号：模块目录的编号、交给加载命令的那个文件的校验值、文件的路径。
MARK = ("p={path}; echo \"$(ls -di /sys/module/ipq807x_eth | awk '{{print $1}}') "
        "$(md5sum $p | cut -c1-32) $p\" > /tmp/e8-load")
LOAD_COMMAND = re.compile(r"(?:^|;|&&)\s*(insmod|modprobe)\s+(\S+)")
IDENTITY = ("echo \"引导 $(cat /proc/sys/kernel/random/boot_id)\"; "
            "echo \"编号 $(ls -di /sys/module/ipq807x_eth 2>/dev/null | awk '{print $1}')\"; "
            "echo \"记号 $(cat /tmp/e8-load 2>/dev/null)\"; "
            f"echo \"镜像里的 $(md5sum {IMAGE_MODULE} | cut -c1-32)\"; "
            f"echo \"参数 $(ls {PARAMS} 2>/dev/null | tr '\\n' ' ')\"")
# 这几个阶段自己不加载模块：开头和结尾读到的编号、记号要一样。
NO_LOAD = ("alone", "three", "mix", "jamtwo", "mtufail", "fillhealth", "fillorder", "hwmsg")
# 千兆口上一帧暂停帧让对面停多久（秒）。
PAUSE_LASTS = 65535 * 512 / 1e9
SERIAL_COMMAND = lab.serial_command
# 混合负载里转发的那一组：脚本起它、它结束的时刻，和它存的原始输出在哪里（mix_iperf 填）。
FORWARD_CLOCK = {}
# 混合负载里本机发送的那一组：stage_mix 填"命令""存在哪里""流的条数"，mix_iperf 起它以后填"流"和"时刻"。
MIX_SIDE = {}
# 本机发送起来以后最多等多少秒，等它自己的记录里出现头一条收到了字节的每秒记录（报告第 1.15 节第 5 步）。
MIX_CONFIRM_SECONDS = 30
E6_IPERF = e6.iperf
# 读数文件夹里一遍留下的东西的名字：原始输出的文件夹叫"名字"或者"名字-第N次"，摘要前面多"结果-"、后面多".json"。
ATTEMPT_NAME = re.compile(r"(结果-)?(.+?)(?:-第(\d+)次)?(?:\.json)?")


def ask_threads(port, prompt, folder, name, command, timeout):
    """顶替 E-0004 读数脚本里在路由器上执行命令的函数，只管"列收发线程"那一条命令（th）。

    现行的驱动没有收发的专用线程，这条命令什么都不打印；E-0004 的 base 阶段拿到空的输出会出错，整个阶段读不下去。
    空的时候换成一行"没有线程 0"：旧判据 3 照旧判法判成不通过，这个阶段别的判据接着读（报告第 1.13 节戊）。
    """
    text = E4_ASK(port, prompt, folder, name, command, timeout)
    return "没有线程 0" if command == "th" and not text else text


E4_ASK = e4.ask
e4.ask = ask_threads


def marking_serial_command(port, command, prompt, timeout):
    """发一条命令；它是加载模块的命令而且做成了，就紧接着记一个记号。旧读数脚本发的加载命令也走这里。"""
    outcome = SERIAL_COMMAND(port, command, prompt, timeout)
    found = LOAD_COMMAND.search(command)
    if found and outcome.completed and not outcome.exit_code:
        path = found.group(2) if found.group(1) == "insmod" else IMAGE_MODULE
        SERIAL_COMMAND(port, MARK.format(path=path), prompt, 20)
    return outcome


lab.serial_command = marking_serial_command


def read_manifest(path):
    """读清单；每一遍的名字不许重复。"""
    with open(path) as file:
        manifest = json.load(file)
    names = [row["名字"] for row in manifest["每一遍"]]
    if len(names) != len(set(names)):
        raise ValueError("清单里有重复的名字")
    return manifest


def attempts(folder, name):
    """这一遍每一次做下来留下的东西：第几次 -> [原始输出的文件夹, 摘要]，没有的那一样是 None。从早到晚排。"""
    found = {}
    for entry in os.listdir(folder):
        match = ATTEMPT_NAME.fullmatch(entry)
        if match and match.group(2) == name and bool(match.group(1)) == entry.endswith(".json"):
            found.setdefault(int(match.group(3) or 1), [None, None])[1 if match.group(1) else 0] = os.path.join(folder, entry)
    return dict(sorted(found.items()))


def find_row(manifest, name):
    """清单里叫这个名字的那一行。"""
    rows = [row for row in manifest["每一遍"] if row["名字"] == name]
    if not rows:
        raise ValueError(f"清单里没有叫 {name} 的一遍")
    return rows[0]


def identity(port, prompt, folder, tag):
    """这一刻路由器上加载着的模块是哪一次加载的：启动号、模块目录的编号、记号、镜像里模块文件的校验值、模块的参数。"""
    reading = {}
    for line in ask(port, prompt, folder, f"{tag}-加载着的是哪一份模块", IDENTITY, 30).split("\n"):
        key, _, value = line.partition(" ")
        reading[key] = value.strip()
    return reading


def identity_problems(reading, manifest, key):
    """一次身份的读数对不对得上清单里叫 key 的那一份模块。返回对不上的原因，空的就是对得上。"""
    module, problems = manifest["模块"][key], []
    mark = reading.get("记号", "").split()
    if not reading.get("编号"):
        problems.append("这一刻没有加载着这个驱动的模块")
    if len(mark) != 3:
        problems.append("路由器上没有加载模块时留的记号，或者记号不全")
    else:
        if mark[0] != reading.get("编号"):
            problems.append("记号里的编号和这一刻加载着的模块的编号不一样：记号以后模块又被加载过")
        if mark[1] != module["md5"]:
            problems.append(f"交给加载命令的那个文件的校验值不是清单里“{key}”的")
    if key == "正式的模块" and reading.get("镜像里的") != module["md5"]:
        problems.append("镜像里带的模块文件的校验值不是清单里“正式的模块”的")
    return problems


def irq_table(port, prompt, folder, tag):
    """EDMA 的每根中断许跑在哪些核心上：名字 -> 位图（十六进制的数）。用 E-0004 脚本定义的小函数 iq。"""
    lines = ask(port, prompt, folder, f"{tag}-中断和许跑的核心", "iq", 20).split("\n")
    return {name: int(mask.replace(",", ""), 16) for name, mask in (line.split() for line in lines if line.strip())}


def rings_bound(table):
    """十二根环的中断是不是各只许跑在名字末尾那个号的核心上。"""
    return all(table.get(f"edma_{kind}{n}") == 1 << n for kind in RING_KINDS for n in range(4))


def pin_lines(port, prompt, folder, tag, skip=0):
    """系统记录里开机脚本记的"绑了哪根中断"的行数（只数 EDMA 的），从第 skip 行以后数。"""
    return int(ask(port, prompt, folder, f"{tag}-系统记录里绑中断的行数",
                   f"logread | tail -n +{skip + 1} | grep smp_affinity | grep -c edma_; true", 30))


def pin_evidence(count, each):
    """系统记录里绑中断的行能说明什么（报告第 1.5 节丙）。只说读得到的。"""
    if not count:
        return "系统记录里没有绑中断的行：从记录辨认不出是哪条路绑的"
    return (f"系统记录里有 {count} 行绑中断的记录（每根几行：{each}）。它们是记录服务起来以后记的；"
            "读源码的推论是开机脚本在记录服务以后跑、热插拔脚本开机那几次在它以前跑。"
            "所以这些行说明开机脚本那一次做过，说明不了热插拔那几次做没做")


def boot_checks(reading):
    """判据 8-1 到 8-5。8-4 只报读得到的证据，不带"通过"。"""
    table, rps = reading["每根中断许跑的核心（位图）"], reading["rps_cpus"]
    return [
        {"编号": "8-1", "看什么": "跑着的是清单里的正式镜像和正式的模块",
         "通过": reading["镜像里的模块对得上清单"] and reading["根文件系统"].endswith("tmpfs") and not reading["开头的记号"],
         "镜像里的模块对得上清单": reading["镜像里的模块对得上清单"], "根文件系统": reading["根文件系统"],
         "开机以来有没有人经读数脚本换过模块（记号文件）": reading["开头的记号"] or "没有",
         "开机到现在多少秒": reading["开机到现在多少秒"]},
        {"编号": "8-2", "看什么": "没有收包、收发完的专用线程", "通过": not reading["名字以napi开头的线程"],
         "名字以napi开头的线程": reading["名字以napi开头的线程"]},
        {"编号": "8-3", "看什么": "十二根环的中断各只许跑在名字末尾那个号的核心上",
         "通过": rings_bound(table), "每根中断许跑的核心（位图）": table},
        {"编号": "8-4", "看什么": "开机时是哪条路绑的（只报读得到的证据，没有正负）",
         "系统记录里绑EDMA中断的行数": reading["绑中断的行数"], "每根中断被记了几次": reading["每根中断被记了几次"],
         "头一行和末一行": reading["头一行和末一行"], "能辨认的": pin_evidence(reading["绑中断的行数"], reading["每根中断被记了几次"]),
         "热插拔脚本的权限": reading["热插拔脚本的权限"], "smp_affinity的配置文件": reading["smp_affinity的配置文件"],
         "renice命令": reading["renice命令"], "内核记录里这个驱动的头一行": reading["内核记录里这个驱动的头一行"]},
        {"编号": "8-5", "看什么": "五个口的 rps_cpus 都是 0",
         "通过": sorted(rps) == sorted(PORTS) and all(int(value.replace(",", ""), 16) == 0 for value in rps.values()),
         "rps_cpus": rps}]


def stage_boot(port, prompt, args, result, manifest, row):
    """开机的原样。只读；末尾记一个"开机时加载的是镜像里那一份"的记号。"""
    folder = args.output
    reading = {"开头的记号": result["身份"]["开头"].get("记号", ""),
               "镜像里的模块对得上清单": result["身份"]["开头"].get("镜像里的") == manifest["模块"]["正式的模块"]["md5"]}
    reading["开机到现在多少秒"] = ask(port, prompt, folder, "开机到现在多少秒", "cut -d' ' -f1 /proc/uptime", 15)
    reading["根文件系统"] = ask(port, prompt, folder, "根文件系统", "grep ' / ' /proc/mounts | cut -d' ' -f1,3", 15)
    napi = ask(port, prompt, folder, "名字以napi开头的全部线程",
               'for c in /proc/[0-9]*/comm; do read n < $c 2>/dev/null; case "$n" in napi/*) echo "$n";; esac; done; true', 30)
    reading["名字以napi开头的线程"] = [line for line in napi.split("\n") if line.strip()]
    reading["每根中断许跑的核心（位图）"] = irq_table(port, prompt, folder, "开机")
    reading["rps_cpus"] = dict(line.split() for line in ask(port, prompt, folder, "五个口的rps_cpus", "rp", 20).split("\n"))
    reading["绑中断的行数"] = pin_lines(port, prompt, folder, "开机")
    reading["每根中断被记了几次"] = ask(
        port, prompt, folder, "每根中断被记了几次",
        "logread | grep smp_affinity | grep -o 'edma_[a-z]*[0-9]' | sort | uniq -c | tr -s ' ' | tr '\\n' ';'; true", 30)
    reading["头一行和末一行"] = ask(port, prompt, folder, "绑中断的记录的头一行和末一行",
                              "logread | grep smp_affinity | grep edma_ | sed -n '1p;$p' | cut -c1-110; true", 30).split("\n")
    reading["热插拔脚本的权限"] = ask(port, prompt, folder, "热插拔脚本的权限",
                                "ls -l /etc/hotplug.d/net/40-edma-smp-affinity | cut -c1-10", 15)
    reading["smp_affinity的配置文件"] = ask(port, prompt, folder, "有没有smp_affinity的配置文件",
                                      "[ -e /etc/config/smp_affinity ] && echo 有 || echo 没有", 15)
    reading["内核记录里这个驱动的头一行"] = ask(port, prompt, folder, "内核记录里这个驱动的头一行",
                                     "dmesg | grep -m1 -E 'ipq807x|ethernet-switch' | cut -c1-100; true", 20)
    reading["renice命令"] = ask(port, prompt, folder, "有没有renice命令", "which renice >/dev/null 2>&1 && echo 有 || echo 没有", 15)
    result["判据"] = boot_checks(reading)
    # 开机时由系统加载的那一次没有经过这份脚本，读完原样以后在这里补记。
    SERIAL_COMMAND(port, MARK.format(path=IMAGE_MODULE), prompt, 20)
    result["要看的数"] = {check["编号"]: check.get("通过", check.get("能辨认的")) for check in result["判据"]}


def reload_driver(port, prompt, folder, tag):
    """把驱动卸掉再装上，装上以后不手动绑任何中断。返回卸掉以后还剩几行 EDMA 的中断、装上以后等了几秒、十二根中断的去向。

    卸掉以前先把十二根中断许跑的核心写回默认值并读回：内核在一根中断重新登记时，保留以前由用户写进去的值
    （kernel/irq/manage.c 的 irq_setup_affinity），不先放回默认，就分不清装上以后读到的是这一次绑的还是以前留下的。
    新增的绑中断的记录，从这一次写进系统记录的记号那一行往后数：系统记录装满了会滚动，照行号数不出新增。
    """
    default = int(ask(port, prompt, folder, f"{tag}-新中断默认许跑的核心", "cat /proc/irq/default_smp_affinity", 15).replace(",", ""), 16)
    ask(port, prompt, folder, f"{tag}-卸掉以前把十二根中断放回默认",
        "for i in $(grep edma_ /proc/interrupts | grep -v edma_misc | cut -d: -f1); do "
        "cat /proc/irq/default_smp_affinity > /proc/irq/$i/smp_affinity; done", 20)
    cleared = irq_table(port, prompt, folder, f"{tag}-放回默认以后")
    if any(cleared.get(f"edma_{kind}{n}") != default for kind in RING_KINDS for n in range(4)):
        raise RuntimeError(f"{tag}：卸掉以前十二根中断没有放回默认：{cleared}")
    mark = uuid.uuid4().hex[:12]
    ask(port, prompt, folder, f"{tag}-往系统记录里写记号", f"logger -t e8mark {mark}; sleep 1; logread | grep -c 'e8mark.*{mark}'; true", 20)
    unload = lab.serial_command(port, "rmmod ipq807x-eth", prompt, 60)
    left = ask(port, prompt, folder, f"{tag}-卸掉以后EDMA的中断还剩几行", "grep -c edma_ /proc/interrupts; true", 15)
    insert = lab.serial_command(port, "modprobe ipq807x-eth", prompt, 60)
    if not unload.completed or unload.exit_code or not insert.completed or insert.exit_code:
        raise RuntimeError(f"{tag}：卸载或者加载没有做成")
    # 等的是十二根中断都绑好这个状态出现，最多等 30 秒；等不到就照读到的记。
    waited = ask(port, prompt, folder, f"{tag}-等十二根中断绑好",
                 'i=0; while [ $i -lt 30 ]; do [ "$(iq | grep -v misc | cut -d" " -f2 | sort | uniq -c | tr -s " " | '
                 f'tr "\\n" ";")" = "{BOUND}" ] && break; i=$((i+1)); sleep 1; done; echo $i', 60)
    table = irq_table(port, prompt, folder, f"{tag}-装上以后")
    counted = ask(port, prompt, folder, f"{tag}-记号以后绑中断的记录行数",
                  f"sleep 2; logread | grep -c 'e8mark.*{mark}'; logread | sed -n '/e8mark.*{mark}/,$p' | grep smp_affinity | grep -c edma_; true",
                  30).split("\n")
    if counted[0] == "0":
        raise RuntimeError(f"{tag}：系统记录里找不到这一次写的记号，新增的行数没有读成")
    return {"卸掉以前放回默认以后十二根中断的去向": cleared, "卸掉以后EDMA的中断还剩几行": left, "装上以后等了几秒": waited,
            "装上以后十二根中断的去向": table, "十二根都绑在名字末尾的那个核心上": rings_bound(table),
            "这一次新增的绑中断的记录行数": int(counted[1]), "新增的行数是怎样数的": "从这一次写进系统记录的记号那一行往后数"}


def stage_late(port, prompt, args, result, manifest, row):
    """判据 8-6。"""
    folder = args.output
    before = irq_table(port, prompt, folder, "卸掉以前")
    default = ask(port, prompt, folder, "新中断默认许跑的核心", "cat /proc/irq/default_smp_affinity", 15)
    again = reload_driver(port, prompt, folder, "晚加载")
    linked = e3.wait_router_link(port, prompt, folder, "晚加载", ("lan2", "lan3", "wan"))
    result["判据"] = [{"编号": "8-6", "看什么": "驱动在开机脚本跑完以后才加载，十二根中断照样绑上",
                     "通过": again["卸掉以后EDMA的中断还剩几行"] == "0" and again["十二根都绑在名字末尾的那个核心上"]
                     and again["这一次新增的绑中断的记录行数"] >= 12,
                     "卸掉以前": before, "新中断默认许跑的核心（位图）": default, **again, "口重新连上": linked}]
    result["要看的数"] = {"8-6": result["判据"][0]["通过"]}


def stage_switch(port, prompt, args, result, manifest, row):
    """判据 8-7。配置文件只写在内存里的根文件系统上，做完删掉。"""
    folder, steps = args.output, {}
    default = int(ask(port, prompt, folder, "新中断默认许跑的核心", "cat /proc/irq/default_smp_affinity", 15).replace(",", ""), 16)
    make = ("touch /etc/config/smp_affinity; uci set smp_affinity.general=general; "
            "uci set smp_affinity.general.enable={0}; uci set smp_affinity.general.enable_log={1}; uci commit smp_affinity")
    ask(port, prompt, folder, "关掉enable", make.format(0, 1), 20)
    steps["enable=0"] = reload_driver(port, prompt, folder, "enable关着")
    ask(port, prompt, folder, "打开enable、关掉enable_log", make.format(1, 0), 20)
    steps["enable=1、enable_log=0"] = reload_driver(port, prompt, folder, "不记")
    ask(port, prompt, folder, "删掉配置文件", "rm -f /etc/config/smp_affinity; [ -e /etc/config/smp_affinity ] && echo 还在 || echo 没有了", 20)
    steps["没有配置文件"] = reload_driver(port, prompt, folder, "默认")
    linked = e3.wait_router_link(port, prompt, folder, "开关", ("lan2", "lan3", "wan"))
    off, quiet, usual = steps["enable=0"], steps["enable=1、enable_log=0"], steps["没有配置文件"]
    unbound = all(off["装上以后十二根中断的去向"].get(f"edma_{kind}{n}") == default for kind in RING_KINDS for n in range(4))
    result["判据"] = [{"编号": "8-7", "看什么": "两个开关管得住晚加载的那条路",
                     "通过": unbound and off["这一次新增的绑中断的记录行数"] == 0
                     and quiet["十二根都绑在名字末尾的那个核心上"] and quiet["这一次新增的绑中断的记录行数"] == 0
                     and usual["十二根都绑在名字末尾的那个核心上"] and usual["这一次新增的绑中断的记录行数"] >= 12,
                     "新中断默认许跑的核心（位图）": default, "三步": steps, "口重新连上": linked}]
    result["要看的数"] = {"8-7": result["判据"][0]["通过"]}


def load_module(port, prompt, args, manifest, key, params=""):
    """把清单里叫 key 的那一份模块换上。正式的模块用 modprobe 取镜像里的；别的先核主机上文件的校验值，再传到路由器上核一遍。"""
    folder, module = args.output, manifest["模块"][key]
    if key == "正式的模块":
        return e3.switch_module(port, prompt, folder, "换回正式的模块", ["modprobe ipq807x-eth"])
    with open(os.path.join(e3.VARIANTS, module["文件"]), "rb") as file:
        if e3.hashlib.md5(file.read()).hexdigest() != module["md5"]:
            raise RuntimeError(f"主机上的 {module['文件']} 的校验值不是清单里记的")
    # 文件走 USB 网卡和 lan3 这一路取（E-0003 的办法）。
    ask(port, prompt, folder, "路由器的桥上的测试地址", f"ip addr replace {e3.ROUTER_USB_SIDE}/24 dev br-lan", 15)
    server = subprocess.Popen([sys.executable, "-m", "http.server", "--bind", e3.USB_ADDRESS, "--directory",
                               e3.VARIANTS, "8000"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        ask(port, prompt, folder, "取模块", f"uclient-fetch -q -O /tmp/variant.ko http://{e3.USB_ADDRESS}:8000/{urllib.parse.quote(module['文件'])}", 60)
    finally:
        # 边界：文件服务不管取没取成都要停掉。
        lab.stop_process(server, 15, 5)
    if ask(port, prompt, folder, "取到的模块的校验值", "md5sum /tmp/variant.ko | cut -c1-32", 15) != module["md5"]:
        raise RuntimeError("取到路由器上的模块和清单里记的不一样")
    return e3.switch_module(port, prompt, folder, f"换上{key}", [f"insmod /tmp/variant.ko {params}".strip()])


def stage_swap(port, prompt, args, result, manifest, row):
    """换模块，不绑中断。"""
    result["卸载加载以后"] = load_module(port, prompt, args, manifest, row["换成"], row.get("加载时的参数", ""))
    result["换成了"] = row["换成"]
    result["判据"] = []
    result["要看的数"] = {"换成了": row["换成"], "加载时的参数": row.get("加载时的参数", "")}


def stage_visible(port, prompt, args, result, manifest, row):
    """先换成清单里写的那一份模块，再读它写进硬件的表、用户看得见的名字。

    内核记录里这个驱动的话，只取这一次写进内核记录的记号那一行以后的（卸掉上一份、加载这一份留下的），排好次序。
    """
    folder = args.output
    mark = uuid.uuid4().hex[:12]
    ask(port, prompt, folder, "往内核记录里写记号", f"echo e8mark-{mark} > /dev/kmsg; dmesg | grep -c e8mark-{mark}; true", 15)
    result["卸载加载以后"] = load_module(port, prompt, args, manifest, row["换成"])
    result["刚加载完"] = identity(port, prompt, folder, "刚加载完")
    ask(port, prompt, folder, "定义读表的小函数", e1.HELPERS, 15)
    tables = e1.shorten(e1.read_everything(port, prompt, folder, "表"))
    lines = ask(port, prompt, folder, "记号以后这个驱动在内核记录里的话",
                f"dmesg | grep -c e8mark-{mark}; dmesg | sed -n '/e8mark-{mark}/,$p' | grep -E 'ipq807x|ethernet-switch'; true", 30).split("\n")
    if lines[0] == "0":
        raise RuntimeError("内核记录里找不到这一次写的记号，这个驱动的话没有读成")
    tables["驱动的记录"] = sorted(re.sub(r"^\[[^\]]*\]\s*", "", line) for line in lines[1:])
    names = {}
    for netdev in PORTS:
        text = ask(port, prompt, folder, f"{netdev}-ethtool-S的名字", f"ethtool -S {netdev} | cut -d: -f1 | tr -d ' ' | tr '\\n' ' '", 30)
        queues = ask(port, prompt, folder, f"{netdev}-收发队列的条数",
                     f"ls -d /sys/class/net/{netdev}/queues/tx-* | wc -l; ls -d /sys/class/net/{netdev}/queues/rx-* | wc -l", 15).split()
        names[netdev] = {"ethtool -S 的名字": text.split(), "发送队列的条数": queues[0], "收的队列的条数": queues[1],
                         "驱动的名字": ask(port, prompt, folder, f"{netdev}-驱动的名字", f"ethtool -i {netdev} | sed -n 1p", 15),
                         "物理口名": ask(port, prompt, folder, f"{netdev}-物理口名", f"cat /sys/class/net/{netdev}/phys_port_name", 15),
                         "交换机的编号": ask(port, prompt, folder, f"{netdev}-交换机的编号", f"cat /sys/class/net/{netdev}/phys_switch_id", 15),
                         "最大MTU": ask(port, prompt, folder, f"{netdev}-最大MTU", f"ip -d link show {netdev} | grep -o 'maxmtu [0-9]*'", 15)}
    interrupts = ask(port, prompt, folder, "EDMA中断的名字", "grep -o 'edma_[a-z]*[0-9]*' /proc/interrupts | tr '\\n' ' '", 15).split()
    ports = e6.devlink(port, prompt, folder, "devlink端口", "port show").get("port", {})
    health = e6.health(port, prompt, folder, "健康报告")
    result["读到的"] = {"表": tables, "五个口": names, "EDMA中断的名字": interrupts,
                     "devlink端口": {key: {item: value.get(item) for item in ("netdev", "flavour", "port", "type")}
                                   for key, value in ports.items()},
                     "健康报告": {name: {item: value.get(item) for item in ("state", "error", "recover", "auto_recover", "grace_period")}
                              for name, value in health.items()}}
    result["判据"] = []
    result["要看的数"] = {"读了几张表": len(tables["读数"]) + len(tables["摘要值"]), "加载的是": row["换成"],
                       "记号以后这个驱动的话几行": len(tables["驱动的记录"])}


def differences(old, new, path=""):
    """两份读数里不一样的地方，一处一行。"""
    if isinstance(old, dict) and isinstance(new, dict):
        found = []
        for key in sorted(set(old) | set(new)):
            found += differences(old.get(key), new.get(key), f"{path}/{key}")
        return found
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        found = []
        for index, (left, right) in enumerate(zip(old, new)):
            found += differences(left, right, f"{path}[{index}]")
        return found
    return [] if old == new else [{"在哪里": path, "草稿的正式模块": old, "重写的正式模块": new}]


def compare(pair, manifest):
    """判据 8-8、8-9：比两份 visible 的摘要。身份不成立、两份是同一次采集、两份是同一份模块、有一份没有读到表，都不判"一样"。"""
    with open(pair[0]) as file:
        old = json.load(file)
    with open(pair[1]) as file:
        new = json.load(file)
    wanted = (manifest["模块"]["草稿的正式模块"]["md5"], manifest["模块"]["正式的模块"]["md5"])
    loaded = [(summary.get("身份", {}).get("结尾", {}).get("记号", "").split() + ["", ""])[1] for summary in (old, new)]
    barred = []
    if os.path.realpath(pair[0]) == os.path.realpath(pair[1]) or old.get("采集号") == new.get("采集号"):
        barred.append("两个输入是同一次采集")
    for name, summary in (("头一份", old), ("后一份", new)):
        if summary.get("身份", {}).get("不成立的原因", ["没有身份的读数"]):
            barred.append(f"{name}的身份不成立：{summary.get('身份', {}).get('不成立的原因', ['没有身份的读数'])}")
        if not ((summary.get("读到的") or {}).get("表") or {}).get("读数"):
            barred.append(f"{name}没有读到的表")
    if loaded[0] == loaded[1]:
        barred.append("两次加载的是同一份模块，或者都读不到")
    if loaded[0] != wanted[0]:
        barred.append("头一份加载的不是清单里草稿的正式模块")
    if loaded[1] != wanted[1]:
        barred.append("后一份加载的不是清单里正式的模块")
    if old.get("启动号") != new.get("启动号"):
        barred.append("两份不是同一次引导")
    found = differences(old.get("读到的"), new.get("读到的"))
    tables = [item for item in found if item["在哪里"].startswith("/表/读数") or item["在哪里"].startswith("/表/摘要值")]
    # 许不一样的只有会随流量涨的那一张计数表。
    counters = [item for item in tables if "优先级设置写到的地方" in item["在哪里"]]
    others = [item for item in found if item not in tables]
    return {"代号": "E-0008", "阶段": "compare", "读完": True, "采集号": uuid.uuid4().hex,
            "两份摘要的采集号": [old.get("采集号"), new.get("采集号")], "两次加载的文件的校验值": loaded,
            "不能判的原因": barred,
            "判据": [{"编号": "8-8", "看什么": "写进硬件的表，重写前后一样",
                    "通过": not barred and len(tables) == len(counters),
                    "不一样的表项": tables, "其中属于会随流量涨的计数表的": len(counters)},
                   {"编号": "8-9", "看什么": "用户看得见的，重写前后一样", "通过": not barred and not others,
                    "不一样的地方": others}],
            "要看的数": {"不能判的原因": barred, "不一样的表项几处": len(tables), "表以外不一样的几处": len(others)}}


def stage_alone(port, prompt, args, result, manifest, row):
    """只有主机往 wan 发 64 条 TCP 流 60 秒。测速工具的原始输出存下来。"""
    folder = args.output
    e3.router_addresses(port, prompt, folder, "只有主机发", "wan")
    e3.ensure_bridge_address(folder, "只有主机发")
    e4.firewall_open(port, prompt, folder, "只有主机发", "wan")
    e4.iperf_servers(port, prompt, folder, "只有主机发", (5201,))
    before = e4.snapshot(port, prompt, folder, "以前")
    process, events, thread = start_stream(e4.iperf_argv(e4.ROUTER_BRIDGE_SIDE, e4.BRIDGE_ADDRESS, 60, e4.FLOWS, interval=5),
                                           os.path.join(folder, "测速-主机往wan发.jsonl"))
    try:
        process.wait(timeout=150)
        thread.join(10)
    finally:
        # 边界：这一组流不管怎样都要收掉。
        lab.stop_process(process, 2, 5)
    delta = e4.snapshot_delta(before, e4.snapshot(port, prompt, folder, "以后"))
    ask(port, prompt, folder, "停iperf3", "killall iperf3 2>/dev/null; true", 20)
    flow = stream_report(events)
    result.update(delta)
    result["做完以后防火墙里带记号的规则还剩几条"] = e4.firewall_close(port, prompt, folder, "只有主机发")
    result["主机往wan发的那一组"] = flow_summary(flow)
    result["判据"] = []
    result["读数里不对劲的地方"] = [] if flow["跑完"] else ["这一组流没有跑完"]
    result["要看的数"] = {"主机往wan发每5秒的速率（兆比特每秒）": [item[3] for item in flow["间隔"]], "重传": flow["重传"],
                       "wan自己发的暂停帧": delta["路由器的口"]["wan"]["发出的暂停帧"],
                       "四个核心各忙在哪里（百分之几）": delta["四个核心各忙在哪里（百分之几）"]}


def collect_stream(process, events, path):
    """一组流的 iperf3 逐行吐出来的 JSON，一行一行收下：每一行记下到主机的时刻，连同时刻原样存进 path。在自己的线程里跑。"""
    with open(path, "x") as file:
        for line in process.stdout:
            when = time.time()
            file.write(f"{when:.6f}\t{line}")
            try:
                events.append((when, json.loads(line)))
            except ValueError:
                events.append((when, {"event": "读不懂的一行", "data": line[:200]}))


def stream_report(events):
    """一组流的原始输出读成：连上对端的时刻、间隔起点的范围、每个间隔（开始、结束、字节、兆比特每秒）、重传、跑完没有、测速工具报的错。

    起点不早于连上对端的时刻，不晚于"每一条间隔记录到主机的时刻减去这个间隔的结束"里最小的那个（报告第 1.12 节甲、第 1.13 节）。
    """
    connected, latest, intervals, retransmits, done, peer, error = None, None, [], "未取得", False, "", None
    for when, event in events:
        data = event.get("data", {})
        if event.get("event") == "start":
            connected = data["timestamp"]["timemillisecs"] / 1000
        elif event.get("event") == "interval":
            total = data["sum"]
            intervals.append((total["start"], total["end"], total["bytes"], round(total["bits_per_second"] / 1e6)))
            latest = when - total["end"] if latest is None else min(latest, when - total["end"])
        elif event.get("event") == "server_output_text":
            peer = data
        elif event.get("event") == "error":
            error = data
        elif event.get("event") == "end":
            # 测速工具中途出错时也会发一条"结束"，里面是空的：有整遍的合计才算跑完。
            # 重传只认明确写出来的数：合计里没有这一栏就是"未取得"，不当成 0（报告第 1.13 节己三）。
            retransmits, done = data.get("sum_sent", {}).get("retransmits", "未取得"), "sum_sent" in data
    return {"连上对端的时刻": connected, "起点最早": connected, "起点最晚": latest, "间隔": intervals,
            # 一个间隔都没有时没有字节可加：写"未取得"，不写 0（报告第 1.13 节己四）。
            "间隔里的字节": sum(item[2] for item in intervals) if intervals else "未取得", "重传": retransmits, "跑完": done and error is None,
            "测速工具报的错": error, "对端的输出": peer}


def classify(low, high, before, joint, after):
    """wan 的一个间隔可能占的范围落在哪一种（报告第 1.13 节甲、己一）。

    before：两个发暂停帧的进程里先起来的那个起来的时刻；joint：两个口同时受压的各段；after：两个口都已经放开的时刻。
    """
    if high <= before:
        return "压以前"
    if joint and any(low >= item[0] and high <= item[1] for item in joint):
        return "都压着"
    if after is not None and low >= after:
        return "放开以后"
    return "边界上的"


def jam_verdict(table, ping, free, ports, joint):
    """判据 8-13 的第二次补测：E-0006 判据 4-7（甲）的原判法，用报告第 1.13 节甲、己一分出来的间隔。"""
    overlap = {}
    for name in ("路由器往wan发", "主机往wan发"):
        early, during = steady_groups(table[name], "压以前", 2, True), steady_groups(table[name], "都压着", 3, False)
        if early is None or during is None:
            overlap[name] = "没有测到"
        else:
            overlap[name] = {"压以前两个5秒的平均": early, "都压着三个5秒的平均": during,
                             "范围重叠": max(during) >= min(early) and min(during) <= max(early)}
    check = {"编号": "8-13", "看什么": "lan2、lan3 发着长帧一起被压住，wan 两个方向不受影响（第二次补测的量法，报告第 1.13 节甲、己一）",
             "压以前和都压着的范围": overlap, "压着时ping-wan": ping, "放开以后各口占着的缓冲": free,
             "两个口各自有证据受压的各段": {name: port["受压"] or "没有测到受压" for name, port in ports.items()},
             "两个口各自缺的": {name: port["缺的"] for name, port in ports.items()},
             "两个口同时受压的各段": joint or "没有测到两个口同时受压"}
    if joint is None or any(value == "没有测到" for value in overlap.values()):
        check["结论"] = "没有测到"
    else:
        check["通过"] = all(value["范围重叠"] for value in overlap.values()) and ping == [20, 20] and not any(free)
    return check


def stage_jamtwo(port, prompt, args, result, manifest, row):
    """lan2、lan3 发着长帧一起被压住 25 秒，wan 两个方向各 64 条流（报告第 1.13 节甲）。

    四组流每 1 秒一个间隔，原始输出连同到的时刻都存下来；发暂停帧前后隔两三秒读一次两个口收到的暂停帧的计数。
    """
    folder = args.output
    linked = e6.bridge_mtu(port, prompt, folder, "长帧", e6.LONG_MTU)
    sender = os.path.join(HERE, "发暂停帧记时刻.py")
    groups = {"路由器往wan发": e4.iperf_argv(e4.ROUTER_BRIDGE_SIDE, e4.BRIDGE_ADDRESS, 70, e4.FLOWS, reverse=True, interval=1),
              "路由器往lan2发": e4.iperf_argv(e4.ROUTER_LAN, e4.ENO2_ADDRESS, 70, e4.FLOWS, reverse=True, server_port=5202, interval=1),
              "路由器往lan3发": e4.iperf_argv(e4.ROUTER_USB_SIDE, e4.USB_ADDRESS, 70, e4.FLOWS, reverse=True, server_port=5203, interval=1),
              "主机往wan发": e4.iperf_argv(e4.ROUTER_BRIDGE_SIDE, e4.BRIDGE_ADDRESS, 70, e4.FLOWS, server_port=5204, interval=1)}
    streams, senders, spawned, buffers, ping, reads = {}, {}, {}, {}, None, []
    try:
        e3.router_addresses(port, prompt, folder, "压", "wan")
        e3.ensure_bridge_address(folder, "压")
        e4.firewall_open(port, prompt, folder, "压", "wan")
        e4.iperf_servers(port, prompt, folder, "压", (5201, 5202, 5203, 5204))
        before = e4.snapshot(port, prompt, folder, "以前")
        for name, argv in groups.items():
            streams[name] = start_stream(argv, os.path.join(folder, f"测速-{name}.jsonl"))
        time.sleep(15)
        buffers["压以前"] = e4.bm_ports(port, prompt, folder, "压以前")
        reads.append(read_pause_counts(port, prompt, folder, "暂停帧计数-0"))
        for name, nic in (("lan2", "eno2"), ("lan3", e4.USB)):
            spawned[name] = time.time()
            senders[name] = subprocess.Popen(["sudo", "-n", sys.executable, "-B", sender, nic, "25"],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        # 发 25 秒，发完以后再读 6 秒：计数不再涨的那几次也要读到。
        ending = time.time() + 31
        while time.time() < ending:
            time.sleep(2)
            reads.append(read_pause_counts(port, prompt, folder, f"暂停帧计数-{len(reads)}"))
            if len(reads) == 4:
                buffers["压着第一次"] = e4.bm_ports(port, prompt, folder, "压着第一次")
                ping = list(e4.host_ping(folder, "压着时ping-wan", e4.BRIDGE_ADDRESS, e4.ROUTER_BRIDGE_SIDE, 20, None, 0.05))
            if len(reads) == 7:
                buffers["压着第二次"] = e4.bm_ports(port, prompt, folder, "压着第二次")
        sent = {name: json.loads(process.communicate(timeout=60)[0]) for name, process in senders.items()}
        for process, _events, thread in streams.values():
            process.wait(timeout=120)
            thread.join(10)
    finally:
        # 边界：四组流、两个发暂停帧的进程都要收掉；MTU 不管怎样都要改回 1500。
        for process in [stream[0] for stream in streams.values()] + list(senders.values()):
            lab.stop_process(process, 2, 5)
        back = e6.bridge_mtu(port, prompt, folder, "收尾", 1500)
    time.sleep(3)
    delta = e4.snapshot_delta(before, e4.snapshot(port, prompt, folder, "以后"))
    buffers["放开以后"] = e4.bm_ports(port, prompt, folder, "放开以后")
    ask(port, prompt, folder, "停iperf3", "killall iperf3 2>/dev/null; true", 20)
    left = e4.firewall_close(port, prompt, folder, "压")
    with open(os.path.join(folder, "发暂停帧的两个进程记的.json"), "x") as file:
        json.dump({"脚本起它们的时刻": spawned, "它们自己记的": sent, "读暂停帧计数的各次": reads}, file, ensure_ascii=False)
    flows = {name: stream_report(events) for name, (_process, events, _thread) in streams.items()}
    if any(flow["起点最早"] is None or flow["起点最晚"] is None for flow in flows.values()):
        raise RuntimeError(f"有一组流没有起来或者一个间隔都没有：{[name for name, flow in flows.items() if flow['起点最晚'] is None]}")
    ports, joint, table, check = jam_judgement(flows, sent, spawned, reads, ping, buffers["放开以后"]["各口占着的缓冲"])
    zero = min(flow["起点最早"] for flow in flows.values())
    for rows in table.values():
        for item in rows:
            item["范围"] = shifted(item["范围"], zero)
    for key in ("两个口各自有证据受压的各段", "两个口同时受压的各段"):
        check[key] = {name: shifted(value, zero) for name, value in check[key].items()} if isinstance(check[key], dict) \
            else shifted(check[key], zero)
    check.update({"MTU改成12262以后两路通了": linked, "改回1500以后两路通了": back,
                  "wan自己发的暂停帧": delta["路由器的口"]["wan"]["发出的暂停帧"]})
    result.update(delta)
    result["做完以后防火墙里带记号的规则还剩几条"] = left
    result["PPE缓冲管理"] = buffers
    result["时间轴（秒，从最早连上对端的那一组的那个时刻起算）"] = {
        "零点在主机的钟上": zero,
        "四组流间隔起点的范围": {name: [round(flow["起点最早"] - zero, 3), round(flow["起点最晚"] - zero, 3)] for name, flow in flows.items()},
        "两个口": {name: {key: shifted(value, zero) for key, value in port.items()} for name, port in ports.items()},
        "两个口同时受压的各段": shifted(joint, zero) if joint else "没有测到两个口同时受压",
        "两个口同时受压一共多少秒": round(sum(item[1] - item[0] for item in joint), 3) if joint else "没有测到",
        "脚本起两个发暂停帧的进程的时刻": {name: round(value - zero, 3) for name, value in spawned.items()},
        "发暂停帧的两个进程": {name: {key: shifted(value, zero) for key, value in sent[name].items()} for name in sent},
        "读暂停帧计数的各次": [{key: shifted(value, zero) for key, value in read.items()} for read in reads],
        "两个口整遍各收到几帧暂停帧": {name: delta["路由器的口"][name]["收到的暂停帧"] for name in ("lan2", "lan3")}}
    result["每一组每个间隔"] = table
    result["四组流"] = {name: flow_summary(flow) for name, flow in flows.items()}
    result["四组流的重传"] = {name: flow["重传"] for name, flow in flows.items()}
    result["判据"] = [check]
    result["读数里不对劲的地方"] = [f"{name}那一组没有跑完" for name, flow in flows.items() if not flow["跑完"]]
    kinds = ("压以前", "都压着", "放开以后", "边界上的")
    result["要看的数"] = {
        "时间轴": result["时间轴（秒，从最早连上对端的那一组的那个时刻起算）"],
        "每一种里各有几个间隔": {name: {kind: sum(1 for item in rows if item["哪一种"] == kind) for kind in kinds}
                          for name, rows in table.items()},
        "判据": check}


def set_param(port, prompt, folder, tag, name, value):
    """写诊断模块的一个开关，读回来。"""
    return ask(port, prompt, folder, f"{tag}-写{name}", f"echo {value} > {PARAMS}/{name}; cat {PARAMS}/{name}", 15)


def mtu_state(port, prompt, folder, tag):
    """lan3 在帧长表里的那一行（两个字）、多播的寄存器、lan3 的 MTU。"""
    row = [line.split(": ")[1] for line in ask(port, prompt, folder, f"{tag}-帧长表lan3的一行", "r $((0x63018)) 2", 15).split("\n")]
    multicast = ask(port, prompt, folder, f"{tag}-多播的寄存器", "r $((0x60a0c)) 1", 15).split(": ")[1]
    return {"帧长表的一行": row, "多播的寄存器": multicast,
            "MTU": ask(port, prompt, folder, f"{tag}-lan3的MTU", "cat /sys/class/net/lan3/mtu", 15)}


def set_mtu(port, prompt, folder, tag, mtu):
    """ip link set lan3 mtu；返回这条命令自己的退出码。"""
    return ask(port, prompt, folder, f"{tag}-改MTU到{mtu}", f"ip link set lan3 mtu {mtu} 2>/dev/null; echo $?", 20).split("\n")[-1]


def stage_mtufail(port, prompt, args, result, manifest, row):
    """判据 8-10。输入和该有的结果在报告第 1.9 节第 5 处。"""
    folder, steps = args.output, {}
    ask(port, prompt, folder, "定义读寄存器的小函数", e3.e0002.HELPERS, 15)
    lines = int(ask(port, prompt, folder, "以前-内核记录的行数", "dmesg | wc -l", 20))
    steps["开始"] = mtu_state(port, prompt, folder, "开始")
    set_param(port, prompt, folder, "一", "exp_fail_mc_mtu", 1)
    steps["写多播的寄存器当作失败：命令的退出码"] = set_mtu(port, prompt, folder, "一", 9000)
    steps["写多播的寄存器当作失败以后"] = mtu_state(port, prompt, folder, "一以后")
    set_param(port, prompt, folder, "二", "exp_fail_mc_mtu", 0)
    steps["不当作失败：命令的退出码"] = set_mtu(port, prompt, folder, "二", 9000)
    steps["改成9000以后"] = mtu_state(port, prompt, folder, "二以后")
    set_mtu(port, prompt, folder, "三", 1500)
    steps["改回1500以后"] = mtu_state(port, prompt, folder, "三以后")
    set_param(port, prompt, folder, "四", "exp_fail_mc_mtu", 1)
    set_param(port, prompt, folder, "四", "exp_fail_mtu_restore", 1)
    steps["写回去也当作失败：命令的退出码"] = set_mtu(port, prompt, folder, "四", 9000)
    steps["写回去也当作失败以后"] = mtu_state(port, prompt, folder, "四以后")
    steps["内核记录新增的写不回去的行数"] = ask(
        port, prompt, folder, "写不回去的行数",
        f'dmesg | tail -n +{lines + 1} | grep -c "frame size limits could not be put back"; true', 20)
    set_param(port, prompt, folder, "五", "exp_fail_mc_mtu", 0)
    set_param(port, prompt, folder, "五", "exp_fail_mtu_restore", 0)
    set_mtu(port, prompt, folder, "五", 9000)
    set_mtu(port, prompt, folder, "五回", 1500)
    steps["最后设回1500以后"] = mtu_state(port, prompt, folder, "五以后")
    start = steps["开始"]
    result["判据"] = [{"编号": "8-10", "看什么": "改 MTU 失败，硬件和 Linux 都回到改以前",
                     "通过": steps["写多播的寄存器当作失败：命令的退出码"] != "0" and steps["写多播的寄存器当作失败以后"] == start
                     and steps["不当作失败：命令的退出码"] == "0" and steps["改成9000以后"]["帧长表的一行"][0] == "233e233e"
                     and int(steps["改成9000以后"]["多播的寄存器"], 16) & 0x3fff == 0x233e and steps["改成9000以后"]["MTU"] == "9000"
                     and steps["改回1500以后"] == start
                     and steps["写回去也当作失败：命令的退出码"] != "0" and steps["写回去也当作失败以后"]["MTU"] == "1500"
                     and steps["内核记录新增的写不回去的行数"] == "1" and steps["最后设回1500以后"] == start,
                     "每一步读到的": steps}]
    result["要看的数"] = {"8-10": result["判据"][0]["通过"]}


def rxfill_health(port, prompt, folder, tag):
    """edma_rxfill 这个健康报告的状态和出错次数。"""
    report = e6.health(port, prompt, folder, tag)["edma_rxfill"]
    return {"状态": report.get("state"), "出错次数": report.get("error")}


def stage_fillhealth(port, prompt, args, result, manifest, row):
    """判据 8-11。输入和该有的结果在报告第 1.9 节第 1 处。"""
    folder, steps = args.output, {}
    e4.iperf_servers(port, prompt, folder, "空缓冲区环", (5201,))
    run = subprocess.Popen(e4.iperf_argv(e4.ROUTER_LAN, e4.ENO2_ADDRESS, 60, e4.FLOWS),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(5)
        steps["开始"] = rxfill_health(port, prompt, folder, "开始")
        for tag, command in (("写成3", "echo 3"), ("写成2", "echo 2"), ("写成0", "echo 0"), ("写成1", "echo 1"),
                             ("写0紧接着写1", "echo 0 > P; echo 1"), ("最后写0", "echo 0")):
            path = f"{PARAMS}/exp_fake_empty"
            ask(port, prompt, folder, f"{tag}-写开关", f"{command.replace('P', path)} > {path}; cat {path}", 15)
            time.sleep(3)
            steps[tag] = rxfill_health(port, prompt, folder, tag)
    finally:
        # 边界：这一组流不管怎样都要收掉，开关不管怎样都要写回 0。
        lab.stop_process(run, 2, 5)
        SERIAL_COMMAND(port, f"echo 0 > {PARAMS}/exp_fake_empty; killall iperf3 2>/dev/null; true", prompt, 20)
    base = int(steps["开始"]["出错次数"])
    count = {tag: int(reading["出错次数"]) - base for tag, reading in steps.items()}
    state = {tag: reading["状态"] for tag, reading in steps.items()}
    result["判据"] = [{"编号": "8-11", "看什么": "几个空缓冲区环先后空了，健康状态说实话",
                     "通过": state["开始"] == "healthy" and state["写成3"] == "error" and count["写成3"] == 2
                     and state["写成2"] == "error" and count["写成2"] == 2
                     and state["写成0"] == "healthy" and count["写成0"] == 2
                     and state["写成1"] == "error" and count["写成1"] == 3
                     and state["写0紧接着写1"] == "error" and state["最后写0"] == "healthy",
                     "每一步读到的": steps, "每一步的出错次数比开始时多几次": count}]
    result["要看的数"] = {"8-11": result["判据"][0]["通过"], "每一步的状态": state, "每一步多几次": count}


def stage_hwmsg(port, prompt, args, result, manifest, row):
    """判据 8-12。输入和该有的结果在报告第 1.9 节第 2 处。"""
    folder = args.output
    lines = int(ask(port, prompt, folder, "以前-内核记录的行数", "dmesg | wc -l", 20))
    before = e6.health(port, prompt, folder, "以前")["edma_hw"]
    ask(port, prompt, folder, "写进两种错", f"echo 0x11 > {PARAMS}/exp_misc_inject", 15)
    time.sleep(3)
    message = ask(port, prompt, folder, "交给edma_hw的那一句话", f"cat {PARAMS}/exp_hw_msg", 15)
    logged = ask(port, prompt, folder, "内核记录新增的行",
                 f'dmesg | tail -n +{lines + 1} | grep -o "EDMA: .*" | cut -c1-80; true', 20).split("\n")
    after = e6.health(port, prompt, folder, "以后")["edma_hw"]
    result["判据"] = [{"编号": "8-12", "看什么": "健康报告的话里写明是哪几种错",
                     "通过": message == "EDMA hardware error: AXI read error, TX SRAM full"
                     and sorted(logged) == ["EDMA: AXI read error", "EDMA: TX SRAM full"]
                     and int(after.get("error")) - int(before.get("error")) == 1,
                     "交给edma_hw的那一句话": message, "内核记录新增的行": logged,
                     "edma_hw以前": {"状态": before.get("state"), "出错次数": before.get("error")},
                     "edma_hw以后": {"状态": after.get("state"), "出错次数": after.get("error")}}]
    result["要看的数"] = {"8-12": result["判据"][0]["通过"], "那一句话": message}


def run_old(row, args, summary):
    """原样跑旧读数脚本的一个阶段：把命令行换成它的，调它自己的入口。返回它的退出码。"""
    script = OLD_SCRIPTS[row["脚本"]]
    argv = [item.replace("{USB}", e3.USB) for item in row["参数"]]
    argv += ["--label", args.row, "--module", args.module, "--output", os.path.join(args.output, "旧脚本"), "--summary", summary]
    if row["脚本"] in ("E-0004", "E-0005", "E-0006"):
        argv += ["--work", args.work]
    saved = sys.argv
    sys.argv = [script.__file__] + argv
    try:
        return script.main()
    except SystemExit as stop:
        # 外部边界：旧脚本自己用 sys.exit 报用法错误，照它的退出码记。
        return stop.code
    finally:
        sys.argv = saved


def old_result(row, code, summary):
    """旧读数脚本的摘要包成这一遍的结果。没有摘要就是没有读完。"""
    if not os.path.exists(summary):
        return {"读完": False, "原因": f"旧读数脚本没有写出摘要，退出码 {code}"}
    with open(summary) as file:
        old = json.load(file)
    result = {"读完": bool(old.get("读完", True)), "旧脚本": row["脚本"], "旧脚本的参数": row["参数"], "旧脚本的退出码": code,
              "判据": [dict(check) for check in old.get("判据", [])], "旧摘要": old,
              "读数里不对劲的地方": old.get("读数里不对劲的地方", []), "要看的数": old.get("要看的数", {})}
    run = old.get("iperf3")
    if isinstance(run, dict) and run.get("UDP丢的") is None:
        # 旧脚本跑的 TCP 测速：原始记录里没有重传这一栏时它记成空的，这里明写"未取得"（报告第 1.13 节己三）。
        result["这一遍测速的重传"] = "未取得" if run.get("重传") is None else run["重传"]
    return result


def old_values(summary, load):
    """从一遍新读数的摘要里取出要和旧双软中断比的三样：每个间隔的速率、整遍的重传、路由器的口自己发的暂停帧。"""
    old = summary.get("旧摘要", summary)
    look = old.get("要看的数", {})
    if load == "只有主机往wan发":
        return {"速率": {"主机往wan": look["主机往wan发每5秒的速率（兆比特每秒）"]}, "重传": {"主机往wan": look["重传"]},
                "暂停帧": {"wan": look["wan自己发的暂停帧"]}}
    if load == "只有路由器往wan发":
        check = old["判据"][0]
        return {"速率": {"路由器往wan": check["每10秒的速率（兆比特每秒）"]}, "重传": {"路由器往wan": check["重传"]},
                "暂停帧": {"wan": old["路由器的口"]["wan"]["发出的暂停帧"]}}
    if load.startswith("只有转发"):
        return {"速率": {"转发": [round(rate / 1e6) for rate in old["iperf3"]["每10秒的速率"]]}, "重传": {"转发": old["iperf3"]["重传"]},
                "暂停帧": {name: old["路由器的口"][name]["发出的暂停帧"] for name in ("wan", "lan2")}}
    if load.startswith("混合"):
        check = old["判据"][0]
        values = {"速率": {"转发": check["转发每10秒的速率（兆比特每秒）"]}, "重传": {"转发": check["转发发送端的重传"]},
                  "暂停帧": check["wan和lan2自己发的暂停帧涨"]}
        if "通过" not in check:
            values["没有测全"] = f"这一遍自己的结论是“{check.get('结论')}”"
        return values
    return {"速率": look["三个口每10秒的速率（兆比特每秒）"], "重传": {name: group["重传"] for name, group in old["三组iperf3"].items()},
            "暂停帧": look["三个口自己发的暂停帧"]}


def against_one(need, new, old_runs, why):
    """一遍新读数的一次，照清单"要有的"一项一项和旧读数各遍比（报告第 1.13 节丙、己三）。一项一个结论，不合并。

    need：清单规定的 {"速率": {名字: 几个间隔}, "重传": [名字], "暂停帧": [口]}；new：这一次读到的，取不到就是 None，why 写为什么。
    """
    rows = []
    for kind in ("速率", "重传", "暂停帧"):
        for name in need[kind]:
            row = {"项目": kind, "名字": name}
            rows.append(row)
            count = need["速率"][name] if kind == "速率" else None
            if new is None or name not in new.get(kind, {}):
                row.update({"结论": "没有测全", "原因": why or "新读数里没有这一项"})
                continue
            value = new[kind][name]
            if kind == "重传" and value in (None, "未取得"):
                row.update({"结论": "未取得", "原因": "发送端的原始记录里没有重传这一栏"})
                continue
            if value is None:
                row.update({"结论": "没有测全", "原因": "新读数里这一项是空的"})
                continue
            row["这一轮读到的"] = value
            if kind == "速率" and len(value) != count:
                row.update({"结论": "没有测全", "原因": f"新读数的间隔是 {len(value)} 个，规定 {count} 个"})
                continue
            if any(run.get(kind, {}).get(name) in (None, "未取得") or (kind == "速率" and len(run[kind][name]) != count) for run in old_runs):
                row.update({"结论": "无法比较", "原因": "旧对照里没有这一项，无法判断有没有新增退步"})
                continue
            if kind == "速率":
                floors = [min(run["速率"][name][index] for run in old_runs) for index in range(count)]
                worse = [{"第几个间隔": index + 1, "新读数": rate, "旧读数里最小的": floors[index]}
                         for index, rate in enumerate(value) if rate < 0.95 * floors[index]]
            else:
                ceiling = max(run[kind][name] for run in old_runs)
                worse = [{"新读数": value, "旧读数里最大的": ceiling}] if value > 1.10 * ceiling else []
            row.update({"通过": not worse, "出了界的": worse})
    return rows


def against(manifest, work):
    """判据 8-14：从清单"对照"一段规定的负载、遍、指标、名字出发，一项一项去找新读数，和旧双软中断的各遍比（报告第 1.13 节丙、己三）。

    一遍做过几次，每一次都比。少一遍、少一个名字、少一个间隔写"没有测全"；旧对照缺这一项写"无法比较"；重传没有取到写"未取得"。
    """
    checks = []
    for load, entry in manifest["对照"]["负载"].items():
        for name in entry["新读数是清单里的哪几遍"]:
            done = attempts(os.path.join(work, "读数"), name)
            for number in done or {0: None}:
                base = {"编号": "8-14", "负载": load, "这一遍": name, "第几次": number or "一次都没有做",
                        "看什么": "相对旧双软中断没有新增的退步"}
                values, why = new_values(done[number][1], load) if number else (None, "这一遍一次都没有做")
                checks += [dict(base, **item) for item in against_one(entry["要有的"], values, entry["旧读数"], why)]
    labels = [[check["负载"], check["这一遍"], check["第几次"], check["项目"], check["名字"]] for check in checks]
    return {"代号": "E-0008", "阶段": "against", "读完": True, "采集号": uuid.uuid4().hex, "判据": checks,
            "旧读数": {load: entry["旧读数"] for load, entry in manifest["对照"]["负载"].items()},
            "要看的数": {"一共几项": len(checks), "通过的几项": sum(1 for check in checks if check.get("通过") is True),
                       "没有通过的": [label for label, check in zip(labels, checks) if check.get("通过") is False],
                       "没有测全的": [label + [check["原因"]] for label, check in zip(labels, checks) if check.get("结论") == "没有测全"],
                       "无法比较的": [label + [check["这一轮读到的"]] for label, check in zip(labels, checks) if check.get("结论") == "无法比较"],
                       "重传未取得的": [label for label, check in zip(labels, checks) if check.get("结论") == "未取得"]}}


def merge(manifest, work):
    """照清单一遍一遍查，把摘要拢成一个。缺的、空的、重复的、身份不成立的、多出来的都列出来；一遍做了几次，每一次都列出来。

    要碰路由器的一遍，最后一次只有摘要、没有原始输出的文件夹，不算完整（报告第 1.12 节戊）。
    """
    folder = os.path.join(work, "读数")
    runs, redone, seen, optional = {}, {}, {}, []
    told = {"清单里有、一次都没有做的": [], "最后一次没有摘要的": [], "最后一次原始输出的文件夹是空的": [],
            "最后一次有摘要、没有原始输出的": [], "摘要里写着没读完的": [], "采集号相同的（同一遍拿来凑数）": [],
            "摘要里的名字和文件名对不上的": [], "最后一次身份不成立的": [], "清单里没有的摘要": []}
    for row in manifest["每一遍"]:
        name = row["名字"]
        done = attempts(folder, name)
        if not done:
            (optional if row.get("按需") else told["清单里有、一次都没有做的"]).append(name)
            continue
        history = []
        for number, (raw, path) in done.items():
            last, label = number == max(done), name if number == 1 else f"{name} 第 {number} 次"
            entry = {"第几次": number, "原始输出的文件夹": "没有" if raw is None else "有" if os.listdir(raw) else "空的",
                     "摘要": "有" if path else "没有"}
            history.append(entry)
            if last and entry["原始输出的文件夹"] == "空的":
                told["最后一次原始输出的文件夹是空的"].append(name)
            if path is None:
                if last:
                    told["最后一次没有摘要的"].append(name)
                continue
            if last and raw is None and row.get("阶段") not in ("compare", "against"):
                told["最后一次有摘要、没有原始输出的"].append(name)
            with open(path) as file:
                summary = json.load(file)
            proof = summary.get("身份", {}).get("不成立的原因", [])
            entry.update({"身份不成立的原因": proof,
                          "没有通过的判据": [check.get("负载", check.get("编号")) for check in summary.get("判据", [])
                                      if check.get("通过") is False],
                          "没有判的判据": [[check.get("负载", check.get("编号")), check["结论"]] for check in summary.get("判据", [])
                                     if "结论" in check]})
            if not summary.get("读完"):
                told["摘要里写着没读完的"].append(label)
            if summary.get("这一次") != name:
                told["摘要里的名字和文件名对不上的"].append(label)
            if summary.get("采集号") in seen:
                told["采集号相同的（同一遍拿来凑数）"].append([seen[summary.get("采集号")], label])
            seen.setdefault(summary.get("采集号"), label)
            if last:
                runs[name] = summary
                if proof:
                    told["最后一次身份不成立的"].append(name)
        if len(history) > 1:
            redone[name] = history
    names = {row["名字"] for row in manifest["每一遍"]}
    for entry in sorted(os.listdir(folder)):
        match = ATTEMPT_NAME.fullmatch(entry)
        if entry.endswith(".json") and match and match.group(1) and match.group(2) not in names:
            told["清单里没有的摘要"].append(entry)
    return {"代号": "E-0008", "阶段": "merge", "读完": True, "清单里一共几遍": len(manifest["每一遍"]), "拢了几遍": len(runs),
            "完整": not any(told.values()), "对清单查出来的": told, "按需的、没有做的": optional, "做了不止一次的": redone,
            "每一遍": runs}


def accept_before_device():
    """自测用：顶替旧读数脚本碰设备以前的头一句。走到这里，说明它的入口收下了参数。"""
    sys.exit("收下了")


def manifest_problems(manifest):
    """清单自己有没有毛病：阶段认不认得、模块在不在模块表里、要比的名字在不在、旧读数脚本的入口收不收这一遍的参数。"""
    names, problems = {row["名字"] for row in manifest["每一遍"]}, []
    real, lab.stop_on_signals = lab.stop_on_signals, accept_before_device
    try:
        for row in manifest["每一遍"]:
            name, stage = row["名字"], row["阶段"]
            if stage not in STAGES and stage not in ("old", "compare", "against"):
                problems.append(f"{name}：阶段 {stage} 不认得")
            if stage not in ("compare", "against") and row.get("模块") not in manifest["模块"]:
                problems.append(f"{name}：该加载着的模块不在模块表里")
            if stage in ("swap", "visible") and row.get("换成") not in manifest["模块"]:
                problems.append(f"{name}：要换成的模块不在模块表里")
            problems += [f"{name}：要比的 {other} 不在清单里" for other in row.get("比哪两遍", []) if other not in names]
            if stage == "old":
                fake = argparse.Namespace(row=name, module="/自测/正式模块.ko", output="/自测/输出", work="/自测")
                code = run_old(row, fake, "/自测/摘要.json")
                if code != "收下了":
                    problems.append(f"{name}：{row['脚本']} 的入口不收这一遍的参数（退出码 {code}）")
    finally:
        # 边界：顶替掉的那个函数不管怎样都要放回去。
        lab.stop_on_signals = real
    for load, entry in manifest["对照"]["负载"].items():
        problems += [f"对照的 {load}：新读数 {other} 不在清单里" for other in entry["新读数是清单里的哪几遍"] if other not in names]
        if sorted(entry.get("要有的", {})) != ["暂停帧", "速率", "重传"]:
            problems.append(f"对照的 {load}：没有写全“要有的”（速率、重传、暂停帧各要哪几个名字）")
    return problems


def fake_summary(folder, name, mark, sample, reading=None, attempt=1, raw=True, extra=None):
    """自测用：写一份假的摘要，raw 是真的就连原始输出的文件夹一起建。mark 是记号里的校验值，sample 是采集号，extra 是另外要带的栏。"""
    usual = {"表": {"读数": {"甲": 1}, "摘要值": {}}, "五个口": {"wan": "p5"}}
    summary = {"代号": "E-0008", "这一次": name, "读完": True, "启动号": "同一次引导", "采集号": sample,
               "身份": {"结尾": {"编号": "7", "记号": f"7 {mark} /tmp/variant.ko" if mark else ""},
                      "不成立的原因": [] if mark else ["路由器上没有加载模块时留的记号，或者记号不全"]},
               "读到的": usual if reading is None else reading, "判据": [], **(extra or {})}
    stem = name if attempt == 1 else f"{name}-第{attempt}次"
    if raw:
        os.makedirs(os.path.join(folder, stem))
        with open(os.path.join(folder, stem, "原始输出.txt"), "w") as file:
            file.write("自测\n")
    path = os.path.join(folder, f"结果-{stem}.json")
    with open(path, "w") as file:
        json.dump(summary, file, ensure_ascii=False)
    return path


def self_test(manifest_path):
    """不要设备。报告第 1.13 节的反例表一行一样，加上早先已经有的反例；每一样的每一条结果逐条对着"该是什么"核。清单在的话核清单。"""
    manifest = {"模块": {"草稿的正式模块": {"md5": "草稿", "文件": "a.ko"}, "正式的模块": {"md5": "正式", "文件": "normal"}},
                "每一遍": [{"名字": name} for name in ("甲", "乙", "丙", "丁", "戊", "庚")] + [{"名字": "己", "按需": True}]}
    found = []
    with tempfile.TemporaryDirectory() as work:
        folder = os.path.join(work, "读数")
        os.makedirs(folder)
        draft = fake_summary(folder, "草稿", "草稿", "一")
        formal = fake_summary(folder, "正式", "正式", "二")
        same_module = fake_summary(folder, "还是草稿", "草稿", "三")
        unreadable = fake_summary(folder, "读不到", "", "四")
        changed = fake_summary(folder, "不一样", "正式", "五", {"表": {"读数": {"甲": 2}, "摘要值": {}}, "五个口": {"wan": "p5"}})
        bare_draft = fake_summary(folder, "草稿没有读到的", "草稿", "六", {})
        bare_formal = fake_summary(folder, "正式没有读到的", "正式", "七", {})
        cases = (("同一份摘要比自己", (draft, draft), [False, False]), ("两次加载的是同一份模块", (draft, same_module), [False, False]),
                 ("身份读不到", (draft, unreadable), [False, False]), ("头尾颠倒", (formal, draft), [False, False]),
                 ("两份摘要都没有“读到的”", (bare_draft, bare_formal), [False, False]),
                 ("表里有一处不一样", (draft, changed), [False, True]), ("两份都对、一处不一样都没有", (draft, formal), [True, True]))
        for name, pair, expected in cases:
            passed = [check["通过"] for check in compare(pair, manifest)["判据"]]
            found.append({"试什么": f"比前后：{name}", "两条判据该是": expected, "判成了": passed, "对": passed == expected})
    with tempfile.TemporaryDirectory() as work:
        folder = os.path.join(work, "读数")
        os.makedirs(folder)
        fake_summary(folder, "甲", "正式", "十")
        negative = fake_summary(folder, "乙", "正式", "十一")
        with open(negative) as file:
            body = json.load(file)
        body["判据"] = [{"编号": "负面的一条", "通过": False}]
        with open(negative, "w") as file:
            json.dump(body, file, ensure_ascii=False)
        fake_summary(folder, "乙", "正式", "十三", attempt=2)
        fake_summary(folder, "丙", "正式", "十")
        os.makedirs(os.path.join(folder, "丁"))
        fake_summary(folder, "庚", "正式", "十四", raw=False)
        fake_summary(folder, "清单以外", "正式", "十二")
        merged = merge(manifest, work)
        told = merged["对清单查出来的"]
        expected = {"完整": False, "清单里有、一次都没有做的": ["戊"], "最后一次没有摘要的": ["丁"], "最后一次原始输出的文件夹是空的": ["丁"],
                    "最后一次有摘要、没有原始输出的": ["庚"], "采集号相同的（同一遍拿来凑数）": [["甲", "丙"]], "清单里没有的摘要": ["结果-清单以外.json"],
                    "按需的、没有做的": ["己"], "乙算数的是哪一次的采集号": "十三", "乙头一次没有通过的判据": ["负面的一条"]}
        got = {"完整": merged["完整"], **{key: told[key] for key in expected if key in told}, "按需的、没有做的": merged["按需的、没有做的"],
               "乙算数的是哪一次的采集号": merged["每一遍"]["乙"]["采集号"], "乙头一次没有通过的判据": merged["做了不止一次的"]["乙"][0]["没有通过的判据"]}
        found.append({"试什么": "汇总：一遍没有做、一遍只有空目录、一遍只有摘要没有原始输出、同一遍凑数、多出来的摘要、负面的一遍重做过、按需的一遍没有做",
                      "该是": expected, "判成了": got, "对": got == expected})
        only_summary = merge({"每一遍": [{"名字": "庚"}]}, work)
        got = [only_summary["完整"], only_summary["对清单查出来的"]["最后一次有摘要、没有原始输出的"]]
        found.append({"试什么": "汇总：清单里只有一遍，这一遍只有摘要、整个原始输出的文件夹都没有", "该是": [False, ["庚"]], "判成了": got,
                      "对": got == [False, ["庚"]]})
    with tempfile.TemporaryDirectory() as work:
        folder = os.path.join(work, "读数")
        os.makedirs(folder)
        fake_summary(folder, "甲", "正式", "二十")
        negative = fake_summary(folder, "辛", "正式", "二十一")
        with open(negative) as file:
            body = json.load(file)
        body["判据"] = [{"编号": "负面的一条", "通过": False}]
        with open(negative, "w") as file:
            json.dump(body, file, ensure_ascii=False)
        whole = merge({"每一遍": [{"名字": "甲"}, {"名字": "辛"}, {"名字": "己", "按需": True}]}, work)
        got = [whole["完整"], whole["拢了几遍"], whole["每一遍"]["辛"]["判据"][0]["通过"]]
        found.append({"试什么": "汇总：每一遍都做了、都有原始输出，其中一遍完整做过、结果是负面的", "该是": [True, 2, False], "判成了": got,
                      "对": got == [True, 2, False]})
    found += self_test_jam() + self_test_mix() + self_test_against() + self_test_order()
    reading = {"镜像里的模块对得上清单": True, "根文件系统": "rootfs tmpfs", "开头的记号": "", "开机到现在多少秒": "60",
               "名字以napi开头的线程": [], "每根中断许跑的核心（位图）": {}, "rps_cpus": {}, "绑中断的行数": 12,
               "每根中断被记了几次": "", "头一行和末一行": [], "热插拔脚本的权限": "", "smp_affinity的配置文件": "",
               "renice命令": "", "内核记录里这个驱动的头一行": ""}
    report = [check for check in boot_checks(reading) if check["编号"] == "8-4"][0]
    found.append({"试什么": "开机：只报证据的那一条不带“通过”", "判成了": sorted(report), "对": "通过" not in report})
    problems = identity_problems({"编号": "8", "记号": "7 正式 /x", "镜像里的": "正式"}, manifest, "正式的模块")
    found.append({"试什么": "身份：记号以后模块又被加载过", "判成了": problems, "对": bool(problems)})
    if os.path.exists(manifest_path):
        problems = manifest_problems(read_manifest(manifest_path))
        found.append({"试什么": f"清单 {manifest_path} 自己有没有毛病", "判成了": problems, "对": not problems})
    return {"代号": "E-0008", "阶段": "self-test", "读完": True, "都对": all(item["对"] for item in found),
            "不对的": [item["试什么"] for item in found if not item["对"]], "每一样": found}


def start_stream(argv, path):
    """起一组流（主机上的 iperf3 客户端，逐行输出），另起一个线程收它的输出、存进 path。返回（进程，收到的记录，线程）。"""
    process = subprocess.Popen([item if item != "-J" else "--json-stream" for item in argv],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    events = []
    thread = threading.Thread(target=collect_stream, args=(process, events, path), daemon=True)
    thread.start()
    return process, events, thread


def span(flow, interval):
    """一个间隔在主机的钟上可能占的范围：起点最早加间隔的开始，到起点最晚加间隔的结束。"""
    return flow["起点最早"] + interval[0], flow["起点最晚"] + interval[1]


def flow_summary(flow):
    """一组流写进摘要的样子：对端的整份输出不放进去（它在原始输出里）。"""
    kept = {key: value for key, value in flow.items() if key != "对端的输出"}
    kept["起点范围的宽度（秒）"] = None if flow["起点最晚"] is None or flow["起点最早"] is None else round(flow["起点最晚"] - flow["起点最早"], 3)
    return kept


def stage_three(port, prompt, args, result, manifest, row):
    """路由器同时往 wan、lan2、lan3 各发 64 条 TCP 流 30 秒（E-0006 判据 4-6 的负载）。三组的原始输出都存下来。只报数。"""
    folder = args.output
    paths = (("wan", e4.ROUTER_BRIDGE_SIDE, e4.BRIDGE_ADDRESS, 5201), ("lan2", e4.ROUTER_LAN, e4.ENO2_ADDRESS, 5202),
             ("lan3", e4.ROUTER_USB_SIDE, e4.USB_ADDRESS, 5203))
    e3.router_addresses(port, prompt, folder, "三个口", "wan")
    e3.ensure_bridge_address(folder, "三个口")
    e4.firewall_open(port, prompt, folder, "三个口", "wan")
    e4.iperf_servers(port, prompt, folder, "三个口", tuple(path[3] for path in paths))
    before = e4.snapshot(port, prompt, folder, "以前")
    streams = {}
    try:
        for name, target, source, number in paths:
            streams[name] = start_stream(e4.iperf_argv(target, source, 30, e4.FLOWS, reverse=True, server_port=number),
                                         os.path.join(folder, f"测速-路由器往{name}发.jsonl"))
        for process, _events, thread in streams.values():
            process.wait(timeout=120)
            thread.join(10)
    finally:
        # 边界：三组流都要收掉。
        for process, _events, _thread in streams.values():
            lab.stop_process(process, 2, 5)
    delta = e4.snapshot_delta(before, e4.snapshot(port, prompt, folder, "以后"))
    ask(port, prompt, folder, "停iperf3", "killall iperf3 2>/dev/null; true", 20)
    flows = {name: stream_report(events) for name, (_process, events, _thread) in streams.items()}
    rates = {name: [item[3] for item in flow["间隔"]] for name, flow in flows.items()}
    result.update(delta)
    result["做完以后防火墙里带记号的规则还剩几条"] = e4.firewall_close(port, prompt, folder, "三个口")
    result["三组iperf3"] = {name: {"重传": flow["重传"], "做完": flow["跑完"]} for name, flow in flows.items()}
    result["三组流"] = {name: flow_summary(flow) for name, flow in flows.items()}
    result["判据"] = []
    result["读数里不对劲的地方"] = [f"{name} 那一组没有跑完" for name, flow in flows.items() if not flow["跑完"]]
    result["要看的数"] = {"三个口每10秒的速率（兆比特每秒）": rates,
                       "三个口的重传": {name: flow["重传"] for name, flow in flows.items()},
                       "三个口自己发的暂停帧": {name: delta["路由器的口"][name]["发出的暂停帧"] for name in rates},
                       "四个核心各忙在哪里（百分之几）": delta["四个核心各忙在哪里（百分之几）"]}


def mix_iperf(folder, name, *rest, **named):
    """顶替 E-0004 读数脚本里跑转发那一组 iperf3 的函数（报告第 1.15 节第 4 到 6 步）。

    E-0004 的 stage_forward 调到这里的时候，转发要的准备和"以前"的两组数都已经做完。这里才起本机发送那一组，
    等它自己的记录里出现头一条"流正好那么多条、这一秒收到了字节"的每秒记录，随即起转发；两次起流之间不读任何统计。
    另外记下起转发、它结束的时刻和它存的原始输出在哪里。
    """
    spawned = time.time()
    side = start_stream(MIX_SIDE["命令"], MIX_SIDE["存在哪里"])
    MIX_SIDE["流"] = side
    seen = None
    while seen is None and time.time() - spawned < MIX_CONFIRM_SECONDS and side[0].poll() is None:
        time.sleep(0.02)
        seen = next(((when, event["data"]) for when, event in list(side[1])
                     if event.get("event") == "interval" and len(event["data"]["streams"]) == MIX_SIDE["流的条数"]
                     and event["data"]["sum"]["bytes"] > 0), None)
    if seen is None:
        gone = "它的进程已经退出" if side[0].poll() is not None else "它的进程还在"
        raise RuntimeError(f"本机发送起来 {time.time() - spawned:.1f} 秒（{gone}），它的记录里还没有一条 {MIX_SIDE['流的条数']} 条流、"
                           "收到了字节的每秒记录：没有起转发")
    started = time.time()
    report = E6_IPERF(folder, name, *rest, **named)
    FORWARD_CLOCK.update({"起": started, "止": time.time(), "原始输出": os.path.join(folder, name + ".json")})
    MIX_SIDE["时刻"] = {"脚本起本机发送的时刻": spawned, "确认用的那条记录到主机的时刻": seen[0],
                      "确认用的那条记录": {"是这一组的第几秒": [seen[1]["sum"]["start"], seen[1]["sum"]["end"]],
                                    "流几条": len(seen[1]["streams"]), "这一秒收到的字节": seen[1]["sum"]["bytes"]},
                      "脚本起转发的时刻": started, "从确认到起转发隔了多少秒": round(started - seen[0], 3)}
    return report


def forward_flow(clock):
    """转发的那一组：从旧读数脚本存的原始输出里取每个间隔；起点的范围照报告第 1.12 节甲。"""
    with open(clock["原始输出"]) as file:
        report = json.load(file)
    stamp = report["start"]["timestamp"]
    connected = stamp.get("timemillisecs", stamp["timesecs"] * 1000) / 1000
    intervals = [(item["sum"]["start"], item["sum"]["end"], item["sum"]["bytes"], round(item["sum"]["bits_per_second"] / 1e6))
                 for item in report["intervals"]]
    return {"连上对端的时刻": connected, "脚本起它的时刻": clock["起"], "它的进程结束的时刻": clock["止"],
            "起点最早": max(connected, clock["起"]), "起点最晚": clock["止"] - intervals[-1][1], "间隔": intervals,
            "间隔里的字节": sum(item[2] for item in intervals), "重传": report["end"].get("sum_sent", {}).get("retransmits", "未取得")}


def stage_mix(port, prompt, args, result, manifest, row):
    """混合负载：路由器一边转发、一边自己往 wan 发 64 条 TCP 流 240 秒（量法在报告第 1.13 节乙，起流的次序在第 1.15 节）。

    路由器上这一组的服务端用 JSON 输出起，发送端自己每一秒的记录随结果带回主机，原样存在 测速-本机发送.jsonl 里。
    本机发送不在这里起：转发的准备和"以前"的两组数都做完以后，由 mix_iperf 起它、确认它在发、随即起转发。
    """
    folder, seconds = args.output, 240
    args.inner, args.kind, args.flows, args.main, args.rate, args.ping_during, args.samples = "forward", row["走法"], e4.FLOWS, "tcp", "100M", None, 12
    e3.router_addresses(port, prompt, folder, "本机发送", "wan")
    e3.ensure_bridge_address(folder, "本机发送")
    e4.firewall_open(port, prompt, folder, "本机发送", "wan")
    e4.iperf_servers(port, prompt, folder, "本机发送", ())
    ask(port, prompt, folder, "本机发送-起iperf3-5202", "iperf3 -s -D -J -p 5202", 20)
    time.sleep(1)
    MIX_SIDE.clear()
    MIX_SIDE.update({"命令": e4.iperf_argv(e4.ROUTER_BRIDGE_SIDE, e4.BRIDGE_ADDRESS, seconds, e4.FLOWS, reverse=True, server_port=5202,
                                         interval=1) + ["--get-server-output"],
                     "存在哪里": os.path.join(folder, "测速-本机发送.jsonl"), "流的条数": e4.FLOWS})
    FORWARD_CLOCK.clear()
    e4.iperf = mix_iperf
    try:
        e5.stage_run(port, prompt, args, result)
        side = MIX_SIDE["流"]
        # 转发测量做完以后等本机发送自己跑完，不中途停它：这样才拿得到路由器那一头自己的记录。
        side[0].wait(timeout=seconds + 60)
        side[2].join(10)
    finally:
        # 边界：顶替掉的函数要放回去，本机发送那一组起了的话要收掉。
        e4.iperf = E6_IPERF
        if "流" in MIX_SIDE:
            lab.stop_process(MIX_SIDE["流"][0], 2, 5)
        SERIAL_COMMAND(port, "killall iperf3 2>/dev/null; true", prompt, 20)
    result["做完以后防火墙里带记号的规则还剩几条"] = e4.firewall_close(port, prompt, folder, "本机发送")
    # 读"以后"两组数的时候本机发送还在跑，wan 的几样计数不是同一刻读的，这一遍 wan 的三本账不能比（和 E-0006 一样）。
    result["读数里不对劲的地方"] = [item for item in result["读数里不对劲的地方"] if not item.startswith("wan：")]
    result["wan的三本账这一遍不能比"] = "读“以后”两组数的时候本机发送还在跑，wan 的几样计数不是同一刻读的"
    result["起流的时刻"] = MIX_SIDE["时刻"]
    flow, forward, unreadable = stream_report(side[1]), forward_flow(FORWARD_CLOCK), None
    try:
        sender = sender_record(side[1])
    except (KeyError, TypeError, IndexError) as error:
        # 外部边界：路由器上那一份测速工具带回来的记录不是预想的样子。照实写读不出来，原始输出留着。
        sender, unreadable = None, f"发送端的记录带回来了，读不出来：{error!r}"
    ports = result["整个阶段前后涨了的"]["路由器的口"]
    sent_pause = {name: ports[name]["发出的暂停帧"] for name in ("wan", "lan2")}
    check = mix_verdict(args.kind, forward, result["iperf3"]["做完"], flow, sender, sent_pause, e4.FLOWS, seconds)
    if unreadable:
        check["没有测全的原因"].append(unreadable)
    result["本机发送的那一组（主机这一头收到的，只报数）"] = flow_summary(flow)
    result["本机发送：发送端的记录"] = sender_totals(sender, seconds)
    result["转发的那一组"] = forward
    result["判据"] = [check]
    if not flow["跑完"]:
        result["读数里不对劲的地方"].append("本机发送那一组没有自己跑完")
    result["要看的数"] = {"判据": {key: value for key, value in check.items() if key != "每个转发间隔"}, "每个转发间隔": check["每个转发间隔"],
                       "起流的时刻": result["起流的时刻"],
                       "本机发送：发送端的记录": result["本机发送：发送端的记录"],
                       "本机发送：主机这一头": {"连上对端的时刻": flow["连上对端的时刻"], "间隔几个": len(flow["间隔"]),
                                       "收到的字节": flow["间隔里的字节"], "自己跑完": flow["跑完"]},
                       "转发": {"起点最早": forward["起点最早"], "起点最晚": forward["起点最晚"], "间隔里的字节": forward["间隔里的字节"]}}


def read_pause_counts(port, prompt, folder, tag):
    """读一次路由器 lan2、lan3 两个口"收到的暂停帧"的计数，连同命令发出以前、结果回来以后主机的时刻（报告第 1.13 节甲第 2 样）。"""
    sent = time.time()
    text = ask(port, prompt, folder, tag, "ethtool --json -I -a lan2; echo ==; ethtool --json -I -a lan3", 20)
    back = time.time()
    first, second = text.split("==", 1)
    return {"发出以前": sent, "回来以后": back, "lan2": json.loads(first)[0]["statistics"]["rx_pause_frames"],
            "lan3": json.loads(second)[0]["statistics"]["rx_pause_frames"]}


def port_pressure(flow, sender, reads, name):
    """一个口有证据受压的各段（报告第 1.13 节甲、己一）："发着""收着""停着"三样的各段重叠出来的每一段。缺哪一样写哪一样。

    flow 是路由器往这个口发的那一组；sender 是发这个口的暂停帧的小程序记的；reads 是 read_pause_counts 读到的各次。
    """
    report = {"发着": "没有", "收着": "没有", "停着": "没有", "受压": [], "缺的": [], "已经放开从": None}
    sending, why = sending_segments(sender)
    if sending:
        report["发着"] = sending
        report["相邻两帧隔得最久多少秒"] = sender["相邻两帧隔得最久多少秒"]
    else:
        report["发着"] = "无法确认" if sender and sender.get("头一帧") is not None else "没有"
        report["缺的"].append(why or "发暂停帧的记录里没有一段是连着的")
    runs = received_runs(reads, name)
    if runs:
        report["收着"] = [[reads[first + 1]["回来以后"], reads[last - 1]["发出以前"]] for first, last in runs]
        report["收着各串是第几次到第几次读"] = [[first + 1, last + 1] for first, last in runs]
        report["各串里收到几帧"] = [reads[last][name] - reads[first][name] for first, last in runs]
        report["相邻两次读隔得最久多少秒"] = round(max(reads[index + 1]["回来以后"] - reads[index]["发出以前"]
                                              for first, last in runs for index in range(first, last)), 3)
    else:
        report["缺的"].append("没有收到暂停帧（计数连着涨的不到三段）")
    still, items = zero_runs(flow), flow["间隔"]
    if still:
        report["停着"] = [[flow["起点最晚"] + items[first][0], flow["起点最早"] + items[last][1]] for first, last in still]
        report["停着各串是第几到第几个间隔"] = [[first + 1, last + 1] for first, last in still]
        report["流的起点范围宽多少秒"] = round(flow["起点最晚"] - flow["起点最早"], 3)
        if still[-1][1] + 2 < len(items):
            report["已经放开从"] = flow["起点最晚"] + items[still[-1][1] + 2][0]
    else:
        report["缺的"].append("数据流没有停（没有一个 1 秒间隔是 0 字节）")
    if not report["缺的"]:
        report["受压"] = segments_overlap(segments_overlap(report["发着"], report["收着"]), report["停着"])
        if not report["受压"]:
            report["缺的"].append("三样的各段不重叠")
    return report


def joint_pressure(ports):
    """两个口同时受压的各段：两个口各自有证据受压的各段重叠出来的每一段；一段都没有就是 None。"""
    first, second = [port["受压"] for port in ports.values()]
    return segments_overlap(first, second) or None


def steady_groups(rows, kind, groups, from_end):
    """一组流里某一种间隔合成 5 秒的平均：只在一秒接一秒的一串里取（下标连着，前一个的结束就是后一个的开始）。

    from_end 取这一种最后那一串的最后 5×groups 个，不然取头一串够 5×groups 个的最前 5×groups 个。凑不出就是 None。
    """
    chains, chain, need = [], [], 5 * groups
    for index, row in enumerate(rows):
        joined = bool(chain) and chain[-1][0] == index - 1 and abs(row["间隔"][0] - chain[-1][1]["间隔"][1]) < 0.01
        if row["哪一种"] == kind and joined:
            chain.append((index, row))
            continue
        if chain:
            chains.append(chain)
        chain = [(index, row)] if row["哪一种"] == kind else []
    if chain:
        chains.append(chain)
    long_enough = [item for item in chains if len(item) >= need]
    if not chains or (from_end and len(chains[-1]) < need) or not long_enough:
        return None
    picked = chains[-1][-need:] if from_end else long_enough[0][:need]
    rates = [row["兆比特每秒"] for _index, row in picked]
    return [round(sum(rates[index:index + 5]) / 5) for index in range(0, len(rates), 5)]


def jam_judgement(flows, senders, spawned, reads, ping, free):
    """判据 8-13 的第二次补测，从原始读数判到底（报告第 1.13 节甲）。

    flows：四组流各自的 stream_report；senders：两个发暂停帧的小程序各自记的；spawned：脚本起它们的时刻；
    reads：read_pause_counts 读到的各次；ping、free：压着时 ping 的结果、放开以后各口占着的缓冲。
    返回（两个口各自的证据，两个口同时受压的各段，每一组每个间隔落在哪一种，判据）。
    """
    ports = {name: port_pressure(flows[f"路由器往{name}发"], senders.get(name), reads, name) for name in ("lan2", "lan3")}
    joint = joint_pressure(ports)
    released = [port["已经放开从"] for port in ports.values()]
    after = max(released) if all(value is not None for value in released) else None
    table = {}
    for name, flow in flows.items():
        table[name] = []
        for item in flow["间隔"]:
            low, high = span(flow, item)
            table[name].append({"间隔": [item[0], item[1]], "范围": [low, high], "兆比特每秒": item[3], "字节": item[2],
                                "哪一种": classify(low, high, min(spawned.values()), joint, after)})
    return ports, joint, table, jam_verdict(table, ping, free, ports, joint)


def shifted(value, zero):
    """把主机的钟上的时刻换成从 zero 起算的秒数，留三位小数；列表里的每一个都换；不是时刻的原样留着。"""
    if isinstance(value, list):
        return [shifted(item, zero) for item in value]
    if isinstance(value, float) and value > 1e9:
        return round(value - zero, 3)
    return value


def sender_record(events):
    """混合负载里发送端（路由器）自己的记录：主机这一头逐行输出里 server_output_json 那一行（报告第 1.13 节乙）。

    没有带回来就是 None；带回来了，返回每一秒 [开始, 结束, 字节, 重传, 这一秒有记录的发送的流几条] 和带回主机的时刻。
    哪一秒的记录里没有重传这一栏，那一秒的重传就是 None（报告第 1.13 节己三）。
    """
    for when, event in events:
        if event.get("event") == "server_output_json":
            seconds = [[item["sum"]["start"], item["sum"]["end"], item["sum"]["bytes"], item["sum"].get("retransmits"),
                        sum(1 for stream in item["streams"] if stream.get("sender"))]
                       for item in event["data"]["intervals"]]
            return {"每一秒": seconds, "带回主机的时刻": when}
    return None


def forward_problems(forward, done):
    """原定的三个连着的十秒转发间隔齐不齐（报告第 1.13 节乙）。返回缺的是什么；齐就是空的。"""
    items, problems = forward["间隔"], []
    if not done:
        problems.append("转发没有做完")
    if len(items) != 3:
        problems.append(f"转发间隔是 {len(items)} 个，不是 3 个")
    problems += [f"第 {index + 1} 个转发间隔长 {round(item[1] - item[0], 3)} 秒，不在 9.5 到 10.5 秒里"
                 for index, item in enumerate(items) if not 9.5 <= item[1] - item[0] <= 10.5]
    problems += [f"第 {index + 1} 个和第 {index + 2} 个转发间隔接不上" for index in range(len(items) - 1)
                 if abs(items[index + 1][0] - items[index][1]) >= 0.01]
    return problems


def task_problems(side, sender, seconds):
    """原定的发送任务整个跑全了没有（报告第 1.13 节乙第 3 样）。返回缺的是什么；跑全了就是空的。

    side 是主机这一头这一组流的 stream_report；sender 是 sender_record 取到的；seconds 是规定发多少秒。
    """
    if sender is None:
        return ["发送端的记录缺失"]
    rows, problems = sender["每一秒"], []
    if not side["跑完"]:
        problems.append("主机这一头这一组流没有自己跑完")
    if not rows:
        return problems + ["发送端的记录里一个间隔都没有"]
    if rows[0][0] > 0.01 or any(abs(rows[index + 1][0] - rows[index][1]) >= 0.01 for index in range(len(rows) - 1)):
        problems.append("发送端的记录不是从 0 秒起一个接一个")
    if rows[-1][1] < seconds - 1:
        problems.append(f"发送端的记录到第 {round(rows[-1][1], 3)} 秒就没有了，规定 {seconds} 秒：发送任务提前退出")
    return problems


def applied(forward, side, sender, flows):
    """每一个转发间隔，发送端的记录包没包住它、流的条数对不对，发送端发了多少（报告第 1.13 节乙第 1、2 样，己二、己四）。

    发送端每一秒记录的起点在主机的钟上只有范围：不早于主机这一头连上对端的时刻，
    不晚于"记录带回主机的时刻减去最后一条记录的结束"。
    发了多少分两样：沾到它的、有记录的那几秒的合计（是那几秒已记录的数）；十秒窗口自己的只有范围，
    上限只在记录全的时候才有。
    """
    rows, seconds = [], sender["每一秒"] if sender else []
    low_origin = side["连上对端的时刻"]
    high_origin = sender["带回主机的时刻"] - seconds[-1][1] if seconds else None
    for interval in forward["间隔"]:
        low, high = span(forward, interval)
        row = {"转发的间隔": [interval[0], interval[1]], "转发的速率（兆比特每秒）": interval[3],
               "在主机的钟上可能占的范围": [round(low, 3), round(high, 3)], "缺的": []}
        rows.append(row)
        touching = [item for item in seconds if high_origin + item[1] > low and low_origin + item[0] < high]
        if not touching:
            row["缺的"].append("发送端的记录里没有沾到它的秒")
            continue
        if high_origin + touching[0][0] > low or low_origin + touching[-1][1] < high:
            row["缺的"].append("发送端的记录没有把它整个包住")
        if any(abs(touching[index + 1][0] - touching[index][1]) >= 0.01 for index in range(len(touching) - 1)):
            row["缺的"].append("沾到它的发送端的秒不是一个接一个")
        odd = [[item[0], item[1], item[4]] for item in touching if item[4] != flows]
        if odd:
            row["缺的"].append(f"有 {len(odd)} 秒有记录的发送的流不是 {flows} 条：{odd[:5]}")
        complete = not row["缺的"]
        # 不管两个起点落在各自范围里的哪一处，都整个在这个转发间隔里面的那些秒。
        inside = [item for item in touching if low_origin + item[0] >= forward["起点最晚"] + interval[0]
                  and high_origin + item[1] <= forward["起点最早"] + interval[1]]
        total, lasted, length = sum(item[2] for item in touching), sum(item[1] - item[0] for item in touching), interval[1] - interval[0]
        least = sum(item[2] for item in inside)
        # 长度是 0 的记录算不出速率：照实写"未取得"，不拿它当除数。
        timed = [item for item in touching if item[1] > item[0]]
        row["沾到它的、有记录的那几秒"] = {
            "是发送端第几到第几秒": [touching[0][0], touching[-1][1]], "有记录的一共几秒": round(lasted, 3), "记录全不全": complete,
            "已记录的字节合计": total, "有记录的这几秒平均多少兆比特每秒": round(total * 8 / lasted / 1e6, 3) if lasted > 0 else "未取得",
            "最慢的一秒（兆比特每秒）": round(min(item[2] * 8 / (item[1] - item[0]) for item in timed) / 1e6, 3) if timed else "未取得",
            "已记录的重传合计": "未取得" if any(item[3] is None for item in touching) else sum(item[3] for item in touching),
            "说明": "这是有记录的这几秒的数，不是十秒窗口的数；相邻两个转发间隔沾到的秒有共用的，合计不能相加"}
        # 上限只在记录全的时候才成立：缺了的那一秒发了多少不知道（报告第 1.13 节己四）。
        row["十秒窗口自己"] = {
            "发送端发的字节的下限和上限": [least, total if complete else "未取得"],
            "合多少兆比特每秒的下限和上限": [round(least * 8 / length / 1e6, 3) if length > 0 else "未取得",
                                round(total * 8 / length / 1e6, 3) if complete and length > 0 else "未取得"],
            "下限用的是哪几秒": [inside[0][0], inside[-1][1]] if inside else "没有哪一秒一定整个在窗口里",
            "下限用了有记录的几秒": len(inside)}
    return rows


def mix_verdict(kind, forward, done, side, sender, sent_pause, flows, seconds):
    """旧判据 4-4 的第二次补测，从原始读数判到底（报告第 1.13 节乙）。不设吞吐的门槛。

    forward：转发那一组；done：转发做完没有；side：主机这一头本机发送那一组的 stream_report；sender：发送端自己的记录；
    sent_pause：wan、lan2 自己发的暂停帧；flows、seconds：原定的发送任务是几条流、多少秒。
    """
    rows = applied(forward, side, sender, flows)
    missing = [f"第 {index + 1} 个转发间隔：{problem}" for index, row in enumerate(rows) for problem in row["缺的"]]
    whole = forward_problems(forward, done) + task_problems(side, sender, seconds)
    for row in rows:
        row["发送任务全程施加"] = not whole and not row["缺的"]
    missing = whole + missing
    check = {"编号": "4-4", "看什么": "转发的时候收包没有被挤：路由器的口自己不发暂停帧（三个转发间隔齐、发送任务全程施加才判）",
             "走法": kind, "wan和lan2自己发的暂停帧涨": sent_pause,
             "转发每10秒的速率（兆比特每秒）": [item[3] for item in forward["间隔"]], "转发发送端的重传": forward["重传"],
             "每个转发间隔": rows}
    if missing:
        check["结论"], check["没有测全的原因"] = "没有测全", missing
    else:
        check["通过"] = all(value == 0 for value in sent_pause.values())
    return check


def new_values(path, load):
    """一遍新读数的一次，取出要比的三样。取不到就返回（None，为什么取不到）。"""
    if path is None:
        return None, "这一次没有摘要"
    with open(path) as file:
        summary = json.load(file)
    if summary.get("身份", {}).get("不成立的原因", ["没有身份的读数"]):
        return None, "这一次的身份不成立"
    try:
        values = old_values(summary, load)
    except (KeyError, IndexError, TypeError) as error:
        # 外部边界：摘要是别的脚本、别的时候写的，里面没有要的那一栏就照实写取不到。
        return None, f"摘要里取不到要比的数：{error!r}"
    return (None, values["没有测全"]) if "没有测全" in values else (values, None)


def health_samples(port, prompt, folder, tag, seconds, samples):
    """读 seconds 秒 edma_rxfill 的状态和出错次数：读完一次等 0.5 秒再读，每一次连同主机的时刻接在 samples 后面。返回这一段读到的。"""
    got, ending = [], time.time() + seconds
    while time.time() < ending:
        reading = rxfill_health(port, prompt, folder, f"{tag}-{len(samples) + len(got)}")
        got.append({"时刻": round(time.time(), 3), "步": tag, **reading})
        time.sleep(0.5)
    samples += got
    return got


def order_verdict(steps):
    """判据 8-11 的第二次补测（报告第 1.13 节丁）：每一步读到的对着"该是"的核。steps 是 stage_fillorder 每一步读到的。"""
    base, wrong = int(steps["一"][-1]["出错次数"]), []
    tail = {tag: [item for item in got if item["时刻"] >= got[-1]["时刻"] - last] for tag, got, last in
            (("五", steps["五"], 4), ("六", steps["六"], 3))}
    expected = (("一", steps["一"], "healthy", 0), ("二", steps["二"][-1:], "error", 1), ("五", tail["五"], "error", 2),
                ("六", tail["六"], "healthy", 2), ("七", steps["七"][-1:], "error", 4), ("八", steps["八"], "error", 4),
                ("九", steps["九"][-1:], "healthy", 4))
    for tag, got, state, more in expected:
        if any(item["状态"] != state for item in got) or int(got[-1]["出错次数"]) != base + more:
            wrong.append({"第几步": tag, "该是": [state, f"出错次数比开始多 {more}"],
                          "读到的": [[item["状态"], int(item["出错次数"]) - base] for item in got]})
    check = {"编号": "8-11", "看什么": "后台工作正在处理上一次恢复时另一个环又空了，持续的故障不会漏；都补好以后回到健康（报告第 1.13 节丁）",
             "第三步读到后台工作停着": steps["三"]["读到后台工作停着"], "第四步读到的": steps["四"],
             "每一步末一次读到的": {tag: [got[-1]["状态"], int(got[-1]["出错次数"]) - base] for tag, got in steps.items()
                           if tag not in ("三", "四")},
             "第五步每一次的状态": [item["状态"] for item in steps["五"]], "不一样的": wrong}
    held = steps["三"]["读到后台工作停着"] and steps["四"]["后台工作还停着"] == "1" and steps["四"]["现在空着的环"] == "2"
    if held:
        check["通过"] = not wrong
    else:
        check["结论"] = "没有测到"
        check["原因"] = "没有读到“后台工作正停在处理恢复的中间、这时第 1 组登记了新故障”"
    return check


def stage_fillorder(port, prompt, args, result, manifest, row):
    """判据 8-11 的第二次补测。每一步做什么、该读到什么在报告第 1.13 节丁。"""
    folder, steps, samples = args.output, {}, []
    fake, hold = f"{PARAMS}/exp_fake_empty", f"{PARAMS}/exp_work_hold_ms"
    e4.iperf_servers(port, prompt, folder, "先后", (5201,))
    run = subprocess.Popen(e4.iperf_argv(e4.ROUTER_LAN, e4.ENO2_ADDRESS, 150, e4.FLOWS),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(5)
        steps["一"] = health_samples(port, prompt, folder, "一", 2, samples)
        ask(port, prompt, folder, "二-写开关", f"echo 1 > {fake}; cat {fake}", 15)
        steps["二"] = health_samples(port, prompt, folder, "二", 5, samples)
        ask(port, prompt, folder, "三-写开关", f"echo 6000 > {hold}; echo 0 > {fake}; cat {hold} {fake}", 15)
        seen, ending = [], time.time() + 5
        while time.time() < ending and "1" not in seen:
            seen.append(ask(port, prompt, folder, f"三-后台工作停着没有-{len(seen)}", f"cat {PARAMS}/exp_work_holding", 15))
        steps["三"] = {"读到后台工作停着": "1" in seen, "各次读到的": seen}
        bits = ask(port, prompt, folder, "四-写开关",
                   f"echo 2 > {fake}; echo 0 > {hold}; sleep 1; cat {PARAMS}/exp_fill_bits {PARAMS}/exp_work_holding", 15).split()
        steps["四"] = {"现在空着的环": bits[0], "空过还没有上报的环": bits[1], "后台工作还停着": bits[-1], "原样": bits}
        steps["五"] = health_samples(port, prompt, folder, "五", 12, samples)
        ask(port, prompt, folder, "六-写开关", f"echo 0 > {fake}; cat {fake}", 15)
        steps["六"] = health_samples(port, prompt, folder, "六", 8, samples)
        ask(port, prompt, folder, "七-写开关", f"echo 3 > {fake}; cat {fake}", 15)
        steps["七"] = health_samples(port, prompt, folder, "七", 5, samples)
        ask(port, prompt, folder, "八-写开关", f"echo 2 > {fake}; cat {fake}", 15)
        steps["八"] = health_samples(port, prompt, folder, "八", 6, samples)
        ask(port, prompt, folder, "九-写开关", f"echo 0 > {fake}; cat {fake}", 15)
        steps["九"] = health_samples(port, prompt, folder, "九", 5, samples)
    finally:
        # 边界：这一组流不管怎样都要收掉，两个开关不管怎样都要写回 0。
        lab.stop_process(run, 2, 5)
        SERIAL_COMMAND(port, f"echo 0 > {fake}; echo 0 > {hold}; killall iperf3 2>/dev/null; true", prompt, 20)
    check = order_verdict(steps)
    result["每一次读到的"] = samples
    result["判据"] = [check]
    result["要看的数"] = {"8-11（第二次补测）": check.get("通过", check.get("结论")), "判据": check}


def fake_flow(earliest, latest, zero=(), missing=(), rate=900):
    """自测用：一组流的 stream_report 的样子。70 个 1 秒间隔；下标在 zero 里的是 0 字节，在 missing 里的没有记录。"""
    intervals = [(index, index + 1, 0 if index in zero else rate * 125000, 0 if index in zero else rate)
                 for index in range(70) if index not in missing]
    return {"连上对端的时刻": earliest, "起点最早": earliest, "起点最晚": latest, "间隔": intervals,
            "间隔里的字节": sum(item[2] for item in intervals), "重传": 0, "跑完": True}


def fake_reads(first, step, lan2, lan3):
    """自测用：读暂停帧计数的各次。从 first 秒起每 step 秒发出一次、过 0.4 秒回来；lan2、lan3 是两个口每一次读到的数。"""
    return [{"发出以前": first + step * index, "回来以后": first + step * index + 0.4, "lan2": lan2[index], "lan3": lan3[index]}
            for index in range(len(lan2))]


def fake_sender_seconds(count, size, flows=64):
    """自测用：发送端的记录。count 个 1 秒间隔，每秒发 size 字节，每秒有记录的发送的流 flows 条；带回主机的时刻照 2000.6 秒起点算。"""
    return {"每一秒": [[index, index + 1, size, 0, flows] for index in range(count)], "带回主机的时刻": 2000.6 + count}


def self_test_jam():
    """自测：报告第 1.13 节甲、己一的反例表，一行一样，拿实际判定的函数 jam_judgement 过。"""
    found = []
    # 报告第 1.13 节甲第四种输入的数：每 3 秒读一次，两个口各十二次读到的计数。
    got2 = [5, 45, 345, 645, 945, 1245, 1545, 1845, 2145, 2445, 2505, 2505]
    got3 = [7, 7, 147, 447, 747, 1047, 1347, 1647, 1947, 2247, 2507, 2507]
    flat = [5] * 12
    # 第三种输入：每 2 秒读一次，一共二十一次；lan2 在第 1020 到 1030 秒每秒收到 100 帧，lan3 在第 1040 到 1050 秒。
    apart2 = [round(100 * (min(max(1016 + 2 * index, 1020), 1030) - 1020)) for index in range(21)]
    apart3 = [round(100 * (min(max(1016 + 2 * index, 1040), 1050) - 1040)) for index in range(21)]
    both = {"路由器往lan2发": fake_flow(1000.0, 1000.3, range(23, 48)), "路由器往lan3发": fake_flow(1000.1, 1000.2, range(25, 50)),
            "路由器往wan发": fake_flow(1000.0, 1000.1), "主机往wan发": fake_flow(1000.0, 1000.1)}
    steady = {"相邻两帧隔得最久多少秒": 0.012, "隔得超过一帧管的时间的各处": [], "各处有没有记全": True}
    senders = {"lan2": dict(steady, 头一帧发以前=1022.50, 头一帧=1022.51, 末一帧=1047.50),
               "lan3": dict(steady, 头一帧发以前=1024.59, 头一帧=1024.60, 末一帧=1049.60)}
    broken = dict(senders["lan2"], 相邻两帧隔得最久多少秒=0.5, 隔得超过一帧管的时间的各处=[[1035.0, 1035.5]])
    unplaced = {"头一帧发以前": 1022.50, "头一帧": 1022.51, "末一帧": 1047.50, "相邻两帧隔得最久多少秒": 0.5}
    unknown = {"头一帧发以前": 1022.50, "头一帧": 1022.51, "末一帧": 1047.50}
    spawned, free = {"lan2": 1022.4, "lan3": 1024.5}, [0] * 15
    whole2, whole3 = [[1023.4, 1047.0]], [[1026.4, 1047.0]]
    cases = (
        ("一、两个口的流都停了、发暂停帧的记录都在，两个口收到的暂停帧一直没有涨", both, senders, spawned, fake_reads(1020, 3, flat, flat),
         {"lan2": [], "lan3": [], "同时": None, "判": "没有测到"}),
        ("二、lan2 三样都在；lan3 的流没有停、计数没有涨", dict(both, 路由器往lan3发=fake_flow(1000.1, 1000.2)), senders, spawned,
         fake_reads(1020, 3, got2, flat), {"lan2": whole2, "lan3": [], "同时": None, "判": "没有测到"}),
        ("三、两个口三样都在；lan2 压在第 1020 到 1030 秒，lan3 压在第 1040 到 1050 秒",
         dict(both, 路由器往lan2发=fake_flow(1000.0, 1000.1, range(20, 30)), 路由器往lan3发=fake_flow(1000.0, 1000.1, range(40, 50))),
         {"lan2": dict(steady, 头一帧=1020.01, 末一帧=1030.0), "lan3": dict(steady, 头一帧=1040.01, 末一帧=1050.0)}, {"lan2": 1019.9, "lan3": 1039.9},
         fake_reads(1016, 2, apart2, apart3), {"lan2": [[1022.4, 1028.0]], "lan3": [[1042.4, 1048.0]], "同时": None, "判": "没有测到"}),
        ("四、两个口三样都在，时间重叠", both, senders, spawned, fake_reads(1020, 3, got2, got3),
         {"lan2": whole2, "lan3": whole3, "同时": [[1026.4, 1047.0]], "判": True}),
        ("五、同四；主机往 wan 发的那一组在“都压着”的那一串中间缺了一秒的记录", dict(both, 主机往wan发=fake_flow(1000.0, 1000.1, missing=(36,))),
         senders, spawned, fake_reads(1020, 3, got2, got3), {"lan2": whole2, "lan3": whole3, "同时": [[1026.4, 1047.0]], "判": "没有测到"}),
        ("六、同四；lan2 的暂停帧在第 1035.00 到 1035.50 秒之间断了一次，断在哪里记下来了", both, dict(senders, lan2=broken), spawned,
         fake_reads(1020, 3, got2, got3), {"lan2": [[1023.4, 1035.0], [1035.5, 1047.0]], "lan3": whole3,
                                           "同时": [[1026.4, 1035.0], [1035.5, 1047.0]], "判": "没有测到"}),
        ("七、同四；lan2 的记录里相邻两帧最长隔了 0.5 秒，断在哪里没有记", both, dict(senders, lan2=unplaced), spawned,
         fake_reads(1020, 3, got2, got3), {"lan2": [], "lan3": whole3, "同时": None, "判": "没有测到"}),
        ("八、同四；lan2 的记录里没有“相邻两帧隔得最久多少秒”这一栏", both, dict(senders, lan2=unknown), spawned,
         fake_reads(1020, 3, got2, got3), {"lan2": [], "lan3": whole3, "同时": None, "判": "没有测到"}))
    for name, flows, sent, started, reads, expected in cases:
        ports, joint, _table, check = jam_judgement(flows, sent, started, reads, [20, 20], free)
        got = {"lan2": [[round(value, 3) for value in item] for item in ports["lan2"]["受压"]],
               "lan3": [[round(value, 3) for value in item] for item in ports["lan3"]["受压"]],
               "同时": joint and [[round(value, 3) for value in item] for item in joint], "判": check.get("通过", check.get("结论"))}
        found.append({"试什么": f"压两个口：{name}", "该是": expected, "判成了": got, "lan2的发着": ports["lan2"]["发着"],
                      "两个口各自缺的": check["两个口各自缺的"], "带不带“通过”": "通过" in check,
                      "对": got == expected and ("通过" in check) == (expected["判"] is True)})
    return found


def self_test_mix():
    """自测：报告第 1.13 节乙、己二、己三、己四的反例表，一行一样，拿实际判定的函数 mix_verdict、sender_totals 过。"""
    found, quiet, size = [], {"wan": 0, "lan2": 0}, 375000000
    forward = {"起点最早": 2010.0, "起点最晚": 2010.4, "间隔": [(0, 10, 1125000000, 900), (10, 20, 1125000000, 900), (20, 30, 1125000000, 900)], "重传": 5}
    side, cut = {"连上对端的时刻": 2000.0, "跑完": True}, {"连上对端的时刻": 2000.0, "跑完": False}
    short, odd, slow, blank = fake_sender_seconds(35, size), fake_sender_seconds(240, size), fake_sender_seconds(240, 1000), fake_sender_seconds(240, size)
    odd["每一秒"][15][4] = 63
    blank["每一秒"][15][3] = None
    for index in (12, 13, 14):
        slow["每一秒"][index][2] = 0
    empty = {"每一秒": [], "带回主机的时刻": 2240.6}
    gap_zero, gap_full = fake_sender_seconds(240, 0), fake_sender_seconds(240, size)
    del gap_zero["每一秒"][15], gap_full["每一秒"][15]
    cases = (("一、发送端的记录到第 35 秒就没有了", forward, cut, short, quiet, "没有测全"),
             ("二、发送端的记录整个没有带回来", forward, side, None, quiet, "没有测全"),
             ("三、转发只有两个间隔", dict(forward, 间隔=forward["间隔"][:2]), side, fake_sender_seconds(240, size), quiet, "没有测全"),
             ("四、发送端的记录里有一秒只有 63 条流", forward, side, odd, quiet, "没有测全"),
             ("五、发送任务跑全，每一秒只发一千字节上下，其中三秒是 0；暂停帧是 0", forward, side, slow, quiet, True),
             ("六、同五，wan 自己发了 12 帧暂停帧", forward, side, slow, {"wan": 12, "lan2": 0}, False),
             ("七、发送任务跑全，速率正常，暂停帧是 0", forward, side, fake_sender_seconds(240, size), quiet, True),
             ("十二、发送端的结果带回来了，里面一条逐秒记录都没有", forward, side, empty, quiet, "没有测全"),
             ("十三、发送端的记录里没有第 15 秒，别的秒每一秒都是 0 字节", forward, side, gap_zero, quiet, "没有测全"))
    for name, flow, host, sender, pause, expected in cases:
        check = mix_verdict("route-up", flow, True, host, sender, pause, 64, 240)
        got = check.get("通过", check.get("结论"))
        found.append({"试什么": f"混合负载：{name}", "该是": expected, "判成了": got, "没有测全的原因": check.get("没有测全的原因", []),
                      "带不带“通过”": "通过" in check, "对": got == expected and ("通过" in check) == isinstance(expected, bool)})
    totals = sender_totals(empty, 240)
    got = [totals["已记录的字节合计"], totals["已记录的重传合计"]]
    found.append({"试什么": "混合负载的发送量：十二、发送端一条逐秒记录都没有：整遍的发送摘要里两个合计", "该是": ["未取得", "未取得"], "判成了": got,
                  "整遍的发送摘要": totals, "对": got == ["未取得", "未取得"]})
    amounts = (("八、十七、发送端每秒发 375000000 字节（记录全）：头一个转发间隔", fake_sender_seconds(240, size), 0,
                {"是发送端第几到第几秒": [9, 21], "有记录的一共几秒": 12, "记录全不全": True, "已记录的字节合计": 4500000000,
                 "十秒窗口里的字节": [3000000000, 4500000000], "十秒窗口里的速率": [2400.0, 3600.0], "已记录的重传合计": 0}),
               ("九、每秒一千字节、第 12 到 14 秒是 0：头一个转发间隔", slow, 0,
                {"是发送端第几到第几秒": [9, 21], "有记录的一共几秒": 12, "记录全不全": True, "已记录的字节合计": 9000,
                 "十秒窗口里的字节": [5000, 9000], "十秒窗口里的速率": [0.004, 0.007], "已记录的重传合计": 0}),
               ("十一、发送端的记录里第 15 秒没有重传这一栏：头一个转发间隔", blank, 0,
                {"是发送端第几到第几秒": [9, 21], "有记录的一共几秒": 12, "记录全不全": True, "已记录的字节合计": 4500000000,
                 "十秒窗口里的字节": [3000000000, 4500000000], "十秒窗口里的速率": [2400.0, 3600.0], "已记录的重传合计": "未取得"}),
               ("十一、发送端的记录里第 15 秒没有重传这一栏：第三个转发间隔", blank, 2,
                {"是发送端第几到第几秒": [29, 41], "有记录的一共几秒": 12, "记录全不全": True, "已记录的字节合计": 4500000000,
                 "十秒窗口里的字节": [3000000000, 4500000000], "十秒窗口里的速率": [2400.0, 3600.0], "已记录的重传合计": 0}),
               ("十三、没有第 15 秒，别的秒每一秒都是 0 字节：头一个转发间隔", gap_zero, 0,
                {"是发送端第几到第几秒": [9, 21], "有记录的一共几秒": 11, "记录全不全": False, "已记录的字节合计": 0,
                 "十秒窗口里的字节": [0, "未取得"], "十秒窗口里的速率": [0.0, "未取得"], "已记录的重传合计": 0}),
               ("十四、没有第 15 秒，别的秒每一秒发 375000000 字节：头一个转发间隔", gap_full, 0,
                {"是发送端第几到第几秒": [9, 21], "有记录的一共几秒": 11, "记录全不全": False, "已记录的字节合计": 4125000000,
                 "十秒窗口里的字节": [2625000000, "未取得"], "十秒窗口里的速率": [2100.0, "未取得"], "已记录的重传合计": 0}),
               ("十五、记录到第 35 秒就没有了：第三个转发间隔", short, 2,
                {"是发送端第几到第几秒": [29, 35], "有记录的一共几秒": 6, "记录全不全": False, "已记录的字节合计": 2250000000,
                 "十秒窗口里的字节": [1500000000, "未取得"], "十秒窗口里的速率": [1200.0, "未取得"], "已记录的重传合计": 0}),
               ("十六、第 15 秒只有 63 条流：头一个转发间隔", odd, 0,
                {"是发送端第几到第几秒": [9, 21], "有记录的一共几秒": 12, "记录全不全": False, "已记录的字节合计": 4500000000,
                 "十秒窗口里的字节": [3000000000, "未取得"], "十秒窗口里的速率": [2400.0, "未取得"], "已记录的重传合计": 0}))
    for name, sender, index, expected in amounts:
        row = mix_verdict("route-up", forward, True, side, sender, quiet, 64, 240)["每个转发间隔"][index]
        near, window = row["沾到它的、有记录的那几秒"], row["十秒窗口自己"]
        got = {key: near[key] for key in ("是发送端第几到第几秒", "有记录的一共几秒", "记录全不全", "已记录的字节合计")}
        got.update({"十秒窗口里的字节": window["发送端发的字节的下限和上限"], "十秒窗口里的速率": window["合多少兆比特每秒的下限和上限"],
                    "已记录的重传合计": near["已记录的重传合计"]})
        found.append({"试什么": f"混合负载的发送量：{name}", "该是": expected, "判成了": got, "下限用的是哪几秒": window["下限用的是哪几秒"],
                      "下限用了有记录的几秒": window["下限用了有记录的几秒"], "对": got == expected})
    return found


def self_test_against():
    """自测：报告第 1.13 节丙、己三的反例表，一行一样，拿实际判定的函数 against_one、against、stream_report 过。"""
    found = []
    three = {"速率": {"wan": 3, "lan2": 3, "lan3": 3}, "重传": ["wan", "lan2", "lan3"], "暂停帧": ["wan", "lan2", "lan3"]}
    old = [{"速率": {"wan": [2400, 747, 721], "lan2": [929, 942, 941], "lan3": [508, 578, 734]},
            "重传": {"wan": 9, "lan2": 6249, "lan3": 1370}, "暂停帧": {"wan": 0, "lan2": 0, "lan3": 0}}]
    good = {"速率": {"wan": [2400, 750, 730], "lan2": [930, 942, 941], "lan3": [600, 600, 740]},
            "重传": {"wan": 5, "lan2": 100, "lan3": 100}, "暂停帧": {"wan": 0, "lan2": 0, "lan3": 0}}
    passing = {f"{kind} {name}": True for kind in ("速率", "重传", "暂停帧") for name in ("wan", "lan2", "lan3")}
    alone = {"速率": {"主机往wan": 1}, "重传": ["主机往wan"], "暂停帧": ["wan"]}
    router = {"速率": {"路由器往wan": 1}, "重传": ["路由器往wan"], "暂停帧": ["wan"]}
    cases = (("一、三个口同时发，新读数里没有 lan3", three, {kind: {name: value for name, value in good[kind].items() if name != "lan3"} for kind in good},
              old, dict(passing, **{"速率 lan3": "没有测全", "重传 lan3": "没有测全", "暂停帧 lan3": "没有测全"})),
             ("二、三个口同时发，wan 的速率只有两个间隔", three, dict(good, 速率=dict(good["速率"], wan=[2400, 750])), old,
              dict(passing, **{"速率 wan": "没有测全"})),
             ("三、只有主机往 wan 发，新读数重传 691311 次，旧对照没有重传", alone,
              {"速率": {"主机往wan": [4400]}, "重传": {"主机往wan": 691311}, "暂停帧": {"wan": 0}},
              [{"速率": {"主机往wan": [4300]}, "暂停帧": {"wan": 0}}], {"速率 主机往wan": True, "重传 主机往wan": "无法比较", "暂停帧 wan": True}),
             ("五、每一项都有，都在界里", three, good, old, passing),
             ("六、每一项都有，wan 的第 2 个间隔低于旧读数最小的 95%", three, dict(good, 速率=dict(good["速率"], wan=[2400, 600, 730])), old,
              dict(passing, **{"速率 wan": False})),
             ("七、新读数里 lan2 的重传是“未取得”，旧对照有数", three, dict(good, 重传=dict(good["重传"], lan2="未取得")), old,
              dict(passing, **{"重传 lan2": "未取得"})),
             ("八、新读数里重传明确是 0，旧对照各遍也是 0", router,
              {"速率": {"路由器往wan": [4600]}, "重传": {"路由器往wan": 0}, "暂停帧": {"wan": 0}},
              [{"速率": {"路由器往wan": [4600]}, "重传": {"路由器往wan": 0}, "暂停帧": {"wan": 0}}],
              {"速率 路由器往wan": True, "重传 路由器往wan": True, "暂停帧 wan": True}))
    for name, need, new, runs, expected in cases:
        rows = against_one(need, new, runs, None)
        got = {f"{row['项目']} {row['名字']}": row.get("通过", row.get("结论")) for row in rows}
        found.append({"试什么": f"和旧读数比：{name}", "该是": expected, "判成了": got, "对": got == expected})
    kept = [row for row in against_one(alone, cases[2][2], cases[2][3], None) if row["项目"] == "重传"][0]
    found.append({"试什么": "和旧读数比：第三种输入里“无法比较”的那一项带没带着这一轮读到的 691311", "该是": 691311,
                  "判成了": kept.get("这一轮读到的"), "对": kept.get("这一轮读到的") == 691311 and "通过" not in kept})
    zero = [row for row in against_one(router, cases[6][2], cases[6][3], None) if row["项目"] == "重传"][0]
    found.append({"试什么": "和旧读数比：第八种输入里重传那一项这一轮读到的是不是 0", "该是": [True, 0],
                  "判成了": [zero.get("通过"), zero.get("这一轮读到的")], "对": zero.get("通过") is True and zero.get("这一轮读到的") == 0})
    start = {"event": "start", "data": {"timestamp": {"timemillisecs": 5000000}}}
    piece = {"event": "interval", "data": {"sum": {"start": 0, "end": 1, "bytes": 10, "bits_per_second": 80}}}
    for name, total, expected in (("九、测速工具“结束”里的合计没有重传这一栏", {"bytes": 10}, "未取得"),
                                  ("十、测速工具“结束”里的合计写着重传 0", {"bytes": 10, "retransmits": 0}, 0)):
        flow = stream_report([(5000.0, start), (5001.1, piece), (5001.2, {"event": "end", "data": {"sum_sent": total}})])
        found.append({"试什么": f"重传：{name}", "该是": expected, "判成了": flow["重传"], "对": flow["重传"] == expected and flow["重传"] is not None
                      and (flow["重传"] != 0 or expected == 0)})
    bare = stream_report([(5000.0, start)])
    found.append({"试什么": "重传：十八、主机这一头一组流有“开始”、没有一个间隔：间隔里的字节和重传", "该是": ["未取得", "未取得"],
                  "判成了": [bare["间隔里的字节"], bare["重传"]], "对": [bare["间隔里的字节"], bare["重传"]] == ["未取得", "未取得"]})
    with tempfile.TemporaryDirectory() as work:
        folder = os.path.join(work, "读数")
        os.makedirs(folder)
        look = {"要看的数": {"三个口每10秒的速率（兆比特每秒）": good["速率"], "三个口自己发的暂停帧": good["暂停帧"]},
                "三组iperf3": {name: {"重传": value} for name, value in good["重传"].items()}}
        fake_summary(folder, "三个口-1", "正式", "三十", extra=look)
        fake_summary(folder, "三个口-2", "", "三十一", extra=look)
        manifest = {"对照": {"负载": {"三个口同时发": {"新读数是清单里的哪几遍": ["三个口-1", "三个口-2", "三个口-3"], "要有的": three, "旧读数": old}}}}
        judged = against(manifest, work)["判据"]
        got = {name: sorted({str(check.get("通过", check.get("结论"))) for check in judged if check["这一遍"] == name})
               for name in ("三个口-1", "三个口-2", "三个口-3")}
        expected = {"三个口-1": ["True"], "三个口-2": ["没有测全"], "三个口-3": ["没有测全"]}
        found.append({"试什么": "和旧读数比：四、规定三遍，第一遍做了，第二遍身份不成立，第三遍一次都没有做", "该是": expected, "判成了": got,
                      "一共几项": len(judged), "对": got == expected and len(judged) == 27})
    return found


def self_test_order():
    """自测：判据 8-11 的第二次补测的判法 order_verdict，拿三种读数过。"""
    found = []
    steps = {"一": [{"时刻": 1.0, "状态": "healthy", "出错次数": "7"}], "二": [{"时刻": 6.0, "状态": "error", "出错次数": "8"}],
             "三": {"读到后台工作停着": True}, "四": {"现在空着的环": "2", "空过还没有上报的环": "2", "后台工作还停着": "1"},
             "五": [{"时刻": 10.0 + index, "状态": state, "出错次数": count} for index, (state, count) in
                   enumerate([("error", "8")] * 4 + [("healthy", "8")] + [("error", "9")] * 7)],
             "六": [{"时刻": 30.0 + index, "状态": "healthy", "出错次数": "9"} for index in range(6)],
             "七": [{"时刻": 40.0, "状态": "error", "出错次数": "11"}],
             "八": [{"时刻": 50.0 + index, "状态": "error", "出错次数": "11"} for index in range(6)],
             "九": [{"时刻": 60.0, "状态": "healthy", "出错次数": "11"}]}
    lost = dict(steps, 五=[{"时刻": 10.0 + index, "状态": "healthy" if index > 4 else "error", "出错次数": "8"} for index in range(12)])
    unseen = dict(steps, 三={"读到后台工作停着": False})
    half = dict(steps, 八=[{"时刻": 50.0 + index, "状态": "healthy" if index == 3 else "error", "出错次数": "11"} for index in range(6)])
    for name, reading, expected in (("后台工作处理恢复时新故障登记上了，中间出现过一次健康，随后一直出错；都补好以后健康", steps, True),
                                    ("新故障登记上了，可是最后停在健康上（持续的故障漏了）", lost, False),
                                    ("没有读到后台工作停在处理恢复的中间", unseen, "没有测到"),
                                    ("两个环同时空、只补好一个以后有一次读到健康", half, False)):
        check = order_verdict(reading)
        got = check.get("通过", check.get("结论"))
        found.append({"试什么": f"健康状态的先后：{name}", "该是": expected, "判成了": got, "不一样的": check["不一样的"],
                      "带不带“通过”": "通过" in check, "对": got == expected and ("通过" in check) == isinstance(expected, bool)})
    return found


def zero_runs(flow):
    """一组流里一秒接一秒、一个字节都没有收到的间隔的每一串：[(头一个的下标，最后一个的下标)]，从早到晚。

    中间缺了一秒的记录（后一个的开始不是前一个的结束），就从缺的地方断成两串。
    """
    runs, start, items = [], None, flow["间隔"]
    for index in range(len(items) + 1):
        zero = index < len(items) and items[index][2] == 0
        joined = zero and start is not None and abs(items[index][0] - items[index - 1][1]) < 0.01
        if start is not None and not joined:
            runs.append((start, index - 1))
            start = None
        if zero and start is None:
            start = index
    return runs


def received_runs(reads, name):
    """一个口"收着"暂停帧的每一串读数（报告第 1.13 节甲第 2 样、己一）：相邻两次读之间计数涨了的、连着的每一串。

    返回 [(这一串头一次读的下标，最后一次读的下标)]；不到三段的一串不算。
    """
    runs, start = [], None
    for index in range(len(reads)):
        rising = index + 1 < len(reads) and reads[index + 1][name] > reads[index][name]
        if rising and start is None:
            start = index
        if not rising and start is not None:
            if index - start >= 3:
                runs.append((start, index))
            start = None
    return runs


def sending_segments(sender):
    """一个口"发着"暂停帧的各段（报告第 1.13 节己一）：从头一帧到末一帧，在相邻两帧隔得超过一帧管的时间的每一处断开。

    返回（各段，None），或者（None，为什么定不出来）。sender 是发这个口的暂停帧的小程序记的。
    """
    if not sender or sender.get("头一帧") is None:
        return None, "没有发暂停帧的记录"
    widest, breaks = sender.get("相邻两帧隔得最久多少秒"), sender.get("隔得超过一帧管的时间的各处")
    if widest is None:
        return None, "发暂停帧的记录里没有“相邻两帧隔得最久多少秒”，中间断没有断无法确认"
    if widest > PAUSE_LASTS and (breaks is None or not sender.get("各处有没有记全")):
        return None, f"暂停帧中间断过（相邻两帧最长隔了 {widest} 秒），断在哪里没有记全，无法确认"
    segments, start = [], sender["头一帧"]
    for before, after in breaks or []:
        segments.append([start, before])
        start = after
    segments.append([start, sender["末一帧"]])
    return [item for item in segments if item[0] < item[1]], None


def segments_overlap(first, second):
    """两组时间段重叠出来的每一段，从早到晚。"""
    found = [[max(a[0], b[0]), min(a[1], b[1])] for a in first for b in second]
    return sorted(item for item in found if item[0] < item[1])


def sender_totals(sender, seconds):
    """整遍的发送摘要（报告第 1.13 节己四）：发送端的记录有几秒、全不全、已记录的字节合计和重传合计。

    没有带回来就是"没有"。带回来了、一条逐秒记录都没有：两个合计都是"未取得"，不是 0。
    sender 是 sender_record 取到的；seconds 是规定发多少秒。
    """
    if sender is None:
        return "没有"
    rows = sender["每一秒"]
    whole = bool(rows) and rows[0][0] <= 0.01 and rows[-1][1] >= seconds - 1 \
        and all(abs(rows[index + 1][0] - rows[index][1]) < 0.01 for index in range(len(rows) - 1))
    return {"带回主机的时刻": sender["带回主机的时刻"], "有几条记录": len(rows), "最后一条的结束": rows[-1][1] if rows else "未取得",
            "记录是不是从0秒起一个接一个、到了规定的秒数": whole,
            "已记录的字节合计": sum(item[2] for item in rows) if rows else "未取得",
            "已记录的重传合计": "未取得" if not rows or any(item[3] is None for item in rows) else sum(item[3] for item in rows)}


STAGES = {"boot": stage_boot, "late": stage_late, "switch": stage_switch, "visible": stage_visible, "swap": stage_swap,
          "alone": stage_alone, "three": stage_three, "mix": stage_mix, "jamtwo": stage_jamtwo, "mtufail": stage_mtufail, "fillhealth": stage_fillhealth,
          "fillorder": stage_fillorder, "hwmsg": stage_hwmsg}


def router_stage(args, manifest, row):
    """做碰路由器的一遍：开头读身份，做这个阶段，结尾读身份，照清单判身份成不成立。"""
    prompt = re.compile(lab.LINUX_PROMPT.encode())
    port = lab.open_serial(args.device, args.baud, os.path.join(args.output, "串口.log"))
    level = None
    try:
        if lab.console_is_booting(port, 0.5):
            raise RuntimeError("控制台上有启动的输出，什么都没有发")
        result, level = e3.identity(port, prompt, args)
        result.update({"代号": "E-0008", "这一次": args.row, "阶段": row["阶段"]})
        for index, helper in enumerate(e4.ROUTER_HELPERS):
            ask(port, prompt, args.output, f"01-定义小函数-{index}", helper, 15)
        result["身份"] = {"该加载着": row["模块"], "开头": identity(port, prompt, args.output, "开头")}
        STAGES[row["阶段"]](port, prompt, args, result, manifest, row)
        result["身份"]["结尾"] = identity(port, prompt, args.output, "结尾")
    finally:
        if level is not None:
            SERIAL_COMMAND(port, f"dmesg -n {level}", prompt, 15)
        lab.close_serial(port)
    return result


def old_stage(args, manifest, row, summary):
    """原样跑旧读数脚本的一遍：前后各开一次串口读身份，中间把串口让给旧脚本。"""
    prompt, readings = re.compile(lab.LINUX_PROMPT.encode()), {}
    for tag in ("开头", "结尾"):
        port = lab.open_serial(args.device, args.baud, os.path.join(args.output, f"串口-{tag}.log"))
        try:
            readings[tag] = identity(port, prompt, args.output, tag)
            readings.setdefault("启动号", readings[tag].get("引导"))
        finally:
            lab.close_serial(port)
        if tag == "开头":
            code = run_old(row, args, summary)
    result = old_result(row, code, summary)
    result.update({"代号": "E-0008", "这一次": args.row, "阶段": "old", "启动号": readings["启动号"],
                   "身份": {"该加载着": row["模块"], "开头": readings["开头"], "结尾": readings["结尾"]}})
    return result


def settle_identity(result, manifest, row):
    """照清单判这一遍的身份。不成立的，每一条判据都不判通过。"""
    proof = result["身份"]
    problems = identity_problems(proof["结尾"], manifest, row["模块"])
    if row["阶段"] in NO_LOAD or (row["阶段"] == "old" and not row.get("这一遍里会重新加载模块")):
        if any(proof["开头"].get(key) != proof["结尾"].get(key) for key in ("编号", "记号", "引导")):
            problems.append("开头和结尾读到的不是同一次加载")
        problems += [item for item in identity_problems(proof["开头"], manifest, row["模块"]) if item not in problems]
    if row["阶段"] == "visible" and any(result["刚加载完"].get(key) != proof["结尾"].get(key) for key in ("编号", "记号")):
        problems.append("刚加载完和读完以后读到的不是同一次加载")
    proof["不成立的原因"] = problems
    for check in result.get("判据", []):
        if problems and "通过" in check:
            check["通过"] = False
            check["身份不成立"] = problems


def main():
    """读命令行，做清单里的一遍，把结果打印成一行 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device", default="/dev/ttyUSB0", help="主机上的串口（默认 /dev/ttyUSB0）")
    parser.add_argument("--baud", type=int, default=115200, help="波特率（默认 115200）")
    parser.add_argument("--row", help="做清单里的哪一遍（名字）")
    parser.add_argument("--manifest", default=os.path.join(HERE, "清单.json"), help="清单（默认是这个文件夹里的 清单.json）")
    parser.add_argument("--work", help="上机期间放东西的工作文件夹（里面有 实验用的模块/、工具/、读数/）")
    parser.add_argument("--module", help="主机上那份正式的 ipq807x-eth.ko（从镜像里取出来的），给旧读数脚本核镜像里带的模块")
    parser.add_argument("--attempt", type=int, default=1, help="这一遍是第几次做（第 2 次起原始输出放 名字-第N次/，摘要叫 结果-名字-第N次.json）")
    parser.add_argument("--merge", metavar="写到哪里", help="照清单把每一遍的摘要拢成一个 JSON，写到这个新文件")
    parser.add_argument("--self-test", action="store_true", help="不要设备的自测")
    args = parser.parse_args()
    if args.self_test:
        result = self_test(args.manifest)
        return lab.print_result(result, result["都对"])
    if not args.work:
        parser.error("要给 --work")
    manifest = read_manifest(args.manifest)
    if args.merge:
        result = merge(manifest, args.work)
        with open(args.merge, "x") as file:
            json.dump(result, file, ensure_ascii=False, indent=1)
        return lab.print_result({key: value for key, value in result.items() if key != "每一遍"}, True)
    if not args.row:
        parser.error("要给 --row、--merge 或者 --self-test")
    row = find_row(manifest, args.row)
    folder = os.path.join(args.work, "读数")
    tail = "" if args.attempt == 1 else f"-第{args.attempt}次"
    summary = os.path.join(folder, f"结果-{args.row}{tail}.json")
    args.output = os.path.join(folder, args.row + tail)
    if os.path.exists(summary) or os.path.exists(args.output):
        parser.error(f"{args.row} 的第 {args.attempt} 次已经做过了：重做要给 --attempt 一个没有用过的次数")
    if row["阶段"] == "compare":
        pair = [([None] + [path for _raw, path in attempts(folder, name).values()])[-1] for name in row["比哪两遍"]]
        result = compare(pair, manifest) if all(pair) else {"读完": False, "原因": "要比的两遍里有一遍最后一次没有摘要"}
    elif row["阶段"] == "against":
        result = against(manifest, args.work)
    else:
        if not args.module:
            parser.error("碰路由器的一遍要给 --module")
        # E-0003 的读数脚本把这两个位置写死在它自己的临时文件夹里；和 E-0004 以后的脚本一样改到工作文件夹下面。
        e3.VARIANTS = os.path.join(args.work, "实验用的模块")
        e3.BRIDGE_SNAPSHOT = os.path.join(args.work, "主机br-lan-开工以前.txt")
        args.layout, args.kind, args.stage, args.label = "万兆口四个", None, row["阶段"], args.row
        e4.LAYOUT = args.layout
        lab.stop_on_signals()
        os.makedirs(args.output)
        try:
            if row["阶段"] == "old":
                result = old_stage(args, manifest, row, os.path.join(args.output, "旧脚本的摘要.json"))
            else:
                result = router_stage(args, manifest, row)
            if result["读完"]:
                settle_identity(result, manifest, row)
        except (RuntimeError, ValueError, KeyError, IndexError, OSError, TimeoutError, termios.error,
                subprocess.SubprocessError) as error:
            # 外部边界：串口、设备、主机网卡的错误，和读回来的东西认不出，都照实报出来，不往上抛。
            result = {"读完": False, "原因": str(error)}
    result.update({"代号": "E-0008", "这一次": args.row, "阶段": row["阶段"]})
    if result["读完"]:
        result.setdefault("采集号", uuid.uuid4().hex)
        e3.e0002.write_summary(summary, result)
        result = {"代号": "E-0008", "这一次": args.row, "阶段": row["阶段"], "读完": True, "摘要写在": summary,
                  "身份不成立的原因": result.get("身份", {}).get("不成立的原因", []),
                  "没有通过的判据": [check.get("负载", check["编号"]) for check in result.get("判据", []) if check.get("通过") is False],
                  "没有判的判据": [[check.get("负载", check["编号"]), check["结论"]] for check in result.get("判据", []) if "结论" in check],
                  "读数里不对劲的地方": result.get("读数里不对劲的地方", []), "要看的数": result.get("要看的数", {})}
    return lab.print_result(result, result["读完"])


if __name__ == "__main__":
    sys.exit(main())
