#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after the root filesystem image is made ($BINARIES_DIR), in the
# FLSUN V400 build (flsunv400_defconfig).
#
# Experimental: no update or install files for a printer are published
# (docs/devices.md, "Status"). This makes what the card needs besides the
# loaders: the KILNBOOT partition (boot.vfat: boot.scr, which post-build.sh
# made from boot.cmd, and S00kiln-card's flag), the KILNLOG partition
# (kilnlog.vfat, empty) and the update for the other slot
# (flsunv400-system.ext4.xz with the sha256 of the uncompressed rootfs).
# The card image comes from board/flsunv400/build.sh once U-Boot is built
# too (image/assemble.sh). No FLSun file goes in any of them: boot.scr
# copies FLSun's kernel, device tree and Wi-Fi firmware from the pad's own
# eMMC at the first start. Never give these files to another printer.
set -e
REPO=$(cd "$BR2_EXTERNAL_AD5X_PATH/.." && pwd)
cd "$BINARIES_DIR"

# configs/flsunv400_defconfig is generated: refuse a stale one
python3 "$REPO/tools/make_defconfig.py" --check flsunv400

# KILNBOOT and KILNLOG: fixed volume IDs and file dates, the same bytes
# every build
rm -f boot.vfat boot.scr kilnlog.vfat kiln-card-fit
cp "$TARGET_DIR/usr/share/kiln/boot.scr" boot.scr
touch -d "2026-01-01 00:00:00" boot.scr
truncate -s 64M boot.vfat
"$HOST_DIR/sbin/mkfs.fat" -F 16 -n KILNBOOT -i 4b494c42 boot.vfat >/dev/null
"$HOST_DIR/bin/mcopy" -m -i boot.vfat boot.scr ::boot.scr
# S00kiln-card's flag: fit the partition table to the card at the first
# start (a card written on a computer; on an installer card it fits)
echo "Kiln OS: fit the partition table to this card at the first start (S00kiln-card)" > kiln-card-fit
touch -d "2026-01-01 00:00:00" kiln-card-fit
"$HOST_DIR/bin/mcopy" -m -i boot.vfat kiln-card-fit ::kiln-card-fit
rm -f kiln-card-fit
truncate -s 128M kilnlog.vfat
"$HOST_DIR/sbin/mkfs.fat" -F 32 -n KILNLOG -i 4b494c4e kilnlog.vfat >/dev/null

# The update: the rootfs alone, for kiln-v400-update and os-update
cp rootfs.ext4 flsunv400-system.ext4
xz -T0 -6 -k -f flsunv400-system.ext4
sha256sum flsunv400-system.ext4 > flsunv400-system.ext4.sha256
rm -f flsunv400-system.ext4

cat > IMAGES.txt <<'TXT'
Kiln OS for the FLSUN V400: EXPERIMENTAL. Never give these files to
another printer.

rootfs.ext4               the system (ext4 with /boot/kiln-boot.scr), for
                          slot A or B (p5/p6)
flsunv400-system.ext4.xz  the same, compressed: the update
                          (kiln-v400-update, os-update); .sha256 is of the
                          uncompressed file
boot.vfat                 the KILNBOOT partition (p1): boot.scr
kilnlog.vfat              the KILNLOG partition (p9), empty
The card image and U-Boot: buildroot/board/flsunv400/build.sh.
See docs/flsunv400/.
TXT
