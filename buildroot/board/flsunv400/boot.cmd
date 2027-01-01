# SPDX-License-Identifier: GPL-3.0-or-later
echo "Kiln V400: boot script 4"
# The card's boot script (boot.scr on the boot partition, KILNBOOT).
# Starting takes two scripts:
#   boot.scr (this file): chooses the rootfs slot (tried at most twice
#     after an update), then hands over to the chosen slot's own script.
#     Updates (kiln-v400-update) do not change it; kiln-v400-bootscript
#     installs a newer one (the old one is kept as boot/boot.scr, which
#     U-Boot runs if boot.scr fails).
#   /boot/kiln-boot.scr in each slot (boot/kiln-boot.cmd): starts that
#     slot's kernel. Every release carries its own, so an update tries it
#     together with the new rootfs.
# A slot whose script could not start a kernel starts with the steps at
# the end of this file. The "boot script N" line above is this file's
# version (kiln-v400-bootscript reads it).
#
# Version 4 names the root "ro" itself.
# Since version 3 there is one kernel: the slot's mainline kernel
# (/boot/Image and its device tree, built from source with the rootfs).
# Nothing is read from the pad's eMMC. A card from before still has
# flsun/ and kiln-kernel.txt on this partition; they are not used.
# The SPL sets the AXP806 LDOs (CONFIG_AXP806_SPEEDER_PAD_LDOS).
#
# Rootfs slot: A (p5) or B (p6). kiln-slot.txt on this partition says which
# (kiln_slot). An update (kiln-v400-update) writes the other slot and sets
# kiln_try: that slot is started at most twice; S99kiln-slot makes it
# kiln_slot once it has started. After two starts that never got there
# (a kernel panic restarts after 10 s: panic=10; a start that hangs is
# reset by the watchdog, armed by the slot's kiln-boot.scr: kiln_guard),
# this goes back to kiln_slot and records kiln_failed.
setenv kiln_guard
setenv kiln_slot a
setenv kiln_try
setenv kiln_tries 0
setenv kiln_failed
if load mmc ${devnum}:1 ${scriptaddr} kiln-slot.txt; then
	env import -t ${scriptaddr} ${filesize}
fi
setenv kiln_boot ${kiln_slot}
if test -n "${kiln_try}"; then
	if test ${kiln_tries} -lt 2; then
		setexpr kiln_tries ${kiln_tries} + 1
		setenv kiln_boot ${kiln_try}
		setenv kiln_guard 1
		echo "Kiln V400: trying slot ${kiln_try} (start ${kiln_tries} of 2)"
	else
		echo "Kiln V400: slot ${kiln_try} did not start twice: back to slot ${kiln_slot}"
		setenv kiln_failed ${kiln_try}
		setenv kiln_try
		setenv kiln_tries 0
	fi
	if env export -t ${scriptaddr} kiln_slot kiln_try kiln_tries kiln_failed; then
		fatwrite mmc ${devnum}:1 ${scriptaddr} kiln-slot.txt ${filesize}
	fi
fi
if test "${kiln_boot}" = b; then
	setenv kiln_root /dev/mmcblk0p6
	setenv kiln_part 6
else
	setenv kiln_root /dev/mmcblk0p5
	setenv kiln_part 5
fi
echo "Kiln V400: slot ${kiln_boot}, root ${kiln_root}"
# Hand over to the slot's own boot script. It gets devnum, kiln_boot,
# kiln_part, kiln_root and kiln_guard (1 while the slot is on trial) and
# returns only if it could not start a kernel. kiln_kboot=mainline is for
# a slot from before version 3, whose script also knew FLSun's kernel.
# Loaded 1 MiB above scriptaddr (U-Boot runs this script from a copy, but
# kiln-slot.txt was loaded at scriptaddr).
setenv kiln_kboot mainline
setexpr kiln_saddr ${scriptaddr} + 0x100000
if test -e mmc ${devnum}:${kiln_part} /boot/kiln-boot.scr && ext4load mmc ${devnum}:${kiln_part} ${kiln_saddr} /boot/kiln-boot.scr; then
	source ${kiln_saddr}
	echo "Kiln V400: kiln-boot.scr of slot ${kiln_boot} started no kernel: trying here"
fi
# Built-in start: the fallback when the slot's script starts no kernel. No
# watchdog here: such a slot may not keep it alive.
if ext4load mmc ${devnum}:${kiln_part} ${kernel_addr_r} /boot/Image && ext4load mmc ${devnum}:${kiln_part} ${fdt_addr_r} /boot/sun50i-a133-flsun-speeder-pad.dtb; then
	echo "Kiln V400: kernel from slot ${kiln_boot}"
	fdt addr ${fdt_addr_r}
	fdt resize
	# BL31 (TF-A) lives here
	fdt rsvmem add 0x48000000 0x1000000
	setenv bootargs console=ttyS0,115200 root=${kiln_root} ro rootwait panic=10 init=/sbin/init cma=32M fbcon=logo-count:1 fbcon=logo-pos:center vt.global_cursor_default=0 kiln_script=builtin
	booti ${kernel_addr_r} - ${fdt_addr_r}
fi
echo "Kiln V400: slot ${kiln_boot} has no kernel that starts"
if test "${kiln_boot}" != "${kiln_slot}"; then
	echo "Kiln V400: restarting into slot ${kiln_slot}"
	reset
fi
