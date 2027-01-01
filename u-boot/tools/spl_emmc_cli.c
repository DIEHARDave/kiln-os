// SPDX-License-Identifier: GPL-2.0+
/*
 * Host driver for the SPL's eMMC setup (arch/mips/mach-jz47xx/x2600/
 * spl_emmc.c, which test_spl_emmc.py takes out of the patches, its #include
 * lines cut, into spl_emmc.inc), for test_spl_emmc.py:
 *
 *   spl_emmc_cli CARD USB
 *
 * A simulated MSC0 with a virtual clock (udelay() moves it) and the
 * watchdog. CARD: ok; dead (no response: the controller's command timeout);
 * silent (the controller never says anything); busy (CMD1 is answered, the
 * card never gets ready); inhibit (the CMD line never gets free); second
 * (dead until the controller's second reset); cmd7 (CMD7 gets a CRC error);
 * noreset (the controller's reset never ends). USB: 1 for a start over USB.
 * Prints the SPL's own lines, then "init RET ms MS resets N cmd0 N"; "WATCHDOG"
 * and exit 3 when the watchdog would have reset the board.
 */
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;

#define __iomem
#define BIT(n)			(1U << (n))
#define IS_ENABLED(x)		0	/* CONFIG_AD5X_SPL_CHAINLOAD only */
#define X2600_EXCLK_DS_POC	BIT(31)
#define AD5X_SPL_WDT_MS		10000

static const char *card;
static uint64_t now_us, wdt_us;
static u32 regs[0x40], cdr = 0x40308000, resets, cmd0;

static void udelay(u32 us)
{
	now_us += us;
	if (now_us > wdt_us) {
		printf("WATCHDOG at %u ms\n", (u32)(now_us / 1000));
		exit(3);
	}
}

static void mdelay(u32 ms) { udelay(ms * 1000); }
static uint64_t get_ticks(void) { return now_us * 24; }
static void x2600_wdt_start(u32 ms) { wdt_us = now_us + ms * 1000ULL; }
static u32 x2600_msc_pads_1v8(void) { return X2600_EXCLK_DS_POC; }

static bool is(const char *s) { return !strcmp(card, s); }

static u32 sim_read(uintptr_t a)
{
	u32 off = a - 0xb3450000;

	if (a == 0xb0000068)
		return cdr;
	if (off >= 0x100)
		return 0;
	if (off == 0x24)	/* present state: CMD and DAT lines high */
		return 0x01f00000 | (is("inhibit") ? 1 : 0);
	if (off == 0x2c)	/* clock stable; the reset bits clear */
		return 2 | (is("noreset") ? 1 << 24 : 0);
	return regs[off / 4];
}

static void sim_cmd(u32 cmd)
{
	u32 idx = cmd >> 8;
	bool dead = is("dead") || (is("second") && resets < 2);

	cmd0 += idx == 0;
	regs[0x30 / 4] = 0;
	if (is("silent"))
		return;
	if (dead && idx) {
		regs[0x30 / 4] = 0x00018000;	/* error, command timeout */
		return;
	}
	if (is("cmd7") && idx == 7) {
		regs[0x30 / 4] = 0x00028001;	/* done, error, CRC */
		return;
	}
	regs[0x30 / 4] = 1 | ((cmd & 3) == 3 ? 2 : 0);
	regs[0x10 / 4] = idx == 1 ? (is("busy") ? 0x40ff8080 : 0xc0ff8080) :
			 4 << 9;		/* tran */
}

static void sim_write(u32 v, uintptr_t a)
{
	u32 off = a - 0xb3450000;

	if (a == 0xb0000068)
		cdr = v & ~BIT(28);
	else if (off == 0x0e)
		sim_cmd(v);
	else if (off == 0x2f)
		resets += v & 1;
	else if (off == 0x30)
		regs[off / 4] &= ~v;
}

#define readl(a)		sim_read((uintptr_t)(a))
#define writel(v, a)		sim_write(v, (uintptr_t)(a))
#define writew(v, a)		sim_write(v, (uintptr_t)(a))
#define writeb(v, a)		sim_write(v, (uintptr_t)(a))
#define clrbits_le32(a, b)	writel(readl(a) & ~(b), a)
#define setbits_le32(a, b)	writel(readl(a) | (b), a)
#undef puts
#define puts(s)			fputs(s, stdout)

#include "spl_emmc.inc"

int main(int argc, char **argv)
{
	int ret;

	if (argc != 3)
		return 2;
	card = argv[1];
	x2600_wdt_start(AD5X_SPL_WDT_MS);
	ret = ad5x_emmc_init(atoi(argv[2]));
	printf("init %d ms %u resets %u cmd0 %u\n", ret, (u32)(now_us / 1000),
	       resets, cmd0);
	return 0;
}
