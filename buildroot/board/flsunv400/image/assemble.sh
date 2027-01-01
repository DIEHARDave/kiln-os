#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS, FLSUN V400: the microSD card image from the system and the open
# loaders (board/flsunv400/build.sh runs it last). Layout: mkimage.py (a
# 9-entry GPT, no backup table; S00kiln-card or the USB installer fits the
# table to the card):
#   8 KiB          u-boot-sunxi-with-spl.bin: SPL + TF-A + U-Boot (raw)
#   p1 KILNBOOT    64 MiB FAT    boot.scr; flsun/ is filled at the first start
#   p2-p4, p7      1 MiB each    empty (FLSun's names kept)
#   p9 KILNLOG    128 MiB FAT    logs
#   p5 rootfs       1 GiB ext4   slot A: the system
#   p6 rootfs_b     1 GiB        slot B (empty), in the table only
#   p8 data       256 MiB        data (made at the first start), in the
#                                table only
# Nothing from FLSun goes in.
# Env: V400_SYSTEM (system output), V400_UBOOT_WORK (uboot/build.sh's work
# folder, its out/), V400_WORK (work folder), V400_OUT (results).
# Output in V400_OUT: flsunv400-sdcard.img.xz, flsunv400-system.ext4.xz
# (the update), kiln-version, SHA256SUMS.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
SYS=${V400_SYSTEM:?V400_SYSTEM not set}
IMG=$SYS/images
BL=${V400_UBOOT_WORK:?V400_UBOOT_WORK not set}/out
OUT=${V400_OUT:?V400_OUT not set}
W=${V400_WORK:?V400_WORK not set}/image
for f in "$IMG/rootfs.ext4" "$IMG/boot.vfat" "$IMG/kilnlog.vfat" \
	"$IMG/flsunv400-system.ext4.xz" "$IMG/flsunv400-system.ext4.sha256" \
	"$BL/u-boot-sunxi-with-spl.bin"; do
	[ -f "$f" ] || { echo "image: missing $f (build system and uboot first)" >&2; exit 1; }
done
mkdir -p "$W" "$OUT"
rm -f "$W/flsunv400-sdcard.img" "$OUT"/*
python3 "$HERE/mkimage.py" "$BL/u-boot-sunxi-with-spl.bin" "$IMG/boot.vfat" \
	"$IMG/rootfs.ext4" "$IMG/kilnlog.vfat" "$W/flsunv400-sdcard.img"
xz -T0 -6 -c "$W/flsunv400-sdcard.img" > "$OUT/flsunv400-sdcard.img.xz"
cp "$IMG/flsunv400-system.ext4.xz" "$IMG/flsunv400-system.ext4.sha256" "$OUT/"
sed -n 's/^VERSION=//p' "$SYS/target/etc/kiln-version" > "$OUT/kiln-version"
(cd "$OUT" && sha256sum flsunv400-sdcard.img.xz flsunv400-system.ext4.xz > SHA256SUMS)
echo "image: $OUT/flsunv400-sdcard.img.xz (write it to a microSD card of 4 GB or more, on Linux or a Mac: never on Windows)"
