#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after board/common/post-build.sh in the FLSUN V400 build ($1 =
# target dir; flsunv400_defconfig names both).
# - The device profile as /usr/share/kiln/device.toml (as the FLSUN T1's).
# - /usr/lib/kiln/device/own-boot-layer: the card's boot layer
#   (flsunv400-system) arms and feeds the SoC watchdog for a trial start
#   (S00kiln-boot-wdt) and confirms the slot (S99kiln-slot): Kiln's
#   S05ad5x-watchdog leaves the watchdog alone.
# - /usr/lib/kiln/device/klipper-on: Klipper starts without
#   /data/ad5x/klipper.enable (the mainboard runs Klipper firmware from the
#   factory; S61klipper).
# - The boot scripts (board/flsunv400/boot.cmd, kiln-boot.cmd): the card's
#   boot.scr as /usr/share/kiln/boot.scr (post-image.sh puts it on
#   KILNBOOT; kiln-v400-bootscript installs it on a card that has an older
#   one), and this slot's own /boot/kiln-boot.scr, which starts FLSun's
#   kernel from KILNBOOT's flsun/ or the slot's mainline /boot/Image.
#   Fixed header date: the same bytes every build.
# - The mainboard firmware tool's settings for the V400 (t1-mcu.conf: the
#   mainboard's USB port, no eMMC copy of FLSun's firmware) over the T1's.
# - The vendor file list (vendor-files.txt: what boot.scr copies from the
#   pad's eMMC, with the hashes S02kiln-flsun checks).
# - Wi-Fi firmware: FLSun's kernel uses FLSun's own file from the card
#   (S02kiln-flsun); for the optional mainline kernel, of what
#   linux-firmware's Broadcom option installs only the BCM43430 files stay,
#   with FLSun's nvram.txt under the name brcmfmac looks for.
# - The optional mainline kernel (KILN_V400_KERNEL: a built kernel tree,
#   KILN_V400_MODULES: its modules as a .tar.gz), built outside this tree:
#   /boot/Image, its device tree and /lib/modules. Without them the slot
#   has no mainline kernel and FLSun's 4.9 starts (kiln-v400-kernel).
set -e
TARGET=$1
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/flsunv400

install -D -m 0644 "$BOARD/device.toml" "$TARGET/usr/share/kiln/device.toml"
mkdir -p "$TARGET/usr/lib/kiln/device"
: > "$TARGET/usr/lib/kiln/device/own-boot-layer"
: > "$TARGET/usr/lib/kiln/device/klipper-on"
install -D -m 0644 "$BOARD/t1-mcu.conf" "$TARGET/usr/share/kiln/t1-mcu.conf"
install -D -m 0644 "$BOARD/vendor-files.txt" "$TARGET/usr/share/kiln/vendor-files.txt"

# The boot scripts
MK=$HOST_DIR/bin/mkimage
mkdir -p "$TARGET/usr/share/kiln" "$TARGET/boot"
SOURCE_DATE_EPOCH=1767225600 "$MK" -A arm64 -T script -C none -n "Kiln V400 boot.scr" \
	-d "$BOARD/boot.cmd" "$TARGET/usr/share/kiln/boot.scr" >/dev/null
SOURCE_DATE_EPOCH=1767225600 "$MK" -A arm64 -T script -C none -n "Kiln V400 kiln-boot.scr" \
	-d "$BOARD/kiln-boot.cmd" "$TARGET/boot/kiln-boot.scr" >/dev/null
chmod 0644 "$TARGET/usr/share/kiln/boot.scr" "$TARGET/boot/kiln-boot.scr"

# Wi-Fi firmware: FLSun's files never come from the build
F=$TARGET/lib/firmware
rm -f "$F/fw_bcm43438a1.bin" "$F/nvram.txt"
if [ -e "$F/brcm/brcmfmac43430-sdio.bin" ]; then
	find "$F/brcm" "$F/cypress" \( -type f -o -type l \) \
		! -name 'brcmfmac43430-sdio.bin' ! -name 'brcmfmac43430-sdio.clm_blob' \
		! -name 'cyfmac43430-sdio.*' ! -name 'LICENCE.*' -delete 2>/dev/null || true
	ln -sf ../nvram.txt "$F/brcm/brcmfmac43430-sdio.flsun,speeder-pad.txt"
fi

# Bluetooth (the optional mainline kernel): bluetoothd keeps its pairings
# on the data partition, which survives updates and a read-only root
# (S39kiln-bt-addr makes /data/kiln/bluetooth)
if [ -e "$TARGET/usr/libexec/bluetooth/bluetoothd" ]; then
	rm -rf "$TARGET/var/lib/bluetooth"
	ln -sfn /data/kiln/bluetooth "$TARGET/var/lib/bluetooth"
fi

# The optional mainline kernel
rm -rf "$TARGET/lib/modules" "$TARGET/boot/Image" \
	"$TARGET/boot/sun50i-a133-flsun-speeder-pad.dtb" "$TARGET/boot/kernel.release"
if [ -n "${KILN_V400_MODULES:-}" ]; then
	gzip -dc "$KILN_V400_MODULES" | tar -x -C "$TARGET"
fi
if [ -n "${KILN_V400_KERNEL:-}" ]; then
	K=$KILN_V400_KERNEL
	R=$(cat "$K/include/config/kernel.release")
	[ -d "$TARGET/lib/modules/$R" ] ||
		{ echo "post-build: KILN_V400_KERNEL is $R but KILN_V400_MODULES has no lib/modules/$R" >&2; exit 1; }
	install -D -m 0644 "$K/arch/arm64/boot/Image" "$TARGET/boot/Image"
	install -m 0644 "$K/arch/arm64/boot/dts/allwinner/sun50i-a133-flsun-speeder-pad.dtb" "$TARGET/boot/"
	echo "$R" > "$TARGET/boot/kernel.release"
fi

# Klipper: klipper.mk installs klipper/flsunv400 (flsunv400.cfg read-only
# in /usr/share/kiln/klipper/flsunv400, printer.cfg as the first-boot
# template, the extras). Besides that, as on the FLSUN T1:
# - klipper/flsun/flsun.cfg, Kiln OS's print behaviour on FLSun's deltas,
#   read-only in /usr/share/kiln/klipper/flsun (flsunv400.cfg includes it);
# - the editable macros' templates (klipper/flsun/macros) and local.cfg's
#   (klipper/flsun/defaults) in /usr/share/ad5x/defaults, where
#   S05ad5x-data copies local.cfg from at the first start and
#   ad5x-config-templates (lib/printer-data.sh, flsunv400-system) keeps
#   macros/ up to date;
# - /usr/share/ad5x/config/kiln-v400.cfg: the path a printer.cfg from
#   before Kiln OS 1.3 includes.
KCFG=$BR2_EXTERNAL_AD5X_PATH/../klipper
rm -rf "$TARGET/usr/share/ad5x/defaults/macros"
install -d -m 0755 "$TARGET/usr/share/ad5x/defaults/macros"
install -m 0644 -t "$TARGET/usr/share/ad5x/defaults/macros" "$KCFG"/flsun/macros/*.cfg
install -D -m 0644 "$KCFG/flsun/defaults/local.cfg" "$TARGET/usr/share/ad5x/defaults/local.cfg"
install -D -m 0644 "$KCFG/flsun/flsun.cfg" "$TARGET/usr/share/kiln/klipper/flsun/flsun.cfg"
[ -f "$TARGET/usr/share/kiln/klipper/flsunv400/flsunv400.cfg" ] ||
	{ echo "post-build: no flsunv400.cfg (klipper.mk, BR2_KILN_PRINTER)" >&2; exit 1; }
install -d -m 0755 "$TARGET/usr/share/ad5x/config"
ln -sfn ../../kiln/klipper/flsunv400/flsunv400.cfg "$TARGET/usr/share/ad5x/config/kiln-v400.cfg"

# /kiln is the KILNLOG partition's mount point (S01kilnlog)
mkdir -p "$TARGET/kiln"
