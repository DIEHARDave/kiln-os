#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS installer for the FLSUN V400 (Speeder Pad), run from a USB stick.
#
# FLSun's stock system runs /sbin/cfgguard as root at every boot. If a USB
# stick holds update.bin, cfgguard unpacks it to /root and runs
# /root/tmpdat/update.sh (this file). build.sh packs it.
#
# On the stick, next to update.bin: one flsunv400-sdcard.img.xz or
# kiln-v400*.img.xz (and its .sha256).
# With a blank SD card in the slot at power-on, the boot ROM finds no boot
# code on the card and starts the stock system from the eMMC, which runs
# this. It:
#   1. checks the image on the stick, that the stock system runs from the
#      eMMC and that an SD card is in the slot
#   2. reads the FLSun kernel, device tree and Wi-Fi firmware from the eMMC
#      (read only: the eMMC is never written) and checks them against
#      vendor-files.txt (a pad with other files is refused unless the stick
#      holds a file named kiln-vendor-any)
#   3. writes the Kiln image to the card and checks it, holding back the
#      boot code at 8 KiB, so a card that fails part way never boots; the
#      partition table is fitted to the card (card-gpt.py: the data
#      partition fills the rest of it)
#   4. makes the data partition's file system (KILNDATA) and copies the
#      FLSun files into flsun/ on the card's first partition
#   5. writes the boot code, renames update.bin to update.bin.done and
#      restarts: the boot ROM now starts Kiln OS from the card
# Log: kiln_install.log on the stick and in ~/gcode_files.
#
# Test without a stick: KILN_STICK=<dir> KILN_NO_REBOOT=1 bash update.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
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
	umount "$WORK/p1" 2>/dev/null
	finish 1
}

main() {
	log "=== Kiln OS V400 installer ==="

	# 1. the image, the system we run on, the card
	# nullglob: a name pattern with no match adds nothing
	local imgs
	shopt -s nullglob
	imgs=("$STICK"/flsunv400*.img.xz "$STICK"/kiln-v400*.img.xz)
	shopt -u nullglob
	[ ${#imgs[@]} -eq 1 ] && [ -f "${imgs[0]}" ] ||
		fail "need exactly one flsunv400*.img.xz or kiln-v400*.img.xz on the stick, found: ${imgs[*]}"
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

	# 2. the FLSun files, before anything is written
	rm -rf "$WORK"
	mkdir -p "$WORK/flsun" "$WORK/p1"
	python3 "$HERE/flsun-extract.py" "$EMMC" "$WORK/flsun" || fail "reading the FLSun files from the eMMC"
	for f in fw_bcm43438a1.bin nvram.txt; do
		cp /lib/firmware/$f "$WORK/flsun/" || fail "no /lib/firmware/$f on the stock system"
	done
	(cd "$WORK/flsun" && sha256sum Image sun50iw10p1.dtb fw_bcm43438a1.bin nvram.txt > SHA256SUMS)
	log "FLSun files read from the eMMC"
	# the files Kiln was tested with (vendor-files.txt); other FLSun
	# firmware only with kiln-vendor-any on the stick
	local diff
	if diff=$(sh "$HERE/vendor-check.sh" "$HERE/vendor-files.txt" "$WORK/flsun"); then
		log "FLSun files match vendor-files.txt"
	else
		printf '%s\n' "$diff" | while read -r l; do log "  $l"; done
		[ -e "$STICK/kiln-vendor-any" ] ||
			fail "this pad's FLSun files are not the ones Kiln OS was tested with (other FLSun firmware?). To install anyway, put an empty file named kiln-vendor-any on the stick"
		log "kiln-vendor-any on the stick: installing with these files anyway"
	fi

	# 3. the image; the first MiB (table and boot code) is held back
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

	# 4. the FLSun files on partition 1
	blockdev --rereadpt "$CARD" 2>/dev/null || partprobe "$CARD" 2>/dev/null
	udevadm settle 2>/dev/null
	local i=0
	while [ ! -b "${CARD}p1" ] && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
	[ -b "${CARD}p1" ] && [ -b "${CARD}p8" ] || fail "the card's partitions did not show up"
	mkfs.ext4 -F -q -L KILNDATA -m 1 "${CARD}p8" || fail "making the data partition's file system"
	log "data partition: $(( $(blockdev --getsize64 "${CARD}p8") / MIB )) MiB, KILNDATA"
	mount -t vfat "${CARD}p1" "$WORK/p1" || fail "mounting the card's boot partition"
	mkdir -p "$WORK/p1/flsun" &&
		cp "$WORK"/flsun/* "$WORK/p1/flsun/" &&
		(cd "$WORK/p1/flsun" && sha256sum -c --status SHA256SUMS) ||
		fail "copying the FLSun files to the card"
	{
		echo "Copied from this pad's eMMC by the Kiln OS installer, $(date -u '+%Y-%m-%d %H:%M UTC')."
		echo "FLSun's files, for this printer only: not part of Kiln OS."
		echo "Image, sun50iw10p1.dtb: the stock kernel and device tree"
		echo "fw_bcm43438a1.bin, nvram.txt: the stock Wi-Fi firmware"
		echo "Kiln image: $(basename "$IMG")"
	} > "$WORK/p1/flsun/README.txt"
	sync
	umount "$WORK/p1" || fail "unmounting the card's boot partition"
	log "FLSun files on the card"

	# 5. the boot code, last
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

main > "$LOG" 2>&1
cp -f "$LOG" "$STICK/kiln_install.log" 2>/dev/null
sync
if grep -q '^.\{9\}DONE$' "$LOG" && [ -z "${KILN_NO_REBOOT:-}" ]; then
	sleep 3
	systemctl reboot 2>/dev/null || reboot
fi
