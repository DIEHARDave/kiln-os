#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after the root filesystem image is made ($BINARIES_DIR), in the AD5M
# build (ad5m_defconfig): the install and update file. Experimental:
# nothing is published. No Flashforge file is in it.
set -e
REPO=$(cd "$BR2_EXTERNAL_AD5X_PATH/.." && pwd)
cd "$BINARIES_DIR"

# configs/ad5m_defconfig is generated: refuse a stale one
python3 "$REPO/tools/make_defconfig.py" --check ad5m

"$REPO/buildroot/board/ad5m/installer/make_package.py" rootfs.tar .

cat > IMAGES.txt <<'TXT'
Kiln OS for the Flashforge Adventurer 5M and 5M Pro: EXPERIMENTAL. Tried on
a 5M, not on a Pro. Never give these files to another printer.

rootfs.ext4   the system, without a kernel: it runs on the printer's own
              Flashforge 5.4 kernel
rootfs.tar    the same as a tar file
Adventurer5M-kiln-VERSION.tgz    installs or updates Kiln, from a USB stick
              or over SSH; with Zmod on the printer or without
kiln-os-VERSION-flashforge-ad5m-update.tar    the same file, the name a
              running Kiln looks for
Adventurer5M-kiln-remove.tgz     takes Kiln away, from a USB stick
Adventurer5MPro-kiln-...         the same two files for a 5M Pro's USB stick
See docs/ad5m/.
TXT
