#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS USB installer for the FLSUN T1, stage 1 (EXPERIMENTAL).
#
# Started as root over SSH on FLSun's system or DeltaKit, from T1update.zip
# unzipped anywhere, with the stick in (FLSun's screen only installs
# FLSun's online updates):
#   bash update.sh [STICK]   (STICK: where the stick is mounted; found
#                             by its T1update.zip otherwise)
#
# It changes only FLSun's recovery partition (saved to the stick first):
#   1. checks: a T1 on FLSun's system (FLSun's partition table on the
#      eMMC, running from it), no print, no microSD card in the slot yet
#      (stage 2 asks for a Kiln OS card), a stick with room for the backup
#   2. saves FLSun's settings and files to the stick (flsun-settings.sh:
#      printer_data with printer.cfg and its bed meshes, the add-ons in
#      /home/pi, Wi-Fi), always, with KILN-NO-BACKUP.txt too
#   3. copies to the stick, in kiln-usb-install/: flsunt1-emmc.tar (Kiln
#      OS for the eMMC) and the system unpacked (flsunt1-system.ext4, for
#      stage 2 to run from), both checked
#   4. FLSun's recovery partition to kiln-usb-install/flsun-recovery.img,
#      then kiln-installer.img (Kiln's kernel and the installer, stage 2:
#      board/flsunt1/usb-install/init) into it
#   5. restarts into recovery, for this one start ("reboot recovery"):
#      stage 2 backs up the whole eMMC to the stick and installs Kiln OS.
#      If stage 2 doesn't start, the next start is FLSun's system again.
#      An empty KILN-NO-BACKUP.txt next to T1update.zip skips the backup
#      (about 10 minutes instead of an hour; no way back to FLSun's system).
# Log: kiln-usb-install/install.log on the stick. The steps show on the
# touchscreen too (screen-log.py, from Kiln OS's /usr/lib/kiln).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
# The steps on the touchscreen too (screen-log.py; FLSun's screen program
# is stopped meanwhile, and started again if this stops with an error).
if [ -z "${KILN_SCREEN_LOG:-}" ] && command -v python3 >/dev/null &&
	(cd "$HERE" && grep " screen-log.py$" SHA256SUMS | sha256sum -c --quiet) 2>/dev/null; then
	exec python3 "$HERE/screen-log.py" --title "Kiln OS USB installer - do not switch off" \
		--keep-on-success -- bash "$0" "$@"
fi
EMMC=/dev/mmcblk0
REC=${EMMC}p4
NEED_MB=5000

LOGF=/tmp/kiln-usb-install.log
say() { echo "$*"; echo "$(date '+%F %T') $*" >> "$LOGF"; }
stop() {
	say "kiln-usb-install: NOT installed: $*"
	[ -n "${D:-}" ] && cp "$LOGF" "$D/install.log" 2>/dev/null
	exit 1
}

say "Kiln OS USB installer, stage 1"
[ "$(id -u)" = 0 ] || stop "run as root"

# 1. the printer
grep -q "flsun" /proc/device-tree/compatible 2>/dev/null ||
	stop "this is not a FLSun T1 ($(tr -d '\0' < /proc/device-tree/model 2>/dev/null))"
[ "$(cat /sys/block/mmcblk0/device/type 2>/dev/null)" = MMC ] || stop "no eMMC at $EMMC"
case "$(findmnt -no SOURCE / 2>/dev/null)" in
"${EMMC}p6") ;;
*) stop "FLSun's system is not running from the eMMC: from Kiln OS on a microSD card use kiln-emmc-install" ;;
esac
for f in kiln-installer.img flsunt1-emmc.tar emmc-gpt.py flsun-settings.sh SHA256SUMS; do
	[ -f "$HERE/$f" ] || stop "$f is missing next to update.sh"
done
(cd "$HERE" && sha256sum -c --quiet SHA256SUMS) || stop "the files don't match SHA256SUMS (copy T1update.zip again)"
total=$(cat /sys/block/mmcblk0/size)
dd if=$EMMC of=/tmp/kiln-head.bin bs=512 count=34 2>/dev/null
python3 "$HERE/emmc-gpt.py" plan /tmp/kiln-head.bin "$total" /tmp/kiln-gpt.bin /tmp/kiln-gpt2.bin >/dev/null ||
	stop "the eMMC's partition table is not FLSun's"
python3 "$HERE/emmc-gpt.py" check /tmp/kiln-head.bin "$total" &&
	stop "Kiln OS is on the eMMC already"
rsz=$(($(cat /sys/class/block/mmcblk0p4/size) * 512))
[ "$rsz" -ge "$(stat -c %s "$HERE/kiln-installer.img")" ] || stop "kiln-installer.img is larger than the recovery partition"
state=$(python3 -c '
import json, urllib.request
try:
    r = urllib.request.urlopen("http://127.0.0.1:7125/printer/objects/query?print_stats=state", timeout=5)
    print(json.load(r)["result"]["status"]["print_stats"]["state"])
except Exception:
    print("unknown")
' 2>/dev/null)
case "$state" in printing|paused) stop "the printer is $state: wait until the print has ended" ;; esac

# With a card in, the restart would start the card, not stage 2
if grep -qsx SD /sys/block/mmcblk*/device/type; then
	stop "take the microSD card out of the printer's slot now and start this again. Keep a Kiln OS card at hand: the installer asks for it after the restart"
fi

# the stick: the one with T1update.zip, or STICK
S=${1:-}
if [ -z "$S" ]; then
	while read -r dev mnt _; do
		case "$dev" in /dev/sd*) ;; *) continue ;; esac
		mnt=$(printf '%b' "$mnt")
		[ -f "$mnt/T1update.zip" ] && { S=$mnt; break; }
	done < /proc/mounts
fi
[ -n "$S" ] && [ -d "$S" ] || stop "no USB stick with T1update.zip is mounted"
case "$(findmnt -no SOURCE --target "$S" 2>/dev/null)" in
/dev/sd*) ;;
*) stop "$S is not on a USB stick" ;;
esac
D=$S/kiln-usb-install
# FLSun mounts the stick read-only at times: make it writable
touch "$S/.kiln-w" 2>/dev/null || mount -o remount,rw "$(findmnt -no TARGET --target "$S")" 2>/dev/null
rm -f "$S/.kiln-w"
mkdir -p "$D" || stop "can't write to the stick ($S)"
# KILN-NO-BACKUP.txt next to T1update.zip: no backup of the eMMC (no way
# back to FLSun's system then); stage 2 reads kiln-usb-install/no-backup
rm -f "$D/no-backup"
if [ -f "$S/KILN-NO-BACKUP.txt" ]; then
	NEED_MB=1000
	echo "KILN-NO-BACKUP.txt was on the stick" > "$D/no-backup"
	say "KILN-NO-BACKUP.txt: NO backup of the eMMC will be made"
fi
say "measuring FLSun's settings and files"
sm=$(bash "$HERE/flsun-settings.sh" size) || stop "measuring the settings and files failed"
NEED_MB=$((NEED_MB + sm))
free=$(df -m --output=avail "$S" | tail -1 | tr -d ' ')
[ "$free" -gt "$NEED_MB" ] || stop "the stick has $free MiB free, $NEED_MB MiB are needed (the backups go there)"
say "stick: $S ($free MiB free)"

# 2. FLSun's settings and files (always: the way back without the full backup)
say "saving FLSun's settings and files to the stick ($sm MB before compression)"
bash "$HERE/flsun-settings.sh" backup "$D" 2>&1 | while IFS= read -r l; do say "$l"; done
[ "${PIPESTATUS[0]}" = 0 ] || stop "saving the settings and files failed"

# 3. Kiln OS onto the stick
say "copying Kiln OS to the stick"
cp "$HERE/flsunt1-emmc.tar" "$D/flsunt1-emmc.tar.part" && sync &&
	cmp "$HERE/flsunt1-emmc.tar" "$D/flsunt1-emmc.tar.part" && mv "$D/flsunt1-emmc.tar.part" "$D/flsunt1-emmc.tar" ||
	stop "copying flsunt1-emmc.tar to the stick failed"
mkdir -p /tmp/kiln-t && rm -f /tmp/kiln-t/*
tar -xf "$HERE/flsunt1-emmc.tar" -C /tmp/kiln-t flsunt1-system.ext4.sha256 kiln-version ||
	stop "flsunt1-emmc.tar can't be read"
want=$(cut -d' ' -f1 < /tmp/kiln-t/flsunt1-system.ext4.sha256)
say "unpacking the system onto the stick (Kiln OS $(cat /tmp/kiln-t/kiln-version))"
tar -xOf "$HERE/flsunt1-emmc.tar" flsunt1-system.ext4.xz | xz -dc > "$D/flsunt1-system.ext4.part"
st=("${PIPESTATUS[@]}")
[ "${st[0]}" = 0 ] || stop "reading the system from flsunt1-emmc.tar failed"
[ "${st[1]}" = 0 ] || stop "unpacking the system to the stick failed (xz exit ${st[1]})"
sync
got=$(sha256sum < "$D/flsunt1-system.ext4.part" | cut -d' ' -f1)
[ "$got" = "$want" ] || stop "the system on the stick does not read back right"
# whose system it is (stage 2 checks it again, also when this can't read it)
id=$(debugfs -R "cat /etc/kiln/device.json" "$D/flsunt1-system.ext4.part" 2>/dev/null |
	python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])' 2>/dev/null)
case "$id" in
flsunt1|"") ;;
*) stop "this Kiln OS is for another printer ($id)" ;;
esac
mv "$D/flsunt1-system.ext4.part" "$D/flsunt1-system.ext4"

# 4. the recovery partition: FLSun's saved, then the installer
if [ -f "$D/flsun-recovery.img" ]; then
	say "flsun-recovery.img is on the stick already (an earlier try): kept"
elif cmp -s -n "$(stat -c %s "$HERE/kiln-installer.img")" "$HERE/kiln-installer.img" "$REC"; then
	stop "the recovery partition holds the Kiln installer already, and FLSun's copy is not on this stick"
else
	dd if="$REC" of="$D/flsun-recovery.img" bs=1M 2>/dev/null && sync &&
		cmp "$D/flsun-recovery.img" "$REC" || stop "saving FLSun's recovery partition failed"
	say "FLSun's recovery partition saved to kiln-usb-install/flsun-recovery.img"
fi
say "writing the installer into the recovery partition"
dd if="$HERE/kiln-installer.img" of="$REC" bs=1M conv=fsync 2>/dev/null &&
	cmp -n "$(stat -c %s "$HERE/kiln-installer.img")" "$HERE/kiln-installer.img" "$REC" ||
	{ dd if="$D/flsun-recovery.img" of="$REC" bs=1M conv=fsync 2>/dev/null
	  stop "writing the recovery partition failed (FLSun's put back)"; }

# 5. into the installer
say "After the restart the screen asks for a Kiln OS microSD card of this"
say "printer: put it in then, not before. Without it nothing is installed."
if [ -f "$D/no-backup" ]; then
	say "restarting into the Kiln OS installer: it installs Kiln OS, with no"
	say "backup of the eMMC (about 10 minutes). Leave the stick in, don't switch off."
else
	say "restarting into the Kiln OS installer: it backs up the eMMC to the stick"
	say "(about an hour) and installs Kiln OS. Leave the stick in, don't switch off."
fi
cp "$LOGF" "$D/install.log"
sync
sleep 5
systemctl reboot recovery 2>/dev/null || reboot recovery
