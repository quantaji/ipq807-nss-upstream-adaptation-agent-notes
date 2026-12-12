#!/usr/bin/env python3
"""E-0009（NSS 固件启动、就绪和原生网口收发）的读数脚本。

要回答的事、量法、判据在同一个文件夹的 报告.md 第 1 节；要做的每一遍、每一份镜像和模块的校验值在 清单.json。
每一遍都经这份脚本做，一遍一个名字，名字就是清单里的那一个：

  python3 E-0009.py --row 名字 --work /tmp/E-0009

这一遍做哪个阶段、带什么参数、该跑着哪一份镜像、开头和结尾预定是什么样子，都从清单里这个名字的那一行取。
碰路由器的每一遍都要给 --power：这一次引导是“断电上电以后”还是“不断电重启以后”。
原始输出放 工作文件夹/读数/名字/，摘要写 工作文件夹/读数/结果-名字.json。重做一遍加 --attempt 2：原始输出放 名字-第2次/，
摘要叫 结果-名字-第2次.json，早先的不盖掉。一次引导里的各遍连着做用 --boot 引导的名字，--attempt、--power 原样传给每一遍。

阶段（清单里每一行的“阶段”）：
  prep     一次引导开头做一遍：把 e9peek 小模块传到路由器上加载；把读每队列统计的工具包（python 和内核源码树里的 ynl）
           传到路由器的内存里，试读一次三个口各条发包环收到的帧数。
  clk      读时钟：三个共用频率源和两个核的核心时钟那一串（甲-1、乙-11）。
  gate     甲-2：关掉 CPU 口的发送开关 10 秒再打开，看主机的四个收包环还涨不涨。
  pass     一遍流量（乙-4，也是甲-7 的一遍）：三个口的 ping、四段 TCP、两段转发；每一段前后读对账用的各样计数。
  tables   甲-6：读阶段一上机实验读的那些表。
  load     加载 qcom-nss（正式的，或者清单里写的测量模块和参数），读就绪的记录、两个核的状态、开关关了多久（乙-1、乙-2、乙-5、甲-4）。
           测量模块带 exp_scan 时另读每根中断的读数（甲-3）；带 exp_dump 时另读共享结构和通信环（乙-3）；
           带 exp_no_run、exp_fail 时另读失败收尾的各样读数（乙-8 的第 2 到 5 种）。
  queues   甲-5：20 段流量各做一段，每一段核量成了没有，读涨了的队列，照固件写出来的表还原做法甲下各进哪个环。
           --only 名字,名字 只做点名的几段（判法里规定的“照原样再做一次”）。
  onecore  乙-6、乙-8 的第 1 种：先把核 0 的固件文件挪开，核 1 单独启动。
  corezero 乙-7 里“核 1 在前”的那一遍：把核 0 的固件文件放回来，叫核 0 补探测。
  unbind   乙-9：解绑以太网设备、再绑上、手动叫核 0 探测、试卸两个模块。
  final    最终的镜像开机以后：乙-1、乙-2 里加载以后的那一半；重启以后的那一遍另核启动号变了（乙-10）。
引导（碰路由器，也动主机接 lan2、lan3 的两块网卡的地址）：
  --boot-image 镜像 --how 不断电重启|等着|断电上电 --work 工作文件夹 --output 新文件夹
           把一份镜像引导进内存。次序总是：先撤掉上一次留下的测试地址，文件就位、文件服务在听，最后加地址。
           “断电上电”由用户动手、分两次通知：文件服务、串口、自动截停都核过以后，标准错误上出现 ready_for_power_off，
           这时才请用户断电；看到三根线一起断开满 5 秒，出现 power_off_seen，这时才请用户上电。
           做成了引导却没有看到断电的证据，这一次记“没有确认到断电”，不算数。
           每一次做成的引导记进 工作文件夹/引导记录.json，读数的每一遍开头照它核 --power。
  --trial  试跑：读数和引导记录放进 工作文件夹/试跑/，不算数。
不碰路由器的用法：
  --row 名字（阶段 judge 开头的）  把清单里点名的几遍放在一起判；规定几次就要几次，缺的列出来（报告第 1.6 节）。
                              速率照两种引导分开判，起始的对照和追加的对照一起用。
                              “判-队列”把 Q-队列 各次做的放在一起，照设计决定-008 的三种情形判。
  --merge 写到哪里            照清单查每一遍，把摘要拢成一个 JSON；缺什么都列出来。
  --host begin / --host end   开工、收工：begin 先把主机有线网络的原样记下来，再把 br-lan 固定住；end 只照那一份记录改回去、回读。
  --ram-boot 参数…            用 脚本/boot-ram.py 做一次内存引导，参数原样交给它；串口记录换掉地址样式的字再落盘。
  --self-test                 不要设备：报告第 1.8 节的表一行一样，拿正式用的判定函数过。

主机这一头做的事和 E-0003、E-0004 的读数脚本一样（给 br-lan 加测试地址、把一块网卡放进网络命名空间再放回来），做完都放回去。
路由器这一头的改动都只在内存里。地址（MAC）的数值不显示、不写进任何文件：路由器和主机上每一条命令的输出、串口的记录，
都是换掉地址样式的字以后才写进文件的。
结果是标准输出最后一行的一个 JSON 对象。退出码 0 表示读完了（不等于每条判据都通过），1 表示没读完，2 表示用法错误。
"""

import argparse
import tempfile
import hashlib
import importlib.util
import inspect
import json
import math
import os
import re
import socket
import statistics
import subprocess
import sys
import termios
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))


def load_script(name, folder):
    """把以前一个上机实验的读数脚本当成模块取进来。"""
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", folder, folder + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


e1 = load_script("e0001", "E-0001")
e4 = load_script("e0004", "E-0004")
e3 = e4.e3
lab = e4.lab

CORES = ("39000000.nss", "39400000.nss")
CORE_NAMES = {"39000000.nss": "核0", "39400000.nss": "核1"}
FIRMWARE = {"39000000.nss": "qca-nss0.bin", "39400000.nss": "qca-nss1.bin"}
HOST_RINGS = (12, 13, 14, 15)
CPU_QUEUES = list(range(0, 144)) + list(range(256, 272))
HOST_QUEUES = range(16, 24)
QUEUE_COUNT = 300
MAGIC = 0x4E52522E
PPE_PHYS = 0x3A000000
GATE_REGISTER, GATE_BIT = PPE_PHYS + 0x60300, 0x10000
GCC_UBI_RESET = 0x01868010
LOAD_ADDRESS = {"39000000.nss": 0x40000000, "39400000.nss": 0x40800000}
PEEK = "/sys/kernel/debug/e9peek"
MARK_FILE = "/tmp/e9-load"
# 读每队列统计的工具（阶段一 E-0006 的读法）：工具包解到路由器的内存里以后，ynl 在这里。
YNL = "python3 /tmp/ynl/pyynl/cli.py --no-schema --spec /tmp/ynl/netdev.yaml"
MOVED = ".off"
SHELL_LINE = 480
# 速率怎样比（报告第 1.6 节）：60 秒的流量取第 5 到 55 秒，30 秒的转发取第 5 到 25 秒。
WINDOWS = {60: (5, 55), 30: (5, 25)}
ACCOUNT_SLACK = 64
ENDS_LOW, ENDS_HIGH = 0.99, 1.01
VLAN_ID, VLAN_HOST, VLAN_ROUTER = e3.VLAN_ID, e3.VLAN_HOST, e3.VLAN_ROUTER
PROBE_COUNT, PROBE_PORT = 2000, 47000

PING_PORTS = ("wan", "lan2", "lan3")
LINK_PORTS = ("lan2", "lan3", "wan")
ROUTER_PORTS = ("lan2", "lan3", "wan")
# 主机上接着三个口的网卡。摘要里不写 USB 网卡的名字（名字里带着地址的数字），写“USB网卡”。
HOST_NIC = {"lan2": "eno2", "lan3": e4.USB, "wan": "eno1"}
NIC_LABEL = {"eno2": "eno2", e4.USB: "USB网卡", "eno1": "eno1"}
# 固件登记处理函数时写进共享结构的两个号码（设计决定-003）。
EXPECTED_NUMBERS = {"核0": [56, 57], "核1": [23, 24]}
# PPE 里每条单播队列丢的帧：每条队列 6 个计数，各占 0x10，帧数在头一个字（阶段一驱动的 ppe_regs.h）。
QDROP_BASE, QDROP_COUNTERS, QDROP_QUEUES = 0x9E0000, 6, 144
# 速率怎样判（报告第 1.6 节）：一种引导一组 10 次；碰巧的机会不超过百分之二点五才判退步；对照最多 6 组。
GROUP_BOOTS, CHANCE_LIMIT, MAX_CONTROLS = 10, 0.025, 6
COLD, WARM = "断电上电以后", "不断电重启以后"

# 驱动里用“错误”一级写的每一句话里都有的字（设计“内核记录里的每一行”那张表）。
ERROR_MARKS = ("already released", "cannot ", "not up after", "did not clear", "read back wrong", "could not be", "no memory", "damaged",
               "outside the image", "wrong magic", "unknown kind", "no shared structure", "no on-chip memory", "exp: start taken",
               "exp: the firmware did not", "exp: the queue to ring table read back wrong", "has no memory request area")

MASKS = ((re.compile(r"enx[0-9a-f]{12}"), "enx<遮掉>"),
         (re.compile(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}"), "<地址遮掉>"))


def masked(text):
    """把网卡硬件地址样式的字换掉：往文件里写、往摘要里放以前都过这一道。"""
    for pattern, replacement in MASKS:
        text = pattern.sub(replacement, text)
    return text


class MaskedLog:
    """套在串口记录文件外面：一行一行地换掉地址样式的字再写，没有换过的字不落到盘上。"""

    def __init__(self, raw):
        self.raw, self.held = raw, b""

    def write(self, data):
        self.held += data
        lines = self.held.split(b"\n")
        self.held = lines.pop()
        for line in lines:
            self.raw.write(masked(line.decode("utf-8", "replace")).encode() + b"\n")

    def flush(self):
        self.raw.flush()

    def close(self):
        self.raw.write(masked(self.held.decode("utf-8", "replace")).encode())
        self.raw.close()


def ask(port, prompt, folder, name, command, timeout):
    """在路由器上执行一条命令，把换过地址的输出存成 文件夹/名字.txt，返回换过地址的输出。

    路由器的 shell 一行只收五百来个字，超过 480 个字的命令不发。没做完或者退出码不是 0 就停。"""
    if len(command) > SHELL_LINE:
        raise RuntimeError(f"{name}：这条命令有 {len(command)} 个字，路由器的 shell 一行收不下，没有发")
    outcome = lab.serial_command(port, command, prompt, timeout)
    output = masked(outcome.output)
    with open(os.path.join(folder, name + ".txt"), "x") as file:
        file.write(output)
    if not outcome.completed:
        raise RuntimeError(f"{name}：命令没有在 {timeout} 秒里做完，这一次读数作废")
    if outcome.exit_code:
        raise RuntimeError(f"{name}：命令的退出码是 {outcome.exit_code}")
    return output.strip("\n")


def host(argv, folder, name, timeout=60):
    """在主机上执行一条命令，把换过地址的输出存成 文件夹/名字.txt，返回（退出码，换过地址的标准输出）。"""
    done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    shown, number = masked(" ".join(argv)), 1
    while os.path.exists(os.path.join(folder, name + ("" if number == 1 else f"-第{number}次") + ".txt")):
        number += 1
    with open(os.path.join(folder, name + ("" if number == 1 else f"-第{number}次") + ".txt"), "x") as file:
        file.write(f"$ {shown}\n退出码 {done.returncode}\n{masked(done.stdout)}{masked(done.stderr)}")
    return done.returncode, masked(done.stdout)


# 以前的读数脚本里的函数发命令时也过这一道长度的核对。
e1.ask = e4.ask = e3.ask = e3.e0002.ask = ask
e3.host = host


def read_manifest(path):
    with open(path) as file:
        return json.load(file)


def find_row(manifest, name):
    rows = [row for row in manifest["各遍"] if row["名字"] == name]
    if len(rows) != 1:
        raise SystemExit(f"清单里叫“{name}”的有 {len(rows)} 行，要正好一行")
    return rows[0]


def file_digest(path, kind="md5"):
    with open(path, "rb") as file:
        return hashlib.new(kind, file.read()).hexdigest()


# ───────────────────────── 路由器上的读数 ─────────────────────────

def define_helpers(port, prompt, folder):
    """读寄存器的小函数（E-0001 的 r、t）、读收发包数的小函数（E-0003）、E-0004 的几个小函数。"""
    ask(port, prompt, folder, "01-读寄存器的小函数", e1.HELPERS, 15)
    for index, helper in enumerate(e3.COUNT_HELPERS + e4.ROUTER_HELPERS):
        ask(port, prompt, folder, f"01-小函数-{index}", helper, 15)
    # pk：经 e9peek 读写物理地址的字。pk r 地址 个数；pk m 地址 掩码 值。
    ask(port, prompt, folder, "01-小函数-pk", f'pk() {{ echo "$@" > {PEEK}/cmd && cat {PEEK}/out; }}', 15)


def identity(port, prompt, folder, tag):
    """这一刻路由器上跑的是哪一次引导、镜像里带的两个模块和两个固件文件是哪一份、加载着的 qcom-nss 是哪一份。"""
    reading = {}
    commands = (
        'echo "引导 $(cat /proc/sys/kernel/random/boot_id)"; echo "内核 $(uname -r)"; '
        'for f in ipq807x-eth qcom-nss; do echo "镜像里的模块:$f $(md5sum /lib/modules/$(uname -r)/$f.ko 2>/dev/null | cut -c1-32)"; done',
        'for f in qca-nss0.bin qca-nss1.bin; do echo "固件:$f $(md5sum /lib/firmware/$f 2>/dev/null | cut -c1-32) '
        '$(ls -l /lib/firmware/$f 2>/dev/null | cut -c1-10)"; done; '
        'echo "自动加载的文件有几个字节 $([ -e /etc/modules.d/19-qcom-nss ] && wc -c < /etc/modules.d/19-qcom-nss)"',
        f'for f in qca-nss0.bin qca-nss1.bin; do echo "挪开的固件:$f $(md5sum /lib/firmware/$f{MOVED} 2>/dev/null | cut -c1-32)"; done',
        'echo "加载着 $(ls /sys/module | grep -E "^(qcom_nss|ipq807x_eth|e9peek)$" | tr "\\n" " ")"; '
        f'echo "qcom_nss的编号 $(ls -di /sys/module/qcom_nss 2>/dev/null | awk "{{print \\$1}}")"; echo "记号 $(cat {MARK_FILE} 2>/dev/null)"',
        'for f in /sys/module/qcom_nss/parameters/exp_*; do [ -e "$f" ] && echo "参数:${f##*/} $(cat $f)"; done; true',
    )
    for index, command in enumerate(commands):
        for line in ask(port, prompt, folder, f"{tag}-身份-{index}", command, 30).split("\n"):
            key, _, value = line.partition(" ")
            reading[key] = value.strip()
    return reading


def loaded_module(reading):
    """照身份的读数，这一刻加载着的 qcom-nss 是哪一份：None（没有加载）、“正式的”、“测量模块”；和测量模块不是 0 的参数。"""
    if "qcom_nss" not in reading.get("加载着", "").split():
        return None, {}
    # 开关一类的参数，内核显示成 Y、N；清单里写的是 1、0。
    params = {key[len("参数:"):]: {"Y": "1", "N": "0"}.get(value, value) for key, value in reading.items() if key.startswith("参数:")}
    return ("测量模块" if params else "正式的"), {name: value for name, value in params.items() if value != "0"}


def wanted_params(text):
    """清单里写的加载参数（例如 exp_scan=1 exp_restore_all=1）读成 {名字: 值}。"""
    return dict(item.split("=", 1) for item in text.split())


def identity_problems(reading, manifest, row, when):
    """身份的读数对不对得上清单里这一遍在这一刻（when 是“开头”或者“结尾”）预定的样子。返回对不上的地方。

    预定的样子在清单这一行的“开头的样子”“结尾的样子”里：加载着哪一份 qcom-nss、带什么参数、哪个固件文件是挪开的。"""
    image, state, problems = manifest["镜像"][row["镜像"]], row.get(f"{when}的样子", {}), []
    moved = state.get("挪开的固件", [])
    for name, digest in image.get("镜像里的模块", {}).items():
        if reading.get(f"镜像里的模块:{name}", "") != digest:
            problems.append(f"镜像里的 {name}.ko 的校验值不是清单里“{row['镜像']}”的")
    for name, digest in image.get("固件", {}).items():
        got, away = reading.get(f"固件:{name}", "").split(), reading.get(f"挪开的固件:{name}", "")
        if name in moved:
            if away != digest:
                problems.append(f"{name} 这一遍预定是挪开的：挪开以后的位置上没有它，或者校验值不是清单里记的")
            if got:
                problems.append(f"{name} 这一遍预定是挪开的，原来的名字上却还有文件")
        elif not got or got[0] != digest:
            problems.append(f"镜像里的 {name} 的校验值不是清单里记的")
        elif len(got) < 2 or got[1][1] != "r" or got[1][4] != "r" or got[1][7] != "r":
            problems.append(f"镜像里的 {name} 不是所有人可读")
    if "自动加载的文件有几个字节" in image and reading.get("自动加载的文件有几个字节", "") != str(image["自动加载的文件有几个字节"]):
        problems.append("/etc/modules.d/19-qcom-nss 的字节数不是清单里这份镜像的")
    kind, params = loaded_module(reading)
    if "加载着" in state:
        if kind != state["加载着"]:
            problems.append(f"加载着的 qcom-nss 是“{kind}”，这一遍{when}预定的是“{state['加载着']}”")
        elif kind == "测量模块" and params != wanted_params(state.get("参数", "")):
            problems.append(f"测量模块带的参数是 {params}，这一遍{when}预定的是“{state.get('参数', '')}”")
        mark = reading.get("记号", "").split()
        expect = {"正式的": image.get("镜像里的模块", {}).get("qcom-nss"), "测量模块": manifest["模块"][state.get("哪一份", "测量模块")]["md5"]}.get(kind)
        if kind and mark and (mark[0] != reading.get("qcom_nss的编号") or mark[-1] != expect):
            problems.append("加载的记号对不上：加载着的不是读数脚本最后一次加载的那个文件，或者那个文件的校验值不是清单里记的")
    return problems


def nss_state(port, prompt, folder, tag):
    """两个核的状态：驱动目录下有哪几个核的设备；/proc/interrupts 里每个核的就绪中断那一行（没有这一行就是 None）。"""
    devices = ask(port, prompt, folder, f"{tag}-驱动目录",
                  "ls /sys/bus/platform/drivers/qcom-nss 2>/dev/null | grep nss$; true", 15).split()
    text = ask(port, prompt, folder, f"{tag}-中断那几行", "grep -E '[0-9a-f]+\\.nss' /proc/interrupts; true", 15)
    lines = {}
    for line in text.split("\n"):
        fields = line.split()
        if len(fields) < 6:
            continue
        counts = []
        for field in fields[1:]:
            if not field.isdigit():
                break
            counts.append(int(field))
        lines.setdefault(fields[-1], []).append(sum(counts))
    return {"驱动目录下有没有 qcom-nss": bool(ask(port, prompt, folder, f"{tag}-有没有驱动目录",
                                              "ls -d /sys/bus/platform/drivers/qcom-nss 2>/dev/null; true", 15)),
            "驱动目录下的设备": sorted(devices),
            "中断那一行的次数": {core: (lines[core][0] if len(lines.get(core, [])) == 1 else (lines.get(core) or None))
                           for core in CORES}}


def nss_log(port, prompt, folder, tag):
    """内核记录里两个核的每一行（驱动写的行都以设备名开头）。返回 {设备名: [行]}。"""
    text = ask(port, prompt, folder, f"{tag}-内核记录里两个核的行", "dmesg | grep -E '[0-9a-f]+\\.nss: '; true", 60)
    found = {core: [] for core in CORES}
    for line in text.split("\n"):
        hit = re.search(r"\[\s*([0-9.]+)\] (?:qcom-nss )?([0-9a-f]+\.nss): (.*)", line)
        if hit and hit.group(2) in found:
            found[hit.group(2)].append({"时刻": float(hit.group(1)), "话": hit.group(3)})
    return found


def qid2rid(port, prompt, folder, name):
    """“队列到环”表 64 个字。"""
    return e3.read_registers(port, prompt, folder, name, e3.REG_QID2RID, 64)


def queue_counts(port, prompt, folder, name):
    """PPE 里每条队列的包数（300 条，每条读第 0 个字）。"""
    words = e3.read_registers(port, prompt, folder, name, e3.REG_QUEUE_COUNTERS, QUEUE_COUNT * 4)
    return [words[index * 4] for index in range(QUEUE_COUNT)]


def peek(port, prompt, folder, name, address, count):
    """经 e9peek 从一个物理地址起读几个字。"""
    values = []
    for line in ask(port, prompt, folder, name, f"pk r {address:#x} {count}", 20).split("\n"):
        values.append(int(line.split(": ")[1], 16))
    if len(values) != count:
        raise RuntimeError(f"{name}：读回来 {len(values)} 个字，要的是 {count} 个")
    return values


def severe(port, prompt, folder, name):
    """内核记录里警告和致命错误的行数。"""
    return int(ask(port, prompt, folder, name,
                   'dmesg | grep -ciE "WARNING:|BUG:|Oops|Call trace|Unable to handle|Internal error"; true', 30))


# 主机上给路由器取文件用的文件服务的端口。用户 2026-12-11 定的：这个端口留给这个实验用。
HOST_FILE_PORT = 8000


def serve_folder(directory, address, number=HOST_FILE_PORT):
    """在主机的 address 上起一个只供这一次取文件用的文件服务，端口是 number。
    返回（进程，端口）；五秒里它没有在这个端口上听就报错，写明端口被占着（不让路由器去取一个取不到的文件）。"""
    server = subprocess.Popen([sys.executable, "-m", "http.server", "--bind", address, "--directory", directory, str(number)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until = time.time() + 5
    while time.time() < until and server.poll() is None:
        sockets = subprocess.run(["ss", "-H", "-ltnp", f"sport = :{number}"], capture_output=True, text=True).stdout
        if any(f"{address}:{number}" in line and f"pid={server.pid}," in line for line in sockets.split("\n")):
            return server, number
        time.sleep(0.2)
    lab.stop_process(server, 15, 5)
    raise RuntimeError(f"主机上给路由器取文件用的文件服务没有在 {address}:{number} 上听起来：这个端口被主机上别的进程占着")


def fetch_module(port, prompt, folder, manifest, key, work):
    """把清单里叫 key 的那一份模块传到路由器的内存盘里，核校验值。文件走 USB 网卡和 lan3 这一路取。"""
    module = manifest["模块"][key]
    source = os.path.join(work, "模块", module["文件"])
    if file_digest(source) != module["md5"]:
        raise RuntimeError(f"主机上的 {module['文件']} 的校验值不是清单里记的")
    ask(port, prompt, folder, f"取{key}-路由器的桥上的测试地址", f"ip addr replace {e3.ROUTER_USB_SIDE}/24 dev br-lan", 15)
    host_address = e3.USB_ADDRESS
    server, number = serve_folder(os.path.join(work, "模块"), host_address)
    target = f"/tmp/{module['文件']}"
    try:
        ask(port, prompt, folder, f"取{key}", f"uclient-fetch -q -O {target} http://{host_address}:{number}/{module['文件']}", 60)
    finally:
        # 边界：文件服务不管取没取成都要停掉。
        lab.stop_process(server, 15, 5)
    if ask(port, prompt, folder, f"取{key}-校验值", f"md5sum {target} | cut -c1-32", 15) != module["md5"]:
        raise RuntimeError(f"取到路由器上的 {module['文件']} 和清单里记的不一样")
    return target


# ───────────────────────── 主机上的读数 ─────────────────────────

def nic_counter(nic, item, netns=None):
    """主机一块网卡 statistics/ 下面的一个数；网卡在网络命名空间里时到里面去读。读不到返回 None。"""
    path = f"/sys/class/net/{nic}/statistics/{item}"
    if netns:
        done = subprocess.run(["sudo", "-n", "ip", "netns", "exec", netns, "cat", path], capture_output=True, text=True)
        return int(done.stdout) if done.returncode == 0 and done.stdout.strip().isdigit() else None
    return e4.host_counter(nic, item)


def nic_counters(nic, netns=None):
    return {item: nic_counter(nic, item, netns) for item in ("rx_packets", "tx_packets", "rx_missed_errors", "rx_dropped",
                                                              "rx_errors")}


def receiver_seconds(report, reverse, server_report=None):
    """收的一端自己记的每个 1 秒间隔收到的字节。客户端发的时候收的一端是服务端：服务端的记录在客户端输出的
    server_output_json 里，或者（转发时服务端就在主机上）在服务端自己的输出里。取不到返回 None。"""
    if reverse:
        source = report
    elif server_report is not None:
        source = server_report
    else:
        source = report.get("server_output_json")
    if not source or "intervals" not in source:
        return None
    return [{"开始": round(item["sum"]["start"], 3), "结束": round(item["sum"]["end"], 3), "字节": item["sum"]["bytes"]}
            for item in source["intervals"]]


def run_iperf(folder, name, argv, seconds, netns=None):
    """跑一遍 iperf3 客户端，把它的 JSON 原样存下来，返回读成的对象（读不懂返回 {"error": ...}）。"""
    if netns:
        argv = ["sudo", "-n", "ip", "netns", "exec", netns] + argv
    done = subprocess.run(argv, capture_output=True, text=True, timeout=seconds + 120)
    with open(os.path.join(folder, name + ".json"), "x") as file:
        file.write(done.stdout or done.stderr)
    try:
        return json.loads(done.stdout)
    except ValueError:
        return {"error": (done.stderr or done.stdout)[-200:]}


def flow_reading(report, seconds, reverse, server_report=None):
    """一段 TCP 流量读成：跑完没有、收的一端每秒的字节、发的一端发的字节和重传。"""
    end = report.get("end", {})
    ran = end.get("sum_sent", {}).get("seconds")
    # 跑完：发的一端自己报的时长不少于设定的秒数减 1（60 秒的至少 59 秒，30 秒的至少 29 秒；报告第 1.4 节）。
    return {"跑完": "error" not in report and "sum_sent" in end and ran is not None and ran >= seconds - 1,
            "测速工具报的错": report.get("error"), "设定的秒数": seconds, "发的一端实际跑了几秒": ran, "收的一端每秒": receiver_seconds(report, reverse, server_report),
            "发的一端一共发的字节": end.get("sum_sent", {}).get("bytes"),
            "收的一端一共收的字节": end.get("sum_received", {}).get("bytes"),
            "重传": end.get("sum_sent", {}).get("retransmits")}


# ───────────────────────── 判定用的纯函数（自测过的就是这些） ─────────────────────────

def window_rates(per_second, seconds):
    """收的一端每秒的字节里，取报告第 1.6 节写的那一段，算成兆比特每秒。记录不全（缺秒、不是一秒一个）返回 None。"""
    if not per_second:
        return None
    low, high = WINDOWS[seconds]
    chosen = []
    for index in range(low, high):
        match = [item for item in per_second if abs(item["开始"] - index) < 0.2 and abs(item["结束"] - index - 1) < 0.2]
        if len(match) != 1:
            return None
        chosen.append(round(match[0]["字节"] * 8 / (match[0]["结束"] - match[0]["开始"]) / 1e6, 1))
    return chosen


def rate_change(before, after, seconds):
    """同一种负载同一个方向的两遍：各自通常的速率（这一段各秒的中位数），和以后对以前的变化。

    哪一遍收的一端每秒的记录不全，"变化"是 None，写明原因。"""
    old, new = window_rates(before, seconds), window_rates(after, seconds)
    if old is None or new is None:
        return {"变化": None, "原因": "收的一端每秒的记录不全：" + ("以前那一遍" if old is None else "以后那一遍")}
    first, second = statistics.median(old), statistics.median(new)
    if first <= 0:
        return {"变化": None, "原因": "以前那一遍通常的速率是 0"}
    return {"以前通常的速率": first, "以后通常的速率": second, "变化": round((second - first) / first, 5),
            "以前最低和最高的一秒": [min(old), max(old)], "以后最低和最高的一秒": [min(new), max(new)]}


MORE_CONTROLS = "分不清：要追加对照"


def chance(low, controls, boots=GROUP_BOOTS):
    """固件没有影响时，boots 次引导和 controls 组对照的变化里，最低的 low 个碰巧全是带固件的引导的机会。"""
    return math.comb(boots, low) / math.comb(boots + controls, low)


def chance_but_one(low, controls, boots=GROUP_BOOTS):
    """固件没有影响时，最低的 low 加 1 个里最多混进一组对照的机会（把最低的那一组对照放在一边以后用）。"""
    return (math.comb(boots, low + 1) + controls * math.comb(boots, low)) / math.comb(boots + controls, low + 1)


def group_verdict(changes, base, extra, planned=GROUP_BOOTS):
    """一种负载一个方向、一种引导的一组（报告第 1.6 节）。

    changes：照清单排好的这一组各次引导的 rate_change，没有比成的那一次是 None。
    base：起始的两组对照的 rate_change（没有比成的是 None）；extra：追加的各组对照里比成了的 rate_change。
    照先后判四种：
      负面                    偏低的（负的、比每一组对照都低）次数多到不像碰巧。
      分不清是不是固件造成的  把最低的一组对照放在一边以后，偏低的次数多到不像碰巧：这一组的掉速是观测到的，
                              那一组对照自己也掉了。一组对照只能让结论变成分不清，不能变成通过。
      分不清，要追加对照      对照还不到 6 组，加够以后上面两种里有一种判得出。
      没有持续的退步          别的。偏低的那几次照实列出。"""
    lacking = [index + 1 for index, change in enumerate(changes) if change is None or change["变化"] is None]
    lacking += list(range(len(changes) + 1, planned + 1))
    good_base = [control["变化"] for control in base if control is not None and control["变化"] is not None]
    if lacking or len(changes) != planned or len(good_base) != 2:
        return {"结论": "没有测全", "没有比成的引导": lacking, "比成了的起始对照有几组": len(good_base)}
    controls = (good_base + [control["变化"] for control in extra])[:MAX_CONTROLS]
    values, ranked, count = [change["变化"] for change in changes], sorted(controls), len(controls)
    low = [index + 1 for index, value in enumerate(values) if value < 0 and value < ranked[0]]
    low_but_one = [index + 1 for index, value in enumerate(values) if value < 0 and value < ranked[1]]
    odds, odds_but_one = chance(len(low), count, planned), chance_but_one(len(low_but_one), count, planned)
    if odds <= CHANCE_LIMIT:
        verdict = "负面：持续的退步"
    elif odds_but_one <= CHANCE_LIMIT:
        verdict = "分不清是不是固件造成的：这一组掉得比别的各组对照都多，有一组对照自己也掉得一样多或者更多"
    elif count < MAX_CONTROLS and (chance(len(low), MAX_CONTROLS, planned) <= CHANCE_LIMIT
                                   or chance_but_one(len(low_but_one), MAX_CONTROLS, planned) <= CHANCE_LIMIT):
        verdict = MORE_CONTROLS
    else:
        verdict = "没有持续的退步"
    return {"结论": verdict, "偏低的是第几次": low, "偏低的各掉了多少": [values[index - 1] for index in low],
            "碰巧的机会": round(odds, 4), "放开最低的一组对照以后偏低的是第几次": low_but_one,
            "放开最低的一组对照以后碰巧的机会": round(odds_but_one, 4), "最低的那一组对照的变化": ranked[0],
            "用了几组对照": count, "各次引导的变化": values, "变化的中位数": statistics.median(values), "各组对照的变化": controls}


def rate_check(name, groups):
    """一种负载一个方向的这一条判据：两种引导各自的结论拢成一条。两组都没有持续的退步才通过；
    有一组是负面就不通过，结论里写明是哪一组；别的（没有测全、分不清）不给“通过”，结论里写明是哪一组、是什么。"""
    verdicts = {kind: group["结论"] for kind, group in groups.items()}
    check = {"编号": "乙-4 速率", "看什么": f"{name}：固件启动以后有没有持续的退步（两种引导分开判）", "两种引导各自的结论": verdicts,
             "两种引导各自偏低的次数": {kind: len(group.get("偏低的是第几次", [])) for kind, group in groups.items()}}
    others = "；".join(f"{kind}的那一组：{verdict}" for kind, verdict in verdicts.items()
                      if verdict != "没有持续的退步" and not verdict.startswith("负面"))
    negative = [kind for kind, verdict in verdicts.items() if verdict.startswith("负面")]
    if negative:
        check.update({"通过": False, "结论": "负面：" + "、".join(negative) + "的那一组持续的退步" + ("；" + others if others else "")})
    elif others:
        check["结论"] = others
    else:
        check.update({"通过": True, "结论": "两种引导都没有持续的退步"})
    return check


def ring_of(table, queue):
    """照“队列到环”表，这条队列进哪个收包环。"""
    return (table[queue // 8] >> ((queue % 8) * 4)) & 0xF


def table_as_plan_a(firmware_table, host_entry_value):
    """做法甲下面的表：固件写出来的表，把主机的那一项（第 2 字）换成主机写回的值。"""
    table = list(firmware_table)
    table[2] = host_entry_value
    return table


def grown_queues(before, after):
    """CPU 口的队列里计数涨了的：{队列号: 涨了多少}。"""
    return {queue: after[queue] - before[queue] for queue in CPU_QUEUES if after[queue] != before[queue]}


def queue_rings(grown, table):
    """涨了的每一条队列照这张表进哪个环、是不是主机的环。"""
    return [{"队列": queue, "涨了": rise, "进的环": ring_of(table, queue), "是主机的环": ring_of(table, queue) in HOST_RINGS}
            for queue, rise in sorted(grown.items())]


def segment_measured(segment):
    """决定-008 的测量里一段流量量成了没有：四样都有才算（报告第 1.4 节甲-5）。"""
    sent, got = segment["发的一端发了"], segment["收的一端收到"]
    queued = (None if segment["队列涨的合计"] is None or segment["队列丢的合计"] is None
              else segment["队列涨的合计"] + segment["队列丢的合计"])
    parts = {"发的一端真的发了": bool(segment["发的一端做完"]) and bool(sent),
             "收的一端真的在": bool(segment["收的一端在"]) and bool(ends_match(sent, got)),
             "队列的增量和进来的帧对得上": bool(ends_match(segment["各口MAC收到的合计"], queued)),
             "读全了而且核和模块没有变": bool(segment["读全"]) and bool(segment["核和模块没有变"])}
    return {"量成了": all(parts.values()), **parts}


def plan_a_verdict(segments, wanted):
    """决定-008 的测量：wanted 是规定要做的各段的名字，一段不许少。

    segments：[{"名字", "量成了", "队列": queue_rings 的结果}]。返回照用户三种情形的哪一种。"""
    done = {segment["名字"] for segment in segments}
    missing = [name for name in wanted if name not in done]
    failed = [segment["名字"] for segment in segments if not segment["量成了"]]
    bad = [{"哪一段": segment["名字"], **row} for segment in segments if segment["量成了"]
           for row in segment["队列"] if not row["是主机的环"]]
    if bad:
        return {"情形": "有涨了的队列在做法甲下进的不是主机的环：这几段要照原样再做一次，同一条队列再涨才算核准", "队列": bad,
                "没有做的段": missing, "没有量成的段": failed}
    if missing or failed:
        return {"情形": "少了段或者有的段没有量成：不能定做法甲", "队列": [], "没有做的段": missing, "没有量成的段": failed}
    return {"情形": f"{len(wanted)} 段都量成了，涨了的队列在做法甲下都进主机的环", "队列": [], "没有做的段": [], "没有量成的段": []}


def ends_match(sent, received):
    """两端对不对得上：后一个数在前一个数的 99% 到 101% 加 100 帧之间，而且前一个数不是 0。有一头没有读到就是 None。"""
    if sent is None or received is None:
        return None
    return sent > 0 and ENDS_LOW * sent <= received <= ENDS_HIGH * sent + 100


def account_gap(first, second, explained=0):
    """对账的一处：前一个数减后一个数、再减掉数得到的丢帧，差多少帧；有一个数没有读到就是 None。"""
    if first is None or second is None or explained is None:
        return None
    return first - second - explained


def accounts_verdict(gaps_before, gaps_after):
    """对账（报告第 1.6 节）：每一处是四种里的一种。"""
    result = {}
    for name, after in gaps_after.items():
        before = gaps_before.get(name)
        if after is None or before is None:
            result[name] = "没有读全"
        elif abs(after) <= ACCOUNT_SLACK:
            result[name] = "对得上"
        elif abs(before) > ACCOUNT_SLACK:
            result[name] = "基线自己就对不上"
        else:
            result[name] = "对不上"
    return result


def scan_lines(lines):
    """测量模块在内核记录里写的每根中断的读数，读成 {"核": {...}, "线": [{...}]}。"""
    core, irqs = None, []
    for item in lines:
        text = item["话"]
        hit = re.match(r"exp scan: (\d+) interrupts, magic (\S+) first right at (-?\d+) us, numbers (\d+) (\d+) first as expected at (-?\d+) us", text)
        if hit:
            core = {"线的根数": int(hit.group(1)), "末了的标记": int(hit.group(2), 16), "标记变对的微秒": int(hit.group(3)),
                    "两个号码": [int(hit.group(4)), int(hit.group(5))], "号码变成这个核该有的两个数的微秒": int(hit.group(6))}
        hit = re.match(r"exp scan: index (\d+) in reset (\d+) after release (\d+) first magic (\S+) first numbers (\d+) (\d+) stamps (.*)", text)
        if hit:
            count = int(hit.group(3))
            irqs.append({"第几根": int(hit.group(1)), "复位里的次数": int(hit.group(2)), "放开以后的次数": count,
                         "头一次到时的标记": int(hit.group(4), 16), "头一次到时的两个号码": [int(hit.group(5)), int(hit.group(6))],
                         "头几次的微秒": [int(x) for x in hit.group(7).split()][:min(count, 8)]})
    return {"核": core, "线": irqs}


def scan_one_boot(reading, core):
    """一次引导里一个核（core 是“核0”或者“核1”）：哪几根线有三样；两个号码和头一次通知谁先谁后。

    三样：核按在复位里时 0 次；头一次到时标记已经对；放开以后来了不止一次。
    号码单独记：这个核的两个号码变成该有的那两个数（核 0 是 56、57，核 1 是 23、24）的时刻，
    是在认出来的那根线头一次到以前、以后，还是 5 秒里没有出现。只是不是 0、却不是这两个数，算没有出现。"""
    want, full, other = EXPECTED_NUMBERS[core], [], []
    for line in reading["线"]:
        if not line["放开以后的次数"]:
            continue
        if line["头一次到时的标记"] == MAGIC and not line["复位里的次数"] and line["放开以后的次数"] > 1:
            full.append(line["第几根"])
        else:
            other.append(line["第几根"])
    first = {line["第几根"]: line["头几次的微秒"][0] for line in reading["线"] if line["头几次的微秒"]}
    written = reading["核"].get("号码变成这个核该有的两个数的微秒")
    arrived = first.get(full[0]) if len(full) == 1 else None
    if reading["核"]["两个号码"] != want or written is None or written < 0:
        written, order = None, "5 秒里没有出现"
    elif arrived is None:
        order = "没有唯一的一根线可比"
    else:
        order = "先于头一次通知" if written <= arrived else "晚于头一次通知"
    return {"有三样的线": full, "来过但是没有三样的线": other,
            "号码": {"该有的": want, "末了读到的": reading["核"]["两个号码"], "变成该有的两个数的微秒": written,
                   "认出来的线头一次到的微秒": arrived, "和头一次通知的先后": order},
            "复位里来过的线": [line["第几根"] for line in reading["线"] if line["复位里的次数"]]}


def scan_verdict(boots, kinds, planned=10):
    """一个核的 10 次引导。boots 是照清单排好的每一次引导的 scan_one_boot，没有读数的那一次给 None；
    kinds 是每一次实际是断电上电以后还是不断电重启以后。认线和号码各给一个结论。"""
    lacking = [index + 1 for index, boot in enumerate(boots) if boot is None] + list(range(len(boots) + 1, planned + 1))
    if lacking or len(boots) != planned:
        return {"结论": "没有测全", "没有读数的引导": lacking}
    if kinds.count(COLD) != planned // 2 or kinds.count(WARM) != planned // 2:
        return {"结论": "没有测全：断电上电以后、不断电重启以后要各一半", "每一次是怎样上电的": kinds}
    sets = [tuple(boot["有三样的线"]) for boot in boots]
    groups = {kind: sorted({lines for lines, this in zip(sets, kinds) if this == kind}) for kind in (COLD, WARM)}
    orders = [boot["号码"]["和头一次通知的先后"] for boot in boots]
    if all(order == "先于头一次通知" for order in orders):
        numbers = "每一次引导号码都先于头一次通知写好"
    elif "先于头一次通知" not in orders:
        numbers = "没有一次引导的号码先于头一次通知写好"
    else:
        numbers = "有的引导号码先写好、有的不是"
    result = {"两种引导各认出的": groups, "每一次有三样的线": sets, "号码的结论": numbers, "每一次号码和头一次通知的先后": orders,
              "每一次号码变成该有的两个数的微秒": [boot["号码"]["变成该有的两个数的微秒"] for boot in boots],
              "每一次认出来的线头一次到的微秒": [boot["号码"]["认出来的线头一次到的微秒"] for boot in boots]}
    if any(len(lines) > 1 for lines in sets):
        return {"结论": "分不清：有三样的线不止一根", **result}
    if any(len(lines) == 0 for lines in sets):
        return {"结论": "有的引导里没有一根线有三样", **result}
    if len(set(sets)) != 1:
        return {"结论": "几次引导认出来的不是同一根", **result}
    return {"结论": "足以认线", "认出来的线": sets[0][0], **result,
            "另有来源的线": sorted({line for boot in boots for line in boot["来过但是没有三样的线"]})}


def ring_layout_problems(if_map, n2h_base, h2n_base, blocks, core):
    """乙-3：共享结构 512 字节（一个字一个字的小端数）和两块通信环，对着报告里写死的数核。返回对不上的地方。"""
    problems = []
    def ring(direction, index):
        word, half = if_map[(0 if direction == "h2n" else 32) + index * 2], if_map[(1 if direction == "h2n" else 33) + index * 2]
        return word, half & 0xFFFF, half >> 16
    if if_map[62] != MAGIC:
        problems.append(f"标记是 {if_map[62]:#x}")
    version, h2n_rings, n2h_rings = if_map[63] & 0xFFFF, (if_map[63] >> 16) & 0xFF, if_map[63] >> 24
    if (h2n_rings, n2h_rings) != (11, 5):
        problems.append(f"环数读到 {h2n_rings} 和 {n2h_rings}")
    if core == "39400000.nss" and version != 1:
        problems.append(f"核 1 的接口版本是 {version}")
    for direction, base, count in (("n2h", n2h_base, 5), ("h2n", h2n_base, 11)):
        for index in range(count):
            address, size, _ = ring(direction, index)
            if size != 128:
                problems.append(f"{direction} 第 {index} 条环的长度是 {size}")
            if address != base + index * 4160:
                problems.append(f"{direction} 第 {index} 条环的地址是 {address:#x}，照间距 4160 算是 {base + index * 4160:#x}")
    sizes = {block["地址"]: block["大小"] for block in blocks}
    if sizes.get(n2h_base) != 20800 or sizes.get(h2n_base) != 45760:
        problems.append(f"两块通信环的大小是 {sizes.get(n2h_base)} 和 {sizes.get(h2n_base)}")
    spans = sorted((block["地址"], block["地址"] + block["大小"]) for block in blocks)
    if any(first[1] > second[0] for first, second in zip(spans, spans[1:])):
        problems.append("各块普通内存的地址范围有重叠的")
    return {"对不上的地方": problems, "接口版本": version,
            "头两条主机到固件的环末尾的号码": [ring("h2n", 0)[2], ring("h2n", 1)[2]]}


def gate_verdict(readings):
    """甲-2：六次读到的四个收包环各自的帧数（开着两次、关着两次、再开着两次），每一次要是完整的四个数。"""
    if len(readings) != 6 or any(reading is None or len(reading) != 4 or None in reading for reading in readings):
        return {"结论": "没有量成：六次里有一次没有读全四个收包环"}
    totals = [sum(reading) for reading in readings]
    open_before, closed, open_after = totals[1] - totals[0], totals[3] - totals[2], totals[5] - totals[4]
    if open_before <= 0 or open_after <= 0:
        return {"结论": "没有量成：开着的时候收包环也没有涨", "开着时涨的": [open_before, open_after], "关着时涨的": closed}
    return {"结论": "拦得住" if readings[3] == readings[2] else "拦不住：关着的时候收包环还在涨", "开着时涨的": [open_before, open_after],
            "关着时涨的": closed}


def ping_gaps(text):
    """每 10 毫秒一个的 ping 的逐行输出（带时刻）：发了几个、回了几个、丢的序号里最长的一串有多少个、合多少毫秒。"""
    seen = sorted({int(hit.group(1)) for hit in re.finditer(r"icmp_seq=(\d+)", text)})
    sent = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received", text)
    if not seen or not sent:
        return {"发了": int(sent.group(1)) if sent else None, "回了": int(sent.group(2)) if sent else None, "最长的一串丢了几个": None}
    longest = max([second - first - 1 for first, second in zip(seen, seen[1:])] + [int(sent.group(1)) - seen[-1], seen[0] - 1])
    return {"发了": int(sent.group(1)), "回了": int(sent.group(2)), "最长的一串丢了几个": longest, "合多少毫秒": longest * 10}


# ───────────────────────── 一段流量 ─────────────────────────

PATHS = {"lan2": ("eno2", e4.ENO2_ADDRESS, e4.ROUTER_LAN), "lan3": (e4.USB, e4.USB_ADDRESS, e4.ROUTER_USB_SIDE),
         "wan": ("eno1", e4.BRIDGE_ADDRESS, e4.ROUTER_BRIDGE_SIDE)}
EXPECTED_TABLE = [0xFFFFFFFF if index != 2 else 0xFFFFFEDC for index in range(64)]


def stage_table_setup(port, prompt, folder):
    """路由器两头的测试地址、主机 br-lan 的测试地址、wan 上临时放行。"""
    e3.router_addresses(port, prompt, folder, "台子", "wan")
    e3.ensure_bridge_address(folder, "台子")
    e4.firewall_open(port, prompt, folder, "台子", "wan")


# 标准统计里 MAC 一组的名字，对着对账用的名字（阶段一 E-0006 的读法；单播在 ethtool -S 的私有项里）。
MAC_GROUP_NAMES = {"MulticastFramesReceivedOK": "rx_multicast", "BroadcastFramesReceivedOK": "rx_broadcast",
                   "MulticastFramesXmittedOK": "tx_multicast", "BroadcastFramesXmittedOK": "tx_broadcast"}
# 主机上这份脚本自己起的测速服务端用的端口：5201 被主机上系统自己的测速服务占着。
HOST_IPERF_PORT = 5211


def port_stats(port, prompt, folder, name, netdev):
    """路由器一个口的计数，读成 {名字: 数}：ethtool -S 的私有项（MAC 的单播、收包环、PPE 出口队列的丢帧），
    加上标准统计里 MAC 一组的组播、广播，和暂停帧一组的收、发。"""
    return parse_port_stats(ask(port, prompt, folder, name,
                                f"ethtool -S {netdev}; echo ==标准; ethtool --json -S {netdev} --groups eth-mac; echo ==暂停帧; "
                                f"ethtool --json -I -a {netdev}", 60))


def parse_port_stats(text):
    """port_stats 那条命令的输出读成 {名字: 数}。标准统计那两段读不懂时，那几样就不在结果里（对账会写“没有读全”）。"""
    private_text, _, rest = text.partition("==标准")
    standard_text, _, pause_text = rest.partition("==暂停帧")
    stats = {}
    for line in private_text.split("\n"):
        key, _, value = line.strip().partition(": ")
        if value.strip().isdigit():
            stats[key] = int(value)
    try:
        mac = json.loads(standard_text)[0]["eth-mac"]
        pause = json.loads(pause_text)[0]["statistics"]
    except (ValueError, LookupError, TypeError):
        # 外部边界：命令的输出不是预期的 JSON。
        return stats
    stats.update({ours: mac[theirs] for theirs, ours in MAC_GROUP_NAMES.items() if theirs in mac})
    stats.update({ours: pause[theirs] for theirs, ours in (("rx_pause_frames", "rx_pause"), ("tx_pause_frames", "tx_pause")) if theirs in pause})
    return stats


TX_RINGS = {"lan2": 2, "lan3": 2, "wan": 4}


def tx_ring_packets(port, prompt, folder, name):
    """三个口各条发包环收到的帧数：Linux 的每队列统计里每条发送队列的包数，用工具包里的 ynl 读（要先做过 prep 阶段）。

    返回 {口: {第几条发送队列: 包数}}；哪个口读不出来，那个口是 None。驱动每把一帧放进一条发包环，就给这条队列的包数加一。"""
    text = ask(port, prompt, folder, name,
               "for n in " + " ".join(ROUTER_PORTS) + "; do echo \"口 $n $(cat /sys/class/net/$n/ifindex)\"; done; "
               f"{YNL} --dump qstats-get --json '{{\"scope\": \"queue\"}}' --output-json 2>&1; true", 90)
    return parse_queue_stats(text)


def parse_queue_stats(text):
    """tx_ring_packets 那条命令的输出读成 {口: {第几条发送队列: 包数}}。认不出的口是 None。"""
    index_of, rows = {}, None
    for line in text.split("\n"):
        fields = line.split()
        if len(fields) == 3 and fields[0] == "口" and fields[2].isdigit():
            index_of[fields[1]] = int(fields[2])
        elif line.lstrip().startswith("["):
            try:
                rows = json.loads(line)
            except ValueError:
                rows = None
    result = {}
    for name in ROUTER_PORTS:
        queues = {row["queue-id"]: row.get("tx-packets") for row in rows or []
                  if row.get("ifindex") == index_of.get(name) and row.get("queue-type") == "tx"}
        # 这个口的每一条发包环都要有：lan2、lan3 各两条，wan 四条（队列编号从 0 起）。少一条、多一条都算没有读全。
        result[name] = queues if set(queues) == set(range(TX_RINGS[name])) and None not in queues.values() else None
    return result


def queue_drops(port, prompt, folder, name):
    """PPE 里 CPU 口每条单播队列（0 到 143 号）丢的帧：每条队列 6 个计数的头一个字加起来。"""
    words = e3.read_registers(port, prompt, folder, name, QDROP_BASE, QDROP_QUEUES * QDROP_COUNTERS * 4)
    return [sum(words[(queue * QDROP_COUNTERS + index) * 4] for index in range(QDROP_COUNTERS)) for queue in range(QDROP_QUEUES)]


def books(port, prompt, folder, tag, netns_nic=None):
    """一段流量前后各读一次的账：三个口的 MAC 计数和收包环、每个口各条发包环收到的帧数、CPU 口每条队列的
    计数和丢帧数、主机三块网卡的计数。"""
    ports = {name: port_stats(port, prompt, folder, f"{tag}-{name}", name) for name in ROUTER_PORTS}
    rings = tx_ring_packets(port, prompt, folder, f"{tag}-每队列统计")
    return {"口": ports, "发包环": rings, "队列": queue_counts(port, prompt, folder, f"{tag}-队列"),
            "队列丢的": queue_drops(port, prompt, folder, f"{tag}-队列丢的"),
            "主机": {NIC_LABEL[nic]: nic_counters(nic, e4.NETNS if nic == netns_nic else None) for nic in HOST_NIC.values()}}


def mac_rise(before, after, name, way):
    """一个口的 MAC 在这一段里收到（way 是 rx）或者发出去（tx）的帧。万兆口发出去的帧里扣掉它自己发的暂停帧
    （千兆 MAC 的发帧数里本来没有暂停帧，E-0006 的读数脚本里核过的）。少一样计数返回 None。"""
    old, new = before["口"][name], after["口"][name]
    keys = [f"{way}_{kind}" for kind in ("unicast", "multicast", "broadcast")]
    if way == "tx" and name == "wan":
        keys = keys + ["tx_pause"]
    if any(key not in old or key not in new for key in keys):
        return None
    keys = keys[:3]
    rise = sum(new[key] - old[key] for key in keys)
    if way == "tx" and name == "wan":
        rise -= new["tx_pause"] - old["tx_pause"]
    return rise


def host_rise(before, after, name, item):
    """接着这个口的那块主机网卡的一个计数在这一段里涨了多少。没有读到返回 None。"""
    label = NIC_LABEL[HOST_NIC[name]]
    old, new = before["主机"][label][item], after["主机"][label][item]
    return None if old is None or new is None else new - old


def accounts(before, after):
    """对账（报告第 1.6 节）：每一处相减的两个数是同一批帧、同一个方向、同一段时间。返回 {哪一处: 差的帧数}。"""
    gaps, received = {}, []
    for name in ROUTER_PORTS:
        old, new = before["口"][name], after["口"][name]
        mac_rx, mac_tx = mac_rise(before, after, name, "rx"), mac_rise(before, after, name, "tx")
        lost = [host_rise(before, after, name, item) for item in ("rx_missed_errors", "rx_dropped")]
        queue_drop = sum(new[key] - old[key] for key in new if key.startswith("ppe_queue") and key in old)
        first, last = before["发包环"][name], after["发包环"][name]
        handed = None if first is None or last is None or set(first) != set(last) else sum(last[q] - first[q] for q in last)
        gaps[f"线上：主机往{name}"] = account_gap(host_rise(before, after, name, "tx_packets"), mac_rx)
        gaps[f"线上：{name}往主机"] = account_gap(mac_tx, host_rise(before, after, name, "rx_packets"),
                                             None if None in lost else sum(lost))
        gaps[f"主机放进{name}的发包环的"] = account_gap(handed, mac_tx, queue_drop)
        received.append(mac_rx)
    rings = [after["口"]["lan2"].get(f"rx_ring{index}_packets") for index in range(4)]
    rings_before = [before["口"]["lan2"].get(f"rx_ring{index}_packets") for index in range(4)]
    cpu_drop = sum(after["队列丢的"]) - sum(before["队列丢的"])
    gaps["进主机的全部"] = (None if None in received or None in rings or None in rings_before
                       else account_gap(sum(received), sum(rings) - sum(rings_before), cpu_drop))
    return gaps


def close_segment(segment, before, after, where, router_sends, at_least=1):
    """一段流量做完：线上这一段的两头各数到多少帧、CPU 口的队列涨了多少丢了多少、各个口一共收到多少、对账。

    where 是这一段的帧进（或者出）路由器的那个口；router_sends 是路由器发、主机收；at_least 是发的一端至少该发出的帧数。"""
    if router_sends:
        sent, got = mac_rise(before, after, where, "tx"), host_rise(before, after, where, "rx_packets")
    else:
        sent, got = host_rise(before, after, where, "tx_packets"), mac_rise(before, after, where, "rx")
    grown = grown_queues(before["队列"], after["队列"])
    drops = {queue: after["队列丢的"][queue] - before["队列丢的"][queue] for queue in range(QDROP_QUEUES)
             if after["队列丢的"][queue] != before["队列丢的"][queue]}
    received = [mac_rise(before, after, name, "rx") for name in ROUTER_PORTS]
    segment.update({"发的一端发了": sent, "收的一端收到": got, "两端对得上": ends_match(sent, got),
                    "发的一端做完": bool(segment["发的一端做完"]) and sent is not None and sent >= at_least,
                    "涨了的队列": grown, "队列丢的": drops, "队列涨的合计": sum(grown.values()), "队列丢的合计": sum(drops.values()),
                    "各口MAC收到的合计": None if None in received else sum(received),
                    "读全": None not in (sent, got) and None not in received, "账": accounts(before, after),
                    "口自己发的暂停帧": {name: after["口"][name].get("tx_pause", 0) - before["口"][name].get("tx_pause", 0)
                                   for name in ROUTER_PORTS},
                    "口收到的暂停帧": {name: after["口"][name].get("rx_pause", 0) - before["口"][name].get("rx_pause", 0)
                                  for name in ROUTER_PORTS}})
    return segment


def segment_folder(folder, name):
    path = os.path.join(folder, name)
    os.makedirs(path)
    return path


def router_iperf_server(port, prompt, folder):
    """在路由器上起 iperf3 的服务端，确认它在：返回它的进程号（没有起来返回空）。"""
    ask(port, prompt, folder, "起iperf3", "killall iperf3 2>/dev/null; sleep 1; iperf3 -s -D -J -p 5201", 20)
    time.sleep(1)
    return ask(port, prompt, folder, "iperf3在不在", "pidof iperf3; true", 15).strip()


def ping_segment(port, prompt, folder, name, where, count=100):
    """主机 ping 路由器的一个口。"""
    seg = segment_folder(folder, name)
    _nic, source, target = PATHS[where]
    before = books(port, prompt, seg, "以前")
    sent, received = e4.host_ping(seg, "ping", source, target, count)
    after = books(port, prompt, seg, "以后")
    return close_segment({"名字": name, "种类": "ping", "口": where, "发了": sent, "回了": received, "跑完": sent == count,
                          "发的一端做完": sent == count, "收的一端在": received == count}, before, after, where, False, count)


def tcp_segment(port, prompt, folder, name, where, reverse, seconds=60):
    """主机和路由器之间 64 条 TCP 流。reverse 是路由器发。收的一端每秒收到多少取收的一端自己的记录。"""
    seg = segment_folder(folder, name)
    _nic, source, target = PATHS[where]
    server = router_iperf_server(port, prompt, seg)
    argv = e4.iperf_argv(target, source, seconds, e4.FLOWS, reverse=reverse, interval=1)
    if not reverse:
        argv.append("--get-server-output")
    before = books(port, prompt, seg, "以前")
    report = run_iperf(seg, "iperf3", argv, seconds)
    after = books(port, prompt, seg, "以后")
    ask(port, prompt, seg, "停iperf3", "killall iperf3 2>/dev/null; true", 20)
    reading = flow_reading(report, seconds, reverse)
    reading.update({"名字": name, "种类": "tcp", "口": where, "方向": "路由器发" if reverse else "路由器收",
                    "发的一端做完": reading["跑完"], "收的一端在": bool(server) and "error" not in report})
    return close_segment(reading, before, after, where, reverse)


def forward_segment(port, prompt, folder, name, kind, seconds=30):
    """转发：eno2 放进网络命名空间当一头，主机的 br-lan 当另一头，包从路由器的一个口进、另一个口出。"""
    seg = segment_folder(folder, name)
    nic, address, route, _inside, server_address, client_address, server_sends, in_port, out_port, _speed = e4.FORWARD_KINDS[kind]
    e4.nic_into_netns(seg, nic, address, route)
    server, server_text, listening = None, "", False
    try:
        if not e4.wait_ping(seg, "等线连上", client_address, server_address, e4.NETNS):
            raise RuntimeError(f"{name}：网卡放进网络命名空间以后 40 秒里 ping 不通对面")
        server = subprocess.Popen(["iperf3", "-s", "-1", "-J", "-B", server_address, "-p", str(HOST_IPERF_PORT)],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        time.sleep(2)
        sockets = subprocess.run(["ss", "-H", "-ltn", f"sport = :{HOST_IPERF_PORT}"], capture_output=True, text=True).stdout
        listening = server.poll() is None and f"{server_address}:{HOST_IPERF_PORT}" in sockets
        if not listening:
            raise RuntimeError(f"{name}：主机上这份脚本自己起的测速服务端没有在 {server_address}:{HOST_IPERF_PORT} 上听，没有起流")
        before = books(port, prompt, seg, "以前", netns_nic=nic)
        argv = ["timeout", "-k", "5", str(seconds + 60)] + e4.iperf_argv(server_address, client_address, seconds, e4.FLOWS,
                                                                         reverse=server_sends, server_port=HOST_IPERF_PORT, interval=1)
        report = run_iperf(seg, "iperf3", argv, seconds, netns=e4.NETNS)
        after = books(port, prompt, seg, "以后", netns_nic=nic)
        try:
            server_text = server.communicate(timeout=30)[0]
        except subprocess.TimeoutExpired:
            server_text = ""
    finally:
        # 边界：服务端要收掉，网卡不管怎样都要放回来。
        if server:
            lab.stop_process(server, 2, 5)
        e4.nic_out_of_netns(seg, nic, address)
    back = e4.wait_ping(seg, "放回来以后等线连上", e4.ENO2_ADDRESS, e4.ROUTER_LAN)
    with open(os.path.join(seg, "iperf3-服务端.json"), "x") as file:
        file.write(server_text)
    try:
        server_report = json.loads(server_text)
    except ValueError:
        server_report = {}
    reading = flow_reading(report, seconds, server_sends, server_report)
    reading.update({"名字": name, "种类": "转发", "从哪个口进": in_port, "从哪个口出": out_port, "网卡放回来以后ping得通": back,
                    "发的一端做完": reading["跑完"], "收的一端在": listening and "error" not in report})
    # 收的一端自己没有留下每秒的记录：这一段没有跑完（连上的不是这份脚本起的服务端，或者服务端中途没了）。
    reading["跑完"] = reading["跑完"] and bool(reading["收的一端每秒"])
    return close_segment(reading, before, after, in_port, False)


def flood_segment(port, prompt, folder, name="过载", seconds=60):
    """过载：主机从 eno2 用 64 条不限速的 UDP 流往路由器发 60 秒（E-0004 判据第 19 条的那一种负载）。

    先确认路由器上收的服务在；发的程序自己的记录留着：有数据的 1 秒间隔有几个，就是它实际发了几秒。"""
    seg = segment_folder(folder, name)
    server = router_iperf_server(port, prompt, seg)
    argv = e4.iperf_argv(e4.ROUTER_LAN, e4.ENO2_ADDRESS, seconds, e4.FLOWS, udp=True, length=e4.FLOOD_LENGTH, interval=1)
    before = books(port, prompt, seg, "以前")
    report = run_iperf(seg, "iperf3", argv, seconds)
    time.sleep(2)
    after = books(port, prompt, seg, "以后")
    lab.serial_command(port, "killall iperf3 2>/dev/null; true", prompt, 20)
    busy = [item for item in report.get("intervals", []) if item.get("sum", {}).get("bytes", 0) > 0]
    total = report.get("end", {}).get("sum", {})
    return close_segment({"名字": name, "种类": "过载", "口": "lan2", "设定的秒数": seconds, "有数据的1秒间隔有几个": len(busy),
                          "发的程序报的一共发的包": total.get("packets"), "测速工具报的错": report.get("error"),
                          "跑完": len(busy) >= seconds - 1, "发的一端做完": len(busy) >= seconds - 1,
                          "收的一端在": bool(server) and bool(busy)}, before, after, "lan2", False)


SEGMENT_PLAN = [("ping-lan2", "ping", ("lan2",)), ("ping-lan3", "ping", ("lan3",)), ("ping-wan", "ping", ("wan",)),
                ("主机往wan发", "tcp", ("wan", False)), ("路由器往wan发", "tcp", ("wan", True)),
                ("主机往lan2发", "tcp", ("lan2", False)), ("路由器往lan2发", "tcp", ("lan2", True)),
                ("转发lan2进wan出", "转发", ("route-up",)), ("转发wan进lan2出", "转发", ("route-down",))]
QUEUE_SEGMENTS = ([name for name, _kind, _rest in SEGMENT_PLAN] + ["过载"] + [f"VLAN优先级{priority}" for priority in range(8)]
                  + ["广播", "多播"])


def run_segments(port, prompt, folder, wanted, only=None, each=None):
    """一遍流量里要做的各段。wanted 是清单里“只做”写的种类，没有写就全做；only 是点名只做的几段的名字；
    each 给了的话，每一段做完调它一次（参数是这一段的名字，返回值并进这一段）。"""
    run = {"ping": ping_segment, "tcp": tcp_segment, "转发": forward_segment}
    done = []
    for name, kind, rest in SEGMENT_PLAN:
        if (wanted and kind not in wanted) or (only and name not in only):
            continue
        state = each(name, None) if each else None
        segment = run[kind](port, prompt, folder, name, *rest)
        if each:
            segment.update(each(name, state))
        done.append(segment)
    return done


# ───────────────────────── 各个阶段 ─────────────────────────

def fetch_tools(port, prompt, folder, manifest, work):
    """把读每队列统计的工具包传到路由器、解到内存里的根上；已经在的不重传。成了返回 True。

    传不上去、校验值对不上、解不开都返回 False：这不是被量的驱动的事，对账里读发包环的那一处会写“没有读全”。"""
    if ask(port, prompt, folder, "工具-在不在", "ls /tmp/ynl/pyynl/cli.py 2>/dev/null; true", 15):
        return True
    bundle = manifest["工具包"]
    source = os.path.join(work, bundle["文件"])
    if not os.path.isfile(source) or file_digest(source, "sha256") != bundle["sha256"]:
        return False
    ask(port, prompt, folder, "工具-路由器的桥上的测试地址", f"ip addr replace {e3.ROUTER_USB_SIDE}/24 dev br-lan", 15)
    server, number = serve_folder(os.path.dirname(source), e3.USB_ADDRESS)
    name = os.path.basename(source)
    try:
        ask(port, prompt, folder, "工具-取", f"uclient-fetch -q -O /tmp/{name} http://{e3.USB_ADDRESS}:{number}/{name}; true", 180)
    finally:
        # 边界：文件服务不管取没取成都要停掉。
        lab.stop_process(server, 15, 5)
    if ask(port, prompt, folder, "工具-校验值", f"sha256sum /tmp/{name} 2>/dev/null | cut -c1-64; true", 30) != bundle["sha256"]:
        return False
    return ask(port, prompt, folder, "工具-解开", f"tar -xzf /tmp/{name} -C / && rm /tmp/{name} && echo 解开了; true", 180) == "解开了"


def stage_prep(port, prompt, args, result, manifest, row):
    """一次引导开头：加载 e9peek；把读每队列统计的工具包传上去，试读一次三个口各条发包环收到的帧数。"""
    folder = args.output
    if "e9peek" not in result["身份"]["开头"].get("加载着", ""):
        target = fetch_module(port, prompt, folder, manifest, "e9peek", args.work)
        ask(port, prompt, folder, "加载e9peek", f"insmod {target}", 30)
    result["0x68010"] = f"{peek(port, prompt, folder, '读0x68010', GCC_UBI_RESET, 1)[0]:08x}"
    result["装载地址加8起的两个字"] = {CORE_NAMES[core]: [f"{word:08x}" for word in peek(port, prompt, folder, f"读装载区-{CORE_NAMES[core]}",
                                                                                 address + 8, 2)]
                              for core, address in LOAD_ADDRESS.items()}
    result["两个核的状态"] = nss_state(port, prompt, folder, "状态")
    result["工具包传上去了"] = fetch_tools(port, prompt, folder, manifest, args.host_work)
    rings = tx_ring_packets(port, prompt, folder, "试读每队列统计")
    result["试读：三个口各条发包环收到的帧数"] = rings
    check = {"编号": "准备", "看什么": "每队列统计读得到三个口各条发包环收到的帧数"}
    if None in rings.values():
        check["结论"] = "没有读全：" + "、".join(name for name, value in rings.items() if value is None) + " 的每队列统计读不出来"
    else:
        check["通过"] = True
    result["判据"] = [check]


def stage_clk(port, prompt, args, result, manifest, row):
    """读 clk_summary 里名字带 nss、ubi、noc 的时钟的频率。只报数。"""
    text = ask(port, prompt, args.output, "clk_summary", "grep -E 'nss|ubi|noc' /sys/kernel/debug/clk/clk_summary", 60)
    rates = {}
    for line in text.split("\n"):
        fields = line.split()
        if len(fields) >= 5 and fields[4].isdigit():
            rates[fields[0]] = {"频率": int(fields[4]), "打开的次数": int(fields[1])}
    result["时钟"] = rates
    result["三个共用的频率源"] = {name: rates.get(name, {}).get("频率") for name in
                           ("nss_noc_bfdcd_clk_src", "pcnoc_bfdcd_clk_src", "system_noc_bfdcd_clk_src")}
    result["核心时钟那一串"] = {CORE_NAMES[core]: {name: rates.get(name, {}).get("频率") for name in
                                              ("ubi32_pll", f"nss_ubi{n}_clk_src", f"nss_ubi{n}_div_clk_src", f"gcc_ubi{n}_core_clk")}
                         for n, core in enumerate(CORES)}
    result["判据"] = []


def rx_rings(port, prompt, folder, name):
    """主机四个收包环各自收到的帧数：一次读回四个数，少一个就是 None。"""
    stats = port_stats(port, prompt, folder, name, "lan2")
    return [stats.get(f"rx_ring{index}_packets") for index in range(4)]


def stage_gate(port, prompt, args, result, manifest, row):
    """甲-2：主机一直 ping 路由器，关掉 CPU 口的发送开关 10 秒再打开。"""
    folder = args.output

    def rings(tag):
        return rx_rings(port, prompt, folder, f"收包环-{tag}")

    ping = subprocess.Popen(["sudo", "-n", "ping", "-n", "-q", "-i", "0.01", "-w", "60", "-I", e4.ENO2_ADDRESS, e4.ROUTER_LAN],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    readings, moments, queues = [], [], {}
    try:
        time.sleep(2)
        readings.append(rings("开着-1")); moments.append(time.monotonic())
        time.sleep(5)
        readings.append(rings("开着-2")); moments.append(time.monotonic())
        result["关的时候读到的"] = ask(port, prompt, folder, "关开关", f"pk m {GATE_REGISTER:#x} {GATE_BIT:#x} 0", 15).split("\n")
        time.sleep(1)
        queues["关着-1"] = queue_counts(port, prompt, folder, "队列-关着-1")
        readings.append(rings("关着-1")); moments.append(time.monotonic())
        time.sleep(10)
        readings.append(rings("关着-2")); moments.append(time.monotonic())
        queues["关着-2"] = queue_counts(port, prompt, folder, "队列-关着-2")
        result["开的时候读到的"] = ask(port, prompt, folder, "开开关", f"pk m {GATE_REGISTER:#x} {GATE_BIT:#x} {GATE_BIT:#x}", 15).split("\n")
        time.sleep(1)
        readings.append(rings("再开着-1")); moments.append(time.monotonic())
        time.sleep(5)
        readings.append(rings("再开着-2")); moments.append(time.monotonic())
    finally:
        # 边界：开关不管怎样都要打开，发 ping 的进程要收掉。
        lab.serial_command(port, f"pk m {GATE_REGISTER:#x} {GATE_BIT:#x} {GATE_BIT:#x}", prompt, 15)
        lab.stop_process(ping, 2, 5)
    sent, received = e4.host_ping(folder, "打开以后ping", e4.ENO2_ADDRESS, e4.ROUTER_LAN, 100)
    verdict = gate_verdict(readings)
    result.update({"四个收包环各自的帧数（六次）": readings, "六次读数的时刻（秒）": [round(m - moments[0], 2) for m in moments],
                   "关着的那一段里CPU口涨了的队列": grown_queues(queues["关着-1"], queues["关着-2"]),
                   "打开以后ping": [sent, received], **verdict})
    check = {"编号": "甲-2", "看什么": "关了开关，PPE 不再往主机的收包环送帧", "结论": verdict["结论"]}
    if not verdict["结论"].startswith("没有量成"):
        check["通过"] = verdict["结论"] == "拦得住" and (sent, received) == (100, 100)
    result["判据"] = [check]


def stage_pass(port, prompt, args, result, manifest, row):
    """一遍流量。"""
    folder = args.output
    stage_table_setup(port, prompt, folder)
    result["开头的表"] = [f"{word:08x}" for word in qid2rid(port, prompt, folder, "开头-队列到环")]
    result["开头两个核的状态"] = nss_state(port, prompt, folder, "开头-状态")
    severe_before = severe(port, prompt, folder, "开头-严重错误的行数")
    result["各段"] = run_segments(port, prompt, folder, row.get("只做"))
    result["末尾的表"] = [f"{word:08x}" for word in qid2rid(port, prompt, folder, "末尾-队列到环")]
    result["末尾两个核的状态"] = nss_state(port, prompt, folder, "末尾-状态")
    result["新增的警告和致命错误的行数"] = severe(port, prompt, folder, "末尾-严重错误的行数") - severe_before
    result["做完以后防火墙里带记号的规则还剩几条"] = e4.firewall_close(port, prompt, folder, "台子")
    result["判据"] = [connectivity(result["各段"], row.get("只做")),
                    {"编号": "乙-4 表不变", "看什么": "这一遍末尾读到的表和开头读到的一样", "通过": result["末尾的表"] == result["开头的表"]}]


def connectivity(segments, wanted):
    """乙-4 的连通：三个口各判各的；每一段流量都跑完。三个口里有一个没有做，这一项就是没有测全，做了的口照样记。"""
    pings = {seg["口"]: "通" if (seg["发了"], seg["回了"]) == (100, 100) else "不通" for seg in segments if seg["种类"] == "ping"}
    absent = [name for name in PING_PORTS if name not in pings] if not wanted or "ping" in wanted else []
    unfinished = [seg["名字"] for seg in segments if seg["种类"] != "ping" and not seg["跑完"]]
    check = {"编号": "乙-4 连通", "看什么": "三个口的 ping 都是 100 个回 100 个，每一段流量都跑完", "三个口": pings,
             "没有跑完的段": unfinished}
    if absent:
        check.update({"结论": "没有测全", "没有做的口": absent})
    else:
        check["通过"] = all(value == "通" for value in pings.values()) and not unfinished
    return check


def stage_tables(port, prompt, args, result, manifest, row):
    """甲-6：阶段一上机实验读的那些表。整表读回的存每一项，内容多的存摘要值。"""
    folder = args.output
    result["表"] = {table[0]: e1.read_table(port, prompt, folder, "表", table, False) for table in e1.FULL_TABLES}
    result["摘要值"] = {table[0]: e1.read_table(port, prompt, folder, "表", table, True) for table in e1.DIGEST_TABLES}
    result["判据"] = []


def stage_table(port, prompt, args, result, manifest, row):
    """只读“队列到环”表、CPU 口的发送开关、两个核的状态。"""
    folder = args.output
    table = qid2rid(port, prompt, folder, "队列到环")
    gate = e3.read_registers(port, prompt, folder, "CPU口的桥控制寄存器", 0x60300, 1)[0]
    result.update({"表": [f"{word:08x}" for word in table], "表是阶段一的值": table == EXPECTED_TABLE,
                   "CPU口的发送开关开着": bool(gate & GATE_BIT), "两个核的状态": nss_state(port, prompt, folder, "状态")})
    result["判据"] = []


def uptime(port, prompt, folder, name):
    return float(ask(port, prompt, folder, name, "cut -d' ' -f1 /proc/uptime", 15))


def background_line(command, out, rc):
    """在 shell 里后台执行一条命令的那一行：命令自己的输出存进 out，退出码存进 rc。

    命令用花括号包起来：它自己带“> 某个文件”的时候（往 drivers_probe 里写设备名就是这样），后面存输出的那个“>”
    管的是整个花括号，不会把命令自己要写的地方顶掉。"""
    return f"({{ {command}; }} > {out} 2>&1; echo $? > {rc}) &"


def load_in_background(port, prompt, folder, tag, command, module_path, wait, meanwhile=None):
    """在路由器上后台执行一条加载模块的命令，等它做完（最多 wait 秒），留一个“加载的是哪个文件”的记号。返回退出码和输出。

    meanwhile 给了的话，等的时候每一圈调它一次（参数是第几圈）。"""
    ask(port, prompt, folder, f"{tag}-清掉上一次的结果", "rm -f /tmp/e9-ld.rc /tmp/e9-ld.out", 15)
    ask(port, prompt, folder, f"{tag}-后台加载", background_line(command, "/tmp/e9-ld.out", "/tmp/e9-ld.rc"), 15)
    code, until, index = "", time.monotonic() + wait, 0
    while not code and time.monotonic() < until:
        time.sleep(1)
        code = ask(port, prompt, folder, f"{tag}-等加载做完-{index}", "cat /tmp/e9-ld.rc 2>/dev/null; true", 15)
        if meanwhile:
            meanwhile(index)
        index += 1
    if not code:
        raise RuntimeError(f"{tag}：加载的命令 {wait} 秒里没有做完")
    ask(port, prompt, folder, f"{tag}-记号",
        f'echo "$(ls -di /sys/module/qcom_nss 2>/dev/null | awk "{{print \\$1}}") $(md5sum {module_path} | cut -c1-32)" > {MARK_FILE}', 15)
    return int(code), ask(port, prompt, folder, f"{tag}-加载的输出", "cat /tmp/e9-ld.out; true", 15)


def core_lines(log, since):
    """内核记录里某个时刻以后两个核的行，读成每个核的一组读数。"""
    cores = {}
    for core in CORES:
        lines = [item for item in log[core] if item["时刻"] >= since]
        reading = {"行": [f"<{item.get('级别', '?')}> {item['话']}" for item in lines], "错误一级的行": [],
                   "就绪": None, "装好": None}
        for item in lines:
            text = item["话"]
            hit = re.match(r"loaded firmware (\S+), (\d+) bytes, version (\S+)", text)
            if hit:
                reading["装好"] = {"文件名": hit.group(1), "字节数": int(hit.group(2)), "版本": hit.group(3)}
            hit = re.match(r"firmware (\S+) \((\d+) bytes, version (\S+)\) up (-?\d+) us after release(?:, CPU port RX gate closed for (-?\d+) us)?", text)
            if hit:
                reading["就绪"] = {"文件名": hit.group(1), "字节数": int(hit.group(2)), "版本": hit.group(3),
                                 "放开到就绪的微秒": int(hit.group(4)), "开关关了多少微秒": int(hit.group(5)) if hit.group(5) else None,
                                 "这一行的时刻": item["时刻"], "放开的时刻": round(item["时刻"] - int(hit.group(4)) / 1e6, 6)}
            if item.get("级别") is not None and item["级别"] <= 3:
                reading["错误一级的行"].append(text)
        cores[core] = reading
    return cores


def nss_log_levels(port, prompt, folder, tag):
    """内核记录里两个核的每一行，带级别（dmesg -r 每一行开头的 <数字>，3 是错误）。"""
    text = ask(port, prompt, folder, f"{tag}-内核记录里两个核的行",
               "(dmesg -r 2>/dev/null || dmesg) | grep -E '[0-9a-f]+\\.nss: '; true", 60)
    found = {core: [] for core in CORES}
    for line in text.split("\n"):
        hit = re.match(r"(?:<(\d+)>)?\[\s*([0-9.]+)\] (?:qcom-nss )?([0-9a-f]+\.nss): (.*)", line)
        if hit and hit.group(3) in found:
            # 这个 dmesg 不给级别的时候，照驱动里错误一级的那几句话认（报告第 1.3 节）。
            level = int(hit.group(1)) & 7 if hit.group(1) else (3 if any(mark in hit.group(4) for mark in ERROR_MARKS) else 6)
            found[hit.group(3)].append({"级别": level, "时刻": float(hit.group(2)), "话": hit.group(4)})
    return found


def firmware_checks(cores, manifest, wanted=CORES):
    """乙-1：就绪那一行里的文件名、大小、版本字串，和清单里记的主机上的文件一样。"""
    problems = []
    for core in wanted:
        ready, expect = cores[core]["就绪"], manifest["固件"][FIRMWARE[core]]
        if not ready:
            problems.append(f"{CORE_NAMES[core]}没有就绪的那一行")
        elif (ready["文件名"], ready["字节数"], ready["版本"]) != (FIRMWARE[core], expect["字节数"], expect["版本"]):
            problems.append(f"{CORE_NAMES[core]}就绪那一行写的是 {ready['文件名']}、{ready['字节数']} 字节、{ready['版本']}")
    return {"编号": "乙-1", "看什么": "加载的是预期的镜像：文件名、大小、版本字串", "通过": not problems, "对不上的": problems}


def ready_checks(before, after, later, cores):
    """乙-2 的前三样。before 是加载以前两个核的状态（最终的镜像没有这一次读数，给 None）。"""
    checks = []
    if before is not None:
        ok = (not before["驱动目录下有没有 qcom-nss"] and all(value is None for value in before["中断那一行的次数"].values())
              and after["驱动目录下的设备"] == sorted(CORES))
        checks.append({"编号": "乙-2 第1样", "看什么": "加载以前没有驱动目录、没有两个核的中断那两行；加载以后驱动目录下有两个核的设备",
                       "通过": ok})
    else:
        checks.append({"编号": "乙-2 第1样（加载以后的那一半）", "看什么": "驱动目录下有两个核的设备",
                       "通过": after["驱动目录下的设备"] == sorted(CORES)})
    counts, again = after["中断那一行的次数"], later["中断那一行的次数"]
    checks.append({"编号": "乙-2 第2样", "看什么": "两个核的就绪中断各有一行、次数不小于 1，隔 10 秒再读没有变",
                   "通过": all(isinstance(counts[core], int) and counts[core] >= 1 and again[core] == counts[core] for core in CORES),
                   "读到的": [counts, again]})
    checks.append({"编号": "乙-2 第3样", "看什么": "内核记录里两个核各有一行就绪，没有这个驱动的错误一级的行",
                   "通过": all(cores[core]["就绪"] and not cores[core]["错误一级的行"] for core in CORES)})
    return checks


def stage_load(port, prompt, args, result, manifest, row):
    """加载 qcom-nss：清单里“加载”写“正式的”就 modprobe 镜像里的，写别的就把那一份测量模块传上去 insmod，带“参数”。"""
    folder, key, look = args.output, row["加载"], row.get("看什么", "就绪")
    stage_table_setup(port, prompt, folder)
    before = nss_state(port, prompt, folder, "以前-状态")
    result["加载以前的表"] = [f"{word:08x}" for word in qid2rid(port, prompt, folder, "以前-队列到环")]
    if "e9peek" in result["身份"]["开头"].get("加载着", ""):
        result["加载以前的0x68010"] = f"{peek(port, prompt, folder, '以前-读0x68010', GCC_UBI_RESET, 1)[0]:08x}"
    if key == "正式的":
        command, path = "modprobe qcom-nss", "/lib/modules/$(uname -r)/qcom-nss.ko"
    else:
        path = fetch_module(port, prompt, folder, manifest, key, args.work)
        command = f"insmod {path} {row.get('参数', '')}".strip()
    ping, ping_path = None, os.path.join(folder, "每10毫秒ping-wan.txt")
    since = uptime(port, prompt, folder, "以前-开机到现在的秒数")
    if row.get("量停了多久"):
        ping = subprocess.Popen(["sudo", "-n", "ping", "-n", "-D", "-i", "0.01", "-w", "45", "-I", e4.BRIDGE_ADDRESS,
                                 e4.ROUTER_BRIDGE_SIDE], stdout=open(ping_path, "x"), stderr=subprocess.DEVNULL)
        time.sleep(3)
    first, timed = {}, {}

    def table_after_reset(index):
        """失败对照：内核记录里一出现“写了复位”，就读一次表（写复位以后头一次读到的表）；
        从那一次起隔满 1 秒、隔满 60 秒各再读一次（设计乙-8 第 3、4 种规定的时刻）。"""
        if not first:
            if ask(port, prompt, folder, f"等写复位-{index}", "dmesg | grep -c 'reset written to the core'; true", 15).strip("0"):
                first["表"] = qid2rid(port, prompt, folder, "写了复位以后头一次读的队列到环")
                first["时刻"] = time.monotonic()
                first["离开始加载几秒"] = round(first["时刻"] - started, 1)
            return
        for gap in RESET_TABLE_GAPS:
            if gap not in timed and time.monotonic() - first["时刻"] >= gap:
                table = qid2rid(port, prompt, folder, f"写了复位以后隔{gap}秒读的队列到环")
                timed[gap] = {"表": table, "实际隔了几秒": round(time.monotonic() - first["时刻"], 1)}

    pinned = pin_neighbors(folder) if look == "读回不对" else []
    started = time.monotonic()
    try:
        code, output = load_in_background(port, prompt, folder, "加载", command, path, row.get("加载最多等几秒", 40),
                                          table_after_reset if look in ("改完表以后失败", "刚通知时失败") else None)
        if look in ("改完表以后失败", "刚通知时失败"):
            # 加载的命令回来得早（刚通知时失败那一种不等 60 秒）时，规定的几次读表在这里等到时刻补齐。
            table_after_reset("加载做完以后")
            while first and len(timed) < len(RESET_TABLE_GAPS):
                time.sleep(1)
                table_after_reset(f"加载做完以后-{len(timed)}")
        after = nss_state(port, prompt, folder, "以后-状态")
        time.sleep(10)
        later = nss_state(port, prompt, folder, "十秒以后-状态")
        if ping:
            ping.wait(timeout=60)
    finally:
        # 边界：发 ping 的进程要收掉。
        if ping:
            lab.stop_process(ping, 2, 5)
    cores = core_lines(nss_log_levels(port, prompt, folder, "以后"), since - 1)
    result.update({"加载的是": key, "参数": row.get("参数", ""), "加载命令的退出码": code, "加载命令的输出": output,
                   "加载以前两个核的状态": before, "加载以后两个核的状态": after, "十秒以后两个核的状态": later, "两个核的记录": cores,
                   "加载以后的表": [f"{word:08x}" for word in qid2rid(port, prompt, folder, "以后-队列到环")]})
    if ping:
        with open(ping_path) as file:
            result["每10毫秒ping-wan"] = ping_gaps(file.read())
    checks = []
    if look == "就绪":
        checks = [firmware_checks(cores, manifest)] + ready_checks(before, after, later, cores)
    elif look in ("认线", "测量"):
        result["每根中断的读数"] = {CORE_NAMES[core]: scan_lines(log_items(cores[core])) for core in CORES}
        result["这一次引导"] = {name: scan_one_boot(reading, name) if reading["核"] else None
                           for name, reading in result["每根中断的读数"].items()}
        result["共享结构和通信环"] = {CORE_NAMES[core]: ring_dump(log_items(cores[core]), core) for core in CORES}
        result["固件写出来的表"] = firmware_table(cores)
    elif look == "环":
        result["环"] = {CORE_NAMES[core]: ring_dump(log_items(cores[core]), core) for core in CORES}
        checks = [{"编号": "乙-3", "看什么": f"{name}的共享结构和通信环", "通过": reading is not None and not reading["对不上的地方"],
                   "对不上的地方": reading["对不上的地方"] if reading else ["内核记录里没有读全"]} for name, reading in result["环"].items()]
    else:
        result["钉住了地址解析的口"] = pinned
        try:
            checks = failure_checks(port, prompt, folder, look, before, after, cores, result)
        finally:
            # 边界：钉在主机上的地址解析结果要撤掉。
            unpin_neighbors(pinned)
        if look in ("改完表以后失败", "刚通知时失败"):
            result["写了复位以后头一次读的表是阶段一的值"] = first.get("表") == EXPECTED_TABLE if first else None
            result["那一次读离开始加载几秒"] = first.get("离开始加载几秒")
            checks.append({"编号": f"乙-8 {look}", "看什么": "写了复位以后头一次读到的表就是阶段一的值",
                           **({"通过": first["表"] == EXPECTED_TABLE} if first else {"结论": "没有读到"})})
            result["写了复位以后隔一段时间读的表"] = {f"隔{gap}秒": {"是阶段一的值": timed[gap]["表"] == EXPECTED_TABLE,
                                                          "实际隔了几秒": timed[gap]["实际隔了几秒"]} if gap in timed else None
                                           for gap in RESET_TABLE_GAPS}
            checks += [{"编号": f"乙-8 {look}", "看什么": f"写了复位以后隔 {gap} 秒读到的表还是阶段一的值",
                        **({"通过": timed[gap]["表"] == EXPECTED_TABLE} if gap in timed else {"结论": "没有读到"})}
                       for gap in RESET_TABLE_GAPS]
    result["做完以后防火墙里带记号的规则还剩几条"] = e4.firewall_close(port, prompt, folder, "台子")
    result["判据"] = checks


RESET_TABLE_GAPS = (1, 60)
# 主机上到路由器三个口的地址解析结果记在哪个接口上（wan 那一路的地址在桥上）。
NEIGH_DEVICE = {"lan2": "eno2", "lan3": e4.USB, "wan": "br-lan"}


def neighbor_address(text):
    """ip neigh show 的输出里对方的硬件地址；还没有学到返回 None。"""
    hit = re.search(r"lladdr ((?:[0-9a-f]{2}:){5}[0-9a-f]{2})", text)
    return hit.group(1) if hit else None


def pin_neighbors(folder):
    """“表读回不对”那一种做探测以前：趁路由器还收得到包，把三个口上路由器的地址解析结果在主机上钉住。

    不钉的话，收包停掉以后主机等不到地址解析的应答，一个 ping 都发不出去，“发了 20 个、回了 0 个”就没有发生。
    硬件地址只在这个进程里过手，不写进任何文件、不打印。返回钉住了的口。"""
    pinned = []
    for name in PING_PORTS:
        _nic, source, target = PATHS[name]
        e4.host_ping(folder, f"钉住以前先ping-{name}", source, target, 3)
        shown = subprocess.run(["ip", "-4", "neigh", "show", target, "dev", NEIGH_DEVICE[name]], capture_output=True, text=True).stdout
        address = neighbor_address(shown)
        if address and subprocess.run(["sudo", "-n", "ip", "neigh", "replace", target, "lladdr", address, "dev", NEIGH_DEVICE[name],
                                       "nud", "permanent"], capture_output=True).returncode == 0:
            pinned.append(name)
    return pinned


def unpin_neighbors(pinned):
    for name in pinned:
        subprocess.run(["sudo", "-n", "ip", "neigh", "del", PATHS[name][2], "dev", NEIGH_DEVICE[name]], capture_output=True)


def table_from_file(path):
    """读数脚本存下来的一次“队列到环”表（一行一个“地址: 值”）读回 64 个字；文件不在、行数不对返回 None。"""
    if not os.path.exists(path):
        return None
    words = [int(line.split(":")[1], 16) for line in file_text(path).split("\n") if re.fullmatch(r"[0-9a-f]+: [0-9a-f]{8}", line.strip())]
    return words if len(words) == 64 else None


def stage_judge_timed(manifest, row, work):
    """乙-8 第 3、4 种里写了复位以后头一次、隔 1 秒、隔 60 秒读的表：从点名的各遍留下的原始文件里读出来判。

    2026-12-12 做的那两遍，读数脚本把后两次读到的数冲掉了，摘要里记的是“没有读到”；原始文件是全的，这里补判。"""
    readings, checks = {}, []
    for name in row["各遍"]:
        attempt = (attempts_of(work, name) or [1])[-1]
        folder = os.path.join(work, "读数", name + ("" if attempt == 1 else f"-第{attempt}次"))
        readings[name] = {"用的是第几次做的": attempt}
        for label in ("头一次", "隔1秒", "隔60秒"):
            table = table_from_file(os.path.join(folder, f"写了复位以后{label}读的队列到环.txt"))
            readings[name][label] = None if table is None else {"是阶段一的值": table == EXPECTED_TABLE, "第2字": f"{table[2]:08x}"}
            checks.append({"编号": f"乙-8 {name}", "看什么": f"写了复位以后{label}读到的表是阶段一的值（从原始文件读的）",
                           **({"结论": "没有读到"} if table is None else {"通过": table == EXPECTED_TABLE})})
    return {"读完": True, "各遍": readings, "判据": checks}


def log_items(core_reading):
    """core_lines 里一个核的行，去掉级别，给读 exp 那几行的函数用。"""
    return [{"话": line.split("> ", 1)[1]} for line in core_reading["行"]]


def firmware_table(cores):
    """测量模块打进内核记录的、固件写出来的“队列到环”表 64 个字。没有读全返回 None。"""
    table = {}
    for item in log_items(cores[CORES[0]]):
        hit = re.match(r"exp: qid2rid\s+(\d+): (.*)", item["话"])
        if hit:
            for offset, word in enumerate(hit.group(2).split()):
                table[int(hit.group(1)) + offset] = int(word, 16)
    return [f"{table[index]:08x}" for index in range(64)] if len(table) == 64 else None


def ring_dump(items, core):
    """测量模块打进内核记录的共享结构和各块内存，读成字，交给 ring_layout_problems。"""
    words, blocks, bases = {}, [], None
    for item in items:
        text = item["话"]
        hit = re.match(r"exp dump: rings n2h 0x([0-9a-f]+) h2n 0x([0-9a-f]+)", text)
        if hit:
            bases = (int(hit.group(1), 16), int(hit.group(2), 16))
        hit = re.match(r"exp dump: block (\d+) at 0x([0-9a-f]+) size (\d+)", text)
        if hit:
            blocks.append({"地址": int(hit.group(2), 16), "大小": int(hit.group(3))})
        hit = re.match(r"exp dump: if_map ([0-9a-f]+): (.*)", text)
        if hit:
            for offset, word in enumerate(hit.group(2).split()):
                words[int(hit.group(1), 16) // 4 + offset] = int(word, 16)
    if bases is None or len(words) != 128 or not blocks:
        return None
    reading = ring_layout_problems([words[index] for index in range(128)], bases[0], bases[1], blocks, core)
    reading.update({"两块通信环的地址": [f"{bases[0]:#x}", f"{bases[1]:#x}"], "各块普通内存": blocks})
    return reading


def stopped_verdict(gate, probes, rings_before, rings_after):
    """乙-8“读回不对”以后是不是确实停收。gate 是寄存器里开关那一位开着没有；probes 是三个口各一组探测：
    {"发的程序报的", "回了", "网卡的发帧数涨了"}；rings_before、rings_after 是探测前后四个收包环各自的帧数。

    探测报文没有确实发出去（发的程序报的不是 20 个，或者网卡的发帧数没有涨够 20），或者收包环有一次没有读全：没有量成。"""
    check = {"编号": "乙-8 读回不对", "看什么": "开关确实关着：寄存器里那一位是 0；三个口各发出 20 个探测报文，回来 0 个；四个收包环的数都没有涨"}
    complete = len(rings_before) == 4 and len(rings_after) == 4 and None not in rings_before and None not in rings_after
    really_sent = len(probes) == len(PING_PORTS) and all(
        probe["发的程序报的"] == 20 and (probe["网卡的发帧数涨了"] or 0) >= 20 for probe in probes.values())
    if not complete or not really_sent:
        check["结论"] = "没有量成：" + ("四个收包环的数有一次没有读全" if not complete else "主机的探测报文没有确实发出去")
    else:
        check["通过"] = not gate and all(probe["回了"] == 0 for probe in probes.values()) and rings_after == rings_before
    return check


def reboot_check(earlier, boot_id, both_ready):
    """乙-10：重启以后是不是另一次引导。earlier 是重启以前那一遍的摘要（没有就是 None），boot_id 是这一遍的启动号。"""
    check = {"编号": "乙-10", "看什么": "重启以后是另一次引导（启动号和重启以前不一样），两个核都就绪"}
    if earlier is None or not earlier.get("启动号") or unsound(earlier):
        check["结论"] = "没有量成：重启以前的那一遍没有摘要，或者它的身份不成立"
    elif earlier["启动号"] == boot_id:
        check["结论"] = "没有量成：启动号和重启以前一样，没有重启成"
    else:
        check["通过"] = bool(both_ready)
    return check


def failure_checks(port, prompt, folder, look, before, after, cores, result):
    """乙-8 的第 2 到 5 种：失败收尾以后的读数。"""
    core0 = cores[CORES[0]]
    text = "\n".join(core0["行"])
    table = qid2rid(port, prompt, folder, "收尾以后-队列到环")
    gate = bool(e3.read_registers(port, prompt, folder, "收尾以后-CPU口的桥控制寄存器", 0x60300, 1)[0] & GATE_BIT)
    result.update({"收尾以后的表是阶段一的值": table == EXPECTED_TABLE, "收尾以后CPU口的发送开关开着": gate})
    checks = [{"编号": f"乙-8 {look}", "看什么": "内核记录里有“已经照次序写了复位”", "通过": "reset written to the core" in text}]
    if look == "读回不对":
        rings_before = rx_rings(port, prompt, folder, "探测以前-收包环")
        probes = {}
        for name in PING_PORTS:
            nic, source, target = PATHS[name]
            tx_before = nic_counter(nic, "tx_packets")
            # 只给个数、不给总时限（ping 的 -w）：给了 -w，对面不回时 ping 不在发够个数时停，会一直发到时限
            # （iputils 的手册 -c、-w 两条；量到过 -c 20 -w 30 发出 30 个）。不给 -w 时一秒一个，发够 20 个就停。
            sent, received = e4.host_ping(folder, f"读回不对以后ping-{name}", source, target, 20)
            tx_after = nic_counter(nic, "tx_packets")
            probes[name] = {"发的程序报的": sent, "回了": received,
                            "网卡的发帧数涨了": None if tx_before is None or tx_after is None else tx_after - tx_before}
        rings_after = rx_rings(port, prompt, folder, "探测以后-收包环")
        result.update({"读回不对以后的探测": probes, "探测以前四个收包环": rings_before, "探测以后四个收包环": rings_after})
        checks.append({"编号": "乙-8 读回不对", "看什么": "内核记录里有错误一级的一行，写明读回不对、开关关着、收包没有恢复",
                       "通过": any("read back wrong after it was restored" in line and "CPU port RX gate left closed, no Ethernet RX until reboot" in line
                                 for line in core0["错误一级的行"])})
        checks.append(triggered_check(look, any(WRONG_READBACK_LINE in line for line in core0["行"])))
        checks.append(stopped_verdict(gate, probes, rings_before, rings_after))
        return checks
    checks += [{"编号": f"乙-8 {look}", "看什么": "内核记录里有“表已经写回并读回，开关开着”", "通过": "restored and read back, CPU port RX gate open" in text},
               {"编号": f"乙-8 {look}", "看什么": "收尾以后表 64 个字是阶段一的值，开关开着", "通过": table == EXPECTED_TABLE and gate},
               {"编号": f"乙-8 {look}", "看什么": "驱动目录下没有核 0 的设备",
                "通过": CORES[0] not in after["驱动目录下的设备"]}]
    if look == "核不执行":
        checks.append({"编号": "乙-2 第4样", "看什么": "5 秒以后内核记录里有“标记是 0、没有来过中断”；没有两个核的设备；没有中断那两行",
                       "通过": all(NO_RUN_LINE in "\n".join(cores[core]["行"]) for core in CORES)
                       and not after["驱动目录下的设备"] and all(v is None for v in after["中断那一行的次数"].values())})
    if look == "改完表以后失败":
        hit = re.search(r"exp: the interrupt came (\d+) times in the 2 s before the reset and (\d+) times in the 60 s after it", text)
        result["停核前后就绪中断的次数"] = [int(hit.group(1)), int(hit.group(2))] if hit else None
        checks += [triggered_check(look, LATE_FAIL_LINE in text)] + stop_checks(result["停核前后就绪中断的次数"])
    if look == "刚通知时失败":
        reading = early_fail_reading(text)
        result["当成失败的那一刻读表"] = reading
        checks += [triggered_check(look, reading is not None),
                   {"编号": "乙-8 刚通知时失败", "看什么": "当成失败的那一刻读表的两次都读成了（返回码是 0），表的第 2、17 字只报数",
                    **({"通过": reading["读表的返回码"] == 0} if reading else {"结论": "没有量到：内核记录里没有当成失败的那一行"})}]
    return checks


# 下面几句是正式的驱动和测量模块实际打印的原文（nss_main.c 的 nss_wait_ready、variant-e9.diff）。内核里 %#x 打印 0 是“0x0”。
NO_RUN_LINE = "the magic is 0x0, no interrupt came"
LATE_FAIL_LINE = "exp: start taken for failed after the firmware wrote the table"
EARLY_FAIL_LINE = (r"exp: start taken for failed as the firmware said it was up, qid2rid read (-?\d+), "
                   r"host entry ([0-9a-f]{8}) last written entry ([0-9a-f]{8})")
WRONG_READBACK_LINE = "exp: the table read back right, taken for wrong"


def triggered_check(look, seen):
    """失败对照里，故意造的那个故障确实触发了没有：内核记录里有测量模块在那一处打印的那一行才算。"""
    check = {"编号": f"乙-8 {look}", "看什么": "故意造的故障确实触发了：内核记录里有测量模块在那一处打印的一行"}
    if seen:
        check["通过"] = True
    else:
        check["结论"] = "没有量到：内核记录里没有那一行，这一种故障没有触发"
    return check


def stop_checks(counts):
    """乙-8“改完表以后失败”里停核前后就绪中断的两条。counts 是 [停核以前 2 秒里的次数, 停核以后 60 秒里的次数]，
    内核记录里没有那一行时是 None。停核以前没有在涨，“停核以后不再来”就没有量到。"""
    before = {"编号": "乙-8 改完表以后失败", "看什么": "停核以前的 2 秒里就绪中断在涨（对照）"}
    after = {"编号": "乙-8 改完表以后失败", "看什么": "停核以后的 60 秒里就绪中断一次都没有涨"}
    if counts is None:
        before["结论"] = after["结论"] = "没有量到：内核记录里没有数中断的那一行"
    elif counts[0] <= 0:
        before["结论"], after["结论"] = "对照不成立：停核以前的 2 秒里就绪中断没有在涨", "没有量到：停核以前没有在涨"
    else:
        before["通过"], after["通过"] = True, counts[1] == 0
    return [before, after]


def early_fail_reading(text):
    """乙-8“刚通知时失败”：测量模块当成失败的那一刻写进内核记录的读数。没有那一行返回 None。"""
    hit = re.search(EARLY_FAIL_LINE, text)
    return {"读表的返回码": int(hit.group(1)), "第2字": hit.group(2), "第17字": hit.group(3)} if hit else None


def queue_probe(kind, priority=0):
    """经 sudo 起这份脚本的发包那一半（设优先级 7 要 root），返回发出去几个。"""
    done = subprocess.run(["sudo", "-n", sys.executable, os.path.abspath(__file__), "--send", kind, "--priority", str(priority)],
                          capture_output=True, text=True, timeout=120)
    return int(done.stdout.strip() or 0)


def send_probes(kind, priority):
    """发 2000 个 UDP 探测报文，每 2 毫秒一个：vlan（带 VLAN 优先级）、broadcast、multicast。打印发出去几个。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if kind == "vlan":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PRIORITY, priority)
        sock.bind((VLAN_HOST, 0))
        target = (VLAN_ROUTER, PROBE_PORT)
    elif kind == "broadcast":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind((e4.ENO2_ADDRESS, 0))
        target = ("192.168.1.255", PROBE_PORT)
    else:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(e4.ENO2_ADDRESS))
        sock.bind((e4.ENO2_ADDRESS, 0))
        target = (e3.MULTICAST, PROBE_PORT)
    sent = 0
    for index in range(PROBE_COUNT):
        sent += sock.sendto(b"E-0009 probe %06d" % index + bytes(200), target) > 0
        time.sleep(0.002)
    print(sent)
    return 0


def probe_segment(port, prompt, folder, name, kind, priority, present, mac_counter):
    """一批探测报文：主机从 eno2 发 2000 个。present 是发以前核到的“收的一端在”；mac_counter 给了的话
    （广播、多播），另看路由器 lan2 的 MAC 这一种帧的计数涨了多少。"""
    seg = segment_folder(folder, name)
    before = books(port, prompt, seg, "以前")
    sent = queue_probe(kind, priority)
    time.sleep(1)
    after = books(port, prompt, seg, "以后")
    kind_rise = after["口"]["lan2"].get(mac_counter, 0) - before["口"]["lan2"].get(mac_counter, 0) if mac_counter else None
    if mac_counter:
        present = present and kind_rise >= ENDS_LOW * PROBE_COUNT
    return close_segment({"名字": name, "种类": "探测", "口": "lan2", "发的程序报的个数": sent, "这一种帧的MAC计数涨了": kind_rise,
                          "跑完": sent == PROBE_COUNT, "发的一端做完": sent == PROBE_COUNT, "收的一端在": bool(present)},
                         before, after, "lan2", False, PROBE_COUNT)


def stage_vlan_check(port, prompt, args, result, manifest, row):
    """上机开始以后加的一项，只读数：带 VLAN 标签的帧在路由器上到没到 VLAN 子接口。

    两头各建一个 VLAN 号 100 的子接口（阶段一 E-0003 第 11 条的做法），主机 ping 路由器 5 个、路由器 ping 主机 5 个，
    前后各读一次路由器上 VLAN 子接口、lan2、br-lan 收发的包数。同一次引导里加载固件以前、以后各做一遍来比。"""
    folder, host_device, router_device = args.output, f"eno2.{VLAN_ID}", f"lan2.{VLAN_ID}"
    counters = (f'for d in {router_device} lan2 br-lan; do echo "$d $(cat /sys/class/net/$d/statistics/rx_packets) '
                '$(cat /sys/class/net/$d/statistics/tx_packets)"; done')

    def router_counters(tag):
        lines = ask(port, prompt, folder, tag, counters, 15).split("\n")
        return {fields[0]: {"收": int(fields[1]), "发": int(fields[2])} for fields in (line.split() for line in lines) if len(fields) == 3}

    def host_counters():
        return {"收": nic_counter(host_device, "rx_packets"), "发": nic_counter(host_device, "tx_packets")}
    try:
        for index, argv in enumerate((["ip", "link", "add", "link", "eno2", "name", host_device, "type", "vlan", "id", str(VLAN_ID)],
                                      ["ip", "addr", "add", f"{VLAN_HOST}/24", "dev", host_device], ["ip", "link", "set", host_device, "up"])):
            if host(["sudo", "-n"] + argv, folder, f"主机建子接口-{index}")[0]:
                raise RuntimeError("主机的 VLAN 子接口没有建成")
        ask(port, prompt, folder, "路由器建子接口", f"ip link add link lan2 name {router_device} type vlan id {VLAN_ID} && "
            f"ip addr add {VLAN_ROUTER}/24 dev {router_device} && ip link set {router_device} up", 15)
        time.sleep(3)
        result["路由器的口对VLAN的处理（ethtool -k）"] = ask(port, prompt, folder, "网口的VLAN功能", "ethtool -k lan2 | grep -i vlan; true", 15).split("\n")
        before, host_before = router_counters("以前-包数"), host_counters()
        result["主机ping路由器"] = list(e4.host_ping(folder, "主机ping路由器", VLAN_HOST, VLAN_ROUTER, 5))
        middle, host_middle = router_counters("中间-包数"), host_counters()
        text = ask(port, prompt, folder, "路由器ping主机", f"ping -q -c 5 -W 1 -I {router_device} {VLAN_HOST}; true", 30)
        hit = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received", text)
        result["路由器ping主机"] = [int(hit.group(1)), int(hit.group(2))] if hit else None
        after, host_after = router_counters("以后-包数"), host_counters()
        result["路由器上的邻居表"] = ask(port, prompt, folder, "邻居表", f"ip neigh show | grep -F {VLAN_HOST.rsplit('.', 1)[0]}.; true", 15).split("\n")
        result.update({"路由器上三个接口的包数（以前、主机ping以后、路由器ping以后）": [before, middle, after],
                       "主机的VLAN子接口的包数（以前、主机ping以后、路由器ping以后）": [host_before, host_middle, host_after],
                       "两个核的状态": nss_state(port, prompt, folder, "状态")})
    finally:
        # 边界：两头临时建的子接口都要删掉。
        subprocess.run(["sudo", "-n", "ip", "link", "del", host_device], capture_output=True)
        lab.serial_command(port, f"ip link del {router_device}", prompt, 15)
    result["判据"] = []


def core_module_state(port, prompt, folder, tag):
    """两个核在不在驱动目录下、加载着的 qcom-nss 是哪一次加载的：一段流量前后各读一次，要一样。"""
    return ask(port, prompt, folder, tag, 'echo "$(ls /sys/bus/platform/drivers/qcom-nss 2>/dev/null | grep nss$ | tr "\\n" " ")'
               '| $(ls -di /sys/module/qcom_nss 2>/dev/null | awk "{print \\$1}")"', 15)


def stage_queues(port, prompt, args, result, manifest, row):
    """甲-5：20 段流量各做一段，读涨了的队列，照固件写出来的表还原做法甲下各进哪个环。

    --only 点了名的时候只做点名的那几段（判法里规定的“照原样再做一次”），这时不下三种情形的判断。"""
    folder, only = args.output, args.only
    stage_table_setup(port, prompt, folder)
    state = nss_state(port, prompt, folder, "开头-状态")
    cores = core_lines(nss_log_levels(port, prompt, folder, "开头"), 0)
    firmware = firmware_table(cores)
    now = qid2rid(port, prompt, folder, "开头-队列到环")
    if firmware is None:
        raise RuntimeError("内核记录里没有读全固件写出来的那张表：这一遍要在带 exp_restore_all 的测量模块加载以后做")
    plan_a = table_as_plan_a([int(word, 16) for word in firmware], now[2])
    both = " ".join(sorted(CORES))

    def watch(name, before):
        """每一段前后各读一次两个核和模块的状态；后一次调用返回要并进这一段的两栏。"""
        if before is None:
            return core_module_state(port, prompt, folder, f"{name}-以前-核和模块")
        after = core_module_state(port, prompt, folder, f"{name}-以后-核和模块")
        return {"核和模块": [before, after], "核和模块没有变": before == after and before.split("|")[0].split() == both.split()}

    def watched(name, run):
        before = watch(name, None)
        segment = run()
        segment.update(watch(name, before))
        return segment

    segments = run_segments(port, prompt, folder, None, only, watch)
    if not only or "过载" in only:
        segments.append(watched("过载", lambda: flood_segment(port, prompt, folder)))
    vlan_names = [f"VLAN优先级{priority}" for priority in range(8)]
    if not only or set(only) & set(vlan_names):
        # 带 VLAN 优先级的帧：两头各建一个 VLAN 子接口，主机这一头把报文的优先级原样写进 VLAN 标签。
        host_device, router_device = f"eno2.{VLAN_ID}", f"lan2.{VLAN_ID}"
        try:
            for index, argv in enumerate((
                    ["ip", "link", "add", "link", "eno2", "name", host_device, "type", "vlan", "id", str(VLAN_ID), "egress-qos-map"]
                    + [f"{p}:{p}" for p in range(8)],
                    ["ip", "addr", "add", f"{VLAN_HOST}/24", "dev", host_device], ["ip", "link", "set", host_device, "up"])):
                if host(["sudo", "-n"] + argv, folder, f"VLAN-主机建子接口-{index}")[0]:
                    raise RuntimeError("主机的 VLAN 子接口没有建成")
            ask(port, prompt, folder, "VLAN-路由器建子接口", f"ip link add link lan2 name {router_device} type vlan id {VLAN_ID} && "
                f"ip addr add {VLAN_ROUTER}/24 dev {router_device} && ip link set {router_device} up", 15)
            time.sleep(2)
            reached = e4.host_ping(folder, "VLAN-先ping通", VLAN_HOST, VLAN_ROUTER, 3) == (3, 3)
            for priority in range(8):
                if not only or vlan_names[priority] in only:
                    # “收的一端真的在”照报告第 1.4 节甲-5 写定的判：路由器的口的 MAC 收到的帧数和主机网卡发出的对得上。
                    # 两头的 VLAN 子接口 ping 通不通不是“量成了”的条件，另记一栏。
                    segments.append(watched(vlan_names[priority], lambda: probe_segment(
                        port, prompt, folder, vlan_names[priority], "vlan", priority, True, None)))
                    segments[-1]["发以前主机经VLAN子接口ping路由器通不通"] = reached
        finally:
            # 边界：两头临时建的子接口都要删掉。
            subprocess.run(["sudo", "-n", "ip", "link", "del", host_device], capture_output=True)
            lab.serial_command(port, f"ip link del {router_device}", prompt, 15)
    for name, kind, counter in (("广播", "broadcast", "rx_broadcast"), ("多播", "multicast", "rx_multicast")):
        if not only or name in only:
            segments.append(watched(name, lambda: probe_segment(port, prompt, folder, name, kind, 0, True, counter)))
    for seg in segments:
        seg.update(segment_measured(seg))
        seg["队列"] = queue_rings(seg["涨了的队列"], plan_a)
    result.update({"固件写出来的表": firmware, "这一刻的表": [f"{word:08x}" for word in now],
                   "做法甲下面的表（推出来的）": [f"{word:08x}" for word in plan_a], "开头两个核的状态": state,
                   "末尾两个核的状态": nss_state(port, prompt, folder, "末尾-状态"), "各段": segments,
                   "只重做了点名的段": only or None,
                   "照读数是哪一种情形": None if only else plan_a_verdict(segments, QUEUE_SEGMENTS),
                   "做完以后防火墙里带记号的规则还剩几条": e4.firewall_close(port, prompt, folder, "台子")})
    result["判据"] = []


def stage_onecore(port, prompt, args, result, manifest, row):
    """乙-6、乙-8 的第 1 种：加载以前把核 0 的固件文件改名，核 1 单独启动。"""
    folder = args.output
    stage_table_setup(port, prompt, folder)
    before_table = qid2rid(port, prompt, folder, "以前-队列到环")
    before_ping = [e4.host_ping(folder, f"以前-ping-{name}", PATHS[name][1], PATHS[name][2], 100) for name in PING_PORTS]
    ask(port, prompt, folder, "核0的固件文件改名", f"mv /lib/firmware/qca-nss0.bin /lib/firmware/qca-nss0.bin{MOVED}", 15)
    since = uptime(port, prompt, folder, "以前-开机到现在的秒数")
    code, output = load_in_background(port, prompt, folder, "加载", "modprobe qcom-nss", "/lib/modules/$(uname -r)/qcom-nss.ko", 40)
    state = nss_state(port, prompt, folder, "以后-状态")
    cores = core_lines(nss_log_levels(port, prompt, folder, "以后"), since - 1)
    after_table = qid2rid(port, prompt, folder, "以后-队列到环")
    after_ping = [e4.host_ping(folder, f"以后-ping-{name}", PATHS[name][1], PATHS[name][2], 100) for name in PING_PORTS]
    result.update({"加载命令的退出码": code, "加载命令的输出": output, "两个核的状态": state, "两个核的记录": cores,
                   "核1就绪以前的表": [f"{w:08x}" for w in before_table], "核1就绪以后的表": [f"{w:08x}" for w in after_table],
                   "ping的是哪几个口": PING_PORTS, "以前的ping": before_ping, "以后的ping": after_ping,
                   "做完以后防火墙里带记号的规则还剩几条": e4.firewall_close(port, prompt, folder, "台子")})
    core0_text = "\n".join(cores[CORES[0]]["行"])
    result["判据"] = [
        {"编号": "乙-6", "看什么": "只有核 1 的固件在跑：核 1 就绪前后表完全一样，ping 都是 100 个回 100 个",
         "通过": bool(cores[CORES[1]]["就绪"]) and before_table == after_table and all(p == (100, 100) for p in before_ping + after_ping)},
        {"编号": "乙-8 固件文件不存在", "看什么": "内核记录里一行写明缺哪个文件；驱动目录下没有核 0 的设备；没有核 0 的中断那一行；表和加载以前一样",
         "通过": "cannot get firmware qca-nss0.bin" in core0_text and CORES[0] not in state["驱动目录下的设备"]
         and state["中断那一行的次数"][CORES[0]] is None and before_table == after_table}]


def stage_corezero(port, prompt, args, result, manifest, row):
    """乙-7 里“核 1 在前”的那一遍：核 1 已经就绪，把核 0 的固件文件的名字改回来，叫核 0 再探测一次。"""
    folder = args.output
    stage_table_setup(port, prompt, folder)
    ask(port, prompt, folder, "核0的固件文件改回来", f"mv /lib/firmware/qca-nss0.bin{MOVED} /lib/firmware/qca-nss0.bin", 15)
    since = uptime(port, prompt, folder, "补探测以前-开机到现在的秒数")
    code, output = load_in_background(port, prompt, folder, "补探测", f"echo {CORES[0]} > /sys/bus/platform/drivers_probe",
                                      "/lib/modules/$(uname -r)/qcom-nss.ko", 40)
    state = nss_state(port, prompt, folder, "以后-状态")
    log = nss_log_levels(port, prompt, folder, "以后")
    # 核 1 是这一次引导里早先起来的，它的行从头取；核 0 只取叫它补探测以后新写的行：没有新的行，就是内核没有探测它。
    cores = {CORES[0]: core_lines(log, since)[CORES[0]], CORES[1]: core_lines(log, 0)[CORES[1]]}
    table = qid2rid(port, prompt, folder, "以后-队列到环")
    pings = [e4.host_ping(folder, f"以后-ping-{name}", PATHS[name][1], PATHS[name][2], 100) for name in PING_PORTS]
    released = {CORE_NAMES[core]: cores[core]["就绪"]["放开的时刻"] if cores[core]["就绪"] else None for core in CORES}
    result.update({"补探测命令的退出码": code, "补探测命令的输出": output, "补探测以后核0新写的行": cores[CORES[0]]["行"],
                   "两个核的状态": state, "两个核的记录": cores, "两个核各自放开的时刻（内核记录的秒）": released,
                   "核0就绪以后的表": [f"{w:08x}" for w in table], "ping的是哪几个口": PING_PORTS, "核0就绪以后的ping": pings,
                   "做完以后防火墙里带记号的规则还剩几条": e4.firewall_close(port, prompt, folder, "台子")})
    result["判据"] = [corezero_verdict(bool(cores[CORES[0]]["行"]), released, state["驱动目录下的设备"], pings)]


def corezero_verdict(probed, released, devices, pings):
    """乙-7“核 1 在前”这一条。probed：叫核 0 补探测以后内核记录里核 0 有没有新的行。没有，就是请求没有送到内核：
    这一遍没有测成，不判通过也不判不通过。"""
    check = {"编号": "乙-7 核1在前", "看什么": "核 1 先放开、核 0 后放开，两个核都就绪；核 0 就绪以后 ping 都通"}
    if not probed:
        check["结论"] = "补探测没有执行，这一遍没有测成：叫核 0 重新探测以后，内核记录里核 0 没有新的行"
    else:
        check["通过"] = bool(all(released.values()) and released["核1"] < released["核0"] and devices == sorted(CORES)
                           and all(tuple(p) == (100, 100) for p in pings))
    return check


def stage_unbind(port, prompt, args, result, manifest, row):
    """乙-9：解绑以太网设备、再绑上、手动叫核 0 探测、试卸两个模块。"""
    folder, eth, driver = args.output, "3a000000.ethernet-switch", "/sys/bus/platform/drivers/ipq807x-eth"
    since = uptime(port, prompt, folder, "以前-开机到现在的秒数")
    ask(port, prompt, folder, "解绑以太网设备", f"echo {eth} > {driver}/unbind", 60)
    time.sleep(2)
    unbound_state = nss_state(port, prompt, folder, "解绑以后-状态")
    unbound = core_lines(nss_log_levels(port, prompt, folder, "解绑以后"), since - 1)
    middle = uptime(port, prompt, folder, "再绑以前-开机到现在的秒数")
    ask(port, prompt, folder, "再绑上以太网设备", f"echo {eth} > {driver}/bind", 60)
    e3.wait_router_link(port, prompt, folder, "再绑上以后", LINK_PORTS)
    for index, helper in enumerate(e3.COUNT_HELPERS):
        ask(port, prompt, folder, f"再绑上以后-小函数-{index}", helper, 15)
    stage_table_setup(port, prompt, folder)
    pings = [e4.host_ping(folder, f"再绑上以后-ping-{name}", PATHS[name][1], PATHS[name][2], 100) for name in PING_PORTS]
    table = qid2rid(port, prompt, folder, "再绑上以后-队列到环")
    rebound_state = nss_state(port, prompt, folder, "再绑上以后-状态")
    rebound = core_lines(nss_log_levels(port, prompt, folder, "再绑上以后"), middle - 1)
    last = uptime(port, prompt, folder, "手动探测以前-开机到现在的秒数")
    ask(port, prompt, folder, "手动叫核0探测", f"echo {CORES[0]} > /sys/bus/platform/drivers_probe; true", 30)
    time.sleep(2)
    probed = core_lines(nss_log_levels(port, prompt, folder, "手动探测以后"), last - 1)
    probed_state = nss_state(port, prompt, folder, "手动探测以后-状态")
    rmmod = [ask(port, prompt, folder, f"试卸{name}", f'rmmod {name} 2>&1; echo "退出码 $?"', 30) for name in ("qcom-nss", "ipq807x-eth")]
    text0 = "\n".join(unbound[CORES[0]]["行"])
    result.update({"解绑以后": {"状态": unbound_state, "记录": unbound}, "再绑上以后": {"状态": rebound_state, "记录": rebound,
                   "ping的是哪几个口": PING_PORTS, "ping": pings, "表": [f"{w:08x}" for w in table]},
                   "手动探测以后": {"状态": probed_state, "记录": probed}, "试卸两个模块": rmmod,
                   "做完以后防火墙里带记号的规则还剩几条": e4.firewall_close(port, prompt, folder, "台子")})
    result["判据"] = [
        {"编号": "乙-9 解绑以后", "看什么": "核 0 有“写了复位”“表已经写回并读回，开关开着”两行；核 1 没有新的行；驱动目录下只剩核 1",
         "通过": "reset written to the core" in text0 and "restored and read back, CPU port RX gate open" in text0
         and not unbound[CORES[1]]["行"] and unbound_state["驱动目录下的设备"] == [CORES[1]]},
        {"编号": "乙-9 再绑上以后", "看什么": "ping 都通；表是阶段一的值；qcom-nss 没有为核 0 新写任何一行；核 1 的设备还在",
         "通过": all(p == (100, 100) for p in pings) and table == EXPECTED_TABLE and not rebound[CORES[0]]["行"]
         and rebound_state["驱动目录下的设备"] == [CORES[1]]},
        {"编号": "乙-9 手动探测", "看什么": "内核记录里有“这次系统启动里这个核已经放开过”；驱动目录下仍然没有核 0 的设备",
         "通过": "already released in this boot" in "\n".join(probed[CORES[0]]["行"]) and CORES[0] not in probed_state["驱动目录下的设备"]},
        {"编号": "乙-9 卸模块", "看什么": "两条 rmmod 都报卸不掉", "通过": all("退出码 0" not in text for text in rmmod)}]


def stage_final(port, prompt, args, result, manifest, row):
    """最终的镜像开机以后：两个核是开机自动起来的。"""
    folder = args.output
    after = nss_state(port, prompt, folder, "状态")
    time.sleep(10)
    later = nss_state(port, prompt, folder, "十秒以后-状态")
    cores = core_lines(nss_log_levels(port, prompt, folder, "开机以后"), 0)
    result.update({"两个核的状态": after, "十秒以后两个核的状态": later, "两个核的记录": cores,
                   "表": [f"{word:08x}" for word in qid2rid(port, prompt, folder, "队列到环")]})
    result["判据"] = [firmware_checks(cores, manifest)] + ready_checks(None, after, later, cores)
    if row.get("重启以前的那一遍"):
        result["判据"].append(reboot_check(read_summary(args.work, row["重启以前的那一遍"]), result["启动号"],
                                         all(cores[core]["就绪"] for core in CORES)))


STAGES = {"prep": stage_prep, "clk": stage_clk, "gate": stage_gate, "pass": stage_pass, "tables": stage_tables, "table": stage_table,
          "load": stage_load, "queues": stage_queues, "onecore": stage_onecore, "corezero": stage_corezero, "unbind": stage_unbind,
          "final": stage_final, "vlan-check": stage_vlan_check}


def unjudged(check):
    """身份不成立的一遍里的一条判据：不判。原来判出来的“通过”拿掉，结论写明为什么不判。"""
    return {**{key: value for key, value in check.items() if key != "通过"}, "结论": "身份不成立，这一遍的判据不判"}


def router_stage(args, manifest, row):
    """做碰路由器的一遍：开头读身份，对得上才做这个阶段，结尾照这一遍预定的样子再读身份。"""
    prompt = re.compile(lab.LINUX_PROMPT.encode())
    port = lab.open_serial(args.device, args.baud, os.path.join(args.output, "串口.log"))
    port.log = MaskedLog(port.log)
    level = None
    try:
        if lab.console_is_booting(port, 0.5):
            raise RuntimeError("控制台上有启动的输出，什么都没有发")
        level = int(ask(port, prompt, args.output, "00-控制台原来的级别", "cut -f1 /proc/sys/kernel/printk", 15))
        ask(port, prompt, args.output, "00-读数期间控制台不显示内核记录", "dmesg -n 1", 15)
        define_helpers(port, prompt, args.output)
        result = {"读完": True, "第几次做": args.attempt, "这一次引导是怎样上电的": args.power,
                  "身份": {"该跑着的镜像": row["镜像"], "开头": identity(port, prompt, args.output, "开头")}}
        result["启动号"] = result["身份"]["开头"].get("引导")
        problems = identity_problems(result["身份"]["开头"], manifest, row, "开头")
        planned = {boot["名字"]: boot["上电"] for boot in manifest["各次引导"]}.get(row.get("引导"))
        if planned in (COLD, WARM) and args.power != planned:
            problems.append(f"清单里这一次引导排的是{planned}，这一次报的是“{args.power}”")
        mismatch = power_problem(read_boot_records(args.work), result["启动号"], args.power)
        if mismatch:
            problems.append(mismatch)
        if problems:
            # 开头就对不上：这个阶段不做，路由器上什么都没有改。
            result.update({"读完": False, "原因": "开头的身份对不上：" + "；".join(problems)})
            result["身份"]["不成立的原因"] = problems
            return result
        STAGES[row["阶段"]](port, prompt, args, result, manifest, row)
        result["身份"]["结尾"] = identity(port, prompt, args.output, "结尾")
        problems = identity_problems(result["身份"]["结尾"], manifest, row, "结尾")
        if result["身份"]["结尾"].get("引导") != result["启动号"]:
            problems.append("开头和结尾不是同一次引导")
        result["身份"]["不成立的原因"] = problems
        if problems:
            result["判据"] = [unjudged(check) for check in result.get("判据", [])]
    finally:
        if level is not None:
            lab.serial_command(port, f"dmesg -n {level}", prompt, 15)
        lab.close_serial(port)
    return result


# ───────────────────────── 不碰路由器的：放在一起判、汇总、自测 ─────────────────────────

def summary_path(work, name):
    """一遍最后一次做的摘要。没有返回 None。"""
    folder = os.path.join(work, "读数")
    found = sorted((int(hit.group(1) or 1), path) for path in (os.listdir(folder) if os.path.isdir(folder) else [])
                   for hit in [re.fullmatch(rf"结果-{re.escape(name)}(?:-第(\d+)次)?\.json", path)] if hit)
    return os.path.join(folder, found[-1][1]) if found else None


def read_summary(work, name):
    path = summary_path(work, name)
    if not path:
        return None
    with open(path) as file:
        return json.load(file)


def segment_gaps(segment):
    """一段流量对账的每一处差的帧数。"""
    return dict(segment.get("账") or {})


def judge_pair(before, after, plan):
    """一次引导里“以前”“以后”两遍：连通、队列和表、对账、每一段的速率变化。plan 是正式采用的做法（"甲"或者"乙"）。

    两遍的启动号不一样，就不是同一次引导：不比，返回原因。"""
    if not before.get("启动号") or before.get("启动号") != after.get("启动号"):
        return {"没有比成": "两遍的启动号不一样，不是同一次引导", "速率": {}, "判据": []}
    old = {seg["名字"]: seg for seg in before["各段"]}
    table_before = [int(word, 16) for word in before["开头的表"]]
    table_after = [int(word, 16) for word in after["末尾的表"]]
    rates, accounts_of, rows = {}, {}, []
    for seg in after["各段"]:
        base = old.get(seg["名字"])
        if seg["种类"] in ("tcp", "转发"):
            rates[seg["名字"]] = (rate_change(base["收的一端每秒"], seg["收的一端每秒"], seg["设定的秒数"]) if base
                                else {"变化": None, "原因": "以前那一遍没有这一段"})
        accounts_of[seg["名字"]] = accounts_verdict(segment_gaps(base) if base else {}, segment_gaps(seg))
        grown = {int(queue): rise for queue, rise in seg["涨了的队列"].items()}
        rows += [{"哪一段": seg["名字"], **row} for row in queue_rings(grown, table_after)]
    checks = []
    if plan == "甲":
        wrong = [row for row in rows if not row["是主机的环"]]
        table_ok = (table_after[2] == table_before[2] and table_after[38:] == table_before[38:]
                    and not any(table_after[3:16]) and not any(table_after[18:38]))
        checks.append({"编号": "乙-4 队列（做法甲）", "看什么": "涨了的每一条队列进的都是主机的收包环", "通过": not wrong, "进了别的环的": wrong})
        checks.append({"编号": "乙-4 表（做法甲）", "看什么": "第 2 字和第 38 到 63 字和加载以前一样；第 3 到 15、18 到 37 字是 0", "通过": table_ok,
                       "第0、1、16、17字": [after["末尾的表"][index] for index in (0, 1, 16, 17)]})
    else:
        checks.append({"编号": "乙-4 表（做法乙）", "看什么": "表 64 个字和加载以前完全一样", "通过": table_after == table_before})
    kinds = {kind: sorted(f"{name}：{place}" for name, verdict in accounts_of.items() for place, value in verdict.items() if value == kind)
             for kind in ("对不上", "基线自己就对不上", "没有读全")}
    account = {"编号": "乙-4 对账", "看什么": "以后那一遍每一处差的帧数不超过 64", **kinds}
    if kinds["没有读全"]:
        account["结论"] = "没有读全"
    elif kinds["基线自己就对不上"] and not kinds["对不上"]:
        account["结论"] = "基线自己就对不上：分不清是不是固件造成的"
    else:
        account["通过"] = not kinds["对不上"]
    checks.append(account)
    return {"速率": rates, "对账": accounts_of, "涨了的队列": rows, "判据": checks}


def unsound(summary):
    """一遍的摘要里身份不成立的原因（开头或者结尾对不上清单里预定的样子）。成立返回空。"""
    return (summary.get("身份") or {}).get("不成立的原因") or []


def tally_checks(pairs, names, planned):
    """各次引导同一条判据的结果拢成一条。规定的次数都比成了、都通过，才是通过；有一次没有通过就是不通过；
    别的情形（没有比成、没有读全、基线自己就对不上）不给“通过”，照原话写在结论里。"""
    table, judged = {}, 0
    for name, pair in zip(names, pairs):
        if not pair or "没有比成" in pair:
            continue
        judged += 1
        for check in pair["判据"]:
            outcome = {True: "通过", False: "没有通过"}.get(check.get("通过"), check.get("结论"))
            table.setdefault(check["编号"], {}).setdefault(outcome, []).append(name)
    checks = []
    for number, outcomes in table.items():
        check = {"编号": number + "（各次引导合起来）", "看什么": f"规定的 {planned} 次引导每一次的这一条", "各种结果的引导": outcomes,
                 "比成了的引导有几次": judged}
        others = sorted(outcome for outcome in outcomes if outcome not in ("通过", "没有通过"))
        if outcomes.get("没有通过"):
            check["通过"] = False
        elif judged < planned:
            check["结论"] = "没有测全"
        elif others:
            check["结论"] = "；".join(others)
        else:
            check.update({"通过": True, "结论": "测全且每一次都通过"})
        checks.append(check)
    if not table:
        checks.append({"编号": "乙-4（各次引导合起来）", "看什么": f"规定的 {planned} 次引导", "结论": "没有测全", "比成了的引导有几次": 0})
    return checks


def boot_kinds(manifest, work, names):
    """清单里点名的各遍各自实际是怎样上电的（从摘要里取），没有摘要的是 None。"""
    return [(read_summary(work, name) or {}).get("这一次引导是怎样上电的") for name in names]


def control_changes(work, pair):
    """没有固件的一组对照（同一次引导里连着做的两遍）每一段的变化。两遍都没有摘要返回 None（这一组没有做）；
    有摘要但是不是同一次引导、或者身份不成立，返回 {}（这一组没有比成）。"""
    before, after = read_summary(work, pair[0]), read_summary(work, pair[1])
    if before is None and after is None:
        return None
    if before is None or after is None or before.get("启动号") != after.get("启动号") or unsound(before) or unsound(after):
        return {}
    old = {seg["名字"]: seg for seg in before["各段"]}
    return {seg["名字"]: rate_change(old[seg["名字"]]["收的一端每秒"], seg["收的一端每秒"], seg["设定的秒数"])
            for seg in after["各段"] if seg["种类"] in ("tcp", "转发") and seg["名字"] in old}


def planned_kinds(manifest, names):
    """清单里这几遍各自所在的那一次引导排的是哪一种上电。"""
    boots = {boot["名字"]: boot["上电"] for boot in manifest.get("各次引导", [])}
    rows = {row["名字"]: row.get("引导") for row in manifest.get("各遍", [])}
    return [boots.get(rows.get(name)) for name in names]


def stage_judge(manifest, row, work):
    """把清单里点名的几遍放在一起判：每一次引导的“以前”“以后”，和没有固件的对照。规定几次就要几次，缺的列出来。

    速率照两种引导分开判（清单里这一次引导排的是哪一种，就归哪一组）；起始的两组对照和追加的对照里比成了的一起用。"""
    plan, pairs, missing = row["做法"], [], []
    planned = planned_kinds(manifest, [second for _first, second in row["各次引导"]])
    for (first, second), kind in zip(row["各次引导"], planned):
        before, after = read_summary(work, first), read_summary(work, second)
        if before is None or after is None:
            missing.append([first, second])
            pairs.append(None)
            continue
        pair = {"以前": first, "以后": second, "启动号": after.get("启动号"), "怎样上电的": after.get("这一次引导是怎样上电的")}
        if unsound(before) or unsound(after):
            pair.update({"没有比成": "身份不成立：" + "；".join(unsound(before) + unsound(after)), "速率": {}, "判据": []})
        elif pair["怎样上电的"] != kind:
            pair.update({"没有比成": f"清单里这一次引导排的是{kind}，摘要里记的是{pair['怎样上电的']}", "速率": {}, "判据": []})
        else:
            pair.update(judge_pair(before, after, plan))
        if "没有比成" in pair:
            missing.append([first, second])
        pairs.append(pair)
    base = [control_changes(work, pair) or {} for pair in row.get("对照", [])]
    missing += [list(pair) for pair, control in zip(row.get("对照", []), base) if not control]
    extra, extra_failed = [], []
    for pair in row.get("追加的对照", []):
        control = control_changes(work, pair)
        if control:
            extra.append(control)
        elif control is not None:
            extra_failed.append(list(pair))
    names = [name for name, kind, _rest in SEGMENT_PLAN if kind in ("tcp", "转发")]
    rate, checks = {}, tally_checks(pairs, [second for _first, second in row["各次引导"]], len(row["各次引导"]))
    for name in names:
        rate[name] = {}
        for kind in (COLD, WARM):
            members = [pair for pair, wanted in zip(pairs, planned) if wanted == kind]
            if not members:
                continue
            changes = [pair["速率"].get(name) if pair and "没有比成" not in pair else None for pair in members]
            good_extra = [control[name] for control in extra if control.get(name) and control[name]["变化"] is not None]
            rate[name][kind] = group_verdict(changes, [control.get(name) for control in base], good_extra, len(members))
        checks.append(rate_check(name, rate[name]))
    boot_ids = [pair["启动号"] for pair in pairs if pair]
    kinds = [pair["怎样上电的"] if pair else None for pair in pairs]
    more = sorted({f"{name}：{kind}的那一组" for name, groups in rate.items() for kind, group in groups.items()
                   if group["结论"] == MORE_CONTROLS})
    return {"读完": True, "做法": plan, "没有比成的": missing, "各次引导": pairs, "起始的对照": base, "追加的对照里比成了的": extra,
            "追加的对照里没有比成的": extra_failed, "速率的结论": rate, "要追加对照的": more,
            "各次引导的启动号都不一样": len(set(boot_ids)) == len(boot_ids),
            "断电上电以后的有几次": kinds.count(COLD), "不断电重启以后的有几次": kinds.count(WARM), "判据": checks}


def stage_judge_scan(manifest, row, work):
    """甲-3：把 10 次引导每根中断的读数放在一起，两个核各判。缺哪一次列出来，不拿剩下的几次判。"""
    boots, missing = {name: [] for name in CORE_NAMES.values()}, []
    kinds = boot_kinds(manifest, work, row["各次引导"])
    for name in row["各次引导"]:
        summary = read_summary(work, name)
        usable = summary is not None and not unsound(summary)
        if not usable or not all((summary.get("这一次引导") or {}).get(core) for core in boots):
            missing.append(name)
        for core in boots:
            boots[core].append(((summary or {}).get("这一次引导") or {}).get(core) if usable else None)
    verdicts = {core: scan_verdict(readings, kinds, len(row["各次引导"])) for core, readings in boots.items()}
    return {"读完": True, "没有读数的引导": missing, "每一次是怎样上电的": kinds, "每个核": verdicts, "每一次引导": boots,
            "判据": [{"编号": "甲-3", "看什么": f"{core}：等哪一根中断线", "结论": verdict["结论"],
                    **({"通过": True} if verdict["结论"] == "足以认线" else {})} for core, verdict in verdicts.items()]
            + [{"编号": "甲-3 号码", "看什么": f"{core}：头一次通知到的时候，两个处理函数的号码写好了没有（只报数，决定设计里"
                "“就绪以后第二步马上可以用通信环”这句话成不成立）", "结论": verdict["号码的结论"]}
               for core, verdict in verdicts.items() if "号码的结论" in verdict]}


def stage_judge_tables(manifest, row, work):
    """甲-6：每一次引导里固件启动以前、以后各读的那些表，列出变了的每一项。两遍要是同一次引导。"""
    boots, missing = [], []
    for first, second in row["各次引导"]:
        before, after = read_summary(work, first), read_summary(work, second)
        if before is None or after is None or before.get("启动号") != after.get("启动号") or unsound(before) or unsound(after):
            missing.append([first, second])
            continue
        changed = [{"表": name, "第几项": index, "以前": [f"{w:08x}" for w in old], "以后": [f"{w:08x}" for w in new]}
                   for name, rows in before["表"].items() for index, (old, new) in enumerate(zip(rows, after["表"][name])) if old != new]
        digests = [name for name, value in before["摘要值"].items() if after["摘要值"][name] != value]
        boots.append({"以前": first, "以后": second, "整表读回的表里变了的项": changed, "只取摘要值的表里变了的": digests})
    return {"读完": True, "没有比成的": missing, "各次引导": boots, "该有几次": len(row["各次引导"]), "判据": []}


def stage_judge_boots(manifest, row, work):
    """甲-4：数各次引导里两个核起没起来，和每一次加载以前 0x68010 的值。两种引导分开列。"""
    boots, missing = [], []
    for name in row["各次引导"]:
        summary = read_summary(work, name)
        if summary is None or unsound(summary):
            missing.append(name)
            continue
        ready = {CORE_NAMES[core]: bool(summary["两个核的记录"][core]["就绪"]) for core in CORES}
        boots.append({"名字": name, "怎样上电的": summary.get("这一次引导是怎样上电的"), "启动号": summary.get("启动号"),
                      "加载以前的0x68010": summary.get("加载以前的0x68010"), "就绪": ready,
                      "放开到就绪的微秒": {CORE_NAMES[core]: (summary["两个核的记录"][core]["就绪"] or {}).get("放开到就绪的微秒") for core in CORES},
                      "开关关了多少微秒": (summary["两个核的记录"][CORES[0]]["就绪"] or {}).get("开关关了多少微秒"),
                      "放开的时刻（内核记录的秒）": {CORE_NAMES[core]: (summary["两个核的记录"][core]["就绪"] or {}).get("放开的时刻")
                                         for core in CORES},
                      "每10毫秒ping-wan": summary.get("每10毫秒ping-wan")})
    failed = [boot["名字"] for boot in boots if not all(boot["就绪"].values())]
    kinds = [boot["怎样上电的"] for boot in boots]
    half = len(row["各次引导"]) // 2
    complete = not missing and len(boots) == len(row["各次引导"]) and kinds.count(COLD) == half and kinds.count(WARM) == half \
        and len({boot["启动号"] for boot in boots}) == len(boots)
    check = {"编号": "甲-4", "看什么": "四条复位线分四次写，每一次引导两个核都就绪",
             "有核没有起来的引导": {kind: [boot["名字"] for boot in boots if boot["怎样上电的"] == kind and boot["名字"] in failed]
                           for kind in (COLD, WARM)}}
    if complete:
        check["通过"] = not failed
    else:
        check["结论"] = "没有测全"
    order = normal_order_check([boot["放开的时刻（内核记录的秒）"] for boot in boots], complete)
    return {"读完": True, "没有读数的引导": missing, "断电上电以后的有几次": kinds.count(COLD), "不断电重启以后的有几次": kinds.count(WARM),
            "各次引导": boots, "有核没有起来的引导": failed, "判据": [check, order]}


def normal_order_check(released, complete):
    """乙-7“核 0 在前”这一半：正常加载的各次引导里，照内核记录两个核各自放开的时刻，是不是每一次都是核 0 先放开。
    released 一次引导一项 {"核0": 秒, "核1": 秒}；complete 是规定的次数做全了没有。"""
    check = {"编号": "乙-7 核0在前", "看什么": "正常加载的每一次引导里，照内核记录核 0 先放开、核 1 后放开，两个核都就绪",
             "核0先放开的有几次": sum(1 for item in released if all(item.values()) and item["核0"] < item["核1"]),
             "核1先放开的有几次": sum(1 for item in released if all(item.values()) and item["核1"] < item["核0"]),
             "没有读到放开的时刻的有几次": sum(1 for item in released if not all(item.values()))}
    if not complete or check["没有读到放开的时刻的有几次"]:
        check["结论"] = "没有测全"
    else:
        check["通过"] = check["核0先放开的有几次"] == len(released)
    return check


def queues_verdict(attempts, wanted):
    """决定-008 的测量，把同一遍各次做的放在一起判（设计决定-008“第 2 处”的三种情形）。

    attempts：照先后的各次，每一次是 [{"名字", "量成了", "队列": queue_rings 的结果}]（重做的那几次只有点名的几段）。
    一段里量成了的各次才当证据。一条不进主机的环的队列，要在同一段量成了的两次里都涨，才算核准；
    只涨过一次、同一段又量成了一次而它没有再涨：分不清，不算“没有流量进”，也不算核准；只量成过一次：这一段要照原样再做一次。"""
    measured = {name: [] for name in wanted}
    for number, segments in enumerate(attempts, 1):
        for segment in segments:
            if segment["量成了"] and segment["名字"] in measured:
                measured[segment["名字"]].append({row["队列"]: row for row in segment["队列"]})
    lacking = [name for name in wanted if not measured[name]]
    confirmed, again, gone = [], [], []
    for name in wanted:
        risky = sorted({queue for run in measured[name] for queue, row in run.items() if not row["是主机的环"]})
        for queue in risky:
            times = sum(queue in run for run in measured[name])
            ring = next(run[queue]["进的环"] for run in measured[name] if queue in run)
            entry = {"哪一段": name, "队列": queue, "进的环": ring, "量成了几次": len(measured[name]), "其中这条队列涨了几次": times}
            (confirmed if times >= 2 else again if len(measured[name]) < 2 else gone).append(entry)
    if confirmed:
        verdict = "有流量确实进了做法甲下没有主机缓冲区的环：核准了流量、队列和环"
    elif again or lacking:
        verdict = "还不能定：有的段没有量成，或者有的队列只涨过一次、这一段还没有照原样再做"
    elif gone:
        verdict = "分不清：有队列涨过一次、进的不是主机的环，照原样再做时没有再涨"
    else:
        verdict = f"{len(wanted)} 段都量成了，没有流量进做法甲下不是主机的环"
    return {"情形": verdict, "核准了的": confirmed, "要照原样再做一次的": again, "再做时没有再涨的": gone, "没有量成的段": lacking}


def stage_judge_queues(manifest, row, work):
    """甲-5：把 Q-队列 这一遍各次做的摘要放在一起判。身份不成立的那一次不拿来判。"""
    attempts, used, dropped = [], [], []
    for attempt in attempts_of(work, row["那一遍"]):
        with open(os.path.join(work, "读数", f"结果-{row['那一遍']}" + ("" if attempt == 1 else f"-第{attempt}次") + ".json")) as file:
            summary = json.load(file)
        if unsound(summary):
            dropped.append(attempt)
            continue
        attempts.append(summary["各段"])
        used.append(attempt)
    verdict = queues_verdict(attempts, QUEUE_SEGMENTS)
    return {"读完": True, "用了哪几次的摘要": used, "身份不成立没有用的": dropped, **verdict,
            "判据": [{"编号": "甲-5", "看什么": "固件跑着时帧进哪些队列、这些队列在做法甲下进哪个环", "结论": verdict["情形"]}]}


JUDGES = {"judge": None, "judge-timed": stage_judge_timed, "judge-scan": stage_judge_scan, "judge-tables": stage_judge_tables, "judge-boots": stage_judge_boots,
          "judge-queues": stage_judge_queues}


def run_boot(args, manifest):
    """一次引导里清单排的各遍，照先后一遍一遍做（各起一次这份脚本）。有一遍没有读完就停在那里。

    --attempt、--power 原样传给每一遍：整次引导重做的时候，这一次引导里的每一遍都是同一次重做。"""
    done = []
    for row in manifest["各遍"]:
        if row.get("引导") != args.boot:
            continue
        argv = [sys.executable, "-B", os.path.abspath(__file__), "--row", row["名字"], "--work", args.host_work, "--manifest", args.manifest,
                "--device", args.device, "--attempt", str(args.attempt)] + (["--power", args.power] if args.power else []) \
            + (["--trial"] if args.trial else [])
        code = subprocess.run(argv, capture_output=True, text=True)
        last = (code.stdout.strip().split("\n") or [""])[-1]
        try:
            outcome = json.loads(last)
        except ValueError:
            outcome = {"读完": False, "原因": masked((code.stderr or code.stdout)[-300:])}
        done.append({"名字": row["名字"], **{key: outcome.get(key) for key in ("读完", "原因", "身份不成立的原因", "没有通过的判据", "没有判的判据")}})
        if not outcome.get("读完"):
            break
    wanted = [row["名字"] for row in manifest["各遍"] if row.get("引导") == args.boot]
    return {"引导": args.boot, "第几次做": args.attempt, "怎样上电的": args.power, "该做的": wanted, "做了的": done,
            "读完": len(done) == len(wanted) and all(item["读完"] for item in done)}


def attempts_of(work, name):
    """一遍一共有哪几次的摘要（第几次的号）。"""
    folder = os.path.join(work, "读数")
    return sorted(int(hit.group(1) or 1) for path in (os.listdir(folder) if os.path.isdir(folder) else [])
                  for hit in [re.fullmatch(rf"结果-{re.escape(name)}(?:-第(\d+)次)?\.json", path)] if hit)


def merge(manifest, work):
    """照清单查每一遍：有没有摘要、用的是第几次、身份成不成立、每条判据。缺什么都列出来，不拿有的当全部。"""
    rows, missing, doubtful, optional = [], [], [], []
    for row in manifest["各遍"]:
        summary = read_summary(work, row["名字"])
        if summary is None:
            # 清单里标着“可选”的遍（追加的对照）没有做不算缺，单独列。
            (optional if row.get("可选") else missing).append(row["名字"])
            continue
        if unsound(summary):
            doubtful.append(row["名字"])
        attempts, earlier = attempts_of(work, row["名字"]), {}
        for attempt in attempts[:-1]:
            # 早先各次的摘要原样带上：重做不盖掉早先读到的（决定-008 的测量里“照原样再做一次”要两次放在一起看）。
            with open(os.path.join(work, "读数", f"结果-{row['名字']}" + ("" if attempt == 1 else f"-第{attempt}次") + ".json")) as file:
                earlier[f"第{attempt}次"] = json.load(file)
        rows.append({"名字": row["名字"], "阶段": row["阶段"], "引导": row.get("引导"), "有哪几次的摘要": attempts,
                     "摘要": summary, "早先各次的摘要": earlier})
    boots = []
    for boot in manifest["各次引导"]:
        mine = [item for item in rows if item["引导"] == boot["名字"]]
        ids = sorted({item["摘要"].get("启动号") for item in mine if item["摘要"].get("启动号")})
        boots.append({"名字": boot["名字"], "清单里排的": boot["上电"], "实际报的": sorted({item["摘要"].get("这一次引导是怎样上电的") or "没有报"
                                                                           for item in mine}),
                      "启动号": ids, "各遍是同一次引导": len(ids) <= 1,
                      "各遍用的是第几次做的": sorted({item["摘要"].get("第几次做") for item in mine if item["摘要"].get("第几次做")}),
                      "该做的遍数": sum(row.get("引导") == boot["名字"] for row in manifest["各遍"]), "有摘要的遍数": len(mine)})
    return {"代号": "E-0009", "清单里一共几遍": len(manifest["各遍"]), "有摘要的": len(rows), "没有摘要的": missing, "没有做的可选的遍": optional,
            "身份不成立的": doubtful, "一次引导里各遍不是同一次引导的": [boot["名字"] for boot in boots if not boot["各遍是同一次引导"]],
            "各遍的说明": manifest.get("各遍的说明", []), "各次引导": boots, "每一遍": rows}


NM_BRIDGE, NM_ITEMS = "br-lan", ("ipv4.method", "ipv4.addresses", "ipv6.method")


def host_state():
    """主机有线网络这一刻的样子，都换过地址：NetworkManager 的设备和连接、br-lan 这个连接的三项设置、地址和路由。"""
    def run(argv):
        return masked(subprocess.run(argv, capture_output=True, text=True).stdout).strip().split("\n")
    settings = dict(line.split(":", 1) for line in run(["nmcli", "-t", "-f", ",".join(NM_ITEMS), "connection", "show", NM_BRIDGE])
                    if ":" in line)
    bridge = os.path.exists("/sys/class/net/br-lan")
    return {"设备": run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"]),
            "连接": run(["nmcli", "-t", "-f", "NAME,TYPE,AUTOCONNECT,DEVICE", "connection", "show"]),
            "br-lan这个连接的三项": settings, "地址": run(["ip", "-br", "-4", "addr"]), "路由": run(["ip", "-4", "route"]),
            "有br-lan这个设备": bridge, "br-lan的成员": sorted(os.listdir("/sys/class/net/br-lan/brif")) if bridge else [],
            "默认路由": run(["ip", "-4", "route", "show", "default"])}


def host_begin(work):
    """开工，不碰路由器。先把收工要改回去的每一样原样记下来，然后才把主机的 br-lan 改成固定用测试地址。

    br-lan 归 NetworkManager 管，等不到地址就会被它删掉；改成固定的地址它才留得住。"""
    saved, folder = os.path.join(work, "主机-开工以前.json"), os.path.join(work, "主机-开工")
    os.makedirs(folder)
    before = host_state()
    with open(saved, "x") as file:
        json.dump(before, file, ensure_ascii=False, indent=1)
    with open(os.path.join(work, "主机br-lan-开工以前.txt"), "x") as file:
        file.write(e3.bridge_snapshot())
    steps = {"改设置": host(["sudo", "-n", "nmcli", "connection", "modify", NM_BRIDGE, "ipv4.method", "manual",
                          "ipv4.addresses", f"{e4.BRIDGE_ADDRESS}/24", "ipv6.method", "disabled"], folder, "改设置")[0],
             "连上": host(["sudo", "-n", "nmcli", "connection", "up", NM_BRIDGE], folder, "连上", timeout=120)[0]}
    # 桥刚建出来的头三十秒不转发（生成树在听、在学），等过去。
    time.sleep(40)
    after = host_state()
    held = after["有br-lan这个设备"] and e3.bridge_address_present() and "eno1" in after["br-lan的成员"]
    return {"读完": True, "阶段": "主机开工", "开工以前": before, "改了以后": after, "每一步的退出码": steps,
            "默认路由没有变": before["默认路由"] == after["默认路由"],
            "判据": [{"编号": "开工", "看什么": "主机的 br-lan 在、带着测试地址、eno1 在桥里；默认路由没有变",
                    "通过": bool(held) and not any(steps.values()) and before["默认路由"] == after["默认路由"]}]}


def host_end(work):
    """收工，不碰路由器。只照开工时记下的那一份把 br-lan 这个连接改回去；开工时桥在，就让它回到在的样子。回读、逐项比。"""
    saved = os.path.join(work, "主机-开工以前.json")
    if not os.path.exists(saved):
        return {"读完": False, "原因": "没有开工时记下的那一份：这一次没有做过主机开工"}
    folder = os.path.join(work, "主机-收工")
    number = 1
    while os.path.exists(folder + ("" if number == 1 else f"-第{number}次")):
        number += 1
    folder += "" if number == 1 else f"-第{number}次"
    os.makedirs(folder)
    with open(saved) as file:
        before = json.load(file)
    steps = {}
    if os.path.exists(os.path.join(work, NET_POINTER)):
        steps["撤测试地址"] = 0 if tftp_address(work, folder, "restore") else 1
    argv = ["sudo", "-n", "nmcli", "connection", "modify", NM_BRIDGE]
    for item in NM_ITEMS:
        argv += [item, before["br-lan这个连接的三项"].get(item, "")]
    steps["改回去"] = host(argv, folder, "改回去")[0]
    steps["断开"] = host(["sudo", "-n", "nmcli", "connection", "down", NM_BRIDGE], folder, "断开", timeout=120)[0]
    if before["有br-lan这个设备"]:
        # 开工时桥在（NetworkManager 正拿它取地址）：再连一次让它回到那个样子；它取不到地址，这条命令不会报成功。
        steps["再连上"] = host(["sudo", "-n", "nmcli", "--wait", "10", "connection", "up", NM_BRIDGE], folder, "再连上", timeout=60)[0]
    time.sleep(3)
    after = host_state()
    # br-lan 和 eno1 在 NetworkManager 里的状态自己会来回变（它建出桥、取不到地址就删掉、过一阵再建），不拿来判，只照实记。
    def steady(lines):
        return [line for line in lines if not line.startswith(("br-lan:", "eno1:"))]
    same = {key: before[key] == after[key] for key in ("br-lan这个连接的三项", "连接", "默认路由")}
    same["别的各块网卡在 NetworkManager 里的状态"] = steady(before["设备"]) == steady(after["设备"])
    drifting = {key: [before[key], after[key]] for key in ("有br-lan这个设备", "br-lan的成员")}
    drifting["br-lan和eno1在NetworkManager里的状态"] = [[line for line in state["设备"] if line.startswith(("br-lan:", "eno1:"))]
                                                 for state in (before, after)]
    result = {"读完": True, "阶段": "主机收工", "开工以前": before, "收工以后": after, "每一步的退出码": steps, "逐项和开工以前一样": same,
              "自己会变的几样（开工以前、收工以后）": drifting, "测试地址还在": e3.bridge_address_present(),
              "判据": [{"编号": "收工", "看什么": "br-lan 这个连接的三项、连接的名单、默认路由、别的各块网卡在 NetworkManager 里的状态，都和开工以前一样；测试地址不在了",
                      "通过": all(same.values()) and not e3.bridge_address_present()}]}
    with open(os.path.join(folder, "收工.json"), "x") as file:
        json.dump(result, file, ensure_ascii=False, indent=1)
    return result


NET_POINTER, BOOT_RECORDS = "主机网络-现在的状态文件.txt", "引导记录.json"
HOW_REBOOT, HOW_WAIT, HOW_POWER = "不断电重启", "等着", "断电上电"
HOW_UNCONFIRMED = "断电上电（这一遍没有确认到断电）"
HOW_EXTRA_RESET = "断电上电（上电以后引导程序又执行过 reset）"
POWER_HOLD = 5.0


def link_states():
    """主机上接着路由器三个口的三块网卡各自连没连着：1、0；读不到（网卡没有启用）是 None。"""
    states = {}
    for nic in HOST_NIC.values():
        try:
            with open(f"/sys/class/net/{nic}/carrier") as file:
                states[NIC_LABEL[nic]] = int(file.read())
        except (OSError, ValueError):
            states[NIC_LABEL[nic]] = None
    return states


def power_cut(samples, hold=POWER_HOLD):
    """照先后的一串读数 [(时刻, {网卡: 1、0 或者 None})] 里，路由器是哪一刻断的电。

    看的是头一次读数里连着的那几块网卡：它们一起断着、连着断了 hold 秒以上，这一段开始的时刻就是断电的时刻。
    没有这样的一段返回 None。不断电的重启里，线只断一下就回来，不够 hold 秒，不算。"""
    if not samples:
        return None
    watched = [name for name, state in samples[0][1].items() if state == 1]
    if not watched:
        return None
    start = None
    for moment, states in samples:
        if all(states.get(name) == 0 for name in watched):
            start = moment if start is None else start
            if moment - start >= hold:
                return start
        else:
            start = None
    return None


def power_problem(records, boot_id, claimed):
    """一遍读数报的“这一次引导是怎样上电的”，对不对得上引导记录里这个启动号的那一次引导。对得上返回 None。

    报“断电上电以后”的，记录里这一次引导必须是照断电上电的办法做的、带着线断开的时刻；
    报“不断电重启以后”的，记录里必须是在控制台上发重启做的。没有确认到断电的那一次引导，两种都不算。
    记录里没有这个启动号：这一次引导不是经引导命令做的。"""
    record = (records or {}).get(boot_id)
    if record is None:
        return "引导记录里没有这个启动号：这一次引导不是经读数脚本的引导命令做的"
    if record.get("怎样引导") == HOW_UNCONFIRMED:
        return "引导记录里这一次引导没有确认到断电：不算断电上电以后的引导，也不算不断电重启以后的引导"
    if record.get("怎样引导") == HOW_EXTRA_RESET:
        return "引导记录里这一次引导在上电以后引导程序又执行过 reset：不算断电上电以后的引导，也不算不断电重启以后的引导"
    wanted = {COLD: HOW_POWER, WARM: HOW_REBOOT}[claimed]
    if record.get("怎样引导") != wanted:
        return f"这一遍报的是{claimed}，引导记录里这一次引导是用“{record.get('怎样引导')}”的办法做的"
    if claimed == COLD and not (record.get("断电") or {}).get("线都断开的时刻"):
        return "这一遍报的是断电上电以后，引导记录里没有线断开的时刻"
    return None


def read_boot_records(work):
    path = os.path.join(work, BOOT_RECORDS)
    if not os.path.exists(path):
        return {}
    with open(path) as file:
        return json.load(file)


def tftp_address(work, folder, action):
    """给主机接 lan2、lan3 的两块网卡加上（apply）或者撤掉（restore）测试地址，用的是项目的 脚本/test-network.py。

    加地址时的状态文件每一次是新的，名字记在工作文件夹的一个小文件里；撤的时候照这个小文件找。成了返回 True。"""
    script, pointer = os.path.join(HERE, "..", "..", "脚本", "test-network.py"), os.path.join(work, NET_POINTER)
    if action == "apply":
        number = 1
        while os.path.exists(os.path.join(work, f"主机网络-第{number}次.json")):
            number += 1
        state = os.path.join(work, f"主机网络-第{number}次.json")
        code, _ = host(["sudo", "-n", sys.executable, "-B", script, "apply", "--state", state,
                        "--left-interface", "eno2", "--left-address", f"{e3.ENO2_ADDRESS}/24",
                        "--right-interface", e4.USB, "--right-address", f"{e3.USB_ADDRESS}/24"], folder, "加测试地址", timeout=120)
        if code == 0:
            with open(pointer, "x") as file:
                file.write(state)
        return code == 0
    with open(pointer) as file:
        state = file.read().strip()
    with open(state) as file:
        steps = json.load(file)["steps"]
    if all(step.get("undone") for step in steps if step.get("done")):
        # 这一份状态已经整份撤过了（上一次撤完以后没有来得及清记录）：只清记录。
        os.remove(pointer)
        return True
    code, _ = host(["sudo", "-n", sys.executable, "-B", script, "restore", "--state", state], folder, "撤测试地址", timeout=120)
    if code == 0:
        os.remove(pointer)
    return code == 0


def start_boot_child(args, how, limit, folder, number=1):
    """起项目的引导脚本（经这份脚本的 --ram-boot，串口记录换过地址再落盘）。它的标准输出、标准错误各写进一个文件。
    number 是这一次引导里第几回起它（串口设备中途断开又接上时要重新起）。"""
    tail = "" if number == 1 else f"-第{number}回"
    output = open(os.path.join(folder, f"引导脚本的标准输出{tail}.txt"), "x")
    errors = open(os.path.join(folder, f"引导脚本的标准错误{tail}.txt"), "x")
    return subprocess.Popen(["sudo", "-n", sys.executable, "-B", os.path.abspath(__file__), "--ram-boot", "--image", args.boot_image,
                             "--interface", "USB网卡", "--start", "reboot" if how == HOW_REBOOT else "waiting", "--serial", args.device,
                             "--timeout", str(limit), "--ssh", f"root@{e3.ROUTER_LAN}", e3.ENO2_ADDRESS, "eno2",
                             "--output", os.path.join(folder, "引导" + tail)], stdout=output, stderr=errors, stdin=subprocess.DEVNULL)


def child_outcome(folder, number):
    """引导脚本第 number 回的结果（标准输出最后一行的 JSON，换过地址）；读不出来返回 {"error": ...}。"""
    tail = "" if number == 1 else f"-第{number}回"
    output = file_text(os.path.join(folder, f"引导脚本的标准输出{tail}.txt"))
    try:
        return json.loads(masked((output.strip().split("\n") or [""])[-1]))
    except ValueError:
        return {"error": "引导脚本没有给出结果：" + masked(file_text(os.path.join(folder, f"引导脚本的标准错误{tail}.txt")))[-300:]}


def serve_then_address(args, how, limit, folder, host_work, number):
    """照次序把取镜像的这一头备好：撤掉留着的测试地址，起引导脚本（文件服务），等它在听，再加地址。
    返回（引导脚本的进程，没有做成的原因）；做成时原因是 None。"""
    if os.path.exists(os.path.join(host_work, NET_POINTER)) and not tftp_address(host_work, folder, "restore"):
        return None, "留着的测试地址没有撤成，没有往下做"
    child = start_boot_child(args, how, limit, folder, number)
    errors_path = os.path.join(folder, "引导脚本的标准错误" + ("" if number == 1 else f"-第{number}回") + ".txt")
    while child.poll() is None and "tftp_ready" not in file_text(errors_path):
        time.sleep(0.2)
    if child.poll() is not None:
        return None, "文件服务没有起来：" + str(child_outcome(folder, number).get("error"))
    if not tftp_address(host_work, folder, "apply"):
        stop_boot_child(child)
        return None, "文件服务在听了，测试地址没有加成"
    return child, None


def stop_boot_child(child):
    """边界：把引导脚本停掉（它是用 sudo 起的，信号发给 sudo 下面的那个进程；它自己会把文件服务收掉）。"""
    subprocess.run(["sudo", "-n", "pkill", "-TERM", "-P", str(child.pid)], check=False)
    child.wait(timeout=60)


def file_text(path):
    """读一个文件的全文；还没有这个文件返回空字。"""
    if not os.path.exists(path):
        return ""
    with open(path, errors="replace") as file:
        return file.read()


def prompt_in_log(text):
    """串口记录里有没有路由器回的 Linux 提示符（记录里每一行末尾带着回车符）。"""
    return bool(re.search(r"^root@[^\n]*# ?\r?$", text, re.M))


def readiness(folder, child):
    """通知用户断电以前要核过的三样，各是 True 或者 False：文件服务在听、串口读得到、自动截停的程序在跑。

    文件服务在听：提供镜像的地址上 69 端口有 dnsmasq 在听。串口读得到：引导脚本存的串口记录里有路由器回的提示符
    （它隔 10 秒往控制台发一次回车，所以最多等 60 秒）。自动截停的程序在跑：引导脚本的进程还在。"""
    sockets = subprocess.run(["sudo", "-n", "ss", "-H", "-lunp", "sport = :69"], capture_output=True, text=True).stdout
    listening = f"{e3.USB_ADDRESS}:69" in sockets and "dnsmasq" in sockets
    log, prompt, until = os.path.join(folder, "引导", "serial.log"), False, time.time() + 60
    while not prompt and time.time() < until and child.poll() is None:
        text = subprocess.run(["sudo", "-n", "cat", log], capture_output=True, text=True, errors="replace").stdout
        prompt = prompt_in_log(text)
        time.sleep(0 if prompt else 2)
    return {"文件服务在听": listening, "串口读得到": prompt, "自动截停的程序在跑": child.poll() is None}


def boot_image(args):
    """把一份镜像引导进路由器的内存，三种办法（--how）：

      不断电重启  路由器的 Linux 开着：在它的控制台上发一次 reboot。
      等着        路由器停在引导程序里、或者不出声（开工时遇到才用）：只等它来取镜像，最多等 --wait 秒。文件服务在听、
                  自动截停的程序在跑，核过以后在标准错误上打印 ready_for_power_cycle；路由器要断电上电才会再来取的时候，
                  这以后才可以请用户断电再上电。这样的引导只拿来把路由器救回来，不算数。
      断电上电    由用户亲手断电、再上电，分两次通知，用户不负责计时。这条命令先把文件服务、串口、自动截停备好并核过，
                  在标准错误上打印 ready_for_power_off；这时才可以发第一次通知，请用户断电。然后它只看主机三块网卡的线：
                  通知以前连着的每一根线一起断开满 5 秒，是断电的证据，它打印 power_off_seen；这时才可以发第二次通知，
                  请用户上电。它不往控制台上发任何让路由器重启的东西。下面三种都不算断电上电以后的引导：
                  做成了引导却没有看到断电的证据（记“没有确认到断电”）；上电以后引导程序又执行过 reset；引导没有做成。
                  主机上的串口设备中途断开又接上时（上电的一瞬间遇到过），它把地址撤掉、等设备回来、重新起文件服务和
                  自动截停、再加地址，接着等；断开过几回记进结果。

    次序都是：先把留着的测试地址撤掉，文件就位、文件服务在听（脚本/boot-ram.py 打印 tftp_ready），最后才加地址。
    做成以后把这一次引导记进 工作文件夹/引导记录.json（启动号、怎样引导的、线断开和回来的时刻），读数的各遍照它核。"""
    work, folder, how, host_work = args.work, args.output, args.how, args.host_work
    os.makedirs(folder)
    result = {"读完": False, "怎样引导": how, "镜像的sha256": file_digest(args.boot_image, "sha256"), "引导脚本的结果": {}}
    limit, number, started = (600 if how == HOW_REBOOT else args.wait), 1, time.time()
    child, reason = serve_then_address(args, how, limit, folder, host_work, number)
    if child is None:
        return {**result, "原因": reason}
    samples, cut, back, reattached = [], None, None, []
    if how == HOW_WAIT:
        # 路由器不出声的时候串口上读不到它的回话，这里只核得到文件服务在听、引导脚本（守着串口的自动截停）在跑。
        sockets = subprocess.run(["sudo", "-n", "ss", "-H", "-lunp", "sport = :69"], capture_output=True, text=True).stdout
        result["通知以前核过的两样"] = {"文件服务在听": f"{e3.USB_ADDRESS}:69" in sockets and "dnsmasq" in sockets,
                                 "自动截停的程序在跑": child.poll() is None}
        print("ready_for_power_cycle " + json.dumps(result["通知以前核过的两样"], ensure_ascii=False), file=sys.stderr, flush=True)
    if how == HOW_POWER:
        result["通知以前核过的三样"] = readiness(folder, child)
        samples.append((time.time(), link_states()))
        watched = sorted(name for name, state in samples[0][1].items() if state == 1)
        result["断电"] = {"通知以前连着的线": watched, "线都断开的时刻": None, "线回来的时刻": None, "线断着的秒数": None}
        if not all(result["通知以前核过的三样"].values()) or not watched:
            stop_boot_child(child)
            return {**result, "原因": "通知以前要核的没有都核过，没有发可以通知的记号：" + json.dumps(
                result["通知以前核过的三样"], ensure_ascii=False) + ("" if watched else "；三块网卡没有一块的线连着")}
        print("ready_for_power_off " + json.dumps(result["通知以前核过的三样"], ensure_ascii=False), file=sys.stderr, flush=True)
    while True:
        time.sleep(0.5)
        if how == HOW_POWER:
            states = link_states()
            if cut is None:
                samples.append((time.time(), states))
                del samples[1:-int(POWER_HOLD * 2 + 4)]
                cut = power_cut(samples, POWER_HOLD)
                if cut is not None:
                    print("power_off_seen " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(cut)), file=sys.stderr, flush=True)
            elif back is None and 1 in states.values():
                back = time.time()
        if child.poll() is None:
            continue
        outcome = child_outcome(folder, number)
        lost_serial = "end of file" in str(outcome.get("error")) or "No such device" in str(outcome.get("error"))
        if how != HOW_POWER or not lost_serial or len(reattached) >= 3 or time.time() - started > limit:
            break
        # 主机上的串口设备断开了：引导脚本退出，文件服务跟着停。地址先撤，等设备回来，重新备好，接着等。
        reattached.append(time.strftime("%Y-%m-%d %H:%M:%S"))
        until = time.time() + 30
        while not os.path.exists(args.device) and time.time() < until:
            time.sleep(0.2)
        number += 1
        child, reason = serve_then_address(args, how, max(60, int(limit - (time.time() - started))), folder, host_work, number)
        if child is None:
            result["串口设备断开又接上的时刻"] = reattached
            return {**result, "原因": "串口设备断开以后没有重新备好：" + reason}
    resets = [index for index in range(1, number + 1) if "uboot_reset_sent" in (child_outcome(folder, index).get("milestones") or {})]
    result["引导脚本的结果"] = {key: outcome.get(key) for key in ("stage", "milestones", "image_bytes", "transferred_bytes", "served_by_dnsmasq",
                                                                 "previous_boot_id", "boot_id", "kernel", "root_fs", "ssh_boot_id", "identity_reads", "error")}
    result.update({"串口设备断开又接上的时刻": reattached, "引导程序执行过reset": bool(resets)})
    booted = child.returncode == 0 and bool(outcome.get("boot_id"))
    if how == HOW_POWER:
        stamp = lambda moment: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment)) if moment else None
        result["断电"].update({"线都断开的时刻": stamp(cut), "线回来的时刻": stamp(back),
                             "线断着的秒数": round(back - cut, 1) if cut and back else None})
        if cut is None:
            # 没有观察到断电的证据。说的是没有观察到，不是用户没有断电。
            result["怎样引导"] = HOW_UNCONFIRMED
            result["原因"] = "这一遍没有确认到断电：通知以前连着的线没有一起断开满 5 秒" + ("" if booted else "；引导也没有做成")
        elif resets and booted:
            result["怎样引导"] = HOW_EXTRA_RESET
            result["原因"] = "上电以后引导程序又执行过 reset（自动截停的程序在它的提示符上发的），多了一次不断电的重启：这一次不算断电上电以后的引导"
    result["读完"] = booted and result["怎样引导"] == how
    if booted:
        records = read_boot_records(work)
        records[outcome["boot_id"]] = {"怎样引导": result["怎样引导"], "镜像的sha256": result["镜像的sha256"], "断电": result.get("断电"),
                                       "串口设备断开又接上的时刻": reattached, "引导程序执行过reset": bool(resets),
                                       "启动号读了几回": outcome.get("identity_reads"), "记下的时刻": time.strftime("%Y-%m-%d %H:%M:%S"), "输出在": os.path.basename(folder)}
        with open(os.path.join(work, BOOT_RECORDS), "w") as file:
            json.dump(records, file, ensure_ascii=False, indent=1)
    else:
        if "原因" not in result:
            result["原因"] = "引导没有做成：" + str(outcome.get("error"))
        # 引导没有做成：文件服务已经退出，提供镜像的地址不许留在主机上（路由器来问、有人答、却取不到文件，它就不再出声）。
        result["引导没有做成以后测试地址撤掉了"] = (tftp_address(host_work, folder, "restore")
                                    if os.path.exists(os.path.join(host_work, NET_POINTER)) else True)
    return result


IDENTITY_READS, BOOT_ID_SHAPE = 5, re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def read_identity_again(original, quiet, port, result):
    """项目的引导脚本等控制台安静满 quiet 秒就在串口上读启动号、内核版本、根文件系统。内核正好在这一刻打印一行时
    （遇到过 wan 口连上的那一行），读回来的几行会错位，或者命令被打断。读回来的不是启动号的样子、或者命令没有做完，
    就等控制台再安静满 quiet 秒重读，最多读 IDENTITY_READS 回；读了几回记进结果的 identity_reads。
    引导算不算做成仍然由项目的引导脚本自己判（启动号变了、字节数、文件服务的记录、内存文件系统、ssh 读到的启动号一样）。"""
    for count in range(1, IDENTITY_READS + 1):
        error = original(port, result)
        result["identity_reads"] = count
        if error is None and BOOT_ID_SHAPE.fullmatch(result["boot_id"] or "") and result["root_fs"]:
            return None
        error = error or "identity lines are not a boot_id, a kernel release and a root filesystem"
        result["boot_id"] = result["kernel"] = result["root_fs"] = None
        quiet_since = time.monotonic()
        until = quiet_since + 20
        while time.monotonic() < until and time.monotonic() - quiet_since < quiet:
            if lab.read_serial(port, 0.2):
                quiet_since = time.monotonic()
    return error


def ram_boot(argv):
    """用项目的 脚本/boot-ram.py 做一次内存引导，参数原样交给它。只多做一件事：它存的串口记录一行一行换掉
    地址样式的字再落盘（引导程序一启动就会把网口的硬件地址打印出来）；读启动号的那一步读回来的不成样子时重读
    （read_identity_again）。"""
    opened = lab.open_serial

    def open_masked(device, baud, log_path=None):
        port = opened(device, baud, log_path)
        if port.log:
            port.log = MaskedLog(port.log)
        return port

    lab.open_serial = open_masked
    # 命令行里用“USB网卡”代那块网卡：它的名字里带着地址的数字，不许出现在对话和记录里。
    argv = [e4.USB if item == "USB网卡" else item for item in argv]
    path = os.path.join(HERE, "..", "..", "脚本", "boot-ram.py")
    spec = importlib.util.spec_from_file_location("boot_ram", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read_once = module.read_identity
    module.read_identity = lambda port, result: read_identity_again(read_once, module.QUIET_SECONDS, port, result)
    sys.argv = [path] + argv
    return module.main()


def self_test():
    """报告第 1.8 节的表，一行一样，拿正式用的判定、汇总的函数过。返回 {"都对": 真假, "不对的": [...]}。"""
    wrong = []

    def expect(name, got, want):
        if got != want:
            wrong.append({"哪一样": name, "得到": got, "应该是": want})

    def seconds(rate, count=60, skip=(), other=None):
        """每秒 rate 兆的记录；other 是 {第几秒: 另一个速率}。"""
        return [{"开始": index, "结束": index + 1, "字节": (other or {}).get(index, rate) * 125000}
                for index in range(count) if index not in skip]

    # 速率：比两遍各秒的中位数。
    expect("速率-一样", rate_change(seconds(900), seconds(900), 60)["变化"], 0.0)
    expect("速率-整段低", rate_change(seconds(900), seconds(600), 60)["变化"], round(-1 / 3, 5))
    expect("速率-基线有 3 秒掉到 300，以后稳在 700：盖不住整段掉速",
           rate_change(seconds(900, other={10: 300, 20: 300, 30: 300}), seconds(700), 60)["变化"], round(-2 / 9, 5))
    expect("速率-以后有 3 秒掉到 300：几秒的抖动不算退步",
           rate_change(seconds(900), seconds(900, other={10: 300, 20: 300, 30: 300}), 60)["变化"], 0.0)
    expect("速率-以后那一遍缺一秒", rate_change(seconds(900), seconds(900, skip=(30,)), 60)["变化"], None)
    expect("速率-以前那一遍没有记录", rate_change(None, seconds(900), 60)["变化"], None)
    expect("速率-只在开头 5 秒低，不在比的那一段里",
           rate_change(seconds(900), seconds(900, other={i: 100 for i in range(5)}), 60)["变化"], 0.0)

    def change(value):
        return {"变化": value}

    def group(boots, controls):
        """一组 10 次引导的变化和几组对照的变化（头两组是起始的）交给正式的判法。"""
        return group_verdict([change(value) for value in boots], [change(controls[0]), change(controls[1])],
                             [change(value) for value in controls[2:]])
    quiet, nine = [-0.01, 0.01], [-0.5] * 9 + [0.005]
    expect("一组 10 次每一次都掉一半，两组对照", group([-0.5] * 10, quiet)["结论"], "负面：持续的退步")
    expect("一组 10 次都在正负百分之一以内", group([0.005, -0.005, 0.008, -0.008, 0, 0.003, -0.002, 0.006, -0.009, 0.001], quiet)["结论"],
           "没有持续的退步")
    expect("9 次掉一半、1 次正常，两组对照", group(nine, quiet)["结论"], "分不清：要追加对照")
    expect("追加第三组对照（负百分之一）：用三组判，不写没有测全", (group(nine, quiet + [-0.01])["结论"], group(nine, quiet + [-0.01])["用了几组对照"]),
           ("负面：持续的退步", 3))
    dropped = group(nine, quiet + [-0.6])
    expect("追加的第三组对照自己掉了六成：分不清，不判通过", (dropped["结论"], dropped["放开最低的一组对照以后偏低的是第几次"]),
           ("分不清：要追加对照", list(range(1, 10))))
    expect("再追加一组正常的（四组，一组掉了六成）：还要追加", group(nine, quiet + [-0.6, 0.0])["结论"], "分不清：要追加对照")
    final = group(nine, quiet + [-0.6, 0.0, 0.005])
    expect("五组对照、其中一组掉了六成：分不清是不是固件造成的，不通过也不判负面",
           (final["结论"].split("：")[0], final["最低的那一组对照的变化"], len(final["放开最低的一组对照以后偏低的是第几次"])),
           ("分不清是不是固件造成的", -0.6, 9))
    expect("正负百分之三来回，6 次是负的、3 次比两组对照都低",
           group([-0.03, -0.02, -0.025, -0.005, -0.004, -0.006, 0.01, 0.02, 0.03, 0.015], quiet)["结论"], "没有持续的退步")
    one = group([-0.5, 0.004, -0.003, 0.002, 0.006, -0.001, 0.003, 0.001, 0.005, 0.002], quiet)
    expect("只有 1 次掉一半：不判负面，这 1 次列出来", (one["结论"], one["偏低的是第几次"], one["偏低的各掉了多少"]), ("没有持续的退步", [1], [-0.5]))
    expect("10 次都只低百分之一，对照是负百分之二和负百分之一", group([-0.01] * 10, [-0.02, -0.01])["结论"], "没有持续的退步")
    six = group([-0.5] * 6 + [0.004, 0.002, 0.006, 0.001], quiet)
    expect("6 次掉一半：判不成负面，6 次照实列出", (six["结论"], len(six["偏低的是第几次"])), ("没有持续的退步", 6))
    expect("7 次略低（负千分之五）、对照正负百分之一：正常的起伏不判成退步", group([-0.005] * 7 + [0.005] * 3, quiet)["结论"], "没有持续的退步")
    expect("8 次掉一半，两组对照：要追加；四组对照：负面", (group([-0.5] * 8 + [0.004, 0.002], quiet)["结论"],
                                         group([-0.5] * 8 + [0.004, 0.002], quiet + [0.0, 0.005])["结论"]),
           ("分不清：要追加对照", "负面：持续的退步"))
    expect("一组里有一次没有比成", group_verdict([change(-0.1)] * 9 + [change(None)], [change(0.0), change(0.01)], [])["没有比成的引导"], [10])
    expect("一组只有 9 次引导", group_verdict([change(-0.1)] * 9, [change(0.0), change(0.01)], [])["没有比成的引导"], [10])
    expect("起始的对照只有一组", group_verdict([change(0.0)] * 10, [change(0.0), None], [change(0.01)])["结论"], "没有测全")
    both = rate_check("主机往wan发", {COLD: group([-0.5] * 10, quiet), WARM: group([0.0] * 10, quiet)})
    expect("断电上电以后的一组退步、不断电重启以后的正常：不通过，写明是哪一组", (both["通过"], both["结论"]),
           (False, "负面：断电上电以后的那一组持续的退步"))
    other = rate_check("主机往wan发", {COLD: group([0.0] * 10, quiet), WARM: group([-0.5] * 10, quiet)})
    expect("反过来：不断电重启以后的一组退步", other["结论"], "负面：不断电重启以后的那一组持续的退步")
    unclear = rate_check("主机往wan发", {COLD: final, WARM: group([0.0] * 10, quiet)})
    expect("有一组分不清：不给通过", ("通过" in unclear, unclear["结论"].startswith("断电上电以后的那一组：分不清是不是固件造成的")), (False, True))

    # 决定-008 的测量：固件写出来的表，做法甲只换第 2 字。
    firmware = [0] * 38 + [0xFFFFFFFF] * 26
    firmware[0], firmware[1], firmware[16], firmware[17] = 0x33330000, 0x00001111, 0x22222222, 0x22222222
    plan_a = table_as_plan_a(firmware, 0xFFFFFEDC)
    expect("16号队列进12号环", ring_of(plan_a, 16), 12)
    expect("22号队列进15号环", ring_of(plan_a, 22), 15)
    expect("4号队列进3号环", ring_of(plan_a, 4), 3)
    expect("130号队列进2号环", ring_of(plan_a, 130), 2)
    expect("24号队列进0号环", ring_of(plan_a, 24), 0)

    def flow(**change_these):
        """一段量得好好的流量；change_these 改其中几栏。"""
        base = {"发的一端做完": True, "收的一端在": True, "发的一端发了": 5000000, "收的一端收到": 4990000,
                "队列涨的合计": 4000000, "队列丢的合计": 990020, "各口MAC收到的合计": 4990050, "读全": True, "核和模块没有变": True}
        base.update(change_these)
        return base
    expect("过载：发了 500 万帧，路由器的口收到 499 万，队列涨的加丢的对得上", segment_measured(flow())["量成了"], True)
    expect("过载：发的程序没有起来，零星报文让队列涨了 30",
           segment_measured(flow(**{"发的一端做完": False, "发的一端发了": 0, "收的一端收到": 30, "队列涨的合计": 30, "队列丢的合计": 0,
                                    "各口MAC收到的合计": 30}))["量成了"], False)
    expect("路由器的口只收到一半", segment_measured(flow(**{"收的一端收到": 2500000}))["量成了"], False)
    expect("队列涨的只有进来的一半", segment_measured(flow(**{"队列涨的合计": 1500000}))["量成了"], False)
    expect("一段做完以后少了一个核", segment_measured(flow(**{"核和模块没有变": False}))["量成了"], False)
    expect("少读了一个数", segment_measured(flow(**{"读全": False, "各口MAC收到的合计": None}))["量成了"], False)
    safe = [{"名字": name, "量成了": True, "队列": queue_rings({16: 5, 19: 7}, plan_a)} for name in QUEUE_SEGMENTS]
    expect("一共 20 段", len(QUEUE_SEGMENTS), 20)
    expect("20 段都量成了都进主机的环", plan_a_verdict(safe, QUEUE_SEGMENTS)["情形"], "20 段都量成了，涨了的队列在做法甲下都进主机的环")
    no_lan3 = [segment for segment in safe if segment["名字"] != "ping-lan3"]
    expect("lan3 那一段没有做：不能定做法甲", plan_a_verdict(no_lan3, QUEUE_SEGMENTS),
           {"情形": "少了段或者有的段没有量成：不能定做法甲", "队列": [], "没有做的段": ["ping-lan3"], "没有量成的段": []})
    risky = safe[:-1] + [{"名字": "多播", "量成了": True, "队列": queue_rings({16: 5, 8: 3}, plan_a)}]
    expect("有一条进固件的环", plan_a_verdict(risky, QUEUE_SEGMENTS)["队列"],
           [{"哪一段": "多播", "队列": 8, "涨了": 3, "进的环": 1, "是主机的环": False}])
    void = safe[:-1] + [{"名字": "多播", "量成了": False, "队列": queue_rings({8: 3}, plan_a)}]
    expect("没有量成的一段不当证据", plan_a_verdict(void, QUEUE_SEGMENTS)["情形"], "少了段或者有的段没有量成：不能定做法甲")
    expect("两端对得上", ends_match(2000, 1995), True)
    expect("收的一端少了一成", ends_match(2000, 1800), False)
    expect("一头没有读到", ends_match(None, 5), None)
    expect("一个都没有发", ends_match(0, 0), False)

    # 对账。
    expect("差 10 帧", accounts_verdict({"甲": 3}, {"甲": 10}), {"甲": "对得上"})
    expect("差 5000 帧，以前不差", accounts_verdict({"甲": 3}, {"甲": 5000}), {"甲": "对不上"})
    expect("以前就差", accounts_verdict({"甲": 4000}, {"甲": 5000}), {"甲": "基线自己就对不上"})
    expect("少读了一个数", accounts_verdict({"甲": 3}, {"甲": None}), {"甲": "没有读全"})

    def book(lan2_rx, wan_rx, rings, lan2_tx=0, wan_tx=0):
        """只填对账用得到的几栏的一组账。"""
        def stats(rx, tx):
            return {"rx_unicast": rx, "rx_multicast": 0, "rx_broadcast": 0, "tx_unicast": tx, "tx_multicast": 0, "tx_broadcast": 0,
                    "tx_pause": 0, "ppe_queue0_drop": 0, **{f"rx_ring{i}_packets": rings // 4 for i in range(4)}}
        return {"口": {"lan2": stats(lan2_rx, lan2_tx), "lan3": stats(0, 0), "wan": stats(wan_rx, wan_tx)},
                "发包环": {"lan2": {0: lan2_tx // 2, 1: lan2_tx - lan2_tx // 2}, "lan3": {0: 0, 1: 0},
                        "wan": {0: wan_tx, 1: 0, 2: 0, 3: 0}},
                "队列": [0] * QUEUE_COUNT, "队列丢的": [0] * QDROP_QUEUES,
                "主机": {"eno2": {"tx_packets": lan2_rx, "rx_packets": lan2_tx, "rx_missed_errors": 0, "rx_dropped": 0},
                       "USB网卡": {"tx_packets": 0, "rx_packets": 0, "rx_missed_errors": 0, "rx_dropped": 0},
                       "eno1": {"tx_packets": wan_rx, "rx_packets": wan_tx, "rx_missed_errors": 0, "rx_dropped": 0}}}
    forward = accounts(book(0, 0, 0), book(1000000, 500000, 1500000, lan2_tx=500000, wan_tx=1000000))
    expect("转发：lan2 收 100 万、wan 另收 50 万确认，四个收包环合计 150 万：进主机的全部对得上", forward["进主机的全部"], 0)
    expect("转发：每一处都不差", sorted(set(forward.values())), [0])
    partial = book(10, 0, 8)
    partial["口"]["wan"].pop("rx_unicast")
    expect("少读了一个口的计数：没有读全", accounts(book(0, 0, 0), partial)["进主机的全部"], None)
    expect("lan2 两条发包环各收到 50 万帧，MAC 发出去 100 万帧：对得上", forward["主机放进lan2的发包环的"], 0)
    no_rings = book(1000000, 500000, 1500000, lan2_tx=500000, wan_tx=1000000)
    no_rings["发包环"]["wan"] = None
    expect("wan 的每队列统计没有读出来：这一处没有读全，不拿别的数顶替", accounts(book(0, 0, 0), no_rings)["主机放进wan的发包环的"], None)
    stats_text = ("口 lan2 5\n口 lan3 6\n口 wan 8\n" + json.dumps(
        [{"ifindex": 5, "queue-id": 0, "queue-type": "tx", "tx-packets": 7, "tx-stop": 0, "tx-wake": 0},
         {"ifindex": 5, "queue-id": 1, "queue-type": "tx", "tx-packets": 9}, {"ifindex": 5, "queue-id": 0, "queue-type": "rx"},
         {"ifindex": 8, "queue-id": 0, "queue-type": "tx", "tx-packets": 3}]))
    real_private = ("NIC statistics:\n     rx_unicast: 2710\n     tx_unicast: 1347\n     rx_bad_bytes: 0\n     tx_collisions: 0\n"
                    "     rx_ring0_packets: 28\n     rx_ring1_packets: 1322\n     rx_ring2_packets: 4637\n     rx_ring3_packets: 2\n"
                    "     ppe_queue0_drop: 0\n     stats_read_late: 0\n")
    standard = json.dumps([{"ifname": "lan2", "eth-mac": {"MulticastFramesReceivedOK": 12, "BroadcastFramesReceivedOK": 5,
                                                         "MulticastFramesXmittedOK": 7, "BroadcastFramesXmittedOK": 3, "OctetsReceivedOK": 99}}])
    pauses = json.dumps([{"ifname": "lan2", "autonegotiate": True, "statistics": {"tx_pause_frames": 4, "rx_pause_frames": 0}}])
    whole = parse_port_stats(real_private + "==标准\n" + standard + "\n==暂停帧\n" + pauses)
    expect("口的计数：私有项里只有单播，组播、广播、暂停帧从标准统计里取",
           {key: whole.get(key) for key in ("rx_unicast", "rx_multicast", "rx_broadcast", "tx_unicast", "tx_multicast", "tx_broadcast",
                                            "rx_pause", "tx_pause", "rx_ring2_packets")},
           {"rx_unicast": 2710, "rx_multicast": 12, "rx_broadcast": 5, "tx_unicast": 1347, "tx_multicast": 7, "tx_broadcast": 3,
            "rx_pause": 0, "tx_pause": 4, "rx_ring2_packets": 4637})
    only_private = parse_port_stats(real_private + "==标准\nethtool: bad command line argument(s)\n==暂停帧\n")
    expect("口的计数：标准统计读不出来时没有组播、广播这几样", ("rx_multicast" in only_private, only_private["rx_unicast"]), (False, 2710))
    expect("只有私有项的口（试跑时实际读到的样子）：对账这一处没有读全，不当成 0",
           mac_rise({"口": {"lan2": only_private}}, {"口": {"lan2": only_private}}, "lan2", "rx"), None)
    expect("每队列统计：lan2 两条齐了读得出；lan3 没有；wan 只有一条，算没有读全",
           parse_queue_stats(stats_text), {"lan2": {0: 7, 1: 9}, "lan3": None, "wan": None})

    def queue_rows(counts):
        """counts：{口的 ifindex: 这个口有几条发送队列}。照路由器上 ynl 实际打印的样子造。"""
        return "口 lan2 5\n口 lan3 6\n口 wan 8\n" + json.dumps(
            [{"ifindex": index, "queue-id": queue, "queue-type": "tx", "tx-packets": 10 * index + queue}
             for index, count in counts.items() for queue in range(count)] + [{"ifindex": 5, "queue-id": 0, "queue-type": "rx"}])
    expect("每队列统计：lan2、lan3 各两条，wan 四条，都读得出",
           parse_queue_stats(queue_rows({5: 2, 6: 2, 8: 4})), {"lan2": {0: 50, 1: 51}, "lan3": {0: 60, 1: 61}, "wan": {0: 80, 1: 81, 2: 82, 3: 83}})
    expect("每队列统计：wan 少一条、lan2 多一条，这两个口算没有读全",
           parse_queue_stats(queue_rows({5: 3, 6: 2, 8: 3})), {"lan2": None, "lan3": {0: 60, 1: 61}, "wan": None})

    def sender(ran):
        report = {"end": {"sum_sent": {"bytes": 1, "retransmits": 0}, "sum_received": {"bytes": 1}}}
        if ran is not None:
            report["end"]["sum_sent"]["seconds"] = ran
        return report
    expect("测速：60 秒的，发的一端实际跑了 60.03 秒，算跑完", flow_reading(sender(60.03), 60, True)["跑完"], True)
    expect("测速：60 秒的，发的一端实际跑了 59 秒，算跑完", flow_reading(sender(59.0), 60, True)["跑完"], True)
    expect("测速：60 秒的，发的一端只跑了 41.7 秒，不算跑完", flow_reading(sender(41.7), 60, True)["跑完"], False)
    expect("测速：30 秒的，发的一端跑了 29.2 秒算跑完，28.9 秒不算",
           (flow_reading(sender(29.2), 30, True)["跑完"], flow_reading(sender(28.9), 30, True)["跑完"]), (True, False))
    expect("测速：发的一端没有报时长，不算跑完", flow_reading(sender(None), 60, True)["跑完"], False)

    # 补探测的那一行真的拿 shell 跑一遍：设备名要进命令自己写的那个文件，存输出的文件里不许有它。
    with tempfile.TemporaryDirectory() as scratch:
        target, out, rc = (os.path.join(scratch, name) for name in ("drivers_probe", "out", "rc"))
        subprocess.run(["sh", "-c", background_line(f"echo 39000000.nss > {target}", out, rc) + " wait"], check=False)
        expect("后台执行的那一行：命令自己带“> 文件”时，写进去的是那个文件",
               (file_text(target), file_text(out), file_text(rc)), ("39000000.nss\n", "", "0\n"))
    right_order = {"核0": 345.2, "核1": 340.3}
    ok_pings = [(100, 100)] * 3
    expect("核 1 在前：补探测以后核 0 没有新的行，是没有测成，不判通过也不判不通过",
           ("通过" in corezero_verdict(False, {"核0": None, "核1": 340.3}, [CORES[1]], ok_pings),
            corezero_verdict(False, {"核0": None, "核1": 340.3}, [CORES[1]], ok_pings).get("结论", "").startswith("补探测没有执行，这一遍没有测成")), (False, True))
    expect("核 1 在前：核 0 补探测以后就绪，核 1 先放开", corezero_verdict(True, right_order, sorted(CORES), ok_pings).get("通过"), True)
    expect("核 1 在前：探测了但是核 0 没有就绪，不通过", corezero_verdict(True, {"核0": None, "核1": 340.3}, [CORES[1]], ok_pings).get("通过"), False)
    expect("核 1 在前：两个核都就绪但是 ping 丢了", corezero_verdict(True, right_order, sorted(CORES), [(100, 100), (100, 97), (100, 100)]).get("通过"), False)
    usual = [{"核0": 933.115384 + n, "核1": 933.149503 + n} for n in range(20)]
    expect("核 0 在前：20 次都是核 0 先放开", normal_order_check(usual, True).get("通过"), True)
    expect("核 0 在前：有一次核 1 先放开", normal_order_check(usual[:19] + [{"核0": 9.2, "核1": 9.1}], True).get("通过"), False)
    expect("核 0 在前：有一次没有读到放开的时刻", normal_order_check(usual[:19] + [{"核0": None, "核1": 9.1}], True).get("结论"), "没有测全")
    expect("核 0 在前：次数没有做全", normal_order_check(usual[:18], False).get("结论"), "没有测全")
    # 下面几句照正式的驱动和测量模块的格式串、内核 %#x 的打印法写（0 打印成 0x0）。
    expect("核不执行：正式驱动实际打印的那一句认得出", NO_RUN_LINE in "firmware not up after 5000 ms: the magic is 0x0, no interrupt came", True)
    early = ("exp: start taken for failed as the firmware said it was up, qid2rid read 0, host entry 00000000 "
             "last written entry 22222222")
    expect("刚通知时失败：读得到返回码和表的第 2、17 字", early_fail_reading("<3> " + early), {"读表的返回码": 0, "第2字": "00000000", "第17字": "22222222"})
    expect("刚通知时失败：读表返回了错误", early_fail_reading(early.replace("read 0,", "read -5,"))["读表的返回码"], -5)
    expect("刚通知时失败：内核记录里没有那一行", early_fail_reading("reset written to the core"), None)
    made_up = ":".join(["02"] + ["00"] * 4 + ["2a"])
    expect("地址解析：学到了的读得出，没有学到的是 None",
           (neighbor_address(f"192.168.1.1 dev eno2 lladdr {made_up} REACHABLE") == made_up, neighbor_address("192.168.1.1 dev eno2  FAILED")),
           (True, None))
    with tempfile.TemporaryDirectory() as work:
        run = os.path.join(work, "读数", "T-失败")
        os.makedirs(run)
        with open(os.path.join(work, "读数", "结果-T-失败.json"), "w") as file:
            file.write("{}")
        lines = "\n".join(f"{0xb5a000 + 4 * index:06x}: {word:08x}" for index, word in enumerate(EXPECTED_TABLE)) + "\n"
        for label, text in (("头一次", lines), ("隔1秒", lines.replace("fffffedc", "00000000"))):
            with open(os.path.join(run, f"写了复位以后{label}读的队列到环.txt"), "w") as file:
                file.write(text)
        judged = stage_judge_timed({}, {"各遍": ["T-失败"]}, work)
        expect("从原始文件补判：头一次是阶段一的值，隔 1 秒的被改了，隔 60 秒的没有文件",
               [check.get("通过", check.get("结论")) for check in judged["判据"]], [True, False, "没有读到"])
    expect("故障确实触发了没有", (triggered_check("刚通知时失败", True).get("通过"), triggered_check("刚通知时失败", False).get("结论")[:5]), (True, "没有量到："))
    expect("停核前后的中断：没有那一行，两条都是没有量到", [c.get("结论", "")[:5] for c in stop_checks(None)], ["没有量到："] * 2)
    expect("停核前后的中断：停核以前没有在涨，“不再来”写没有量到",
           [("通过" in c, c.get("结论", "")[:5]) for c in stop_checks([0, 0])], [(False, "对照不成立"), (False, "没有量到：")])
    expect("停核前后的中断：以前在涨、以后不涨", [c.get("通过") for c in stop_checks([1000, 0])], [True, True])
    expect("停核前后的中断：以前在涨、以后还在涨", [c.get("通过") for c in stop_checks([1000, 37])], [True, False])
    expect("工具没有传上去时的输出：三个口都读不出来", parse_queue_stats("口 lan2 5\n口 lan3 6\n口 wan 8\n-ash: python3: not found"),
           {"lan2": None, "lan3": None, "wan": None})

    def ping(where, got=100):
        return {"种类": "ping", "口": where, "名字": f"ping-{where}", "发了": 100, "回了": got, "跑完": True}
    expect("三个口都通", connectivity([ping("lan2"), ping("lan3"), ping("wan")], None)["通过"], True)
    two_ports = connectivity([ping("lan2"), ping("wan")], None)
    expect("lan3 没有做：没有测全", (two_ports.get("结论"), two_ports["没有做的口"], "通过" in two_ports), ("没有测全", ["lan3"], False))
    expect("lan3 没有做：另两个口各记通", two_ports["三个口"], {"lan2": "通", "wan": "通"})
    expect("有一个口不通", connectivity([ping("lan2"), ping("lan3", 97), ping("wan")], None)["通过"], False)

    # 认线：三样里没有号码；号码和头一次通知的先后单独记。
    def line(index, reset, count, magic, numbers, first=31264):
        return {"第几根": index, "复位里的次数": reset, "放开以后的次数": count, "头一次到时的标记": magic,
                "头一次到时的两个号码": numbers, "头几次的微秒": [first + 2 * step for step in range(min(count, 8))]}

    def boot(lines, core="核0", end=None, written=10000):
        """end 是 5 秒以后读到的两个号码（默认是这个核该有的）；written 是号码变成该有的两个数的时刻，-1 是没有出现。"""
        return scan_one_boot({"核": {"两个号码": end or EXPECTED_NUMBERS[core], "末了的标记": MAGIC,
                                    "号码变成这个核该有的两个数的微秒": written}, "线": lines}, core)
    kinds = [COLD, WARM] * 5
    only = boot([line(0, 0, 40, MAGIC, [56, 57])] + [line(i, 0, 0, 0, [0, 0]) for i in range(1, 10)])
    expect("核0：只有第 0 根有三样", (scan_verdict([only] * 10, kinds)["结论"], scan_verdict([only] * 10, kinds)["认出来的线"]), ("足以认线", 0))
    expect("号码在头一次通知以前写好", only["号码"]["和头一次通知的先后"], "先于头一次通知")
    seen0 = boot([line(0, 0, 2489, MAGIC, [0, 0], first=31264)], written=175429)
    expect("试跑时核 0 实际读到的样子：第 0 根有三样；号码 175429 微秒才写好，晚于 31264 微秒的头一次通知",
           (seen0["有三样的线"], seen0["号码"]["和头一次通知的先后"]), ([0], "晚于头一次通知"))
    seen1 = boot([line(0, 0, 2503, MAGIC, [0, 0], first=3802)], "核1", end=[0, 0], written=-1)
    expect("试跑时核 1 实际读到的样子：第 0 根有三样；号码 5 秒里没有出现",
           (seen1["有三样的线"], seen1["号码"]["和头一次通知的先后"], seen1["号码"]["末了读到的"]), ([0], "5 秒里没有出现", [0, 0]))
    expect("核0：末了读到的号码是 1、2（不是 0，却不是 56、57）：算没有出现",
           boot([line(0, 0, 40, MAGIC, [1, 2])], end=[1, 2], written=-1)["号码"]["和头一次通知的先后"], "5 秒里没有出现")
    expect("核1：末了读到的是 56、57（核 0 的数）：算没有出现",
           boot([line(0, 0, 40, MAGIC, [56, 57])], "核1", end=[56, 57], written=-1)["号码"]["和头一次通知的先后"], "5 秒里没有出现")
    expect("核1：号码是 23、24，先写好", boot([line(0, 0, 40, MAGIC, [23, 24])], "核1")["号码"]["和头一次通知的先后"], "先于头一次通知")
    expect("10 次都是号码晚于通知：认线照认，号码的结论单独写",
           (scan_verdict([seen0] * 10, kinds)["结论"], scan_verdict([seen0] * 10, kinds)["号码的结论"]),
           ("足以认线", "没有一次引导的号码先于头一次通知写好"))
    expect("10 次里 9 次号码先写好、1 次晚", scan_verdict([only] * 9 + [seen0], kinds)["号码的结论"], "有的引导号码先写好、有的不是")
    expect("10 次号码都先写好", scan_verdict([only] * 10, kinds)["号码的结论"], "每一次引导号码都先于头一次通知写好")
    early = boot([line(0, 0, 40, MAGIC, [56, 57]), line(3, 0, 1, 0, [0, 0], first=100)])
    expect("另一根先到、到时标记还是 0：不否掉真的那一根", scan_verdict([early] * 10, kinds).get("认出来的线"), 0)
    expect("另一根先到的记成另有来源", scan_verdict([early] * 10, kinds).get("另有来源的线"), [3])
    two = boot([line(0, 0, 40, MAGIC, [56, 57]), line(9, 0, 12, MAGIC, [56, 57], first=100)])
    expect("两根都有三样（一根每次都先到）", scan_verdict([two] * 10, kinds)["结论"], "分不清：有三样的线不止一根")
    once = boot([line(0, 0, 1, MAGIC, [56, 57])])
    expect("只来一次，没有接着来", scan_verdict([once] * 10, kinds)["结论"], "有的引导里没有一根线有三样")
    late_magic = boot([line(0, 0, 40, 0, [0, 0])])
    expect("头一次到时标记还不对", scan_verdict([late_magic] * 10, kinds)["结论"], "有的引导里没有一根线有三样")
    other = boot([line(1, 0, 40, MAGIC, [56, 57])])
    expect("有一次是另一根", scan_verdict([only] * 9 + [other], kinds)["结论"], "几次引导认出来的不是同一根")
    split = scan_verdict([only, other] * 5, kinds)
    expect("断电上电以后是第 0 根、不断电重启以后是第 1 根", (split["结论"], split["两种引导各认出的"]),
           ("几次引导认出来的不是同一根", {COLD: [(0,)], WARM: [(1,)]}))
    expect("只做了 9 次", scan_verdict([only] * 9, kinds[:9]), {"结论": "没有测全", "没有读数的引导": [10]})
    expect("有一次没有读数", scan_verdict([only] * 4 + [None] + [only] * 5, kinds)["没有读数的引导"], [5])
    expect("10 次都是不断电重启以后", scan_verdict([only] * 10, [WARM] * 10)["结论"], "没有测全：断电上电以后、不断电重启以后要各一半")
    expect("复位里来过的线不算", boot([line(0, 2, 40, MAGIC, [56, 57])])["有三样的线"], [])

    # 身份：照这一遍预定的样子核。
    images = {"镜像": {"手动加载的": {"镜像里的模块": {"ipq807x-eth": "aa", "qcom-nss": "bb"}, "固件": {"qca-nss0.bin": "c0", "qca-nss1.bin": "c1"},
                                "自动加载的文件有几个字节": 0}}, "模块": {"测量模块": {"md5": "dd"}}}

    def seen(**change_these):
        base = {"镜像里的模块:ipq807x-eth": "aa", "镜像里的模块:qcom-nss": "bb", "固件:qca-nss0.bin": "c0 -rw-r--r--",
                "固件:qca-nss1.bin": "c1 -rw-r--r--", "挪开的固件:qca-nss0.bin": "", "挪开的固件:qca-nss1.bin": "",
                "自动加载的文件有几个字节": "0", "加载着": "ipq807x_eth qcom_nss", "qcom_nss的编号": "77", "记号": "77 bb"}
        base.update(change_these)
        return base
    plain = {"镜像": "手动加载的", "结尾的样子": {"加载着": "正式的"}}
    moved = {"镜像": "手动加载的", "结尾的样子": {"加载着": "正式的", "挪开的固件": ["qca-nss0.bin"]}}
    away = seen(**{"固件:qca-nss0.bin": "", "挪开的固件:qca-nss0.bin": "c0"})
    expect("平常的一遍，身份成立", identity_problems(seen(), images, plain, "结尾"), [])
    expect("挪开核 0 固件的那一遍：文件在挪开以后的位置上、校验值对，身份成立", identity_problems(away, images, moved, "结尾"), [])
    expect("平常的一遍：核 0 的固件不在原来的名字上，身份不成立", bool(identity_problems(away, images, plain, "结尾")), True)
    expect("挪开的那一遍：挪开以后的位置上校验值不对", bool(identity_problems(seen(**{"固件:qca-nss0.bin": "", "挪开的固件:qca-nss0.bin": "zz"}),
                                                                  images, moved, "结尾")), True)
    variant = seen(**{"参数:exp_scan": "Y", "参数:exp_dump": "N", "参数:exp_fail": "0", "记号": "77 dd"})
    expect("exp_fail=3 读得出", identity_problems(seen(**{"参数:exp_scan": "N", "参数:exp_fail": "3", "记号": "77 dd"}), images, {
        "镜像": "手动加载的", "结尾的样子": {"加载着": "测量模块", "参数": "exp_fail=3"}}, "结尾"), [])
    expect("加载着的是测量模块，预定的是正式的", bool(identity_problems(variant, images, plain, "结尾")), True)
    expect("测量模块带的参数和预定的一样", identity_problems(variant, images, {"镜像": "手动加载的", "结尾的样子": {
        "加载着": "测量模块", "参数": "exp_scan=1"}}, "结尾"), [])
    expect("测量模块带的参数和预定的不一样", bool(identity_problems(variant, images, {"镜像": "手动加载的", "结尾的样子": {
        "加载着": "测量模块", "参数": "exp_scan=1 exp_restore_all=1"}}, "结尾")), True)
    expect("预定没有加载，却加载着", bool(identity_problems(seen(), images, {"镜像": "手动加载的", "开头的样子": {"加载着": None}}, "开头")), True)
    expect("地址样式的字写以前就换掉", masked("eth0 aa:bb:cc:dd:ee:ff enx0011223344ff"), "eth0 <地址遮掉> enx<遮掉>")


    # 通信环：独立照间距 4160 算。
    def if_map(n2h, h2n, pitch=4160, size=128, rings=(11, 5), magic=MAGIC):
        words = [0] * 128
        for index in range(11):
            words[index * 2], words[index * 2 + 1] = h2n + index * pitch, size | ((56 + index if index < 2 else 0) << 16)
        for index in range(5):
            words[32 + index * 2], words[33 + index * 2] = n2h + index * pitch, size
        words[62], words[63] = magic, 1 | (rings[0] << 16) | (rings[1] << 24)
        return words
    blocks = [{"地址": 0x50000000, "大小": 20800}, {"地址": 0x50010000, "大小": 45760}, {"地址": 0x50020000, "大小": 512}]
    expect("摆得对", ring_layout_problems(if_map(0x50000000, 0x50010000), 0x50000000, 0x50010000, blocks, CORES[1])["对不上的地方"], [])
    expect("间距算成4096", bool(ring_layout_problems(if_map(0x50000000, 0x50010000, pitch=4096), 0x50000000, 0x50010000, blocks,
                                                CORES[0])["对不上的地方"]), True)
    expect("环长写成130", bool(ring_layout_problems(if_map(0x50000000, 0x50010000, size=130), 0x50000000, 0x50010000, blocks,
                                               CORES[0])["对不上的地方"]), True)
    expect("标记不对", bool(ring_layout_problems(if_map(0x50000000, 0x50010000, magic=0), 0x50000000, 0x50010000, blocks,
                                             CORES[0])["对不上的地方"]), True)
    small = [{"地址": 0x50000000, "大小": 20480}, {"地址": 0x50010000, "大小": 45760}]
    expect("一块分小了", bool(ring_layout_problems(if_map(0x50000000, 0x50010000), 0x50000000, 0x50010000, small, CORES[0])["对不上的地方"]), True)
    overlap = [{"地址": 0x50000000, "大小": 20800}, {"地址": 0x50004000, "大小": 45760}]
    expect("两块重叠", bool(ring_layout_problems(if_map(0x50000000, 0x50004000), 0x50000000, 0x50004000, overlap, CORES[0])["对不上的地方"]), True)
    expect("号码读出来", ring_layout_problems(if_map(0x50000000, 0x50010000), 0x50000000, 0x50010000, blocks, CORES[0])["头两条主机到固件的环末尾的号码"], [56, 57])

    # 开关：每一次读到的是四个收包环各自的数。
    def four(total):
        return [total // 4] * 4
    expect("关着不涨", gate_verdict([four(0), four(500), four(520), four(520), four(532), four(1000)])["结论"], "拦得住")
    expect("关着还涨", gate_verdict([four(0), four(500), four(520), four(1500), four(1532), four(2000)])["结论"], "拦不住：关着的时候收包环还在涨")
    expect("开着也不涨", gate_verdict([four(0)] * 6)["结论"], "没有量成：开着的时候收包环也没有涨")
    expect("有一次只读到三个数", gate_verdict([four(0), four(500), [130, 130, 130, None], four(520), four(532), four(1000)])["结论"],
           "没有量成：六次里有一次没有读全四个收包环")

    # ping 停了多久。
    text = "".join(f"[1.0] 64 bytes from x: icmp_seq={seq} ttl=64\n" for seq in list(range(1, 100)) + list(range(180, 301)))
    expect("中间丢了一串", ping_gaps(text + "300 packets transmitted, 220 received")["最长的一串丢了几个"], 80)
    expect("一个都没有回", ping_gaps("300 packets transmitted, 0 received")["最长的一串丢了几个"], None)

    # 内核记录里的行。
    log = {CORES[0]: [{"级别": 6, "时刻": 20.5, "话": "firmware qca-nss0.bin (835960 bytes, version NSS.HK.11.4.0.5-6-R) up 51234 us after release, CPU port RX gate closed for 60000 us"}],
           CORES[1]: [{"级别": 3, "时刻": 25.0, "话": "firmware not up after 5000 ms: the magic is 0x0, no interrupt came"}]}
    cores = core_lines(log, 0)
    expect("就绪那一行读得出", cores[CORES[0]]["就绪"]["开关关了多少微秒"], 60000)
    expect("放开的时刻", cores[CORES[0]]["就绪"]["放开的时刻"], round(20.5 - 0.051234, 6))
    expect("错误一级的行", len(cores[CORES[1]]["错误一级的行"]), 1)
    manifest = {"固件": {"qca-nss0.bin": {"字节数": 835960, "版本": "NSS.HK.11.4.0.5-6-R"}, "qca-nss1.bin": {"字节数": 292296, "版本": "NSS.HK.11.4.0.5-6-R"}}}
    expect("核1没有就绪时乙-1不过", firmware_checks(cores, manifest)["通过"], False)
    expect("只看核0时乙-1过", firmware_checks(cores, manifest, (CORES[0],))["通过"], True)
    manifest["固件"]["qca-nss0.bin"]["字节数"] = 1
    expect("同名另一版的文件", firmware_checks(cores, manifest, (CORES[0],))["通过"], False)
    # 读回不对以后停收；重启；身份不成立的一遍不判。
    def probes(reported=20, rose=20, back=0):
        return {name: {"发的程序报的": reported, "回了": back, "网卡的发帧数涨了": rose} for name in PING_PORTS}
    expect("读回不对：三个口各发出 20 个，回来 0 个，收包环前后一样", stopped_verdict(False, probes(), [5, 6, 7, 8], [5, 6, 7, 8]).get("通过"), True)
    expect("读回不对：探测报文一个都没有发出去", stopped_verdict(False, probes(reported=0, rose=0), [5, 6, 7, 8], [5, 6, 7, 8]).get("结论"),
           "没有量成：主机的探测报文没有确实发出去")
    expect("读回不对：发的程序报 20 个，网卡的发帧数没有涨", stopped_verdict(False, probes(rose=0), [5, 6, 7, 8], [5, 6, 7, 8]).get("结论"),
           "没有量成：主机的探测报文没有确实发出去")
    expect("读回不对：收尾以后只读到三个数", stopped_verdict(False, probes(), [5, 6, 7, 8], [5, 6, 7, None]).get("结论"),
           "没有量成：四个收包环的数有一次没有读全")
    expect("读回不对：只探测了两个口", "通过" in stopped_verdict(False, dict(list(probes().items())[:2]), [5, 6, 7, 8], [5, 6, 7, 8]), False)
    expect("读回不对：有探测报文回来了", stopped_verdict(False, probes(back=3), [5, 6, 7, 8], [5, 6, 7, 8]).get("通过"), False)
    expect("读回不对：收包环还在涨", stopped_verdict(False, probes(), [5, 6, 7, 8], [5, 6, 9, 8]).get("通过"), False)
    expect("读回不对：开关那一位开着", stopped_verdict(True, probes(), [5, 6, 7, 8], [5, 6, 7, 8]).get("通过"), False)
    expect("读回不对：发的程序报的是 30 个，不是 20 个", stopped_verdict(False, probes(reported=30, rose=30), [5, 6, 7, 8], [5, 6, 7, 8]).get("结论"),
           "没有量成：主机的探测报文没有确实发出去")
    # 探测的 ping 真的跑一遍：只走回环设备，目标是一个没有人回的地址（192.0.2.1 是留给写文档用的网段）。
    # 参数和 E-0004 的 host_ping 给的一样（-c、-W 1、-p），只把出口换成回环设备。只给 -c 时正好发 3 个；再给 -w，发的就不止 3 个。
    for extra, name, want in (((), "探测的 ping 只给个数：对面不回时正好发那么多个", True), (("-w", "6"), "探测的 ping 再给总时限：对面不回时发的不止那么多个", False)):
        done = subprocess.run(["ping", "-n", "-q", "-c", "3", "-W", "1", "-I", "lo", "-p", "a55a", *extra, "192.0.2.1"],
                              capture_output=True, text=True, check=False)
        found = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received", done.stdout)
        expect(name, bool(found) and (int(found.group(1)) == 3, int(found.group(2))) == (want, 0), True)
    expect("读回不对的探测那一行没有给总时限", "deadline" in inspect.getsource(failure_checks), False)
    # 断电：只看线。断着满 5 秒才算断了电；不断电的重启里线断一下就回来，不算。
    def links(*runs):
        """[(几秒, 三块网卡的状态)] 接成每半秒一次的读数。"""
        out, moment = [], 0.0
        for length, state in runs:
            for _ in range(int(length * 2)):
                out.append((moment, dict(state)))
                moment += 0.5
        return out
    up, down = {"eno2": 1, "USB网卡": 1, "eno1": 1}, {"eno2": 0, "USB网卡": 0, "eno1": 0}
    expect("线一直连着", power_cut(links((20, up))), None)
    expect("线断了 2 秒就回来（不断电的重启）", power_cut(links((3, up), (2, down), (10, up))), None)
    expect("线一起断着 8 秒", power_cut(links((3, up), (8, down), (5, up))), 3.0)
    expect("只有一块网卡的线断了", power_cut(links((3, up), (20, {"eno2": 0, "USB网卡": 1, "eno1": 1}))), None)
    expect("开始时有一块网卡读不到：看连着的那两块", power_cut(links((2, {"eno2": 1, "USB网卡": None, "eno1": 1}),
                                                (8, {"eno2": 0, "USB网卡": None, "eno1": 0}))), 2.0)
    expect("开始时一块都没有连着", power_cut(links((20, down))), None)
    cold_record = {"号一": {"怎样引导": HOW_POWER, "断电": {"线都断开的时刻": "2026-12-11 12:00:00"}}, "号二": {"怎样引导": HOW_REBOOT},
                   "号三": {"怎样引导": HOW_WAIT}, "号四": {"怎样引导": HOW_POWER, "断电": {}}}
    expect("报断电上电以后，记录里是断电上电、有线断开的时刻", power_problem(cold_record, "号一", COLD), None)
    expect("报断电上电以后，记录里这一次是发 reboot 做的", bool(power_problem(cold_record, "号二", COLD)), True)
    expect("报断电上电以后，记录里没有线断开的时刻", bool(power_problem(cold_record, "号四", COLD)), True)
    expect("报不断电重启以后，记录里是发 reboot 做的", power_problem(cold_record, "号二", WARM), None)
    expect("报不断电重启以后，记录里是断电上电", bool(power_problem(cold_record, "号一", WARM)), True)
    expect("等着取镜像的那种引导不算数", bool(power_problem(cold_record, "号三", WARM)), True)
    expect("引导记录里没有这个启动号", bool(power_problem(cold_record, "没有的号", WARM)), True)
    unconfirmed = {"号五": {"怎样引导": HOW_UNCONFIRMED, "断电": {"线都断开的时刻": None}}}
    expect("没有确认到断电的那一次引导：报断电上电以后、报不断电重启以后都不成立",
           (bool(power_problem(unconfirmed, "号五", COLD)), bool(power_problem(unconfirmed, "号五", WARM))), (True, True))
    # 决定-008 的测量：各次做的放在一起判。
    def run_of(names, queues, done=True):
        return [{"名字": name, "量成了": done, "队列": queue_rings(queues, plan_a)} for name in names]
    host_only, with_8 = {16: 5, 19: 7}, {16: 5, 8: 3}
    expect("20 段一次都量成了、都进主机的环", queues_verdict([run_of(QUEUE_SEGMENTS, host_only)], QUEUE_SEGMENTS)["情形"],
           "20 段都量成了，没有流量进做法甲下不是主机的环")
    first = run_of(QUEUE_SEGMENTS[:-1], host_only) + run_of(["多播"], with_8)
    expect("多播那一段 8 号队列涨了一次，还没有再做", queues_verdict([first], QUEUE_SEGMENTS)["要照原样再做一次的"],
           [{"哪一段": "多播", "队列": 8, "进的环": 1, "量成了几次": 1, "其中这条队列涨了几次": 1}])
    expect("再做一次，8 号队列又涨了：核准", queues_verdict([first, run_of(["多播"], with_8)], QUEUE_SEGMENTS)["情形"],
           "有流量确实进了做法甲下没有主机缓冲区的环：核准了流量、队列和环")
    again = queues_verdict([first, run_of(["多播"], host_only)], QUEUE_SEGMENTS)
    expect("再做一次，8 号队列没有再涨：分不清，不判成没有流量进", (again["情形"], len(again["再做时没有再涨的"])),
           ("分不清：有队列涨过一次、进的不是主机的环，照原样再做时没有再涨", 1))
    expect("再做的那一次没有量成：还不能定", queues_verdict([first, run_of(["多播"], with_8, done=False)], QUEUE_SEGMENTS)["情形"],
           "还不能定：有的段没有量成，或者有的队列只涨过一次、这一段还没有照原样再做")
    short = queues_verdict([run_of([name for name in QUEUE_SEGMENTS if name != "ping-lan3"], host_only)], QUEUE_SEGMENTS)
    expect("lan3 那一段没有做：还不能定", (short["情形"][:5], short["没有量成的段"]), ("还不能定：", ["ping-lan3"]))
    expect("过载那一段头一次没有量成、再做量成了", queues_verdict(
        [run_of([n for n in QUEUE_SEGMENTS if n != "过载"], host_only) + run_of(["过载"], host_only, done=False),
         run_of(["过载"], host_only)], QUEUE_SEGMENTS)["没有量成的段"], [])
    expect("串口记录里有提示符（行尾带回车符）", prompt_in_log("\r\nroot@OpenWrt:~# \r\nroot@OpenWrt:~# \r\n"), True)
    expect("串口记录里只有内核的输出", prompt_in_log("[    8.98] kmodloader: loading kernel modules\r\nIPQ807x# \r\n"), False)
    expect("串口记录是空的", prompt_in_log(""), False)
    sound = {"启动号": "甲", "身份": {"不成立的原因": []}}
    expect("重启以后启动号变了，两个核都就绪", reboot_check(sound, "乙", True).get("通过"), True)
    expect("重启以后启动号和以前一样", reboot_check(sound, "甲", True).get("结论"), "没有量成：启动号和重启以前一样，没有重启成")
    expect("重启以前的那一遍没有摘要", "通过" in reboot_check(None, "乙", True), False)
    expect("重启以后启动号变了，有一个核没有就绪", reboot_check(sound, "乙", False).get("通过"), False)
    expect("身份不成立的一遍，判据不判", unjudged({"编号": "乙-1", "看什么": "x", "通过": True}),
           {"编号": "乙-1", "看什么": "x", "结论": "身份不成立，这一遍的判据不判"})

    # 放在一起判、汇总：造出各遍的摘要放进一个临时的工作文件夹，走正式用的那几个函数。
    with tempfile.TemporaryDirectory() as work:
        os.makedirs(os.path.join(work, "读数"))

        def put(name, summary, attempt=1):
            path = os.path.join(work, "读数", f"结果-{name}" + ("" if attempt == 1 else f"-第{attempt}次") + ".json")
            with open(path, "w") as file:
                json.dump(summary, file, ensure_ascii=False)

        table_text = [f"{word:08x}" for word in plan_a]

        def one_pass(boot_id, kind, rate, gap=0, why=None, attempt=1):
            """一遍流量的摘要：四段 TCP 和两段转发都是每秒 rate 兆，对账每一处差 gap 帧。"""
            segments = [{"名字": name, "种类": sort, "设定的秒数": 60 if sort == "tcp" else 30,
                         "收的一端每秒": seconds(rate, 60 if sort == "tcp" else 30), "账": {"进主机的全部": gap}, "涨了的队列": {"16": 5}}
                        for name, sort, _rest in SEGMENT_PLAN if sort != "ping"]
            return {"启动号": boot_id, "这一次引导是怎样上电的": kind, "第几次做": attempt, "身份": {"不成立的原因": why or []},
                    "各段": segments, "开头的表": table_text, "末尾的表": table_text}
        pairs = [[f"T{index:02d}-以前", f"T{index:02d}-以后"] for index in range(1, 21)]
        judge_row = {"名字": "判", "阶段": "judge", "做法": "甲", "各次引导": pairs, "对照": [["TA-1", "TA-2"], ["TA-2", "TA-3"]]}
        for index, (first, second) in enumerate(pairs):
            kind = COLD if index < 10 else WARM
            put(first, one_pass(f"引导{index}", kind, 900))
            put(second, one_pass(f"引导{index}", kind, 900))
        for name in ("TA-1", "TA-2", "TA-3"):
            put(name, one_pass("引导A", WARM, 900))

        plan_of = {"各次引导": [{"名字": f"T{index:02d}", "上电": COLD if index <= 10 else WARM} for index in range(1, 21)],
                   "各遍": [{"名字": name, "引导": name[:3], "阶段": "pass"} for pair in pairs for name in pair]
                   + [{"名字": "判", "阶段": "judge"}]}

        def judged():
            outcome = stage_judge(plan_of, judge_row, work)
            return {check["编号"]: check.get("结论", check.get("通过")) for check in outcome["判据"]}, outcome
        verdicts, outcome = judged()
        expect("20 次都比成了：对账合起来", verdicts["乙-4 对账（各次引导合起来）"], "测全且每一次都通过")
        expect("20 次都比成了：速率", verdicts["乙-4 速率"], "两种引导都没有持续的退步")
        expect("20 次都比成了：两种引导各 10 次", (outcome["断电上电以后的有几次"], outcome["不断电重启以后的有几次"]), (10, 10))
        put("T05-以后", one_pass("引导4", COLD, 900, gap=5000))
        expect("有一次对不上：合起来不通过", judged()[0]["乙-4 对账（各次引导合起来）"], False)
        put("T05-以前", one_pass("引导4", COLD, 900, gap=5000))
        expect("有一次以前就对不上：写基线自己就对不上，不写通过",
               judged()[0]["乙-4 对账（各次引导合起来）"], "基线自己就对不上：分不清是不是固件造成的")
        put("T05-以后", one_pass("引导4", COLD, 900, gap=None))
        expect("有一次少读了一个数：写没有读全", judged()[0]["乙-4 对账（各次引导合起来）"], "没有读全")
        put("T05-以前", one_pass("引导4", COLD, 900))
        put("T05-以后", one_pass("另一次引导", COLD, 900))
        verdicts, outcome = judged()
        expect("以前、以后不是同一次引导：不比，写没有测全", (verdicts["乙-4 对账（各次引导合起来）"], verdicts["乙-4 速率"],
                                           outcome["没有比成的"]), ("没有测全", "断电上电以后的那一组：没有测全", [["T05-以前", "T05-以后"]]))
        put("T05-以后", one_pass("引导4", COLD, 900, why=["加载着的 qcom-nss 是“测量模块”"]))
        expect("有一遍身份不成立：不比，写没有测全", judged()[0]["乙-4 对账（各次引导合起来）"], "没有测全")
        put("T05-以后", one_pass("引导4", COLD, 900))
        os.remove(os.path.join(work, "读数", "结果-TA-3.json"))
        verdicts, outcome = judged()
        expect("对照只做了一组：速率写没有测全", (verdicts["乙-4 速率"], outcome["没有比成的"]),
               ("断电上电以后的那一组：没有测全；不断电重启以后的那一组：没有测全", [["TA-2", "TA-3"]]))
        put("TA-3", one_pass("引导A", WARM, 900))
        for index in range(1, 16):
            put(f"T{index:02d}-以后", one_pass(f"引导{index - 1}", COLD if index <= 10 else WARM, 700))
        expect("断电上电以后的 10 次和不断电重启以后的头 5 次整段低：只写断电上电以后的那一组退步", judged()[0]["乙-4 速率"],
               "负面：断电上电以后的那一组持续的退步")
        # 重做：一次引导重做到一半，前一遍是第 2 次的、后一遍还是第 1 次的。
        put("T01-以前", one_pass("重做的那一次引导", COLD, 900, attempt=2), attempt=2)
        verdicts, outcome = judged()
        expect("重做到一半：以前是第 2 次的、以后是第 1 次的，不比", outcome["没有比成的"], [["T01-以前", "T01-以后"]])
        # 同一次引导里只有“以前”那一遍重做了第 2 次：照样比，汇总里写明各遍用的是第几次的。
        put("T02-以前", one_pass("引导1", COLD, 900, attempt=2), attempt=2)
        expect("同一次引导里以前那一遍重做了第 2 次：照样比", ["T02-以前", "T02-以后"] in judged()[1]["没有比成的"], False)
        listing = {"各次引导": [{"名字": "T01", "上电": COLD}, {"名字": "T02", "上电": COLD}, {"名字": "T21", "上电": WARM}],
                   "各遍": [{"名字": "T01-以前", "引导": "T01", "阶段": "pass"}, {"名字": "T01-以后", "引导": "T01", "阶段": "pass"},
                          {"名字": "T02-以前", "引导": "T02", "阶段": "pass"}, {"名字": "T21-以前", "引导": "T21", "阶段": "pass"}]}
        merged = merge(listing, work)
        expect("汇总：没有做的一遍列出来", merged["没有摘要的"], ["T21-以前"])
        listing["各遍"].append({"名字": "TA9-对照1", "引导": "TA9", "阶段": "pass", "可选": "追加的对照"})
        expect("汇总：没有做的追加对照不算缺，单独列", (merge(listing, work)["没有摘要的"], merge(listing, work)["没有做的可选的遍"]),
               (["T21-以前"], ["TA9-对照1"]))
        expect("汇总：同一次引导里一遍重做过，写明用的是第几次的", (merged["各次引导"][1]["各遍用的是第几次做的"],
                                                 merged["各次引导"][1]["各遍是同一次引导"]), ([2], True))
        expect("汇总：重做到一半的那一次引导列出来", merged["一次引导里各遍不是同一次引导的"], ["T01"])
        expect("汇总：用的是第几次做的", merged["各次引导"][0]["各遍用的是第几次做的"], [1, 2])
        expect("汇总：早先的摘要没有盖掉", merged["每一遍"][0]["有哪几次的摘要"], [1, 2])
        expect("汇总：早先那一次的摘要原样带着", merged["每一遍"][0]["早先各次的摘要"]["第1次"]["启动号"], "引导0")

        # 认线的 10 次、验证两核启动的 20 次：缺的、身份不成立的列出来，不拿剩下的判。
        def scan_summary(kind, lines0, why=None):
            return {"启动号": uuid.uuid4().hex, "这一次引导是怎样上电的": kind, "身份": {"不成立的原因": why or []},
                    "这一次引导": {"核0": boot(lines0), "核1": boot([line(0, 0, 40, MAGIC, [23, 24])], "核1")}}
        scan_row = {"各次引导": [f"TS{index:02d}" for index in range(1, 11)]}
        for index, name in enumerate(scan_row["各次引导"]):
            put(name, scan_summary(COLD if index % 2 == 0 else WARM, [line(0, 0, 40, MAGIC, [56, 57])]))
        scan = stage_judge_scan({}, scan_row, work)
        expect("认线 10 次都读全", [check.get("通过") for check in scan["判据"] if check["编号"] == "甲-3"], [True, True])
        put("TS03", scan_summary(COLD, [line(0, 0, 40, MAGIC, [56, 57])], why=["镜像里的 qcom-nss.ko 的校验值不是清单里的"]))
        scan = stage_judge_scan({}, scan_row, work)
        expect("认线：有一次身份不成立，不判", ([check["结论"] for check in scan["判据"] if check["编号"] == "甲-3"], scan["没有读数的引导"]),
               (["没有测全", "没有测全"], ["TS03"]))

        def load_summary(boot_id, kind, ready1=True):
            up = {"放开到就绪的微秒": 50000, "开关关了多少微秒": 60000}
            return {"启动号": boot_id, "这一次引导是怎样上电的": kind, "身份": {"不成立的原因": []}, "加载以前的0x68010": "00000000",
                    "两个核的记录": {CORES[0]: {"就绪": up}, CORES[1]: {"就绪": up if ready1 else None}}}
        boots_row = {"各次引导": [f"TB{index:02d}" for index in range(1, 21)]}
        for index, name in enumerate(boots_row["各次引导"]):
            put(name, load_summary(f"启动{index}", COLD if index < 10 else WARM))
        expect("20 次两个核都就绪", stage_judge_boots({}, boots_row, work)["判据"][0].get("通过"), True)
        put("TB07", load_summary("启动6", COLD, ready1=False))
        failed = stage_judge_boots({}, boots_row, work)["判据"][0]
        expect("有一次核 1 没有起来", (failed.get("通过"), failed["有核没有起来的引导"][COLD]), (False, ["TB07"]))
        put("TB07", load_summary("启动5", COLD))
        expect("有两次是同一个启动号（同一次引导读了两回）", stage_judge_boots({}, boots_row, work)["判据"][0].get("结论"), "没有测全")
        put("TB07", load_summary("启动6", WARM))
        expect("断电上电以后的只有 9 次", stage_judge_boots({}, boots_row, work)["判据"][0].get("结论"), "没有测全")
        os.remove(os.path.join(work, "读数", "结果-TB07.json"))
        expect("少一次", stage_judge_boots({}, boots_row, work)["判据"][0].get("结论"), "没有测全")
    # 速率的几个例子从各遍的摘要一直走到最后的摘要（报告第 1.8 节）。
    with tempfile.TemporaryDirectory() as work:
        os.makedirs(os.path.join(work, "读数"))

        def keep(name, summary):
            with open(os.path.join(work, "读数", f"结果-{name}.json"), "w") as file:
                json.dump(summary, file, ensure_ascii=False)

        def flow_pass(boot_id, kind, rate):
            segments = [{"名字": name, "种类": sort, "设定的秒数": 60 if sort == "tcp" else 30,
                         "收的一端每秒": seconds(rate, 60 if sort == "tcp" else 30), "账": {"进主机的全部": 0}, "涨了的队列": {"16": 5}}
                        for name, sort, _rest in SEGMENT_PLAN if sort != "ping"]
            return {"启动号": boot_id, "这一次引导是怎样上电的": kind, "第几次做": 1, "身份": {"不成立的原因": []},
                    "各段": segments, "开头的表": table_text, "末尾的表": table_text}

        def boots(cold_after, warm_after):
            """20 次引导：以前都是每秒 1000 兆；以后的速率照给的两组数（各 10 个）。"""
            for index, rate in enumerate(cold_after + warm_after, 1):
                kind = COLD if index <= 10 else WARM
                keep(f"U{index:02d}-以前", flow_pass(f"启动{index}", kind, 1000))
                keep(f"U{index:02d}-以后", flow_pass(f"启动{index}", kind, rate))

        def control(name, first, second, boot_id=None):
            keep(f"{name}-对照1", flow_pass(boot_id or f"对照{name}", WARM, first))
            keep(f"{name}-对照2", flow_pass(boot_id or f"对照{name}", WARM, second))
        names = [[f"U{index:02d}-以前", f"U{index:02d}-以后"] for index in range(1, 21)]
        rate_row = {"名字": "判-速率", "阶段": "judge", "做法": "甲", "各次引导": names, "对照": [["UA-对照1", "UA-对照2"], ["UA-对照2", "UA-对照3"]],
                    "追加的对照": [[f"UA{n}-对照1", f"UA{n}-对照2"] for n in (2, 3, 4, 5)]}
        plan = {"各次引导": [{"名字": f"U{index:02d}", "上电": COLD if index <= 10 else WARM} for index in range(1, 21)],
                "各遍": [{"名字": name, "引导": name[:3], "阶段": "pass"} for pair in names for name in pair] + [rate_row]}
        for name, rate in (("UA-对照1", 1000), ("UA-对照2", 990), ("UA-对照3", 1000)):
            keep(name, flow_pass("对照A", WARM, rate))

        def final_summary():
            """照正式的做法：判，把判的结果存成这一遍的摘要，再汇总；返回汇总里这一遍的速率那一条判据和整个判的结果。"""
            outcome = stage_judge(plan, rate_row, work)
            keep("判-速率", outcome)
            merged = merge(plan, work)
            judged_row = [item for item in merged["每一遍"] if item["名字"] == "判-速率"][0]["摘要"]
            return [check for check in judged_row["判据"] if check["编号"] == "乙-4 速率"][0], judged_row
        normal = [1000, 1005, 995, 1008, 992, 1003, 998, 1006, 991, 1001]
        boots([500] * 10, normal)
        check, _ = final_summary()
        expect("最后的摘要：断电上电以后的 10 次都掉一半、不断电重启以后的正常", (check.get("通过"), check["结论"], check["两种引导各自的结论"]),
               (False, "负面：断电上电以后的那一组持续的退步", {COLD: "负面：持续的退步", WARM: "没有持续的退步"}))
        boots(normal, [500] * 10)
        expect("最后的摘要：反过来，不断电重启以后的 10 次都掉一半", final_summary()[0]["结论"], "负面：不断电重启以后的那一组持续的退步")
        boots(normal, [970, 1030, 975, 1020, 985, 1010, 1025, 990, 1015, 1005])
        check, _ = final_summary()
        expect("最后的摘要：两组都只是正常的起伏", (check.get("通过"), check["结论"]), (True, "两种引导都没有持续的退步"))
        boots([500] * 9 + [1005], normal)
        check, row_summary = final_summary()
        expect("最后的摘要：9 次掉一半，两组对照：分不清、要追加对照，不给通过",
               ("通过" in check, check["结论"], row_summary["要追加对照的"][0]),
               (False, "断电上电以后的那一组：分不清：要追加对照", "主机往lan2发：断电上电以后的那一组"))
        control("UA2", 1000, 990)
        check, row_summary = final_summary()
        expect("最后的摘要：追加的第三组对照是有效的，用三组判成负面（不写没有测全）",
               (check["结论"], row_summary["速率的结论"]["主机往wan发"][COLD]["用了几组对照"]), ("负面：断电上电以后的那一组持续的退步", 3))
        control("UA2", 1000, 400)
        check, row_summary = final_summary()
        expect("最后的摘要：追加的第三组对照自己掉了六成：分不清，不给通过，9 次掉速照实留着",
               ("通过" in check, check["结论"], row_summary["速率的结论"]["主机往wan发"][COLD]["放开最低的一组对照以后偏低的是第几次"]),
               (False, "断电上电以后的那一组：分不清：要追加对照", list(range(1, 10))))
        control("UA3", 1000, 1000)
        control("UA4", 1000, 1005)
        check, row_summary = final_summary()
        expect("最后的摘要：五组对照、其中一组掉了六成：分不清是不是固件造成的，不给通过也不判负面",
               ("通过" in check, check["结论"].startswith("断电上电以后的那一组：分不清是不是固件造成的"),
                row_summary["速率的结论"]["主机往wan发"][COLD]["最低的那一组对照的变化"]), (False, True, -0.6))
        expect("最后的摘要：判成“分不清是不是固件造成的”的组到此结束，不进追加对照的名单", row_summary["要追加对照的"], [])
        keep("UA2-对照2", flow_pass("另一次引导", WARM, 400))
        check, row_summary = final_summary()
        expect("最后的摘要：追加的一组对照两遍不是同一次引导：这一组不算，列出来",
               (row_summary["追加的对照里没有比成的"], row_summary["速率的结论"]["主机往wan发"][COLD]["用了几组对照"]),
               ([["UA2-对照1", "UA2-对照2"]], 4))

    # 引导的先后（报告第 1.3 节）：拿假的引导脚本、假的线、假的地址命令走一遍，核先后和记下的东西。
    class FakeChild:
        """顶替引导脚本的进程：开头在标准错误的文件里写 tftp_ready，过 life 秒结束，结束时写一行结果。"""
        def __init__(self, folder, life, boot_id, code=0, number=1, error="aa:bb:cc:dd:ee:ff", milestones=None):
            self.pid, self.returncode, self.code, self.until, self.folder, self.boot_id = 1, None, code, time.time() + life, folder, boot_id
            self.tail, self.error, self.milestones = ("" if number == 1 else f"-第{number}回"), error, milestones or {}
            with open(os.path.join(folder, f"引导脚本的标准错误{self.tail}.txt"), "w") as file:
                file.write("tftp_ready\n")

        def poll(self):
            if self.returncode is None and time.time() >= self.until:
                self.returncode = self.code
                with open(os.path.join(self.folder, f"引导脚本的标准输出{self.tail}.txt"), "w") as file:
                    file.write(json.dumps({"boot_id": self.boot_id if self.code == 0 else None, "transferred_bytes": 5, "image_bytes": 5,
                                           "root_fs": "tmpfs", "milestones": self.milestones, "error": self.error}) + "\n")
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode
    real = (start_boot_child, stop_boot_child, readiness, tftp_address, link_states, POWER_HOLD)
    with tempfile.TemporaryDirectory() as work:
        image, steps, clock = os.path.join(work, "镜像.itb"), [], {}
        with open(image, "wb") as file:
            file.write(b"12345")

        def fake_address(host_work, folder, action):
            steps.append(action)
            if action == "apply":
                open(os.path.join(host_work, NET_POINTER), "w").close()
            else:
                os.remove(os.path.join(host_work, NET_POINTER))
            return True

        def run_boot_image(how, name, links, ready=True, life=1.5, code=0, lost_serial_first=False, milestones=None):
            """links(从可以通知起过了几秒) 返回三根线的状态。lost_serial_first：头一回起的引导脚本因为串口设备断开退出。"""
            def fake_start(args, how_, limit, folder, number=1):
                steps.append(f"起文件服务（最多等 {limit} 秒）" if how_ == HOW_WAIT else "起文件服务")
                if lost_serial_first and number == 1:
                    return FakeChild(folder, 1.0, name, 1, number, "serial device returned end of file")
                return FakeChild(folder, life, name, code, number, milestones=milestones)

            def fake_ready(folder, child):
                steps.append("核三样")
                clock["起点"] = time.time()
                return {"文件服务在听": ready, "串口读得到": True, "自动截停的程序在跑": True}
            g = globals()
            g.update(start_boot_child=fake_start, stop_boot_child=lambda child: steps.append("停掉引导脚本"), readiness=fake_ready,
                     tftp_address=fake_address, link_states=lambda: links(time.time() - clock.get("起点", time.time())), POWER_HOLD=0.3)
            try:
                return boot_image(argparse.Namespace(work=work, host_work=work, output=os.path.join(work, f"引导-{name}"), how=how,
                                                     boot_image=image, device="/dev/null", wait=30))
            finally:
                g.update(start_boot_child=real[0], stop_boot_child=real[1], readiness=real[2], tftp_address=real[3],
                         link_states=real[4], POWER_HOLD=real[5])
        all_up = {"eno2": 1, "USB网卡": 1, "eno1": 1}
        all_down = {"eno2": 0, "USB网卡": 0, "eno1": 0}
        warm = run_boot_image(HOW_REBOOT, "号甲", lambda age: all_up)
        expect("不断电重启：先起文件服务、后加地址；记进引导记录", (warm["读完"], steps, read_boot_records(work)["号甲"]["怎样引导"]),
               (True, ["起文件服务", "apply"], HOW_REBOOT))
        expect("引导脚本的结果里地址样式的字换掉了", warm["引导脚本的结果"]["error"], "<地址遮掉>")
        del steps[:]
        cold = run_boot_image(HOW_POWER, "号乙", lambda age: all_down if 0.2 < age < 1.2 else all_up, life=2.5)
        expect("断电上电：先撤上一次的地址、起文件服务、加地址、核三样，再等断电", steps, ["restore", "起文件服务", "apply", "核三样"])
        expect("断电上电：线一起断开够久，记下断开和回来的时刻", (cold["读完"], cold["怎样引导"], bool(cold["断电"]["线都断开的时刻"]),
                                               bool(cold["断电"]["线回来的时刻"]), power_problem(read_boot_records(work), "号乙", COLD)),
               (True, HOW_POWER, True, True, None))
        del steps[:]
        short = run_boot_image(HOW_POWER, "号丙", lambda age: all_down if 0.2 < age < 0.35 else all_up, life=2.0)
        expect("做成了引导、线只断了一下：这一遍没有确认到断电，不算数，不写成用户没有断电",
               (short["读完"], short["怎样引导"], short["原因"][:10], "用户" in short["原因"],
                bool(power_problem(read_boot_records(work), "号丙", COLD)), bool(power_problem(read_boot_records(work), "号丙", WARM))),
               (False, HOW_UNCONFIRMED, "这一遍没有确认到断电", False, True, True))
        del steps[:]
        unready = run_boot_image(HOW_POWER, "号丁", lambda age: all_up, ready=False)
        expect("文件服务没有核过：不发可以通知的记号，把引导脚本停掉", (unready["读完"], steps[-1], "号丁" in read_boot_records(work)),
               (False, "停掉引导脚本", False))
        del steps[:]
        lost = run_boot_image(HOW_POWER, "号己", lambda age: all_down if 0.2 < age < 1.4 else all_up, life=2.0, lost_serial_first=True)
        expect("断电上电：串口设备中途断开又接上——撤地址、重新起文件服务、再加地址，接着等到引导做成",
               (lost["读完"], list(steps), len(lost["串口设备断开又接上的时刻"]), lost["怎样引导"]),
               (True, ["restore", "起文件服务", "apply", "核三样", "restore", "起文件服务", "apply"], 1, HOW_POWER))
        del steps[:]
        extra = run_boot_image(HOW_POWER, "号庚", lambda age: all_down if 0.2 < age < 1.2 else all_up, life=2.5,
                               milestones={"uboot_reset_sent": 12.5})
        expect("断电上电：上电以后引导程序又执行过 reset——这一次不算断电上电以后的引导，照实记",
               (extra["读完"], extra["怎样引导"], extra["引导程序执行过reset"], bool(power_problem(read_boot_records(work), "号庚", COLD)),
                bool(power_problem(read_boot_records(work), "号庚", WARM))), (False, HOW_EXTRA_RESET, True, True, True))
        del steps[:]
        failed = run_boot_image(HOW_WAIT, "号戊", lambda age: all_up, code=1)
        expect("等着的办法没有做成：照给的时限等；做不成就把测试地址撤掉，不留地址在、文件服务不在的样子",
               (failed["读完"], steps, failed["引导没有做成以后测试地址撤掉了"], os.path.exists(os.path.join(work, NET_POINTER)),
                "号戊" in read_boot_records(work)),
               (False, ["restore", "起文件服务（最多等 30 秒）", "apply", "restore"], True, False, False))
    # 主机命令的记录文件重名；已经整份撤过的网络状态。
    with tempfile.TemporaryDirectory() as work:
        host(["true"], work, "撤测试地址")
        host(["true"], work, "撤测试地址")
        expect("同一个文件夹里同名的记录：第二次换名字，不报错", sorted(os.listdir(work)), ["撤测试地址-第2次.txt", "撤测试地址.txt"])
        state = os.path.join(work, "主机网络-第1次.json")
        with open(state, "w") as file:
            json.dump({"steps": [{"done": True, "undone": True}, {"done": True, "undone": True}]}, file)
        with open(os.path.join(work, NET_POINTER), "w") as file:
            file.write(state)
        expect("状态文件里每一步都已经撤过：只清记录，不再撤一遍", (tftp_address(work, work, "restore"), os.path.exists(os.path.join(work, NET_POINTER)),
                                                 sorted(os.listdir(work))[:2]), (True, False, ["主机网络-第1次.json", "撤测试地址-第2次.txt"]))
    # 给路由器取文件用的文件服务：核过在听才算起来；端口被占着时报错说清楚。用真的进程在本机回环地址上试。
    with tempfile.TemporaryDirectory() as work:
        with open(os.path.join(work, "一个文件"), "w") as file:
            file.write("内容")
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        taken = blocker.getsockname()[1]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            free = probe.getsockname()[1]
        server, number = serve_folder(work, "127.0.0.1", free)
        try:
            fetched = subprocess.run(["curl", "-s", f"http://127.0.0.1:{number}/%E4%B8%80%E4%B8%AA%E6%96%87%E4%BB%B6"],
                                     capture_output=True, text=True).stdout
        finally:
            lab.stop_process(server, 15, 5)
        expect("文件服务：端口空着时起得来，取得到文件", fetched, "内容")
        try:
            serve_folder(work, "127.0.0.1", taken)
            refused = "没有报错"
        except RuntimeError as error:
            refused = "这个端口被主机上别的进程占着" if str(error).endswith("这个端口被主机上别的进程占着") else str(error)
        blocker.close()
        expect("文件服务：端口被别的进程占着时报错说清楚，不让路由器去取", refused, "这个端口被主机上别的进程占着")
        expect("给路由器取文件用的端口是用户定的 8000", HOST_FILE_PORT, 8000)
    # 读启动号的那一步：两种读坏的样子照 2026-12-11 两次没有做成的引导里实际读到的造。
    good_id, link_line = "ee936abb-2c3d-4a0e-b5f6-9e4e2e8029f0", "[   20.096980] ipq807x-eth 3a000000.ethernet-switch wan: Link is Up - 10Gbps/Full - flow control rx/tx"

    def identity_reads(outcomes):
        """outcomes：一回一个，"好"、"错位"（那行内核记录顶在启动号的位置上）、"打断"（命令没有做完）。"""
        left, got = list(outcomes), {"boot_id": None, "kernel": None, "root_fs": None}

        def one_read(port, result):
            kind = left.pop(0)
            if kind == "打断":
                return "identity command did not complete on the console"
            result.update({"boot_id": good_id if kind == "好" else link_line, "kernel": "6.18.44" if kind == "好" else good_id, "root_fs": "tmpfs"})
            return None

        error = read_identity_again(one_read, 0, None, got)
        return [error, got["boot_id"], got["root_fs"], got["identity_reads"], len(left)]

    expect("读启动号：头一回就读对，只读一回", identity_reads(["好", "好"]), [None, good_id, "tmpfs", 1, 1])
    expect("读启动号：头一回错位，重读读对", identity_reads(["错位", "好"]), [None, good_id, "tmpfs", 2, 0])
    expect("读启动号：头一回被打断，重读读对", identity_reads(["打断", "错位", "好"]), [None, good_id, "tmpfs", 3, 0])
    expect("读启动号：五回都错位，报错，不留下错位的字", identity_reads(["错位"] * 6),
           ["identity lines are not a boot_id, a kernel release and a root filesystem", None, None, 5, 1])
    expect("读启动号：五回都被打断，报项目脚本原来的错", identity_reads(["打断"] * 6),
           ["identity command did not complete on the console", None, None, 5, 1])
    return {"都对": not wrong, "不对的": wrong}


def main():
    """读命令行，做清单里的一遍，把结果打印成一行 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device", default="/dev/ttyUSB0", help="主机上的串口（默认 /dev/ttyUSB0）")
    parser.add_argument("--baud", type=int, default=115200, help="波特率（默认 115200）")
    parser.add_argument("--row", help="做清单里的哪一遍（名字）")
    parser.add_argument("--boot", help="把清单里“引导”是这个名字的各遍照先后做完（有一遍没有读完就停）")
    parser.add_argument("--manifest", default=os.path.join(HERE, "清单.json"), help="清单（默认是这个文件夹里的 清单.json）")
    parser.add_argument("--work", help="上机期间放东西的工作文件夹（里面有 模块/、读数/）")
    parser.add_argument("--trial", action="store_true",
                        help="试跑：读数、引导记录放进 工作文件夹/试跑/，不算数；主机网络的状态仍然记在工作文件夹里")
    parser.add_argument("--attempt", type=int, default=1, help="这一遍（或者 --boot 的这一次引导）是第几次做")
    parser.add_argument("--power", choices=[COLD, WARM], help="这一次引导是怎样上电的；碰路由器的每一遍都要给")
    parser.add_argument("--only", help="只给 queues 阶段用：只做点名的几段（名字用逗号隔开），判法里规定的“照原样再做一次”用它")
    parser.add_argument("--host", choices=["begin", "end"], help="不碰路由器：begin 是开工（先记下主机网络的原样，再固定 br-lan），end 是收工")
    parser.add_argument("--boot-image", metavar="镜像", help="把这份镜像引导进路由器的内存（要给 --how、--work、--output）")
    parser.add_argument("--how", choices=[HOW_REBOOT, HOW_WAIT, HOW_POWER], help="--boot-image 用哪一种办法")
    parser.add_argument("--output", help="--boot-image 的输出放进这个新文件夹")
    parser.add_argument("--wait", type=int, default=28800, help="--how 断电上电、等着 时最多等多少秒（默认 8 小时）")
    parser.add_argument("--ram-boot", nargs=argparse.REMAINDER,
                        help="做一次内存引导：后面的参数原样交给 脚本/boot-ram.py，串口记录换掉地址再落盘")
    parser.add_argument("--merge", metavar="写到哪里", help="照清单把每一遍的摘要拢成一个 JSON，写到这个新文件")
    parser.add_argument("--self-test", action="store_true", help="不要设备的自测")
    parser.add_argument("--send", choices=["vlan", "broadcast", "multicast"], help="只给这份脚本自己用：发一批探测报文")
    parser.add_argument("--priority", type=int, default=0, help="--send vlan 时报文的优先级")
    args = parser.parse_args()
    args.only = [name for name in args.only.split(",") if name] if args.only else None
    if args.ram_boot is not None:
        return ram_boot(args.ram_boot)
    if args.send:
        return send_probes(args.send, args.priority)
    if args.self_test:
        result = self_test()
        return lab.print_result(result, result["都对"])
    if not args.work:
        parser.error("要给 --work")
    args.host_work = args.work
    if args.trial:
        args.work = os.path.join(args.work, "试跑")
    if args.host:
        result = host_begin(args.host_work) if args.host == "begin" else host_end(args.host_work)
        return lab.print_result(result, result["读完"])
    if args.boot_image:
        if not args.how or not args.output or os.path.exists(args.output) or not os.path.isfile(args.boot_image):
            parser.error("--boot-image 要给一份在的镜像、--how、和一个还没有的 --output 文件夹")
        result = boot_image(args)
        return lab.print_result(result, result["读完"])
    manifest = read_manifest(args.manifest)
    if args.merge:
        result = merge(manifest, args.work)
        with open(args.merge, "x") as file:
            json.dump(result, file, ensure_ascii=False, indent=1)
        return lab.print_result({key: value for key, value in result.items() if key != "每一遍"}, True)
    if args.boot:
        result = run_boot(args, manifest)
        return lab.print_result(result, result["读完"])
    if not args.row:
        parser.error("要给 --row、--boot、--merge、--host、--ram-boot 或者 --self-test")
    row = find_row(manifest, args.row)
    if row["阶段"] not in JUDGES and not args.power:
        parser.error("碰路由器的一遍要给 --power：这一次引导是断电上电以后，还是不断电重启以后")
    if args.only and (row["阶段"] != "queues" or not set(args.only) <= set(QUEUE_SEGMENTS)):
        parser.error("--only 只给 queues 阶段用，名字要是那 20 段里的")
    folder = os.path.join(args.work, "读数")
    tail = "" if args.attempt == 1 else f"-第{args.attempt}次"
    summary = os.path.join(folder, f"结果-{args.row}{tail}.json")
    args.output = os.path.join(folder, args.row + tail)
    if os.path.exists(summary) or os.path.exists(args.output):
        parser.error(f"{args.row} 的第 {args.attempt} 次已经做过了：重做要给 --attempt 一个没有用过的次数")
    if row["阶段"] in JUDGES:
        os.makedirs(folder, exist_ok=True)
        result = (JUDGES[row["阶段"]] or stage_judge)(manifest, row, args.work)
    else:
        e3.BRIDGE_SNAPSHOT = os.path.join(args.host_work, "主机br-lan-开工以前.txt")
        e4.LAYOUT = "万兆口四个"
        lab.stop_on_signals()
        os.makedirs(args.output)
        try:
            result = router_stage(args, manifest, row)
        except (RuntimeError, ValueError, KeyError, IndexError, OSError, TimeoutError, termios.error,
                subprocess.SubprocessError) as error:
            # 外部边界：串口、设备、主机网卡的错误，和读回来的东西认不出，都照实报出来，不往上抛。
            result = {"读完": False, "原因": str(error)}
    result.update({"代号": "E-0009", "这一次": args.row, "阶段": row["阶段"]})
    if result["读完"]:
        result.setdefault("采集号", uuid.uuid4().hex)
        with open(summary, "x") as file:
            json.dump(result, file, ensure_ascii=False, indent=1)
        result = {"代号": "E-0009", "这一次": args.row, "阶段": row["阶段"], "读完": True, "摘要写在": summary,
                  "身份不成立的原因": result.get("身份", {}).get("不成立的原因", []),
                  "没有通过的判据": [check["编号"] + "：" + check["看什么"] for check in result.get("判据", []) if check.get("通过") is False],
                  "没有判的判据": [[check["编号"], check["结论"]] for check in result.get("判据", []) if "通过" not in check and "结论" in check]}
    return lab.print_result(result, result["读完"])


if __name__ == "__main__":
    sys.exit(main())
