#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS, FLSUN T1 / T1 Pro: the microSD card image from the system and
# the open loaders (board/flsunt1/build.sh runs it last). Layout:
# image/genimage.cfg (GPT, no backup table; S00kiln-card fits the table to
# the card at the first start):
#   sector 64     idbloader.img   DDR init + SPL (raw, outside the table)
#   p1 uboot       4 MiB          uboot.img: U-Boot + OP-TEE (FIT)
#   p2 misc        4 MiB          empty: Rockchip's boot message; Kiln's
#                                 slot state 1 MiB in (boot.scr, t1-slot.sh)
#   p3 boot       32 MiB          boot-flsunt1.img: the kernel FIT
#   p4 kilnlog    64 MiB  FAT     boot.scr, wifi.conf, README.txt
#   p5 rootfs      1 GiB  ext4    slot A: the system
#   p6 rootfs_b    1 GiB          slot B (empty), in the table only
#   p7 userdata  256 MiB          data (made at the first start), in the
#                                 table only
# Nothing from FLSun goes in.
# Env: T1_SYSTEM (system output), T1_UBOOT_WORK (uboot/build.sh's work
# folder, its out/), T1_WORK (work folder), T1_OUT (results).
# Output in T1_OUT: flsunt1-sdcard.img.xz, flsunt1-system.ext4.xz (the
# update), kiln-version, SHA256SUMS.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
SYS=${T1_SYSTEM:?T1_SYSTEM not set}
IMG=$SYS/images
BL=${T1_UBOOT_WORK:?T1_UBOOT_WORK not set}/out
OUT=${T1_OUT:?T1_OUT not set}
W=${T1_WORK:?T1_WORK not set}/image
H=$SYS/host/bin
for f in "$IMG/rootfs.ext4" "$IMG/boot-flsunt1.img" "$IMG/kilnlog/boot.scr" \
	"$IMG/flsunt1-system.ext4.xz" "$IMG/flsunt1-system.ext4.sha256" \
	"$BL/idblock.bin" "$BL/uboot.img"; do
	[ -f "$f" ] || { echo "image: missing $f (build system and uboot first)" >&2; exit 1; }
done
rm -rf "$W"
mkdir -p "$W/in" "$W/empty" "$OUT"
# idbloader: sectors 64..16383 (the card's first 8 MiB but the GPT)
dd if=/dev/zero of="$W/in/idbloader.img" bs=512 count=16320 status=none
dd if="$BL/idblock.bin" of="$W/in/idbloader.img" conv=notrunc status=none
cp "$BL/uboot.img" "$W/in/uboot.img"
# misc: empty (stock's is all zeros too); the slot state starts empty,
# which boot.scr reads as slot A
dd if=/dev/zero of="$W/in/misc.img" bs=1024 count=4096 status=none
cp "$IMG/boot-flsunt1.img" "$W/in/boot-sd.img"
cp "$IMG/rootfs.ext4" "$W/in/rootfs.ext4"
cp -a "$IMG/kilnlog" "$W/in/kilnlog"
# genimage runs mkdosfs and mcopy by name: Buildroot's host tools first
# (host-dosfstools installs into host/sbin, mtools into host/bin)
PATH="$H:$SYS/host/sbin:$PATH" "$H/genimage" --rootpath "$W/empty" --tmppath "$W/tmp" \
	--inputpath "$W/in" --outputpath "$W" --config "$HERE/genimage.cfg"
rm -f "$OUT"/*
xz -T0 -6 -c "$W/flsunt1-sdcard.img" > "$OUT/flsunt1-sdcard.img.xz"
cp "$IMG/flsunt1-system.ext4.xz" "$IMG/flsunt1-system.ext4.sha256" "$OUT/"
sed -n 's/^VERSION=//p' "$SYS/target/etc/kiln-version" > "$OUT/kiln-version"
(cd "$OUT" && sha256sum flsunt1-sdcard.img.xz flsunt1-system.ext4.xz > SHA256SUMS)
echo "image: $OUT/flsunt1-sdcard.img.xz (write it to a microSD card of 4 GB or more)"
