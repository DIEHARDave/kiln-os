#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after board/common/post-build.sh in the Snapmaker U1 build ($1 =
# target dir).
# - The device profile as /usr/share/kiln/device.toml.
# - own-boot-layer: snapmakeru1-system mounts /data and runs the watchdog;
#   Kiln's S05ad5x-watchdog leaves it alone (docs/devices.md, "Boot layer").
# - klipper-on: Klipper starts without /data/ad5x/klipper.enable (the boards
#   run Klipper firmware from the factory; S61klipper).
# - The "runtime" feature camera (a USB camera is an add-on):
#   probe-features, run by S60u1-features and by udev.
# - Wi-Fi firmware: only the AP6212's (BCM43430A1), its NVRAM under the name
#   brcmfmac looks for last.
# - /usr/lib/kiln/device/os-update: this printer's installer for Kiln OS
#   updates (S68ad5x-update-agent's device mode).
# - vendor-files.txt, and /etc/iqfiles for the camera's tuning.
# - The mount points of the read-only root.
set -e
TARGET=$1
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/snapmakeru1

install -D -m 0644 "$BOARD/device.toml" "$TARGET/usr/share/kiln/device.toml"
mkdir -p "$TARGET/usr/lib/kiln/device"
: > "$TARGET/usr/lib/kiln/device/own-boot-layer"
: > "$TARGET/usr/lib/kiln/device/klipper-on"
install -D -m 0755 "$BOARD/probe-features/probe-features" \
	"$TARGET/usr/lib/kiln/device/probe-features"
install -D -m 0755 "$BOARD/os-update" "$TARGET/usr/lib/kiln/device/os-update"
install -D -m 0755 "$BOARD/probe-features/S60u1-features" \
	"$TARGET/etc/init.d/S60u1-features"
install -D -m 0644 "$BOARD/probe-features/63-kiln-camera-feature.rules" \
	"$TARGET/etc/udev/rules.d/63-kiln-camera-feature.rules"

FW=$TARGET/lib/firmware
for f in brcm/brcmfmac43430-sdio.bin brcm/brcmfmac43430-sdio.AP6212.txt; do
	[ -s "$FW/$f" ] || { echo "post-build: no /lib/firmware/$f" >&2; exit 1; }
done
find "$FW/brcm" "$FW/cypress" \( -type f -o -type l \) \
	! -name 'brcmfmac43430-sdio.*' ! -name 'cyfmac43430-sdio.*' \
	! -name LICENCE.cypress -delete 2>/dev/null || true
ln -sf brcmfmac43430-sdio.AP6212.txt "$FW/brcm/brcmfmac43430-sdio.txt"

# the camera's files from Snapmaker's system (S63u1-camera); its server
# reads the tuning from /etc/iqfiles
install -D -m 0644 "$BOARD/vendor-files.txt" "$TARGET/usr/share/kiln/vendor-files.txt"
ln -sfn /data/kiln/vendor/etc/iqfiles "$TARGET/etc/iqfiles"

mkdir -p "$TARGET/data" "$TARGET/userdata" "$TARGET/oem" "$TARGET/run"

ls "$TARGET"/lib/modules/*/modules.dep >/dev/null ||
	{ echo "post-build: no kernel modules in the root" >&2; exit 1; }
[ -f "$TARGET/usr/share/kiln/klipper/snapmakeru1/snapmakeru1.cfg" ] ||
	{ echo "post-build: no snapmakeru1.cfg" >&2; exit 1; }
