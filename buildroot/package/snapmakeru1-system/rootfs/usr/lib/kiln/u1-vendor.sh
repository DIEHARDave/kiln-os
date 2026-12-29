# SPDX-License-Identifier: GPL-3.0-or-later
# Snapmaker U1: closed files Kiln OS needs from the printer's own stock
# system (vendor-files.txt, docs/devices.md "Vendor files"), copied once
# from the other slot into /data/kiln/vendor and only with a known hash.
# Sourced by S60u1-flow-calc and S63u1-camera, which set TAG (their name in
# the log) first. KILN_ROOT prefixes the paths (tests).
R=${KILN_ROOT:-}
VENDOR_LIST=$R/usr/share/kiln/vendor-files.txt
V=$R/data/kiln/vendor
VENDOR_MNT=$R/run/u1-stock

say() {
	echo "$TAG: $*"
	logger -t "$TAG" -- "$*" 2>/dev/null
}

# good FILE SUMS: FILE has one of the hashes (comma-separated)
good() {
	[ -f "$1" ] || return 1
	h=$(sha256sum < "$1") && h=${h%% *}
	case ",$2," in *",$h,"*) return 0 ;; esac
	return 1
}

# the other slot's system partition, on the eMMC (not an SD card's or a USB
# disk's of the same name)
stock_part() {
	case " $(cat "$R/proc/cmdline")" in
	*' android_slotsufix=_a'*) o=system_b ;;
	*' android_slotsufix=_b'*) o=system_a ;;
	*) return 1 ;;
	esac
	# shellcheck disable=SC2013 # file names, one a line
	for u in $(grep -lx "PARTNAME=$o" "$R"/sys/class/block/mmcblk*/uevent 2>/dev/null); do
		u=${u%/uevent}
		[ "$(cat "$u/../device/type" 2>/dev/null)" = MMC ] || continue
		echo "/dev/${u##*/}"
		return 0
	done
	return 1
}

# sums PATH: the hashes vendor-files.txt lists for PATH, or nothing
sums() {
	while read -r path s _; do
		[ "$path" = "$1" ] && { echo "$s"; return 0; }
	done < "$VENDOR_LIST"
	return 1
}

# vendor PATH...: 0 when each PATH is in /data/kiln/vendor with a listed
# hash, copying the missing ones from the other slot
vendor() {
	missing=
	for path; do
		s=$(sums "$path") || { say "$path is not in vendor-files.txt"; return 1; }
		good "$V$path" "$s" || missing="$missing $path"
	done
	[ -n "$missing" ] || return 0
	[ ! -e "$R/run/kiln/data.degraded" ] || return 1
	dev=$(stock_part) || { say "no other slot to copy from"; return 1; }
	mkdir -p "$VENDOR_MNT"
	mount -t squashfs -o ro,nodev,nosuid,noexec "$dev" "$VENDOR_MNT" 2>/dev/null || {
		say "$dev holds no system to copy Snapmaker's files from"
		return 1
	}
	rc=0
	for path in $missing; do
		s=$(sums "$path")
		if ! good "$VENDOR_MNT$path" "$s"; then
			say "$path in the other slot: missing, or a version Kiln OS doesn't know"
			rc=1
			continue
		fi
		mkdir -p "$V${path%/*}"
		mode=0644
		case $path in */bin/*) mode=0755 ;; esac
		if install -m $mode "$VENDOR_MNT$path" "$V$path.new" && good "$V$path.new" "$s" &&
				mv -f "$V$path.new" "$V$path"; then
			say "$path copied from Snapmaker's system"
		else
			rm -f "$V$path.new"
			rc=1
		fi
	done
	umount "$VENDOR_MNT"
	sync
	return $rc
}
