#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the open boot loaders for the FLSUN V400's Speeder Pad (Allwinner
# A133, DDR4 at 792 MHz, AXP806 PMIC on R_I2C at 0x36): mainline TF-A
# (BL31) and mainline U-Boot (SPL and U-Boot proper) with patches/*.patch,
# applied in order:
#   0001 the Speeder Pad's device tree and defconfigs (AXP806 allowed on
#        the A133, DCDC-D, the DDR4's VDD, at 1.2 V)
#   0002 the DDR4 timing the pad's own boot0 uses (MR0 0x520, MR6 0x862,
#        DRAMTMG6 0x02020005)
#   0003 the boot chain: BL31 at 0x48001000, U-Boot at 0x4a004000 (where
#        FLSun's 4.9 kernel expects them), the AXP806 LDOs set by the
#        SPL, autoboot stopped only by typing "kiln" (a serial lead at
#        the pad picks up noise)
#   0004 the DRAM controller as boot0 leaves it (no DDR4 geardown, no
#        read DBI, SCHED 0x3005): without it the USB host controller
#        stalls under heavy memory traffic
#   0005 the PMIC node in U-Boot's device tree, for TF-A (below)
# and tfa-*.patch for TF-A, applied in order:
#   tfa-0001 BL31 in DRAM, 8 translation tables
#   tfa-0002 the AXP305/AXP806 PMIC: BL31 finds it in U-Boot's device
#            tree and powers the pad off on PSCI SYSTEM_OFF (register
#            0x32 bit 7); without it poweroff only halts the CPUs.
#            From Alexandr Vinogradov's Speeder Pad TF-A patch.
#   tfa-0003 system reset restarts the watchdog counter: Kiln's trial
#            guard runs the same watchdog at 16 s, and setting the 0.5 s
#            reset interval without a restart never fires (BL31 panics
#            and the pad hangs).
# The DRAM numbers were read from the pad's boot0 header and its
# DRAM controller; no FLSun code goes in.
# Runs on a Linux x86_64 build host, as the "uboot" stage of
# board/flsunv400/build.sh, in V400_UBOOT_WORK (default
# buildroot/output-flsunv400-uboot): the sources, the toolchain and out/.
#
#   ./build.sh                 clone (first run), check out the pinned commits, build
#   UBOOT_COMMIT=... TFA_COMMIT=... ./build.sh   other commits
#
# The build is reproducible: SOURCE_DATE_EPOCH is U-Boot's commit date, so
# two runs give the same u-boot-sunxi-with-spl.bin (BUILD_INFO.txt lists
# its sha256).
#
# Output ($V400_UBOOT_WORK/out, which image/assemble.sh reads):
# u-boot-sunxi-with-spl.bin (written to the card at 8 KiB), mkimage (the
# boot scripts' tool, U-Boot's own), BUILD_INFO.txt.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WORK=${V400_UBOOT_WORK:-$(cd "$HERE/../../.." && pwd)/output-flsunv400-uboot}
OUT=${OUT:-$WORK/out}
UBOOT_URL=${UBOOT_URL:-https://github.com/u-boot/u-boot.git}
UBOOT_COMMIT=${UBOOT_COMMIT:-2b2a68fd2c84d9a75fa39025cb9168cf7f3def86}
TFA_URL=${TFA_URL:-https://github.com/ARM-software/arm-trusted-firmware.git}
TFA_COMMIT=${TFA_COMMIT:-87cc230066271910096e025cf07376dba6c361d8}
# Arm's GNU toolchain 14.2.Rel1, bare-metal AArch64 (the SPL and BL31 are
# AArch64 code). sha256 as Arm publishes it (.sha256asc next to the file).
TC_NAME=arm-gnu-toolchain-14.2.rel1-x86_64-aarch64-none-elf
TC_URL=${TC_URL:-https://developer.arm.com/-/media/Files/downloads/gnu/14.2.rel1/binrel/$TC_NAME.tar.xz}
TC_SHA256=eb54c4727440d03199a6af9a6d021e77f45410cad39effce4e5a1c10a88b7f04
TC_DIR=$WORK/$TC_NAME
CROSS=$TC_DIR/bin/aarch64-none-elf-

log() { printf '\n=== %s\n' "$*"; }

mkdir -p "$WORK"
cd "$WORK"

if [ ! -x "${CROSS}gcc" ]; then
	log "toolchain $TC_NAME"
	curl -fL -o "$WORK/$TC_NAME.tar.xz.part" "$TC_URL"
	echo "$TC_SHA256  $WORK/$TC_NAME.tar.xz.part" | sha256sum -c -
	tar -xJf "$WORK/$TC_NAME.tar.xz.part" -C "$WORK"
	rm -f "$WORK/$TC_NAME.tar.xz.part"
fi

fetch() { # dir url commit
	local dir=$1 url=$2 commit=$3
	if [ ! -d "$dir/.git" ]; then
		log "clone $url -> $dir"
		git clone -q "$url" "$dir"
	fi
	if ! git -C "$dir" cat-file -e "$commit^{commit}" 2>/dev/null; then
		git -C "$dir" fetch -q origin
	fi
	# A clean tree at the commit: earlier runs' patches and build files go
	git -C "$dir" checkout -q -f --detach "$commit"
	git -C "$dir" clean -qfdx
	log "$dir $(git -C "$dir" rev-parse --short HEAD)"
}

fetch tf-a "$TFA_URL" "$TFA_COMMIT"
git -C tf-a submodule update -q --init --depth 1 contrib/dtc
for p in "$HERE"/tfa-*.patch; do
	git -C tf-a apply "$p"
	log "patch $(basename "$p")"
done
fetch u-boot "$UBOOT_URL" "$UBOOT_COMMIT"
for p in "$HERE"/patches/*.patch; do
	git -C u-boot apply "$p"
	log "patch $(basename "$p")"
done

SOURCE_DATE_EPOCH=$(git -C u-boot log -1 --format=%ct)
export SOURCE_DATE_EPOCH

log "build TF-A (BL31)"
make -C tf-a -s -j"$(nproc)" CROSS_COMPILE="$CROSS" PLAT=sun50i_a133 DEBUG=1 \
	LOG_LEVEL=40 PRELOADED_BL33_BASE=0x4a004000 BUILD_STRING=kiln \
	BUILD_MESSAGE_TIMESTAMP='"kiln"' bl31
BL31=$WORK/tf-a/build/sun50i_a133/debug/bl31.bin

log "build U-Boot"
make -C u-boot -s CROSS_COMPILE="$CROSS" flsun-speeder-pad-chain_defconfig
make -C u-boot -s -j"$(nproc)" CROSS_COMPILE="$CROSS" BL31="$BL31" SCP=/dev/null

rm -rf "$OUT"
mkdir -p "$OUT"
cp u-boot/u-boot-sunxi-with-spl.bin "$OUT/"
cp u-boot/tools/mkimage "$OUT/"
{
	echo "U-Boot $UBOOT_COMMIT + patches/*.patch"
	echo "TF-A $TFA_COMMIT + tfa-*.patch"
	echo "toolchain $TC_NAME"
	(cd "$OUT" && sha256sum u-boot-sunxi-with-spl.bin)
} > "$OUT/BUILD_INFO.txt"
cat "$OUT/BUILD_INFO.txt"
