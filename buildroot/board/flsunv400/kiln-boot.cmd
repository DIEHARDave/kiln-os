# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln V400: start this slot's kernel (/boot/kiln-boot.scr in the slot).
#
# boot.scr on the card's boot partition (boot/boot.cmd) chose this slot and
# runs this file from the slot, so every release carries its own way of
# starting and an update tries it together with the new rootfs.
# boot.scr sets:
#   devnum      the card's mmc device
#   kiln_boot   the slot (a or b), kiln_part its partition, kiln_root its
#               /dev name
#   kiln_guard  1 while the slot is on trial
# The kernel is mainline Linux built with this rootfs (/boot/Image, its
# device tree next to it, the modules in /lib/modules). This returns only
# when it could not start it; boot.scr then tries itself.
#
# Trial starts are guarded by the SoC watchdog (sun6i layout at 0x030090a0:
# CTRL +0x10, CFG +0x14, MODE +0x18): armed here with its longest time,
# 16 s, to reset the whole system, and kept alive by S00kiln-boot-wdt until
# start-up has finished (S99kiln-slot). A kernel or a start-up that hangs is
# reset and counts as a failed start (boot.scr: two, then back).
# kiln_guard=1 on the kernel command line tells S00kiln-boot-wdt. The
# kernel reaches init about 3 s after booti.
if test "${kiln_guard}" = 1; then
	setenv kiln_wdt "mw.l 0x030090b4 1; mw.l 0x030090b8 0xb0; mw.l 0x030090b0 0x14af; mw.l 0x030090b8 0xb1"
	setenv kiln_gargs kiln_guard=1
	echo "Kiln V400: start on trial: watchdog armed"
else
	setenv kiln_wdt "true"
	setenv kiln_gargs
fi
if ext4load mmc ${devnum}:${kiln_part} ${kernel_addr_r} /boot/Image && ext4load mmc ${devnum}:${kiln_part} ${fdt_addr_r} /boot/sun50i-a133-flsun-speeder-pad.dtb; then
	echo "Kiln V400: kernel, slot ${kiln_boot}"
	fdt addr ${fdt_addr_r}
	fdt resize
	# BL31 (TF-A) lives here
	fdt rsvmem add 0x48000000 0x1000000
	# fbcon: the kernel's boot logo (the Kiln logo, bootlogo.py
	# --kernel) once, centred, where S05kiln-display's logo goes
	# later; no blinking text cursor on it
	setenv bootargs console=ttyS0,115200 root=${kiln_root} ro rootwait panic=10 init=/sbin/init cma=32M fbcon=logo-count:1 fbcon=logo-pos:center vt.global_cursor_default=0 kiln_script=slot ${kiln_gargs}
	run kiln_wdt
	booti ${kernel_addr_r} - ${fdt_addr_r}
	mw.l 0x030090b8 0
fi
echo "Kiln V400: slot ${kiln_boot}: could not start its kernel"
