#!/usr/bin/env python3
"""本轮两个实验的引导入口。保留项目引导与网络处理，只用别名落盘。"""
import dataclasses
import importlib.util
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import threading

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
TOOLS=HERE.parents[1]/"脚本"
WORK=Path("/tmp/E-0010")
USB_NAME="USB网卡"


def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    obj=importlib.util.module_from_spec(spec)
    sys.modules[name]=obj
    spec.loader.exec_module(obj)
    return obj


e9=module("boot9",HERE.parent/"E-0009/E-0009.py")
usb=module("usb10",HERE/"测试网卡.py")
host_original=e9.host
open_original=e9.lab.open_serial
network=module("net10",TOOLS/"test-network.py")
boot=module("boot10",TOOLS/"boot-ram.py")


def redact(text):
    return e9.masked(text.replace(e9.e4.USB,USB_NAME))


def encode(steps):
    return redact(json.dumps({"steps":[dataclasses.asdict(s) for s in steps]},ensure_ascii=False))


def save_state(path,steps):
    tmp=path.with_name(path.name+".new")
    tmp.write_text(encode(steps)+"\n")
    tmp.replace(path)


def decode(text):
    return [network.Step(**item) for item in json.loads(text.replace(USB_NAME,e9.e4.USB))["steps"]]


def restore(args):
    steps=decode(args.state.read_text())
    failures=network.undo_all(args.state,steps)
    return {"action":"restore","steps":json.loads(encode(steps))["steps"],
            "error":str(failures)+" 步未恢复" if failures else None}


def call_host(argv,folder,name,timeout=60):
    if len(argv)>5 and Path(argv[4]).resolve()==TOOLS/"test-network.py":
        argv=argv[:4]+[str(HERE/"引导.py"),"--network"]+[USB_NAME if a==e9.e4.USB else a for a in argv[5:]]
    return host_original(argv,folder,name,timeout)


def masked_open(device,baud,log_path=None):
    port=open_original(device,baud,log_path)
    if port.log:
        port.log=e9.MaskedLog(port.log)
    return port


def log_server(pipe,path):
    with pipe,path.open("w") as log:
        for line in pipe:
            log.write(redact(line))
            log.flush()


def start_tftp(args):
    root=args.output/"tftp"
    root.mkdir()
    served=root/args.filename
    shutil.copyfile(args.image,served)
    served.chmod(0o644)
    # 配置参数只递给进程。不得把带硬件地址的接口名写入配置文件。
    argv=["dnsmasq","--keep-in-foreground","--conf-file=","--port=0",
          "--listen-address="+str(args.server_address),"--bind-dynamic",
          "--enable-tftp="+args.interface,"--tftp-root="+str(root),
          "--log-facility=-","--pid-file=","--user="+pwd.getpwuid(os.geteuid()).pw_name]
    log=args.output/"tftp.log"
    log.touch(exist_ok=False)
    p=subprocess.Popen(e9.lab.in_netns(argv,args.netns),stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors="replace")
    threading.Thread(target=log_server,args=(p.stdout,log)).start()
    return p


def boot_child(args,how,limit,folder,number=1):
    suffix="" if number==1 else f"-第{number}回"
    cmd=["sudo","-n",sys.executable,"-B",str(HERE/"引导.py"),"--ram-boot","--image",args.boot_image,
         "--interface",USB_NAME,"--start","reboot" if how==e9.HOW_REBOOT else "waiting",
         "--serial",args.device,"--timeout",str(limit),"--ssh","root@"+e9.e3.ROUTER_LAN,
         e9.e3.ENO2_ADDRESS,"eno2","--output",str(Path(folder)/("引导"+suffix))]
    with (Path(folder)/("引导脚本的标准输出"+suffix+".txt")).open("x") as out, \
         (Path(folder)/("引导脚本的标准错误"+suffix+".txt")).open("x") as err:
        return subprocess.Popen(cmd,stdout=out,stderr=err,stdin=subprocess.DEVNULL)


def report(result,ok):
    print(redact(json.dumps(result,ensure_ascii=False)))
    return 0 if ok else 1


def self_test():
    step=network.Step("配置 "+e9.e4.USB,["dev",e9.e4.USB],[["dev",e9.e4.USB]])
    step.done=True
    raw=encode([step])
    assert e9.e4.USB not in raw and decode(raw)==[step]
    assert redact("x "+e9.e4.USB)=="x "+USB_NAME
    assert e9.power_problem({},'x',e9.COLD)
    print('{"self_test":true}')


def main():
    if sys.argv[1:]==["--self-test"]:
        self_test()
        return 0
    usb.select(e9)
    e9.lab.print_result=report
    if sys.argv[1:2]==["--network"]:
        network.save=save_state
        network.restore=restore
        sys.argv=[str(TOOLS/"test-network.py")]+[e9.e4.USB if v==USB_NAME else v for v in sys.argv[2:]]
        return network.main()
    if sys.argv[1:2]==["--ram-boot"]:
        e9.lab.open_serial=masked_open
        once=boot.read_identity
        boot.read_identity=lambda port,result:e9.read_identity_again(once,boot.QUIET_SECONDS,port,result)
        boot.start_tftp=start_tftp
        sys.argv=[str(TOOLS/"boot-ram.py")]+[e9.e4.USB if v==USB_NAME else v for v in sys.argv[2:]]
        return boot.main()
    if "--work" not in sys.argv or Path(sys.argv[sys.argv.index("--work")+1]).resolve()!=WORK:
        raise SystemExit("只用本轮工作目录")
    if "--boot-image" in sys.argv:
        file=Path(sys.argv[sys.argv.index("--boot-image")+1]).resolve()
        items=[*json.loads((HERE/"清单.json").read_text())["镜像"].values(),
               *json.loads((HERE.parent/"E-0011/清单.json").read_text())["产物"].values()]
        if not any(file==Path(item["文件"]) and e9.file_digest(file,"sha256")==item["sha256"] for item in items):
            raise ValueError("镜像路径或校验值不符")
    elif "--host" not in sys.argv:
        raise SystemExit("仅支持开工、内存引导和收工")
    e9.host=call_host
    e9.start_boot_child=boot_child
    action=sys.argv[sys.argv.index("--host")+1] if "--host" in sys.argv else None
    directory=usb.workdir(WORK,begin=action=="begin")
    sys.argv[sys.argv.index("--work")+1]=str(directory)
    if action=="begin":
        try:
            usb.suspend(directory)
            result=e9.host_begin(str(directory))
            result["网络目录"]=str(directory)
            if not result["判据"][0]["通过"]:
                raise RuntimeError("网桥开工条件没有成立")
            return report(result,True)
        except BaseException:
            try:
                if (directory/"主机-开工以前.json").exists():
                    e9.host_end(str(directory))
            finally:
                if (directory/"测试口开工前.json").exists():
                    report(usb.reconnect(directory),False)
            raise
    if action=="end":
        if (directory/"已收工.json").exists():
            return report(json.loads((directory/"已收工.json").read_text()),True)
        try:
            result=e9.host_end(str(directory))
        finally:
            restored=usb.reconnect(directory)
        result["Realtek恢复"]=restored
        ok=bool(result.get("判据") and result["判据"][0]["通过"] and restored["一致"])
        if ok:
            with (directory/"已收工.json").open("x") as f:
                f.write(redact(json.dumps(result,ensure_ascii=False)))
        return report(result,ok)
    return e9.main()


if __name__=="__main__":
    sys.exit(main())

