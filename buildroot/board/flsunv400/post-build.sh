#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after board/common/post-build.sh in the FLSUN V400 build ($1 =
# target dir; flsunv400_defconfig names both).
# - The device profile as /usr/share/kiln/device.toml (as the FLSUN T1's).
# - The "runtime" features (device.toml: camera, a USB camera is an
#   add-on): /usr/lib/kiln/device/probe-features writes
#   /run/kiln/device-features.json, run by S60v400-features at every start
#   and by udev when a camera comes or goes, as on the T1 (docs/devices.md,
#   "Features found at start").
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
#   one), and this slot's own /boot/kiln-boot.scr, which starts the slot's
#   /boot/Image. Fixed header date: the same bytes every build.
# - The mainboard firmware tool's settings for the V400 (t1-mcu.conf: the
#   mainboard's USB port, no eMMC copy of FLSun's firmware) over the T1's.
# - Wi-Fi firmware: of what linux-firmware's Broadcom option installs only
#   the BCM43430 files stay, with linux-firmware's AP6212 NVRAM (the pad's
#   module) under the name brcmfmac looks for. No FLSun file.
# - The kernel (V400_KERNEL_OUT: the "kernel" stage's output,
#   linux/build.sh): /boot/Image, its device tree and /lib/modules.
set -e
TARGET=$1
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/flsunv400

install -D -m 0644 "$BOARD/device.toml" "$TARGET/usr/share/kiln/device.toml"
mkdir -p "$TARGET/usr/lib/kiln/device"
: > "$TARGET/usr/lib/kiln/device/own-boot-layer"
: > "$TARGET/usr/lib/kiln/device/klipper-on"
install -D -m 0755 "$BOARD/probe-features/probe-features" \
	"$TARGET/usr/lib/kiln/device/probe-features"
install -D -m 0755 "$BOARD/probe-features/S60v400-features" \
	"$TARGET/etc/init.d/S60v400-features"
install -D -m 0644 "$BOARD/probe-features/63-kiln-camera-feature.rules" \
	"$TARGET/etc/udev/rules.d/63-kiln-camera-feature.rules"
install -D -m 0644 "$BOARD/t1-mcu.conf" "$TARGET/usr/share/kiln/t1-mcu.conf"

# The boot scripts
MK=$HOST_DIR/bin/mkimage
mkdir -p "$TARGET/usr/share/kiln" "$TARGET/boot"
SOURCE_DATE_EPOCH=1767225600 "$MK" -A arm64 -T script -C none -n "Kiln V400 boot.scr" \
	-d "$BOARD/boot.cmd" "$TARGET/usr/share/kiln/boot.scr" >/dev/null
SOURCE_DATE_EPOCH=1767225600 "$MK" -A arm64 -T script -C none -n "Kiln V400 kiln-boot.scr" \
	-d "$BOARD/kiln-boot.cmd" "$TARGET/boot/kiln-boot.scr" >/dev/null
chmod 0644 "$TARGET/usr/share/kiln/boot.scr" "$TARGET/boot/kiln-boot.scr"

# Wi-Fi firmware: the BCM43430's firmware and CLM blob, and the AP6212
# module's NVRAM, all from linux-firmware; brcmfmac looks for the NVRAM
# under the board's compatible first. The links FLSun's files had before
# (to /run/kiln-firmware) go.
F=$TARGET/lib/firmware
rm -f "$F/fw_bcm43438a1.bin" "$F/nvram.txt"
[ -e "$F/brcm/brcmfmac43430-sdio.bin" ] && [ -f "$F/brcm/brcmfmac43430-sdio.AP6212.txt" ] ||
	{ echo "post-build: no BCM43430 firmware or AP6212 NVRAM (linux-firmware)" >&2; exit 1; }
find "$F/brcm" "$F/cypress" \( -type f -o -type l \) \
	! -name 'brcmfmac43430-sdio.bin' ! -name 'brcmfmac43430-sdio.clm_blob' \
	! -name 'brcmfmac43430-sdio.AP6212.txt' \
	! -name 'cyfmac43430-sdio.*' ! -name 'LICENCE.*' -delete 2>/dev/null || true
ln -sf brcmfmac43430-sdio.AP6212.txt "$F/brcm/brcmfmac43430-sdio.flsun,speeder-pad.txt"

# The kernel, from the "kernel" stage (build.sh kernel)
K=${V400_KERNEL_OUT:-}
[ -n "$K" ] && [ -f "$K/Image" ] && [ -f "$K/kernel.release" ] ||
	{ echo "post-build: no kernel in V400_KERNEL_OUT (${K:-unset}): board/flsunv400/build.sh kernel" >&2; exit 1; }
R=$(cat "$K/kernel.release")
rm -rf "$TARGET/lib/modules" "$TARGET/boot/Image" \
	"$TARGET/boot/sun50i-a133-flsun-speeder-pad.dtb" "$TARGET/boot/kernel.release"
gzip -dc "$K/modules.tar.gz" | tar -x -C "$TARGET"
[ -d "$TARGET/lib/modules/$R" ] ||
	{ echo "post-build: modules.tar.gz has no lib/modules/$R" >&2; exit 1; }
install -D -m 0644 "$K/Image" "$TARGET/boot/Image"
install -m 0644 "$K/sun50i-a133-flsun-speeder-pad.dtb" "$TARGET/boot/"
echo "$R" > "$TARGET/boot/kernel.release"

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

# /kiln is the KILNLOG partition's mount point (S01kilnlog); /data the
# KILNDATA partition's (S04kiln-data). Both must be in the image: the
# root is mounted read-only, so S04kiln-data can't create /data at
# start-up.
mkdir -p "$TARGET/kiln" "$TARGET/data"

# SSH host keys on /data (S05ad5x-data binds /data/ad5x/ssh/hostkeys on
# /run/dropbear), so both slots keep one host key. The pad's root is
# mounted read-write, and S50dropbear replaces a link to exactly
# /var/run/dropbear with a directory on the slot itself; a link to
# /run/dropbear (the same place) is left as it is.
rm -rf "$TARGET/etc/dropbear"
ln -s /run/dropbear "$TARGET/etc/dropbear"
