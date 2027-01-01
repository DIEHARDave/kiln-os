# SPDX-License-Identifier: GPL-3.0-or-later
echo "Kiln T1: boot script 3"
# The card's boot script: boot.scr on the KILNLOG partition (p4), which the
# Kiln U-Boot runs before its own boot_fit (uboot/patches/0001). Kiln OS on
# the eMMC (kiln-emmc-install) has the same partitions and runs the same
# script from the eMMC's p4: devtype and devnum name the disk U-Boot
# started from, and each slot's PARTUUID is read from that disk (the
# card's are 4b494c4e-..., the eMMC's 4b494c45-...). Starting takes two
# scripts:
#   boot.scr (this file): chooses the rootfs slot (each new slot is tried
#     at most twice), then hands over to the chosen slot's own script.
#     Updates (kiln-t1-update) do not change it.
#   /boot/kiln-boot.scr in each slot (boot/kiln-boot.cmd): starts that
#     slot's kernel. Every release carries its own kernel and script, so an
#     update tries them together with the new rootfs.
# When neither starts a kernel, this returns and U-Boot starts the boot
# partition's FIT (p3: the image's kernel, root on slot A), as before A/B.
# The "boot script N" line above is this file's version.
# No single quotes outside comments: this U-Boot's shell (hush) fails on
# one even inside double quotes ("syntax error") and skips the rest.
#
# Rootfs slots: A (p5) and B (p6). The slot state lives in one raw sector
# of the misc partition (p2, 12 MiB into the card; the state is 1 MiB into
# it, sector 0x6800), as name=value lines padded with NULs:
#   kiln_slot    the slot that starts (a or b)
#   kiln_try     a slot to try (written by kiln-t1-update)
#   kiln_tries   how often it was started
#   kiln_failed  a slot that was tried twice and never finished starting
#   kiln_ram     factory: start the RAM tool once (kiln-flsun-factory)
# A raw sector rather than a file: this U-Boot's FAT writing (2017.09) is
# not to be trusted with the KILNLOG partition. S99kiln-slot makes a tried
# slot kiln_slot once its start-up has finished; after two starts that
# never got there (a kernel panic restarts after 10 s: panic=10) this goes
# back to kiln_slot and records kiln_failed.
setenv kiln_taddr 0x09e00000
setenv kiln_saddr 0x09f00000
setenv kiln_slot a
setenv kiln_try
setenv kiln_tries 0
setenv kiln_failed
setenv kiln_ram
mmc dev ${devnum}
mw.b ${kiln_taddr} 0 0x200
if mmc read ${kiln_taddr} 0x6800 1; then
	env import -t ${kiln_taddr} 0x200
fi
if test "${kiln_slot}" != b; then
	setenv kiln_slot a
fi
if test -n "${kiln_try}" && test "${kiln_try}" != a && test "${kiln_try}" != b; then
	setenv kiln_try
fi
# The RAM tool (kiln-flsun-factory, Kiln OS on the eMMC): the running
# slot's kernel and device tree with KILNLOG's kiln-ram.cpio.gz as its
# ramdisk, which writes FLSun's factory system to the eMMC from a USB
# stick. Once only: kiln_ram is cleared on the eMMC before the kernel
# starts, so any failure to start it ends in Kiln OS as before.
if test "${kiln_ram}" = factory; then
	setenv kiln_ram
	mw.b ${kiln_taddr} 0 0x200
	if env export -t ${kiln_taddr} kiln_slot kiln_try kiln_tries kiln_failed && mmc write ${kiln_taddr} 0x6800 1; then
		if test "${kiln_slot}" = b; then
			setenv kiln_part 6
		else
			setenv kiln_part 5
		fi
		setenv kiln_faddr 0x08800000
		echo "Kiln T1: the RAM tool (slot ${kiln_slot} kernel)"
		if load ${devtype} ${devnum}:${kiln_part} ${kernel_addr_c} /boot/zImage && load ${devtype} ${devnum}:${kiln_part} ${kiln_faddr} /boot/rv1109-flsun-t1pro.dtb && load ${devtype} ${devnum}:4 ${ramdisk_addr_r} kiln-ram.cpio.gz; then
			setenv kiln_rsize ${filesize}
			fdt addr ${kiln_faddr}
			fdt resize 1024
			if fdt get value kiln_args /chosen bootargs; then
				fdt set /chosen bootargs "${kiln_args} kiln.ram=factory"
				bootz ${kernel_addr_c} ${ramdisk_addr_r}:${kiln_rsize} ${kiln_faddr}
			fi
		fi
		echo "Kiln T1: the RAM tool did not start"
	fi
fi
setenv kiln_boot ${kiln_slot}
if test -n "${kiln_try}"; then
	if test "${kiln_tries}" = 0; then
		setenv kiln_tries 1
	elif test "${kiln_tries}" = 1; then
		setenv kiln_tries 2
	else
		setenv kiln_tries 3
	fi
	if test "${kiln_tries}" = 3; then
		echo "Kiln T1: slot ${kiln_try} did not start twice: back to slot ${kiln_slot}"
		setenv kiln_failed ${kiln_try}
		setenv kiln_try
		setenv kiln_tries 0
	else
		setenv kiln_boot ${kiln_try}
		echo "Kiln T1: trying slot ${kiln_try} (start ${kiln_tries} of 2)"
	fi
	mw.b ${kiln_taddr} 0 0x200
	if env export -t ${kiln_taddr} kiln_slot kiln_try kiln_tries kiln_failed; then
		mmc write ${kiln_taddr} 0x6800 1
	fi
fi
if test "${kiln_boot}" = b; then
	setenv kiln_part 6
	setenv kiln_uuid 4b494c4e-0006-4b49-8000-4b494c4e0006
else
	setenv kiln_part 5
	setenv kiln_uuid 4b494c4e-0005-4b49-8000-4b494c4e0005
fi
# The slot partition's own PARTUUID on the disk U-Boot started from (the
# eMMC has other ones than the card); the card's above if it can't be read
part uuid ${devtype} ${devnum}:${kiln_part} kiln_uuid
echo "Kiln T1: slot ${kiln_boot} (${devtype} ${devnum}, p${kiln_part}, ${kiln_uuid})"
# Hand over to the slot's own script. It gets devtype, devnum, kiln_boot,
# kiln_part and kiln_uuid, and returns only if it could not start a kernel.
if test -e ${devtype} ${devnum}:${kiln_part} /boot/kiln-boot.scr && load ${devtype} ${devnum}:${kiln_part} ${kiln_saddr} /boot/kiln-boot.scr; then
	source ${kiln_saddr}
	echo "Kiln T1: kiln-boot.scr of slot ${kiln_boot} started no kernel"
else
	echo "Kiln T1: slot ${kiln_boot} has no /boot/kiln-boot.scr"
fi
echo "Kiln T1: starting the kernel of the boot partition (slot A)"
