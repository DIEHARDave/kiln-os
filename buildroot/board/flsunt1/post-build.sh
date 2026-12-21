#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after board/common/post-build.sh in the FLSUN T1 build ($1 = target
# dir; flsunt1_defconfig names both).
# - The device profile as /usr/share/kiln/device.toml (as the Neptune 4
#   Max's).
# - The "runtime" features (device.toml: camera, a USB camera is an
#   add-on; motion.accelerometer, with Kiln's mainboard firmware only):
#   /usr/lib/kiln/device/probe-features writes
#   /run/kiln/device-features.json, run by S60t1-features at every start
#   and by udev when a camera comes or goes, as on the Neptune 4 Max
#   (docs/devices.md, "Features found at start").
# - /usr/lib/kiln/device/own-boot-layer: the card's boot layer
#   (flsunt1-system) arms and feeds the SoC watchdog for a slot's trial
#   start (S00kiln-boot-wdt) and confirms the slot (S99kiln-slot):
#   Kiln's S05ad5x-watchdog leaves the watchdog alone.
# - /usr/lib/kiln/device/klipper-on: Klipper starts without
#   /data/ad5x/klipper.enable (the mainboard runs Klipper firmware from the
#   factory; S61klipper).
# - The boot scripts (board/flsunt1/boot.cmd, kiln-boot.cmd): the card's
#   boot.scr as /usr/share/kiln/boot.scr (post-image.sh puts it on KILNLOG;
#   S99kiln-slot tells when the card's is older), and this slot's own
#   /boot/kiln-boot.scr, which starts /boot/zImage with /boot's device tree
#   (Buildroot installs both: BR2_LINUX_KERNEL_INSTALL_TARGET). mkscript.py
#   writes Rockchip's script layout (an upstream mkimage script runs nothing
#   on this U-Boot) with a fixed header date.
# - Wi-Fi firmware: of what linux-firmware's Broadcom option installs, only
#   the AP6212's (BCM43430A1) files stay, and the board's NVRAM under the
#   name brcmfmac looks for last.
set -e
TARGET=$1
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/flsunt1

install -D -m 0644 "$BOARD/device.toml" "$TARGET/usr/share/kiln/device.toml"
mkdir -p "$TARGET/usr/lib/kiln/device"
: > "$TARGET/usr/lib/kiln/device/own-boot-layer"
: > "$TARGET/usr/lib/kiln/device/klipper-on"
install -D -m 0755 "$BOARD/probe-features/probe-features" \
	"$TARGET/usr/lib/kiln/device/probe-features"
install -D -m 0755 "$BOARD/probe-features/S60t1-features" \
	"$TARGET/etc/init.d/S60t1-features"
install -D -m 0644 "$BOARD/probe-features/63-kiln-camera-feature.rules" \
	"$TARGET/etc/udev/rules.d/63-kiln-camera-feature.rules"
# The chamber light's GPIO, before Klipper (S61)
install -D -m 0755 "$BOARD/S60t1-light" "$TARGET/etc/init.d/S60t1-light"

# The boot scripts
SOURCE_DATE_EPOCH=1767225600 python3 "$BOARD/mkscript.py" "Kiln T1 boot.scr" \
	"$BOARD/boot.cmd" "$TARGET/usr/share/kiln/boot.scr"
SOURCE_DATE_EPOCH=1767225600 python3 "$BOARD/mkscript.py" "Kiln T1 kiln-boot.scr" \
	"$BOARD/kiln-boot.cmd" "$TARGET/boot/kiln-boot.scr"
for f in zImage rv1109-flsun-t1pro.dtb kiln-boot.scr; do
	[ -s "$TARGET/boot/$f" ] ||
		{ echo "post-build: no /boot/$f in the root" >&2; exit 1; }
done

# Wi-Fi firmware: the AP6212's files only
FW=$TARGET/lib/firmware
for f in brcm/brcmfmac43430-sdio.bin brcm/brcmfmac43430-sdio.AP6212.txt; do
	[ -s "$FW/$f" ] || { echo "post-build: no /lib/firmware/$f" >&2; exit 1; }
done
find "$FW/brcm" "$FW/cypress" \( -type f -o -type l \) \
	! -name 'brcmfmac43430-sdio.*' ! -name 'cyfmac43430-sdio.*' \
	! -name LICENCE.cypress -delete 2>/dev/null || true
ln -sf brcmfmac43430-sdio.AP6212.txt "$FW/brcm/brcmfmac43430-sdio.txt"

# Klipper: klipper.mk installs klipper/flsunt1 (flsunt1.cfg and the
# mainboard's feature configs read-only in /usr/share/kiln/klipper/flsunt1,
# printer.cfg as the first-boot template, the extras). Besides that:
# - klipper/flsun/flsun.cfg, Kiln OS's print behaviour on FLSun's deltas,
#   read-only in /usr/share/kiln/klipper/flsun (flsunt1.cfg includes it);
# - the editable macros' templates (klipper/flsun/macros, shared with the
#   V400) and local.cfg's (klipper/flsun/defaults) in
#   /usr/share/ad5x/defaults, where S05ad5x-data copies local.cfg from at
#   the first start and ad5x-config-templates (lib/printer-data.sh,
#   flsunt1-system) keeps macros/ up to date, as on the AD5X;
# - /usr/share/ad5x/config/kiln-t1.cfg: the path a printer.cfg from before
#   Kiln OS 1.3 includes.
KCFG=$BR2_EXTERNAL_AD5X_PATH/../klipper
rm -rf "$TARGET/usr/share/ad5x/defaults/macros"
install -d -m 0755 "$TARGET/usr/share/ad5x/defaults/macros"
install -m 0644 -t "$TARGET/usr/share/ad5x/defaults/macros" "$KCFG"/flsun/macros/*.cfg
install -D -m 0644 "$KCFG/flsun/defaults/local.cfg" "$TARGET/usr/share/ad5x/defaults/local.cfg"
install -D -m 0644 "$KCFG/flsun/flsun.cfg" "$TARGET/usr/share/kiln/klipper/flsun/flsun.cfg"
[ -f "$TARGET/usr/share/kiln/klipper/flsunt1/flsunt1.cfg" ] ||
	{ echo "post-build: no flsunt1.cfg (klipper.mk, BR2_KILN_PRINTER)" >&2; exit 1; }
install -d -m 0755 "$TARGET/usr/share/ad5x/config"
ln -sfn ../../kiln/klipper/flsunt1/flsunt1.cfg "$TARGET/usr/share/ad5x/config/kiln-t1.cfg"

# /kiln is the KILNLOG partition's mount point (S01kilnlog)
mkdir -p "$TARGET/kiln"
