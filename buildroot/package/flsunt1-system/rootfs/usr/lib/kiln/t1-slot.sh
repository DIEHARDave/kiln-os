# SPDX-License-Identifier: GPL-3.0-or-later
# Rootfs slots on the T1's card: the board's half of the FLSun boot layer
# (package/flsun-system: S04kiln-data, S99kiln-slot and kiln-flsun-update
# source it as /usr/lib/kiln/flsun-board.sh; S00kiln-card and os-update by
# this name). Slot A is p5, slot B p6, the data partition p7. The API
# those scripts use:
#   slot_running, slot_dev SLOT, slot_other SLOT, slot_state NAME,
#   slot_write SLOT TRY, KILN_DATA_DEV, KILN_FLAG_DEV,
#   KILN_BOOTSCRIPT,
#   bootscript_version FILE, card_bootscript_version, KILN_UPDATE_NEEDS,
#   board_start (S99kiln-slot, at every start), KILN_BOOTSCRIPT_HINT,
#   board_update_waiting (os-update).
#
# U-Boot's slot state (boot/boot.cmd) is one raw sector of the misc
# partition (p2), 1 MiB into it, as name=value lines padded with NULs:
#   kiln_slot    the slot that starts
#   kiln_try     a slot to try (after an update), started at most twice
#   kiln_tries   how often it was started
#   kiln_failed  a slot that was tried twice and never finished starting

# The card: the disk the running rootfs is on (mmcblk2 under the open
# kernel), from the root file system's device numbers. Kiln OS on the eMMC
# (kiln-emmc-install) has the same partitions there: KILN_CARD is mmcblk0
# then, and everything below works on it the same way.
KILN_CARD=$(basename "$(dirname "$(readlink -f "/sys/dev/block/$(mountpoint -d /)")")")
KILN_STATE_SKIP=2048
# The data partition (S04kiln-data)
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_DATA_DEV=/dev/${KILN_CARD}p7
# The FAT partition with the image's flag files (KILNLOG; S00kiln-card,
# S04kiln-data)
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_FLAG_DEV=/dev/${KILN_CARD}p4
# What an update's rootfs must hold besides device.json, kiln-version,
# boot/kiln-boot.scr and sbin/init (kiln-flsun-update): its own kernel and
# device tree (U-Boot loads them from the slot)
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_UPDATE_NEEDS="boot/zImage boot/rv1109-flsun-t1pro.dtb"
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_BOOTSCRIPT_HINT=

# the slot this system runs from: the last root= on the command line (the
# card's PARTUUIDs are 4b494c4e-..., the eMMC's 4b494c45-...)
slot_running() {
	root=
	for a in $(cat /proc/cmdline); do
		case "$a" in root=*) root=${a#root=} ;; esac
	done
	case "$root" in
	PARTUUID=4b494c4[5e]-0005*) echo a ;;
	PARTUUID=4b494c4[5e]-0006*) echo b ;;
	*) echo "?" ;;
	esac
}

slot_dev() {
	case "$1" in a) echo "/dev/${KILN_CARD}p5" ;; b) echo "/dev/${KILN_CARD}p6" ;; esac
}

slot_other() {
	case "$1" in a) echo b ;; b) echo a ;; esac
}

# slot_state NAME: a value from the state sector
slot_state() {
	dd if="/dev/${KILN_CARD}p2" bs=512 skip=$KILN_STATE_SKIP count=1 2>/dev/null |
		tr -d '\000' | sed -n "s/^$1=//p" | head -n 1
}

# slot_write SLOT TRY: write the state sector (one sector: written whole or
# not at all)
slot_write() {
	_sw=/tmp/kiln-slot-state.$$
	{
		echo "kiln_slot=$1"
		if [ -n "$2" ]; then
			echo "kiln_try=$2"
			echo "kiln_tries=0"
		fi
	} > "$_sw" || return 1
	dd if=/dev/zero bs=1 count=$((512 - $(wc -c < "$_sw"))) 2>/dev/null >> "$_sw"
	[ "$(wc -c < "$_sw")" = 512 ] || { rm -f "$_sw"; return 1; }
	dd if="$_sw" of="/dev/${KILN_CARD}p2" bs=512 seek=$KILN_STATE_SKIP count=1 conv=fsync 2>/dev/null
	_rc=$?
	rm -f "$_sw"
	[ $_rc = 0 ] && [ "$(slot_state kiln_slot)" = "$1" ]
}

# The KILNLOG partition's boot.scr (boot/boot.cmd) and this release's copy
# shellcheck disable=SC2034 # read by the scripts that source this file
KILN_BOOTSCRIPT=/usr/share/kiln/boot.scr

# bootscript_version FILE: the version of a boot.scr (its "boot script N"
# line), nothing when there is no FILE
bootscript_version() {
	[ -f "$1" ] || return 0
	grep -ao 'Kiln T1: boot script [0-9]*' "$1" | head -n 1 | sed 's/.* //'
}

# card_bootscript_version: the version of the card's boot.scr (KILNLOG,
# mounted on /kiln by S01kilnlog)
card_bootscript_version() {
	bootscript_version /kiln/boot.scr
}

# board_start: S99kiln-slot's start, after the slot: nothing on the T1
board_start() {
	:
}

# board_update_waiting: what else waits for a reboot (os-update refuses an
# update then): nothing on the T1
board_update_waiting() {
	:
}
