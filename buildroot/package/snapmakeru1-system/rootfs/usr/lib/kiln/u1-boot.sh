# SPDX-License-Identifier: GPL-3.0-or-later
# Snapmaker U1: which Kiln OS starts (sourced by the boot picker, the
# initramfs' /init, and by u1-os).
#
# The printer's U-Boot knows two slots, and one of them is Snapmaker's. So
# Kiln OS has its own choice inside its slot:
#   1, 2   /userdata/kiln/os/1.img and 2.img, the system images updates write
#   r      the slot's system partition, as the firmware file installed it:
#          the recovery
# The state is one 512-byte sector in the misc partition, 2 MiB in (all zero
# on a printer; Snapmaker's software uses the first 48 KiB): a sector is
# written whole or not at all, and it is there without any filesystem.
#   KILN1 ORDER STARTS CONFIRMED TRIAL BOOTID [NODATA] CRC32
# ORDER      what to start, the first one first: "21r". r is always last
# STARTS     starts of the first one that didn't reach the end of start-up
# CONFIRMED  1: the first one is known to work; 0: on trial
# TRIAL      1: Kiln OS itself wrote the boot partition and put the slot on
#            trial (a slot on trial with 0 was installed from outside)
# BOOTID     CRC32 of the boot partition's first 2 KiB (its header, with the
#            hashes of the kernel and the device tree); OLD/NEW while Kiln OS
#            writes another one there
# NODATA     starts in a row whose check or mount of the data partition never
#            came back, or TRIES_DATA when it said no; not there when it is 0
# KILN_MISC, KILN_BOOT, KILN_CMDLINE replace the partitions and
# /proc/cmdline, KILN_SYS /sys (tests).

STATE_AT=4096		# in sectors
TRIES_NEW=3		# starts of a system on trial, or of a fallback
TRIES_GOOD=5		# of a confirmed one: a few quick power cycles are fine
TRIES_DATA=3		# of the data partition, then the recovery goes without

# part NAME: its device, on the eMMC (an SD card or a USB disk may have
# partitions of the same names)
part() {
	local u
	for u in $(grep -lx "PARTNAME=$1" "${KILN_SYS:-/sys}"/class/block/mmcblk*/uevent 2>/dev/null); do
		u=${u%/uevent}
		[ "$(cat "$u/../device/type" 2>/dev/null)" = MMC ] || continue
		echo "/dev/${u##*/}"
		return 0
	done
	return 1
}

# data_check DEV DIR: the data partition is fine. It is mounted on DIR first,
# which replays its journal, then checked read-only (e2fsck -n): nothing is
# repaired, Snapmaker's system shares it. Left unmounted.
data_check() {
	mount -t ext4 -o noatime "$1" "$2" || return 1
	umount "$2" || return 1
	e2fsck -n "$1" > "${KILN_FSCK_LOG:-/dev/null}" 2>&1
	[ $? -lt 4 ]
}

# u1_boot_init: slot (_a, _b), MISC, BOOT
u1_boot_init() {
	local w
	slot=
	for w in $(cat "${KILN_CMDLINE:-/proc/cmdline}"); do
		case $w in android_slotsufix=_[ab]) slot=${w#*=} ;; esac
	done
	[ -n "$slot" ] || return 1
	MISC=${KILN_MISC:-$(part misc)}
	BOOT=${KILN_BOOT:-$(part "boot$slot")}
	[ -n "$MISC" ] && [ -n "$BOOT" ]
}

boot_id() { dd if="$BOOT" bs=2048 count=1 2>/dev/null | crc32; }

# state_read: order starts confirmed trial bootid nodata; false when there is
# none
state_read() {
	local l n=0
	l=$(dd if="$MISC" bs=512 skip=$STATE_AT count=1 2>/dev/null | tr -d '\000' | head -n 1)
	# shellcheck disable=SC2086 # split into its words
	set -- $l
	[ "${1:-}" = KILN1 ] || return 1
	case $# in 7) ;; 8) n=$7 ;; *) return 1 ;; esac
	[ "$(printf '%s' "${l% *}" | crc32)" = "${l##* }" ] || return 1
	case $2 in r|1r|2r|12r|21r) ;; *) return 1 ;; esac
	order=$2 starts=$3 confirmed=$4 trial=$5 bootid=$6 nodata=$n
}

state_write() {
	local l
	l="KILN1 $order $starts $confirmed $trial $bootid"
	[ "$nodata" = 0 ] || l="$l $nodata"
	l="$l $(printf '%s' "$l" | crc32)"
	{ printf '%s\n' "$l"; dd if=/dev/zero bs=512 count=1 2>/dev/null; } | head -c 512 |
		dd of="$MISC" bs=512 seek=$STATE_AT count=1 iflag=fullblock conv=notrunc,fsync 2>/dev/null
	[ "$(dd if="$MISC" bs=512 skip=$STATE_AT count=1 2>/dev/null | tr -d '\000')" = "$l" ]
}

# drop: the first system of the order doesn't work, the next one did
drop() {
	order=${order#?}
	starts=0 confirmed=1
}

# avb_read: U-Boot's own slot data (AvbABData, u1-slot): mine and other,
# each "PRIORITY TRIES SUCCESSFUL"; last_mine (1: this slot had the last good
# start, as the system that started marked it)
avb_read() {
	local sum
	# shellcheck disable=SC2046 # one word per byte
	set -- $(dd if="$MISC" bs=32 skip=64 count=1 2>/dev/null | hexdump -v -e '1/1 "%u "')
	[ $# = 32 ] && [ "$1 $2 $3 $4" = "0 65 66 48" ] || return 1
	sum=$(printf '%02x%02x%02x%02x' "${29}" "${30}" "${31}" "${32}")
	[ "$(dd if="$MISC" bs=4 skip=512 count=7 2>/dev/null | crc32)" = "$sum" ] || return 1
	if [ "$slot" = _a ]; then
		mine="$9 ${10} ${11}" other="${13} ${14} ${15}" last_mine=$((${17} == 0))
	else
		mine="${13} ${14} ${15}" other="$9 ${10} ${11}" last_mine=$((${17} == 1))
	fi
}

# avb_other: this slot doesn't start any more, U-Boot takes the other one.
# False when that one never worked.
avb_other() {
	local b s last crc
	avb_read || return 1
	case $other in 0\ *|*\ 0) return 1 ;; esac
	# shellcheck disable=SC2086 # three numbers
	set -- $other
	s=$(printf '\\%03o\\%03o\\%03o\\000' "$1" "$2" "$3")
	b='\000\000\000\000'
	if [ "$slot" = _a ]; then last='\001' b="$b$s"; else last='\000' b="$s$b"; fi
	b="\\000AB0\\001\\000\\000\\000$b$last\\000\\000\\000\\000\\000\\000\\000\\000\\000\\000\\000"
	# shellcheck disable=SC2059 # the bytes are the format
	crc=$(printf "$b" | crc32)
	b="$b$(printf '\\%03o\\%03o\\%03o\\%03o' "0x${crc%??????}" "0x$(echo "$crc" | cut -c3-4)" \
		"0x$(echo "$crc" | cut -c5-6)" "0x${crc#??????}")"
	# shellcheck disable=SC2059
	printf "$b" | dd of="$MISC" bs=32 seek=64 count=1 iflag=fullblock conv=notrunc,fsync 2>/dev/null
	avb_read && [ "$mine" = "0 0 0" ]
}

# data_try: the caller's "data_up" (it mounts the data partition, or says no),
# noted in the state while it runs: a crash or a hang in it leaves the note, a
# start that ends later doesn't. Sets data (1 or 0).
data_try() {
	nodata=$((nodata + 1))
	state_write
	if data_up; then data=1 nodata=0; else data=0 nodata=$TRIES_DATA; fi
	state_write
	[ "$data" = 1 ]
}

# pick: what to start now, in $what: 1, 2, r or other (Snapmaker's slot).
# A start is counted before anything of it is used, so one that crashes or
# hangs on the way counts too. The caller's "usable WHAT" mounts it, or says
# no. Systems 1 and 2 are files on the data partition: without it the recovery
# steps in for them, and the order stays for the next start, which tries it
# again. The recovery's own starts go without it once the check or the mount
# said no, or never came back TRIES_DATA times (until "u1-os data"). A start
# interrupted later, by the power for one, doesn't count for that.
pick() {
	local id max
	id=$(boot_id)
	mine='' fresh='' data='' last_mine=''
	avb_read
	if ! state_read; then
		order=r starts=0 confirmed=0 trial=0 bootid=$id nodata=0
	fi
	case /$bootid/ in */$id/*) ;; *) fresh=1 ;; esac
	# On trial, and not Kiln OS's own: Kiln OS starts a trial from this slot,
	# confirmed, and leaves the last good start with it. When the other system
	# ran in between (Kiln OS's new kernel never started, or it did not stay),
	# it was installed from there, even with the same kernel.
	case $mine in *\ 0) [ "$trial" = 1 ] && [ "$last_mine" = 1 ] || fresh=1 ;; esac
	if [ -n "$fresh" ]; then
		# a firmware file was installed: that system, whatever was there
		order=r starts=0 confirmed=0 trial=0 bootid=$id nodata=0
	fi
	while :; do
		what=${order%"${order#?}"}
		max=$TRIES_NEW
		[ "$confirmed" = 0 ] || max=$TRIES_GOOD
		if [ "$starts" -lt $max ]; then
			starts=$((starts + 1))
			state_write
			if [ -z "$data" ] && { [ "$what" != r ] || [ "$nodata" -lt $TRIES_DATA ]; }; then
				data_try || :
			fi
			[ "$data" = 1 ] || what=r
			usable "$what" && return 0
		fi
		echo "kiln-boot: $what doesn't start ($starts starts not finished)"
		if [ "$order" = r ]; then
			what=other
			return 0
		fi
		drop
	done
}
