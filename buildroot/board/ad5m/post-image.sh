#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs after the root filesystem image is made ($BINARIES_DIR), in the AD5M
# build (ad5m_defconfig). Experimental:
# nothing is published. No Flashforge file is in it.
set -e
REPO=$(cd "$BR2_EXTERNAL_AD5X_PATH/.." && pwd)
cd "$BINARIES_DIR"

# configs/ad5m_defconfig is generated: refuse a stale one
python3 "$REPO/tools/make_defconfig.py" --check ad5m

cat > IMAGES.txt <<'TXT'
Kiln OS for the Flashforge Adventurer 5M: EXPERIMENTAL. Never give these
files to another printer.

rootfs.ext4   the system, without a kernel: it runs on the printer's own
              Flashforge 5.4 kernel
rootfs.tar    the same as a tar file
See docs/ad5m/.
TXT
