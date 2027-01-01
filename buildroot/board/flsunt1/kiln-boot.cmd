# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln T1: start this slot's kernel (/boot/kiln-boot.scr in the slot).
#
# boot.scr on the card's KILNLOG partition (boot/boot.cmd) chose this slot
# and runs this file from it, so every release carries its own way of
# starting and an update tries it together with the new rootfs. It sets:
#   devtype, devnum  the card
#   kiln_boot        the slot (a or b), kiln_part its partition, kiln_uuid
#                    its PARTUUID
# This returns only when it could not start the kernel.
#
# The kernel command line is the device tree's /chosen/bootargs (console,
# panic=10, root= of slot A for the boot partition's FIT) with this slot's
# root= and kiln_slot= added: Rockchip's U-Boot keeps the last root=.
# zImage goes to kernel_addr_c (it unpacks itself to the start of RAM), the
# device tree clear of the one U-Boot itself took from the boot partition.
# A slot on trial after an update (kiln_try is this slot, boot.scr counts
# its starts) starts with the SoC watchdog armed (DW at 0xff680000, 2^31
# cycles of pclk_wdt at 99 MHz, about 21.7 s, whole-system reset) and
# kiln_guard=1 on the command line: the kernel's dw_wdt driver takes it
# over and S00kiln-boot-wdt keeps it alive until start-up has finished.
# A kernel that hangs, or a start-up that never finishes, resets the
# printer and boot.scr counts a failed start (two, then it goes back).
echo "Kiln T1: slot ${kiln_boot}: kiln-boot.scr 2"
setenv kiln_guard
if test -n "${kiln_try}" && test "${kiln_try}" = "${kiln_boot}"; then
	setenv kiln_guard " kiln_guard=1"
fi
setenv kiln_faddr 0x08800000
if load ${devtype} ${devnum}:${kiln_part} ${kernel_addr_c} /boot/zImage && load ${devtype} ${devnum}:${kiln_part} ${kiln_faddr} /boot/rv1109-flsun-t1pro.dtb; then
	fdt addr ${kiln_faddr}
	fdt resize 1024
	if fdt get value kiln_args /chosen bootargs; then
		fdt set /chosen bootargs "${kiln_args} root=PARTUUID=${kiln_uuid} kiln_slot=${kiln_boot}${kiln_guard}"
		if test -n "${kiln_guard}"; then
			echo "Kiln T1: slot ${kiln_boot} on trial: watchdog armed"
			# pclk_wdt on (CRU CLKGATE_CON6 bit 14, write-masked), TOP 15,
			# enable with a system reset, restart the count
			mw.l 0xff490298 0x40000000
			mw.l 0xff680004 0xff
			mw.l 0xff680000 0x1
			mw.l 0xff68000c 0x76
		fi
		bootz ${kernel_addr_c} - ${kiln_faddr}
	fi
fi
echo "Kiln T1: slot ${kiln_boot}: could not start its kernel"
