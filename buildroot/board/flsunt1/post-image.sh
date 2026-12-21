#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after the root filesystem image is made ($BINARIES_DIR), in the
# FLSUN T1 build (flsunt1_defconfig).
#
# Experimental: no update or install files for a printer are published
# (docs/devices.md, "Status"). This makes what the card needs besides the
# loaders: the boot partition's kernel FIT (boot-flsunt1.img: the kernel
# as written, root on slot A, U-Boot's fallback when no slot script starts
# a kernel), the KILNLOG partition's files (kilnlog/), and the update for
# the other slot (flsunt1-system.ext4.xz with the sha256 of the
# uncompressed rootfs). The card image comes from board/flsunt1/build.sh
# once U-Boot is built too (image/assemble.sh). Never give these files to
# another printer.
set -e
REPO=$(cd "$BR2_EXTERNAL_AD5X_PATH/.." && pwd)
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/flsunt1
BI=$BOARD/boot-image
cd "$BINARIES_DIR"

# configs/flsunt1_defconfig is generated: refuse a stale one
python3 "$REPO/tools/make_defconfig.py" --check flsunt1

# The boot partition's FIT, the same structure as FLSun's stock boot.img
# (fdt, kernel, resource with the DTB under the names U-Boot looks for and
# the boot logo). U-Boot matches the hardware-ID DTB only by the part after
# '#' (SARADC channel 4 reads 1022 on the T1 Pro); rk-kernel.dtb is the
# fallback.
DTB=rv1109-flsun-t1pro.dtb
# make_logo.py needs Pillow. Buildroot has no host Pillow package, and
# $HOST_DIR/bin comes first in PATH here, so its python3 runs it only if
# it can import PIL; otherwise the build host's own python3 does.
LOGO_PY=python3
if ! python3 -c "import PIL" 2>/dev/null; then
	LOGO_PY=/usr/bin/python3
	"$LOGO_PY" -c "import PIL" 2>/dev/null ||
		{ echo "post-image: make_logo.py needs Pillow (python3-pil)" >&2; exit 1; }
fi
"$LOGO_PY" "$BI/make_logo.py" logo.bmp "$BI/logo.jpg"
python3 "$BI/kiln_bootimg.py" resource resource.img \
	"rk-kernel.dtb=$BINARIES_DIR/$DTB" \
	"rv1109-flsun-t1#_saradc_ch4=1022.dtb=$BINARIES_DIR/$DTB" \
	"logo.bmp=$BINARIES_DIR/logo.bmp" \
	"logo_kernel.bmp=$BINARIES_DIR/logo.bmp"
sed -e "s|@FDT@|$BINARIES_DIR/$DTB|" -e "s|@KERNEL@|$BINARIES_DIR/zImage|" \
	-e "s|@RESOURCE@|$BINARIES_DIR/resource.img|" "$BI/boot-kiln.its.in" > boot-flsunt1.its
rm -f boot-flsunt1.img
PATH=$HOST_DIR/bin:$PATH mkimage -E -p 0x800 -B 0x200 -f boot-flsunt1.its \
	boot-flsunt1.img > /dev/null
PATH=$HOST_DIR/bin:$PATH python3 "$BI/kiln_bootimg.py" finalize boot-flsunt1.img
[ "$(stat -c %s boot-flsunt1.img)" -le $((32 * 1024 * 1024)) ] ||
	{ echo "post-image: boot-flsunt1.img is larger than the 32 MiB boot partition" >&2; exit 1; }

# KILNLOG: the README and wifi.conf (CRLF, for Windows' Notepad), boot.scr
# (post-build.sh made it from boot.cmd), S00kiln-card's flag (fit the
# partition table to the card at the first start). Fixed dates: the same
# bytes every build.
rm -rf kilnlog && mkdir kilnlog
cp "$BOARD/image/kilnlog/"* kilnlog/
sed -i 's/$/\r/' kilnlog/README.txt kilnlog/wifi.conf
cp "$TARGET_DIR/usr/share/kiln/boot.scr" kilnlog/boot.scr
echo "Kiln OS: fit the partition table to this card at the first start (S00kiln-card)" > kilnlog/kiln-card-fit
touch -d "2026-01-01 00:00:00" kilnlog/*

# The update: the rootfs alone, for kiln-t1-update and os-update
cp rootfs.ext4 flsunt1-system.ext4
xz -T0 -6 -k -f flsunt1-system.ext4
sha256sum flsunt1-system.ext4 > flsunt1-system.ext4.sha256
rm -f flsunt1-system.ext4

cat > IMAGES.txt <<'TXT'
Kiln OS for the FLSUN T1 / T1 Pro: EXPERIMENTAL. Never give these files
to another printer.

rootfs.ext4             the system (ext4 with /boot/zImage, the device
                        tree and kiln-boot.scr), for slot A or B (p5/p6)
flsunt1-system.ext4.xz  the same, compressed: the update (kiln-t1-update,
                        os-update); .sha256 is of the uncompressed file
zImage, *.dtb           the kernel and device tree (also inside the root)
boot-flsunt1.img        the boot partition's FIT (p3): kernel, device
                        tree, resource with the boot logo
kilnlog/                the KILNLOG partition's files (p4)
The card image and U-Boot: buildroot/board/flsunt1/build.sh.
See docs/flsunt1/.
TXT
