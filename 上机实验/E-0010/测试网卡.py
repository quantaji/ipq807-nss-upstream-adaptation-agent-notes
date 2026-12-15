"""只识别接在 lan3 的已确认 Realtek。名称本身不能证明网卡身份。"""
from pathlib import Path
import json
import subprocess
import os

ROOT = Path("/tmp/E-0010")


def run(*cmd):
    proc = subprocess.run(cmd, text=True, capture_output=True, timeout=100,
                          env=dict(os.environ, LC_ALL="C"))
    if proc.returncode:
        raise RuntimeError(f"{cmd[0]} 读取或设置测试口失败，退出码 {proc.returncode}")
    return proc.stdout.strip()


def validate(expected, driver, vendor, product, permanent):
    if (driver, vendor, product) != ("r8152", "0bda", "8156"):
        raise RuntimeError("目标不是用户指定的 Realtek RTL8156")
    if "enx"+permanent.replace(":", "").lower() != expected:
        raise RuntimeError("eth0 永久地址与项目测试网卡不符")


def select(e9):
    dev = Path("/sys/class/net/eth0/device").resolve(strict=True)
    usb = dev.parent
    permanent = run("ethtool", "-P", "eth0").split()[-1]
    validate(e9.e3.USB, (dev/"driver").resolve().name,
             (usb/"idVendor").read_text().strip(), (usb/"idProduct").read_text().strip(), permanent)
    e9.e3.USB = e9.e4.USB = "eth0"
    e9.HOST_NIC["lan3"] = e9.NEIGH_DEVICE["lan3"] = "eth0"
    e9.NIC_LABEL["eth0"] = "USB网卡"
    e9.PATHS["lan3"] = ("eth0", *e9.PATHS["lan3"][1:])


def workdir(root, begin=False):
    root = Path(root)
    dirs = [d for d in root.glob("续测-*") if d.is_dir() and d.name[3:].isdigit()]
    num = max([int(d.name[3:]) for d in dirs], default=0)
    if begin:
        if num and not (root/f"续测-{num}"/"已收工.json").exists():
            raise RuntimeError("仍有本轮网络未收工")
        num += 1
        (root/f"续测-{num}").mkdir()
    if not num:
        raise RuntimeError("找不到本次主机开工记录")
    return root/f"续测-{num}"


def state():
    fields = run("nmcli","-g","GENERAL.NM-MANAGED,GENERAL.STATE,GENERAL.CON-UUID,GENERAL.AUTOCONNECT",
                 "device","show","eth0").splitlines()
    routes = json.loads(run("ip","-j","-4","route","show","default"))
    return {"托管":fields[0], "状态":fields[1].split()[0], "连接":fields[2],
            "自动连接":fields[3], "备用":[(r.get("gateway",""),r.get("metric",0)) for r in routes if r.get("dev")=="eth0"],
            "其他默认":[(r.get("dev"),r.get("gateway",""),r.get("metric",0)) for r in routes if r.get("dev")!="eth0"]}


def safe_route(old):
    return bool(old["其他默认"]) and (not old["备用"] or
           min(x[1] for x in old["备用"]) > min(x[2] for x in old["其他默认"]))


def suspend(directory):
    old=state()
    if not safe_route(old) or old["状态"] not in ("30","100") or old["托管"]!="yes":
        raise RuntimeError("测试网卡状态不符或承担主路由")
    with (directory/"测试口开工前.json").open("x") as f:
        json.dump(old,f,ensure_ascii=False)
    if old["状态"]=="100":
        run("sudo","-n","nmcli","device","disconnect","eth0")
    run("sudo","-n","nmcli","device","set","eth0","autoconnect","no")
    after=state()
    if after["备用"] or old["其他默认"]!=after["其他默认"]:
        raise RuntimeError("主路由变化或 eth0 仍有默认路由")
    return after


def reconnect(directory):
    old=json.loads((directory/"测试口开工前.json").read_text())
    if old["状态"]=="100":
        run("sudo","-n","nmcli","--wait","75","connection","up","uuid",old["连接"],"ifname","eth0")
    run("sudo","-n","nmcli","device","set","eth0","autoconnect",old["自动连接"])
    after=json.loads(json.dumps(state()))
    result={"开工前":old,"恢复后":after,"一致":old==after}
    return result

