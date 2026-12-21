# SPDX-License-Identifier: GPL-3.0-or-later
# Rootfs slots on the V400 card: the board's half of the FLSun boot layer
# (package/flsun-system: S04kiln-data, S99kiln-slot and kiln-flsun-update
# source it as /usr/lib/kiln/flsun-board.sh; kiln-v400-bootscript,
# kiln-v400-kernel and os-update by this name). The API those scripts use:
#   slot_running, slot_dev SLOT, slot_other SLOT, slot_state NAME,
#   slot_write SLOT TRY, KILN_DATA_DEV, KILN_BOOTSCRIPT,
#   bootscript_version FILE, card_bootscript_version, KILN_UPDATE_NEEDS,
#   board_start (S99kiln-slot, at every start), KILN_BOOTSCRIPT_HINT,
#   board_update_waiting (os-update).
# Slot A is p5, slot B p6. kiln-slot.txt on the card's boot partition (p1,
# KILNBOOT) holds U-Boot's slot state as name=value lines (boot.cmd):
#   kiln_slot    the slot that starts
#   kiln_try     a slot to try (after an update), started at most twice
#   kiln_tries   how often it was started
#   kiln_failed  a slot that was tried twice and never finished starting

KILN_BOOT_DEV=/dev/mmcblk0p1
KILN_BOOT_MNT=/run/kilnboot
# The data partition (S04kiln-data)
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_DATA_DEV=/dev/mmcblk0p8
# What an update's rootfs must hold besides device.json, kiln-version,
# boot/kiln-boot.scr and sbin/init (kiln-flsun-update): nothing more, the
# kernel is FLSun's on KILNBOOT
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_UPDATE_NEEDS=
# What to run when the card's boot.scr is older than this release's
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_BOOTSCRIPT_HINT=": kiln-v400-bootscript install"

# the slot this system runs from (the last root= on the command line)
slot_running() {
	root=
	for a in $(cat /proc/cmdline); do
		case "$a" in root=*) root=${a#root=} ;; esac
	done
	case "$root" in
	/dev/mmcblk0p5) echo a ;;
	/dev/mmcblk0p6) echo b ;;
	*) echo "?" ;;
	esac
}

slot_dev() {
	case "$1" in a) echo /dev/mmcblk0p5 ;; b) echo /dev/mmcblk0p6 ;; esac
}

slot_other() {
	case "$1" in a) echo b ;; b) echo a ;; esac
}

# boot_mount ro|rw / boot_umount
boot_mount() {
	mkdir -p "$KILN_BOOT_MNT"
	mountpoint -q "$KILN_BOOT_MNT" && umount "$KILN_BOOT_MNT"
	mount -t vfat -o "$1" "$KILN_BOOT_DEV" "$KILN_BOOT_MNT"
}

boot_umount() {
	sync
	umount "$KILN_BOOT_MNT"
}

# slot_state NAME: a value from kiln-slot.txt; the boot partition is
# mounted read-only for it when it isn't mounted already
slot_state() {
	if mountpoint -q "$KILN_BOOT_MNT"; then
		sed -n "s/^$1=//p" "$KILN_BOOT_MNT/kiln-slot.txt" 2>/dev/null | head -n 1
	elif boot_mount ro 2>/dev/null; then
		sed -n "s/^$1=//p" "$KILN_BOOT_MNT/kiln-slot.txt" 2>/dev/null | head -n 1
		boot_umount
	fi
}

# The kernel that starts: kiln-kernel.txt next to kiln-slot.txt (boot.cmd)
#   kiln_kernel   flsun (FLSun 4.9, from flsun/) or mainline (the slot's
#                 /boot/Image)
#   kiln_ktry     a kernel to try, started at most twice
#   kiln_ktries   how often it was started
#   kiln_kfailed  a kernel that was tried twice and never finished starting

# the kernel this system runs: flsun or mainline
kernel_running() {
	case "$(uname -r)" in
	4.9.*) echo flsun ;;
	*) echo mainline ;;
	esac
}

# kernel_state NAME: a value from kiln-kernel.txt (boot partition mounted)
kernel_state() {
	sed -n "s/^$1=//p" "$KILN_BOOT_MNT/kiln-kernel.txt" 2>/dev/null | head -n 1
}

# kernel_write KERNEL TRY: write kiln-kernel.txt (boot partition mounted rw)
kernel_write() {
	{
		echo "kiln_kernel=$1"
		if [ -n "$2" ]; then
			echo "kiln_ktry=$2"
			echo "kiln_ktries=0"
		fi
	} >"$KILN_BOOT_MNT/kiln-kernel.new" &&
		mv "$KILN_BOOT_MNT/kiln-kernel.new" "$KILN_BOOT_MNT/kiln-kernel.txt"
}

# The boot partition's boot.scr (boot/boot.cmd: chooses the slot and the
# kernel, then runs the slot's /boot/kiln-boot.scr) and this release's copy
# of it, which kiln-v400-bootscript installs
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_BOOTSCRIPT=/usr/share/kiln/boot.scr

# bootscript_version FILE: the version of a boot.scr (its "boot script N"
# line); 1 for v18's (kernel choice, no version line), 0 for older ones,
# nothing when there is no FILE
bootscript_version() {
	[ -f "$1" ] || return 0
	_bsv=$(grep -ao 'Kiln V400: boot script [0-9]*' "$1" | head -n 1 | sed 's/.* //')
	if [ -n "$_bsv" ]; then
		echo "$_bsv"
	elif grep -q kiln_ktry "$1"; then
		echo 1
	else
		echo 0
	fi
}

# slot_write SLOT TRY: write kiln-slot.txt through a new file and a
# rename; the boot partition is mounted read-write for it when it isn't
# mounted already (a caller that mounted it mounted it read-write)
slot_write() {
	if ! mountpoint -q "$KILN_BOOT_MNT"; then
		boot_mount rw || return 1
		_slot_write "$@"
		_sw_rc=$?
		boot_umount
		return $_sw_rc
	fi
	_slot_write "$@"
}

_slot_write() {
	{
		echo "kiln_slot=$1"
		if [ -n "$2" ]; then
			echo "kiln_try=$2"
			echo "kiln_tries=0"
		fi
	} >"$KILN_BOOT_MNT/kiln-slot.new" &&
		mv "$KILN_BOOT_MNT/kiln-slot.new" "$KILN_BOOT_MNT/kiln-slot.txt"
}

# card_bootscript_version: the version of the card's boot.scr (KILNBOOT)
card_bootscript_version() {
	boot_mount ro 2>/dev/null || return 0
	bootscript_version "$KILN_BOOT_MNT/boot.scr"
	boot_umount
}

# board_start: S99kiln-slot's start, after the slot: the kernel choice
# (kiln-kernel.txt, kiln-v400-kernel) is confirmed as soon as start-up gets
# this far, a kernel that starts this far works
board_start() {
	kcur=$(kernel_running)
	boot_mount ro 2>/dev/null || return 0
	ktry=$(kernel_state kiln_ktry)
	kfailed=$(kernel_state kiln_kfailed)
	boot_umount
	if [ -n "$ktry" ] && [ "$ktry" = "$kcur" ]; then
		if boot_mount rw && kernel_write "$kcur" ""; then
			echo "kiln-slot: the $kcur kernel started: it starts from now on"
		else
			echo "kiln-slot: could not write kiln-kernel.txt"
		fi
		boot_umount
	elif [ -n "$kfailed" ]; then
		echo "kiln-slot: the $kfailed kernel did not start; running the $kcur kernel"
	fi
}

# board_update_waiting: what else waits for a reboot (os-update refuses an
# update then): a kernel change (kiln_ktry in kiln-kernel.txt)
board_update_waiting() {
	boot_mount ro 2>/dev/null || { echo "can't read the boot partition"; return 0; }
	_ktry=$(kernel_state kiln_ktry)
	boot_umount
	[ -z "$_ktry" ] || echo "a kernel change is waiting for a reboot ($_ktry)"
}
