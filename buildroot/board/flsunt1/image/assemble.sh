#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS, FLSUN T1 Pro: the microSD card image from the system and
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
# update), flsunt1-emmc.tar (kiln-emmc-install's bundle), T1update.zip
# (the USB installer, board/flsunt1/usb-install), kiln-version,
# SHA256SUMS.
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
# Kiln OS on the eMMC (kiln-emmc-install, run from Kiln OS on the card):
# U-Boot, the eMMC's kernel FIT (root= on the eMMC's slot A), boot.scr and
# the system, with their SHA256SUMS. Plain tar: the system is xz already.
[ -f "$IMG/boot-flsunt1-emmc.img" ] ||
	{ echo "image: missing $IMG/boot-flsunt1-emmc.img (build system first)" >&2; exit 1; }
mkdir -p "$W/emmc"
cp "$BL/uboot.img" "$W/emmc/uboot.img"
cp "$IMG/boot-flsunt1-emmc.img" "$W/emmc/boot-emmc.img"
cp "$IMG/kilnlog/boot.scr" "$W/emmc/boot.scr"
cp "$IMG/flsunt1-system.ext4.xz" "$IMG/flsunt1-system.ext4.sha256" "$OUT/kiln-version" "$W/emmc/"
(cd "$W/emmc" && sha256sum uboot.img boot-emmc.img boot.scr flsunt1-system.ext4.xz \
	flsunt1-system.ext4.sha256 kiln-version > SHA256SUMS)
tar -C "$W/emmc" --owner=0 --group=0 --mtime="2026-01-01 00:00:00" -cf "$OUT/flsunt1-emmc.tar" \
	uboot.img boot-emmc.img boot.scr flsunt1-system.ext4.xz flsunt1-system.ext4.sha256 \
	kiln-version SHA256SUMS
# The USB installer for FLSun's system (board/flsunt1/usb-install):
# T1update.zip, the name FLSun's screen updates from. Stored, not
# deflated: the big files are compressed already.
[ -f "$IMG/kiln-installer.img" ] ||
	{ echo "image: missing $IMG/kiln-installer.img (build system first)" >&2; exit 1; }
rm -rf "$W/usb" && mkdir -p "$W/usb"
cp "$HERE/../usb-install/update.sh" "$HERE/../usb-install/flsun-settings.sh" \
	"$HERE/../usb-install/README.txt" "$W/usb/"
cp "$IMG/kiln-installer.img" "$OUT/flsunt1-emmc.tar" "$W/usb/"
cp "$HERE/../../../package/flsunt1-system/rootfs/usr/lib/kiln/emmc-gpt.py" \
	"$HERE/../../../package/flsun-system/rootfs/usr/lib/kiln/screen-log.py" "$W/usb/"
(cd "$W/usb" && sha256sum update.sh flsun-settings.sh kiln-installer.img flsunt1-emmc.tar emmc-gpt.py screen-log.py > SHA256SUMS)
python3 - "$W/usb" "$OUT/T1update.zip" <<'PY'
import os, sys, zipfile
src, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
    for n in sorted(os.listdir(src)):
        i = zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0))
        i.external_attr = (0o755 if n in ("update.sh", "flsun-settings.sh") else 0o644) << 16
        with open(os.path.join(src, n), "rb") as f:
            z.writestr(i, f.read())
PY
(cd "$OUT" && sha256sum flsunt1-sdcard.img.xz flsunt1-system.ext4.xz flsunt1-emmc.tar T1update.zip > SHA256SUMS)
echo "image: $OUT/flsunt1-sdcard.img.xz (write it to a microSD card of 4 GB or more)"
