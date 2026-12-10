#!/usr/bin/env python3
"""离线核"收包环的健康状态"的先后（报告第 1.13 节丁）。不要路由器。

做法：从正式源码 edma.c 里把 edma_fill_empty_note 和 edma_fault_work 两个函数的原文取出来，一个字不改，
和下面一小段代替内核的 C 代码拼在一起，用主机的编译器编成一个只在主机上跑的小程序，放在临时文件夹里，跑完就删。
这个小程序不进任何产物。

代替内核的那一小段照目标内核 6.18.44 的源码写（net/devlink/health.c 第 131、566、567、665 到 667、705、706 行，
kernel/workqueue.c 第 1211 到 1220、3255 到 3260 行）：上报一次，出错次数加一、状态写成"出错"；改状态时一样就返回；
排后台工作时它正在跑就记下来，跑完再跑一遍。它是照源码写的模型，不是内核本身。

"别的核心"的动作（某个环空了、某个环补好了）可以插在后台工作的每一个点上：每一次拿锁以前、放锁以后、
每一次调内核接口以前和以后、后台工作的两遍之间。

用法：
  核健康状态的先后.py              取代码树里的正式源码
  核健康状态的先后.py --source 路径  取别的一份 edma.c

结果是标准输出最后一行的一个 JSON 对象。退出码 0 表示每一样都和该是的一样，1 表示有不一样的。
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "..", "..", "worktrees", "openwrt-nss-adaptation-workrepo", "target", "linux", "qualcommax",
                      "files", "drivers", "net", "ethernet", "qualcomm", "ipq807x", "edma.c")
FIRST = "void edma_fill_empty_note("
SECOND = "static void edma_fault_work("
# "两样都是空的才算可以报健康"的那一句；对照的时候换成"照样报健康"。
DECISION = "fill_healthy = !edma->fill_empty && !edma->fill_unreported;"

# 代替内核的那一小段。两个函数用到的结构只写它们用到的成员。
BEFORE = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
#define READ_ONCE(x) (x)
#define scnprintf snprintf
#define dev_err(dev, ...) ((void)0)

enum { DEVLINK_HEALTH_REPORTER_STATE_HEALTHY, DEVLINK_HEALTH_REPORTER_STATE_ERROR };
enum { EDMA_RING_FAULT_BAD_PAGE };
enum { AT_IDLE, AT_LOCK, AT_UNLOCK, AT_BEFORE_REPORT, AT_AFTER_REPORT, AT_BEFORE_STATE, AT_AFTER_STATE, AT_KINDS };

struct work_struct { int unused; };
struct device { int unused; };
struct devlink_health_reporter { int state; int errors; };
struct edma_ring { u8 id; };
struct edma_ring_fault { u8 kind; u8 ring; u32 slot; u32 word[2]; };
struct edma_hw_fault { u32 bits; u32 raw; };
struct edma {
	int misc_lock;
	u32 misc_pending;
	u32 misc_raw;
	bool ring_fault_pending;
	struct edma_ring_fault ring_fault;
	u8 fill_empty;
	u8 fill_unreported;
	bool fill_in_error;
	struct work_struct fault_work;
	int num_rx;
	struct edma_ring rxfill[4];
};
struct ppe_device {
	struct device *dev;
	bool health_ready;
	struct devlink_health_reporter *hw_reporter;
	struct devlink_health_reporter *ring_reporter;
	struct devlink_health_reporter *rxfill_reporter;
	struct edma edma;
};
static const struct { u32 bit; const char *what; } edma_misc_errors[] = { { 1, "x" } };

static void hook(int kind);
static void schedule_work(struct work_struct *work);
static int devlink_health_report(struct devlink_health_reporter *reporter, const char *msg, void *ctx);
static void devlink_health_reporter_state_update(struct devlink_health_reporter *reporter, int state);
#define spin_lock_irqsave(lock, flags) do { (flags) = 0; hook(AT_LOCK); } while (0)
#define spin_unlock_irqrestore(lock, flags) do { (void)(flags); hook(AT_UNLOCK); } while (0)

/* ---- 下面到"取出来的原文到这里为止"是从 edma.c 取出来的，一个字没有改 ---- */
"""

AFTER = r"""
/* ---- 取出来的原文到这里为止 ---- */

#define MAX_ACTIONS 8

/* 一个动作：哪个环，空了还是补好了；插在哪里。 */
struct action {
	int ring;
	bool empty;
	int slot;	/* 穷举用：在第几个点上做（点从 0 数） */
	int run;	/* 指名的先后用：在后台工作的第几遍里（从 1 数）；0 是两遍之间 */
	int kind;	/* 指名的先后用：哪一种点 */
	int occurrence;	/* 指名的先后用：这一遍里这一种点的第几次（从 1 数） */
	bool quiet;	/* 指名的先后用：两遍之间，而且要等到没有待处理的后台工作 */
};

static struct ppe_device device;
static struct devlink_health_reporter reporter;
static struct action actions[MAX_ACTIONS];
static int count, next, hooks, runs, reports, pending, in_work, in_other, truth, verbose, named, stuck;
static int reports_at[MAX_ACTIONS], seen[AT_KINDS];
static const char *kinds[] = { "两遍之间", "拿锁以前", "放锁以后", "上报以前", "上报以后", "改状态以前", "改状态以后" };

static void schedule_work(struct work_struct *work)
{
	(void)work;
	pending = 1;
}

static int devlink_health_report(struct devlink_health_reporter *r, const char *msg, void *ctx)
{
	(void)msg;
	(void)ctx;
	hook(AT_BEFORE_REPORT);
	r->errors++;
	r->state = DEVLINK_HEALTH_REPORTER_STATE_ERROR;
	reports++;
	if (verbose)
		printf("    后台工作上报一次：出错次数 %d，状态 出错\n", r->errors);
	hook(AT_AFTER_REPORT);
	return 0;
}

static void devlink_health_reporter_state_update(struct devlink_health_reporter *r, int state)
{
	hook(AT_BEFORE_STATE);
	if (r->state != state) {
		r->state = state;
		if (verbose)
			printf("    后台工作告诉内核：状态 健康\n");
	}
	hook(AT_AFTER_STATE);
}

static bool due(const struct action *a, int kind)
{
	if (!named)
		return a->slot <= hooks;
	if (a->run == 0)
		return kind == AT_IDLE && !in_work && (!a->quiet || !pending);
	return in_work && a->run == runs && a->kind == kind && a->occurrence == seen[kind];
}

/* 后台工作里的一个点，或者两遍之间：轮到的动作在这里做。动作自己拿锁、放锁时不再往里插。 */
static void hook(int kind)
{
	if (in_other)
		return;
	seen[kind]++;
	while (next < count && due(&actions[next], kind)) {
		struct action *a = &actions[next];

		if (verbose)
			printf("    别的核心：第 %d 组的环%s（后台工作第 %d 遍，%s）\n", a->ring,
			       a->empty ? "空了" : "补好了", in_work ? runs : 0, kinds[kind]);
		reports_at[next] = reports;
		truth = a->empty ? truth | BIT(a->ring) : truth & ~BIT(a->ring);
		next++;
		in_other = 1;
		edma_fill_empty_note(&device, &device.edma.rxfill[a->ring], a->empty);
		in_other = 0;
	}
	hooks++;
}

/*
 * 照 actions 走一遍，走到动作做完、没有待处理的后台工作为止。
 * 返回值的各位：1 走完时有环空着而状态不是出错；2 走完时没有环空着而状态不是健康；4 有一次"环空了"以后没有上报过。
 */
static int play(void)
{
	int i, bad = 0;

	memset(&device, 0, sizeof(device));
	memset(&reporter, 0, sizeof(reporter));
	memset(seen, 0, sizeof(seen));
	device.health_ready = true;
	device.rxfill_reporter = &reporter;
	device.edma.num_rx = 4;
	for (i = 0; i < 4; i++)
		device.edma.rxfill[i].id = 4 + i;
	next = hooks = runs = reports = pending = in_work = in_other = truth = stuck = 0;

	for (;;) {
		hook(AT_IDLE);
		if (pending) {
			pending = 0;
			runs++;
			memset(seen, 0, sizeof(seen));
			if (verbose)
				printf("  后台工作第 %d 遍\n", runs);
			in_work = 1;
			edma_fault_work(&device.edma.fault_work);
			in_work = 0;
			continue;
		}
		if (next == count)
			break;
		if (named && actions[next].run) {
			/* 指名的那个点在这份代码里走不到：后台工作不会再跑了 */
			stuck = 1;
			break;
		}
		if (!named)
			actions[next].slot = hooks;	/* 排在走完以后的点上，等于在没有待处理的工作时做 */
	}

	if (truth && reporter.state != DEVLINK_HEALTH_REPORTER_STATE_ERROR)
		bad |= 1;
	if (!truth && reporter.state != DEVLINK_HEALTH_REPORTER_STATE_HEALTHY)
		bad |= 2;
	for (i = 0; i < count; i++)
		if (actions[i].empty && reports == reports_at[i])
			bad |= 4;
	return bad;
}

static long walked, broken;
static int first_broken[MAX_ACTIONS * 2 + 2];

/* 穷举：前 depth 个动作的点已经定了；第 depth 个动作试遍从上一个动作的点到走完为止的每一个点。 */
static void search(int depth, int total)
{
	int slot, limit, i, bad;

	count = depth;
	bad = play();
	limit = hooks;
	if (depth == total) {
		walked++;
		if (bad) {
			if (!broken) {
				first_broken[0] = bad;
				for (i = 0; i < total; i++) {
					first_broken[1 + 2 * i] = actions[i].ring * 2 + actions[i].empty;
					first_broken[2 + 2 * i] = actions[i].slot;
				}
			}
			broken++;
		}
		return;
	}
	for (slot = depth ? actions[depth - 1].slot : 0; slot <= limit; slot++) {
		actions[depth].slot = slot;
		search(depth + 1, total);
	}
}

static void set(int index, int ring, bool empty, int run, int kind, int occurrence, bool quiet)
{
	actions[index] = (struct action){ ring, empty, 0, run, kind, occurrence, quiet };
}

static void show(const char *title, int total)
{
	int bad;

	printf("%s\n", title);
	named = verbose = 1;
	count = total;
	bad = play();
	named = verbose = 0;
	printf("  走完：状态 %s，出错次数 %d，后台工作跑了 %d 遍，待处理的后台工作 %d，还空着的环（位图）%d，违反 %d\n",
	       reporter.state == DEVLINK_HEALTH_REPORTER_STATE_ERROR ? "出错" : "健康", reporter.errors, runs, pending,
	       truth, bad);
	printf("结果 %s %d %d %d %d\n", stuck ? "指名的点走不到" : reporter.state == DEVLINK_HEALTH_REPORTER_STATE_ERROR ? "出错" : "健康",
	       reporter.errors, pending, truth, bad);
}

int main(void)
{
	int total, pattern, i, state[2];

	/* 先后一：第 0 组空了、上报了；它补好，后台工作处理这次恢复，算出可以报健康、还没有告诉内核时，第 1 组空了，一直不补。 */
	set(0, 0, true, 0, 0, 0, true);
	set(1, 0, false, 0, 0, 0, true);
	set(2, 1, true, 2, AT_UNLOCK, 2, false);
	show("先后一", 3);
	/* 先后二：接着第 1 组也补好了。 */
	set(3, 1, false, 0, 0, 0, true);
	show("先后二", 4);
	/* 先后三：两组同时空（后台工作还没有跑），都上报以后只补好第 0 组。 */
	set(0, 0, true, 0, 0, 0, false);
	set(1, 1, true, 0, 0, 0, false);
	set(2, 0, false, 0, 0, 0, true);
	show("先后三", 3);

	for (total = 1; total <= 4; total++) {
		for (pattern = 0; pattern < 1 << total; pattern++) {
			state[0] = state[1] = 0;
			for (i = 0; i < total; i++) {
				int ring = pattern >> i & 1;

				state[ring] = !state[ring];
				actions[i] = (struct action){ ring, state[ring], 0, 0, 0, 0, false };
			}
			search(0, total);
		}
	}
	printf("穷举 %ld %ld", walked, broken);
	for (i = 0; broken && i < 9; i++)
		printf(" %d", first_broken[i]);
	printf("\n");
	return 0;
}
"""


def extract(text):
    """从 edma.c 的全文里取出两个函数的原文：从头一个函数的定义，到后一个函数结尾的那个大括号。"""
    start, second = text.index(FIRST), text.index(SECOND)
    end = text.index("\n}\n", second) + 3
    if start > second:
        raise ValueError("两个函数的先后和预想的不一样")
    return text[start:end]


def build_and_run(body, folder, name):
    """把取出来的原文和代替内核的那一小段拼起来，编译、运行，返回它打印的每一行。"""
    source, program = os.path.join(folder, name + ".c"), os.path.join(folder, name)
    with open(source, "w") as file:
        file.write(BEFORE + body + AFTER)
    built = subprocess.run(["cc", "-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-o", program, source],
                           capture_output=True, text=True)
    if built.returncode:
        raise RuntimeError("小程序没有编成：" + built.stderr[-2000:])
    done = subprocess.run([program], capture_output=True, text=True, timeout=600)
    if done.returncode:
        raise RuntimeError(f"小程序的退出码是 {done.returncode}")
    return done.stdout.split("\n")


def read_output(lines):
    """小程序打印的行读成：三个先后各自走的过程和走完的样子、穷举走了几种排法、违反的几种。"""
    orders, title, exhaustive = {}, None, None
    for line in lines:
        if line.startswith("先后"):
            title = line.strip()
            orders[title] = {"走的过程": []}
        elif line.startswith("结果 "):
            state, errors, pending, truth, bad = line.split()[1:]
            orders[title].update({"走完的状态": state, "出错次数": int(errors), "待处理的后台工作": int(pending),
                                  "还空着的环（位图）": int(truth), "违反": int(bad)})
        elif line.startswith("穷举 "):
            numbers = [int(item) for item in line.split()[1:]]
            exhaustive = {"走了多少种排法": numbers[0], "违反的几种": numbers[1], "头一种违反的（违反的位、每个动作和它插的点）": numbers[2:]}
        elif title and line.strip():
            orders[title]["走的过程"].append(line.strip())
    return orders, exhaustive


def main():
    """取原文，编、跑两遍（原文一遍，换掉那一句的对照一遍），对着"该是"的核，打印一行 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=SOURCE, help="取哪一份 edma.c（默认是代码树里的正式源码）")
    args = parser.parse_args()
    with open(args.source) as file:
        text = file.read()
    body = extract(text)
    if body.count(DECISION) != 1:
        raise ValueError("取出来的原文里“两样都是空的才算可以报健康”的那一句不是正好一处")
    with tempfile.TemporaryDirectory() as folder:
        orders, exhaustive = read_output(build_and_run(body, folder, "原文"))
        _changed, control = read_output(build_and_run(body.replace(DECISION, "fill_healthy = true;"), folder, "对照"))
    expected = {"先后一": ("出错", 2, 0), "先后二": ("健康", 2, 0), "先后三": ("出错", 2, 0)}
    checks = [{"核什么": f"{title} 走完的状态、出错次数、待处理的后台工作", "该是": list(expected[title]),
               "实际": [order["走完的状态"], order["出错次数"], order["待处理的后台工作"]],
               "对": (order["走完的状态"], order["出错次数"], order["待处理的后台工作"]) == expected[title] and not order["违反"]}
              for title, order in orders.items()]
    checks.append({"核什么": "穷举：两个环、一到四个动作、每个动作插在每一个点上，违反的排法", "该是": 0,
                   "实际": exhaustive["违反的几种"], "对": exhaustive["违反的几种"] == 0 and exhaustive["走了多少种排法"] > 0})
    checks.append({"核什么": "对照：把“两样都是空的才算可以报健康”换成“照样报健康”，这个办法查不查得出毛病", "该是": "违反的排法不是 0",
                   "实际": control["违反的几种"], "对": control["违反的几种"] > 0})
    result = {"代号": "E-0008", "阶段": "核健康状态的先后", "读完": True, "取的源码": os.path.realpath(args.source),
              "源码的sha256": hashlib.sha256(text.encode()).hexdigest(), "取出来的原文几行": body.count("\n"),
              "三个先后": orders, "穷举": exhaustive, "对照": control, "每一样": checks, "都对": all(item["对"] for item in checks)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["都对"] else 1


if __name__ == "__main__":
    sys.exit(main())
