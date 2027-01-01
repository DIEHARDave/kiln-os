#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS installer for the FLSUN V400 (Speeder Pad), run from a USB stick.
#
# FLSun's stock system runs /sbin/cfgguard as root at every boot. If a USB
# stick holds update.bin, cfgguard unpacks it to /root and runs
# /root/tmpdat/update.sh (this file). build.sh packs it.
#
# On the stick, next to update.bin: one card image and its .sha256:
# flsunv400-sdcard.img.xz, kiln-v400*.img.xz or a release's
# kiln-os-*-flsunv400-install.img.xz.
# With a blank SD card in the slot at power-on, the boot ROM finds no boot
# code on the card and starts the stock system from the eMMC, which runs
# this. It:
#   1. checks the image on the stick, that the stock system runs from the
#      eMMC and that an SD card is in the slot
#   2. writes the Kiln image to the card and checks it, holding back the
#      boot code at 8 KiB, so a card that fails part way never boots; the
#      partition table is fitted to the card (card-gpt.py: the data
#      partition fills the rest of it)
#   3. makes the data partition's file system (KILNDATA)
#   4. writes the boot code, renames update.bin to update.bin.done and
#      restarts: the boot ROM now starts Kiln OS from the card
# Nothing is read from the eMMC: Kiln OS needs no file from FLSun's system.
# Log: kiln_install.log on the stick and in ~/gcode_files. The steps show
# on the touchscreen too (screen-log.py, packed next to this file; the
# screen's program, KlipperScreen or DeltaKit's HelixScreen, is stopped
# meanwhile and started again if this stops with an error).
#
# Test without a stick: KILN_STICK=<dir> KILN_NO_REBOOT=1 bash update.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -z "${KILN_SCREEN_LOG:-}" ] && [ -f "$HERE/screen-log.py" ] &&
	command -v python3 >/dev/null; then
	exec python3 "$HERE/screen-log.py" --title "Kiln OS installer - do not switch off" \
		--keep-on-success -- bash "$0" "$@"
fi
STICK=${KILN_STICK:-/home/pi/gcode_files/USB-Disk}
LOG=/home/pi/gcode_files/kiln_install.log
CARD=/dev/mmcblk1
EMMC=/dev/mmcblk0
WORK=/root/kiln-install
MIB=1048576

log() { echo "$(date '+%H:%M:%S') $*"; }

finish() {
	cp -f "$LOG" "$STICK/kiln_install.log" 2>/dev/null
	sync
	exit "$1"
}

fail() {
	log "FAILED: $*"
	log "The card does not start Kiln OS. Nothing on the eMMC was changed."
	finish 1
}

main() {
	log "=== Kiln OS V400 installer ==="

	# 1. the image, the system we run on, the card
	# nullglob: a name pattern with no match adds nothing
	local imgs
	shopt -s nullglob
	imgs=("$STICK"/flsunv400*.img.xz "$STICK"/kiln-v400*.img.xz
		"$STICK"/kiln-os-*-flsunv400-install.img.xz)
	shopt -u nullglob
	[ ${#imgs[@]} -eq 1 ] && [ -f "${imgs[0]}" ] ||
		fail "need exactly one V400 card image (kiln-os-*-flsunv400-install.img.xz, flsunv400*.img.xz or kiln-v400*.img.xz) on the stick, found: ${imgs[*]}"
	IMG=${imgs[0]}
	log "image: $(basename "$IMG")"
	if [ -f "$IMG.sha256" ]; then
		(cd "$(dirname "$IMG")" && sha256sum -c --status "$(basename "$IMG").sha256") ||
			fail "$(basename "$IMG") does not match its .sha256: copy it to the stick again"
		log "image checksum OK"
	else
		log "no $(basename "$IMG").sha256 on the stick: checking the xz data only"
	fi
	SIZE=$(xz --robot --list "$IMG" 2>/dev/null | awk '$1 == "totals" {print $5}')
	[ -n "$SIZE" ] && [ "$SIZE" -gt $((64 * MIB)) ] || fail "$IMG is not a readable xz image"

	[ "$(cat /sys/block/mmcblk0/device/type 2>/dev/null)" = MMC ] ||
		fail "$EMMC is not the eMMC"
	[ "$(stat -c %d /)" = "$(( $(cut -d: -f1 /sys/class/block/mmcblk0p5/dev) * 256 + $(cut -d: -f2 /sys/class/block/mmcblk0p5/dev) ))" ] ||
		fail "the system does not run from the eMMC"
	[ -b "$CARD" ] && [ "$(cat /sys/block/mmcblk1/device/type 2>/dev/null)" = SD ] ||
		fail "no SD card in the slot (put it in before switching on)"
	local cardsize
	cardsize=$(blockdev --getsize64 "$CARD")
	[ "$cardsize" -ge "$SIZE" ] || fail "the card ($cardsize bytes) is smaller than the image ($SIZE bytes)"
	log "card: $CARD, $((cardsize / MIB)) MiB; image: $((SIZE / MIB)) MiB"
	for p in "$CARD"p*; do
		[ -b "$p" ] && umount "$p" 2>/dev/null
	done
	grep -q "^$CARD" /proc/mounts && fail "a card partition is in use and can't be unmounted"

	rm -rf "$WORK"
	mkdir -p "$WORK"

	# 2. the image; the first MiB (table and boot code) is held back
	xz -dc "$IMG" | head -c $MIB > "$WORK/head.bin"
	[ "$(stat -c %s "$WORK/head.bin")" = $MIB ] || fail "reading the image"
	local data
	data=$(python3 "$HERE/card-gpt.py" "$WORK/head.bin" $((cardsize / 512)) "$WORK/backup.bin") ||
		fail "fitting the partition table to the card"
	# card-gpt.py prints the data partition's first and last sector, then
	# the sectors of the table it changed
	log "data partition: sectors ${data% *}"
	# table only, boot code area zeroed, so the card can't boot until done;
	# the backup table on the card's last 33 sectors
	dd if="$WORK/head.bin" of="$CARD" bs=8192 count=1 conv=fsync status=none &&
		dd if=/dev/zero of="$CARD" bs=8192 seek=1 count=127 conv=fsync status=none &&
		dd if="$WORK/backup.bin" of="$CARD" bs=512 seek=$((cardsize / 512 - 33)) conv=fsync status=none ||
		fail "writing the card"
	log "writing the card (a few minutes)"
	xz -dc "$IMG" | dd of="$CARD" bs=$MIB skip=1 seek=1 iflag=fullblock conv=fsync status=none ||
		fail "writing the card"
	sync
	echo 3 > /proc/sys/vm/drop_caches
	blockdev --flushbufs "$CARD"
	local want got
	want=$(xz -dc "$IMG" | tail -c +$((MIB + 1)) | sha256sum | cut -d' ' -f1)
	got=$(dd if="$CARD" bs=$MIB skip=1 iflag=count_bytes count=$((SIZE - MIB)) status=none | sha256sum | cut -d' ' -f1)
	[ "$want" = "$got" ] || fail "the card reads back wrong: try another card"
	log "card written and checked"

	# 3. the data partition
	blockdev --rereadpt "$CARD" 2>/dev/null || partprobe "$CARD" 2>/dev/null
	udevadm settle 2>/dev/null
	local i=0
	while [ ! -b "${CARD}p1" ] && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
	[ -b "${CARD}p1" ] && [ -b "${CARD}p8" ] || fail "the card's partitions did not show up"
	mkfs.ext4 -F -q -L KILNDATA -m 1 "${CARD}p8" || fail "making the data partition's file system"
	log "data partition: $(( $(blockdev --getsize64 "${CARD}p8") / MIB )) MiB, KILNDATA"
	# 4. the boot code, last
	dd if="$WORK/head.bin" of="$CARD" bs=$MIB count=1 conv=fsync status=none || fail "writing the boot code"
	sync
	echo 3 > /proc/sys/vm/drop_caches
	cmp -s -n $MIB "$WORK/head.bin" "$CARD" || fail "the boot code reads back wrong"
	rm -rf "$WORK"
	log "boot code written: the card starts Kiln OS"

	if mv -f "$STICK/update.bin" "$STICK/update.bin.done" 2>/dev/null; then
		log "update.bin renamed to update.bin.done: it won't run again"
	else
		log "could not rename update.bin: take the stick out before starting the stock system again"
	fi
	log "DONE"
}

# the log file, and the screen (screen-log.py reads this script's output)
main 2>&1 | tee "$LOG"
cp -f "$LOG" "$STICK/kiln_install.log" 2>/dev/null
sync
if grep -q '^.\{9\}DONE$' "$LOG" && [ -z "${KILN_NO_REBOOT:-}" ]; then
	sleep 3
	systemctl reboot 2>/dev/null || reboot
fi
