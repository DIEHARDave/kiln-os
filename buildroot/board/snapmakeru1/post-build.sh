#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after board/common/post-build.sh in the Snapmaker U1 build ($1 =
# target dir).
# - The device profile as /usr/share/kiln/device.toml.
# - own-boot-layer: snapmakeru1-system mounts /data and runs the watchdog;
#   Kiln's S05ad5x-watchdog leaves it alone (docs/devices.md, "Boot layer").
# - Wi-Fi firmware: only the AP6212's (BCM43430A1), its NVRAM under the name
#   brcmfmac looks for last.
# - The mount points of the read-only root.
set -e
TARGET=$1
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/snapmakeru1

install -D -m 0644 "$BOARD/device.toml" "$TARGET/usr/share/kiln/device.toml"
mkdir -p "$TARGET/usr/lib/kiln/device"
: > "$TARGET/usr/lib/kiln/device/own-boot-layer"

FW=$TARGET/lib/firmware
for f in brcm/brcmfmac43430-sdio.bin brcm/brcmfmac43430-sdio.AP6212.txt; do
	[ -s "$FW/$f" ] || { echo "post-build: no /lib/firmware/$f" >&2; exit 1; }
done
find "$FW/brcm" "$FW/cypress" \( -type f -o -type l \) \
	! -name 'brcmfmac43430-sdio.*' ! -name 'cyfmac43430-sdio.*' \
	! -name LICENCE.cypress -delete 2>/dev/null || true
ln -sf brcmfmac43430-sdio.AP6212.txt "$FW/brcm/brcmfmac43430-sdio.txt"

mkdir -p "$TARGET/data" "$TARGET/userdata" "$TARGET/oem" "$TARGET/run"

ls "$TARGET"/lib/modules/*/modules.dep >/dev/null ||
	{ echo "post-build: no kernel modules in the root" >&2; exit 1; }
