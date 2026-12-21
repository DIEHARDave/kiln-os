#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the open boot loaders for the FLSUN T1 / T1 Pro (Rockchip RV1109,
# U-Boot's rv1126 target): Rockchip's U-Boot next-dev with patches/*.patch
# (boot.scr from the card's KILNLOG partition first) and the rkbin DDR init,
# SPL and OP-TEE blobs. Nothing from FLSun goes in.
# Runs on a Linux x86_64 build host, as the "uboot" stage of
# board/flsunt1/build.sh, in T1_UBOOT_WORK (default
# buildroot/output-flsunt1-uboot): the sources, the toolchain and out/.
#
#   ./build.sh                 clone (first run), check out the pinned commits, build
#   UBOOT_COMMIT=... RKBIN_COMMIT=... ./build.sh   other commits
#
# The build is reproducible: two runs give the same idblock.bin and
# uboot.img (BUILD_INFO.txt lists their sha256).
#
# Output ($T1_UBOOT_WORK/out, which image/assemble.sh reads):
# idblock.bin (DDR init + SPL, the card's sector 64), uboot.img (FIT with
# U-Boot + OP-TEE), the loader for Rockchip's USB tools, BUILD_INFO.txt.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WORK=${T1_UBOOT_WORK:-$(cd "$HERE/../../.." && pwd)/output-flsunt1-uboot}
OUT=${OUT:-$WORK/out}
UBOOT_URL=${UBOOT_URL:-https://github.com/rockchip-linux/u-boot.git}
UBOOT_BRANCH=next-dev
UBOOT_COMMIT=${UBOOT_COMMIT:-1c535d65b8509f388d09e49fb6961f49fda35a1d}
RKBIN_URL=${RKBIN_URL:-https://github.com/rockchip-linux/rkbin.git}
RKBIN_COMMIT=${RKBIN_COMMIT:-3e288fe814e059dd06833495f845cab04ac20a5c}
# Arm's GNU toolchain 10.3, the one Rockchip's make.sh expects in
# ../prebuilts for rv1126. Arm publishes only its md5
# (87ec580b290df2febc7c476f59484635); this sha256 is of that same file.
TC_NAME=gcc-arm-10.3-2021.07-x86_64-arm-none-linux-gnueabihf
TC_URL=${TC_URL:-https://developer.arm.com/-/media/Files/downloads/gnu-a/10.3-2021.07/binrel/$TC_NAME.tar.xz}
TC_SHA256=aa074fa8371a4f73fecbd16bd62c8b1945f23289e26414794f130d6ccdf8e39c
TC_DIR=$WORK/prebuilts/gcc/linux-x86/arm/$TC_NAME

log() { printf '\n=== %s\n' "$*"; }

# make.sh finds rkbin and the toolchain next to u-boot/ by these names.
mkdir -p "$WORK"
cd "$WORK"

if [ ! -x "$TC_DIR/bin/arm-none-linux-gnueabihf-gcc" ]; then
	log "toolchain $TC_NAME"
	mkdir -p "$(dirname "$TC_DIR")"
	curl -fL -o "$WORK/$TC_NAME.tar.xz.part" "$TC_URL"
	echo "$TC_SHA256  $WORK/$TC_NAME.tar.xz.part" | sha256sum -c -
	tar -xJf "$WORK/$TC_NAME.tar.xz.part" -C "$(dirname "$TC_DIR")"
	rm -f "$WORK/$TC_NAME.tar.xz.part"
fi

fetch() { # dir url commit [clone options]
	local dir=$1 url=$2 commit=$3
	shift 3
	if [ ! -d "$dir/.git" ]; then
		log "clone $url -> $dir"
		git clone "$@" "$url" "$dir"
	fi
	if ! git -C "$dir" cat-file -e "$commit^{commit}" 2>/dev/null; then
		git -C "$dir" fetch origin
	fi
	git -C "$dir" checkout -q --detach "$commit"
	log "$dir $(git -C "$dir" rev-parse --short HEAD)"
}
fetch u-boot "$UBOOT_URL" "$UBOOT_COMMIT" -b "$UBOOT_BRANCH"
# Kiln's changes (patches/*.patch), committed on top with a fixed name and
# the patches' own dates, so the commit (and the version string's hash) is
# the same every run.
for p in "$HERE"/patches/*.patch; do
	[ -e "$p" ] || continue
	git -C u-boot -c user.name="Kiln OS" -c user.email=kiln@localhost \
		am -q --committer-date-is-author-date "$p"
	log "patch $(basename "$p") -> $(git -C u-boot rev-parse --short HEAD)"
done
# rkbin is large (every chip's blobs): fetch file contents only as needed.
fetch rkbin "$RKBIN_URL" "$RKBIN_COMMIT" --filter=blob:none

log "build rv1126"
cd "$WORK/u-boot"
rm -f idblock.bin uboot.img ./*_loader_*.bin
# Same input, same bytes: the version string takes a 7-character hash, the
# user "kiln" instead of whoever builds, and the U-Boot commit's date
# instead of the build time (also the FIT image's timestamp).
# The FIT packer gzips U-Boot and OP-TEE without -n, which stores each file's
# time in the gzip header: a gzip ahead in PATH adds -n.
git config core.abbrev 7
export USER=kiln
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct)}
mkdir -p "$WORK/bin"
printf '#!/bin/sh\nexec %s -n "$@"\n' "$(command -v gzip)" >"$WORK/bin/gzip"
chmod 755 "$WORK/bin/gzip"
export PATH="$WORK/bin:$PATH"
# Rockchip's FIT packer also leaves host memory addresses in the FIT's
# /memreserve/ entries (U-Boot ignores them there); with address space
# randomization off they are the same every run.
setarch "$(uname -m)" -R ./make.sh CROSS_COMPILE="$TC_DIR/bin/arm-none-linux-gnueabihf-" rv1126
./make.sh --idblock

log "out $OUT"
mkdir -p "$OUT"
rm -f "$OUT"/idblock.bin "$OUT"/uboot.img "$OUT"/*_loader_*.bin "$OUT"/BUILD_INFO.txt
cp idblock.bin uboot.img ./*_loader_*.bin "$OUT"/
# The blob names, from the ini files make.sh packed them with.
blob() { sed -n "s|^$2=.*/||p" "$WORK/rkbin/$1" | head -1; }
{
	echo "u-boot $(git rev-parse --short "$UBOOT_COMMIT") $UBOOT_BRANCH +$(ls "$HERE"/patches/*.patch 2>/dev/null | wc -l) patches ($(git rev-parse --short HEAD))"
	echo "rkbin $(git -C "$WORK/rkbin" rev-parse --short HEAD)"
	echo "ddr $(blob RKBOOT/RV1126MINIALL.ini FlashData)" \
		"spl $(blob RKBOOT/RV1126MINIALL.ini FlashBoot)" \
		"tee $(blob RKTRUST/RV1126TOS.ini TOSTA)"
	echo "toolchain ${TC_NAME%%-x86_64*}"
	(cd "$OUT" && sha256sum idblock.bin uboot.img)
} >"$OUT/BUILD_INFO.txt"
cat "$OUT/BUILD_INFO.txt"
