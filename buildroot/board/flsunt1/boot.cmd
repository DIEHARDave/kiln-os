# SPDX-License-Identifier: GPL-3.0-or-later
echo "Kiln T1: boot script 1"
# The card's boot script: boot.scr on the KILNLOG partition (p4), which the
# Kiln U-Boot runs before its own boot_fit (uboot/patches/0001). Starting
# takes two scripts:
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
echo "Kiln T1: slot ${kiln_boot} (p${kiln_part})"
# Hand over to the slot's own script. It gets devtype, devnum, kiln_boot,
# kiln_part and kiln_uuid, and returns only if it could not start a kernel.
if test -e ${devtype} ${devnum}:${kiln_part} /boot/kiln-boot.scr && load ${devtype} ${devnum}:${kiln_part} ${kiln_saddr} /boot/kiln-boot.scr; then
	source ${kiln_saddr}
	echo "Kiln T1: kiln-boot.scr of slot ${kiln_boot} started no kernel"
else
	echo "Kiln T1: slot ${kiln_boot} has no /boot/kiln-boot.scr"
fi
echo "Kiln T1: starting the kernel of the boot partition (slot A)"
