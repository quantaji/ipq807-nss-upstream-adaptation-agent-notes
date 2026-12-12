// SPDX-License-Identifier: GPL-2.0-only
/*
 * E-0009 experiment only: read and write words at physical addresses from
 * the router's shell. It changes nothing in any driver and is not part of
 * the image.
 *
 * Write a line to /sys/kernel/debug/e9peek/cmd:
 *   r ADDR COUNT        read COUNT words from ADDR on
 *   m ADDR MASK VALUE   read the word at ADDR, replace the bits of MASK by
 *                       those of VALUE, write it back
 * and read the words back from /sys/kernel/debug/e9peek/out, one "ADDR:
 * VALUE" line each. After "m" the line holds the word as it was before and
 * a second line holds it as it reads after the write.
 */

#include <linux/cleanup.h>
#include <linux/debugfs.h>
#include <linux/errno.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/seq_file.h>
#include <linux/sprintf.h>
#include <linux/string.h>
#include <linux/types.h>
#include <linux/uaccess.h>

#define E9PEEK_MAX_WORDS	1280

static DEFINE_MUTEX(e9peek_lock);
static struct dentry *e9peek_dir;
static u64 e9peek_addr;
static u32 e9peek_words[E9PEEK_MAX_WORDS];
static unsigned int e9peek_count;

static ssize_t e9peek_cmd_write(struct file *file, const char __user *buf,
				size_t len, loff_t *pos)
{
	unsigned long long addr, a, b;
	void __iomem *p;
	char line[80];
	unsigned int i;
	char op;
	int n;

	if (len >= sizeof(line))
		return -EINVAL;
	if (copy_from_user(line, buf, len))
		return -EFAULT;
	line[len] = '\0';

	n = sscanf(line, "%c %lli %lli %lli", &op, &addr, &a, &b);
	if (n < 3 || (addr & 3))
		return -EINVAL;

	guard(mutex)(&e9peek_lock);

	if (op == 'r' && n == 3 && a >= 1 && a <= E9PEEK_MAX_WORDS) {
		p = ioremap(addr, a * 4);
		if (!p)
			return -ENOMEM;
		for (i = 0; i < a; i++)
			e9peek_words[i] = readl(p + i * 4);
		iounmap(p);
		e9peek_addr = addr;
		e9peek_count = a;
	} else if (op == 'm' && n == 4) {
		p = ioremap(addr, 4);
		if (!p)
			return -ENOMEM;
		e9peek_words[0] = readl(p);
		writel((e9peek_words[0] & ~(u32)a) | ((u32)b & (u32)a), p);
		e9peek_words[1] = readl(p);
		iounmap(p);
		e9peek_addr = addr;
		e9peek_count = 2;
	} else {
		return -EINVAL;
	}

	return len;
}

static const struct file_operations e9peek_cmd_fops = {
	.owner = THIS_MODULE,
	.write = e9peek_cmd_write,
};

static int e9peek_out_show(struct seq_file *s, void *unused)
{
	unsigned int i;

	guard(mutex)(&e9peek_lock);

	/* After "m" both lines are the one word: before, then after */
	for (i = 0; i < e9peek_count; i++)
		seq_printf(s, "%08llx: %08x\n",
			   e9peek_count == 2 && i ? e9peek_addr :
						    e9peek_addr + i * 4,
			   e9peek_words[i]);

	return 0;
}
DEFINE_SHOW_ATTRIBUTE(e9peek_out);

static int __init e9peek_init(void)
{
	e9peek_dir = debugfs_create_dir("e9peek", NULL);
	debugfs_create_file("cmd", 0200, e9peek_dir, NULL, &e9peek_cmd_fops);
	debugfs_create_file("out", 0400, e9peek_dir, NULL, &e9peek_out_fops);

	return 0;
}
module_init(e9peek_init);

static void __exit e9peek_exit(void)
{
	debugfs_remove_recursive(e9peek_dir);
}
module_exit(e9peek_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("E-0009 experiment: physical memory peek");
