#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after board/common/post-build.sh in the AD5M build ($1 = target
# dir; ad5m_defconfig names both).
# - The device profile as /usr/share/kiln/device.toml.
# - /usr/lib/kiln/device/own-boot-layer: Kiln's S05ad5x-watchdog leaves the
#   watchdog alone (whoever starts this system owns it).
# - /usr/lib/kiln/device/klipper-on: Klipper starts without
#   /data/ad5x/klipper.enable (both boards run Klipper firmware).
# - S04ad5m-memory: tmpfs sizes and swap.
# - S39ad5m-mac: Ethernet's address, as Flashforge's system has it.
# - S60ad5m-boards: gets both boards ready for Klipper. ad5m-mcu: writes
#   their firmware, klipper/mcu-firmware/ad5m/ (klipper/mcu-dicts/FLASHED_AD5M
#   names the version), to boards that have Flashforge's.
# - kiln-boot: what the printer starts next, Kiln or Flashforge's system.
#   kiln-update: the two systems on the data partition, and os-update, the
#   name under which the root agent runs it.
#   kiln-start: the program that starts Kiln from the data partition; it
#   goes to /kiln/start there. S99kiln-boot: reports a good start.
# - The "runtime" camera feature (device.toml).
# - Moonraker: no file observer, Flashforge's kernel has no inotify.
set -e
TARGET=$1
BOARD=$BR2_EXTERNAL_AD5X_PATH/board/ad5m

install -D -m 0644 "$BOARD/device.toml" "$TARGET/usr/share/kiln/device.toml"
mkdir -p "$TARGET/usr/lib/kiln/device"
: > "$TARGET/usr/lib/kiln/device/own-boot-layer"
: > "$TARGET/usr/lib/kiln/device/klipper-on"
install -D -m 0755 "$BOARD/S04ad5m-memory" "$TARGET/etc/init.d/S04ad5m-memory"
install -D -m 0755 "$BOARD/kiln-boot" "$TARGET/usr/sbin/kiln-boot"
install -D -m 0755 "$BOARD/kiln-update" "$TARGET/usr/sbin/kiln-update"
ln -sf /usr/sbin/kiln-update "$TARGET/usr/lib/kiln/device/os-update"
install -D -m 0755 "$BOARD/S39ad5m-mac" "$TARGET/etc/init.d/S39ad5m-mac"
install -D -m 0755 "$BOARD/S60ad5m-boards" "$TARGET/etc/init.d/S60ad5m-boards"
install -D -m 0755 "$BOARD/ad5m-mcu" "$TARGET/usr/sbin/ad5m-mcu"
TOOLS=$BR2_EXTERNAL_AD5X_PATH/../tools
install -D -m 0755 "$TOOLS/boot_eboard.py" "$TARGET/usr/bin/boot_eboard"
for t in boot_eboard flash_iap flash_n32 mainboard_isp mcu_version; do
	install -D -m 0644 "$TOOLS/$t.py" "$TARGET/usr/lib/ad5m/$t.py"
done
KL=$BR2_EXTERNAL_AD5X_PATH/../klipper
FW=$(cat "$KL/mcu-dicts/FLASHED_AD5M")
(cd "$KL/mcu-firmware/ad5m/$FW" && sha256sum -c --quiet SHA256SUMS)
rm -rf "$TARGET/usr/share/kiln/mcu"
for f in mainboard.bin eboard.hex SHA256SUMS; do
	install -D -m 0644 "$KL/mcu-firmware/ad5m/$FW/$f" \
		"$TARGET/usr/share/kiln/mcu/$f"
done
echo "$FW" > "$TARGET/usr/share/kiln/mcu/VERSION"
install -m 0644 "$BOARD"/installer/screens/boards*.raw.gz \
	"$TARGET/usr/share/kiln/mcu/"
install -D -m 0755 "$BOARD/S99kiln-boot" "$TARGET/etc/init.d/S99kiln-boot"
# KILN_START: the program built elsewhere (kiln-yocto's kiln-start recipe),
# or its own place in $TARGET when it is there already
START=$TARGET/usr/lib/kiln/device/kiln-start
if [ -z "${KILN_START:-}" ]; then
	"$HOST_DIR/bin/arm-linux-gcc" -std=gnu11 -Os -Wall -Wextra -Werror -static -s \
		-o "$START" "$BOARD/kiln-start.c"
elif [ ! "$KILN_START" -ef "$START" ]; then
	install -D -m 0755 "$KILN_START" "$START"
fi
[ -x "$START" ] || { echo "post-build: no kiln-start" >&2; exit 1; }
install -D -m 0755 "$BOARD/probe-features/probe-features" \
	"$TARGET/usr/lib/kiln/device/probe-features"
install -D -m 0755 "$BOARD/probe-features/S60ad5m-features" \
	"$TARGET/etc/init.d/S60ad5m-features"
install -D -m 0644 "$BOARD/probe-features/63-kiln-camera-feature.rules" \
	"$TARGET/etc/udev/rules.d/63-kiln-camera-feature.rules"

[ -f "$TARGET/usr/share/kiln/klipper/ad5m/ad5m.cfg" ] ||
	{ echo "post-build: no ad5m.cfg (klipper.mk, BR2_KILN_PRINTER)" >&2; exit 1; }

MC=$TARGET/usr/share/ad5x/defaults/moonraker.conf
grep -q '^file_system_observer:' "$MC" || sed -i \
	's/^\[file_manager\]$/&\n# The printer'"'"'s kernel has no inotify\nfile_system_observer: none/' "$MC"
grep -q '^file_system_observer: none$' "$MC" ||
	{ echo "post-build: moonraker.conf has no [file_manager]" >&2; exit 1; }

# SSH host keys on /data (S05ad5x-data binds /data/ad5x/ssh/hostkeys on
# /run/dropbear); the root is read-only. S50dropbear leaves a link to
# /run/dropbear as it is.
rm -rf "$TARGET/etc/dropbear"
ln -s /run/dropbear "$TARGET/etc/dropbear"
# /data's mount point
mkdir -p "$TARGET/data"

# The C library must start on the printer's 5.4 kernel: refuse an image
# built with newer headers
min=$(LC_ALL=C "$HOST_DIR/bin/python3" - "$TARGET/lib/libc.so.6" <<'PY'
import re, struct, sys
d = open(sys.argv[1], "rb").read()
# the ELF note "GNU", type 1 (NT_GNU_ABI_TAG): OS 0 (Linux), version
m = re.search(rb"\x04\0\0\0\x10\0\0\0\x01\0\0\0GNU\0(.{16})", d, re.S)
print("%d.%d" % struct.unpack("<4I", m.group(1))[1:3] if m else "unknown")
PY
)
[ "$min" = 5.4 ] ||
	{ echo "post-build: the C library needs Linux $min, not 5.4" >&2; exit 1; }
