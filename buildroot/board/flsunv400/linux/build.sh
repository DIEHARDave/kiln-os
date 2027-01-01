#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the FLSUN V400's kernel: mainline Linux 7.3 (kernel.org's tarball,
# sha256 below) with patches/*.patch, applied in order:
#   0001-0002 the A100/A133 display series (v1, on 7.3) and the IOMMU
#             binding it needs
#   0003      the Speeder Pad's device tree and flsun_speeder_pad_defconfig:
#             display, touch, USB serial (the mainboard) and camera
#   0005      Wi-Fi (the AP6212's BCM43430 on SDIO)
#   0004, 0006, 0008  defconfig: no SysRq from the serial console, a fixed
#             kernel release (-kiln-v400), USB Ethernet adapters built in
#   0007, 0009, 0010, 0012, 0013, 0015  device tree: the AXP806 (read
#             only), Bluetooth on uart1, eMMC at HS200, CPU frequency
#             scaling with a thermal trip, the PWM backlight, DCDC-A as the
#             CPU's supply
#   0011      Bluetooth: hci_bcm checks the chip's default address without
#             a patch file
#   0014      thermal: sun8i holds back a lone outlier reading
#   0016      EHCI: re-probe the controller (and its OHCI companion) when
#             the async schedule wedges (a Realtek RTL8152 adapter wedges
#             it; docs/flsunv400/hardware.md)
#   0017-0026 the A133 codec (sound) and the RTC (the AP6212's 32 kHz
#             clock)
#   0027      defconfig: the GPIO character device's v1 ABI, which
#             Kiln's sound player uses for the buzzer (PL11)
# and the boot logo (logo_linux_clut224.ppm.gz: the Kiln logo,
# bootlogo.py --kernel) in place of the penguins.
# The configuration is the tree's own flsun_speeder_pad_defconfig: no
# config file is kept here.
#
# Runs on a Linux x86_64 build host, as the "kernel" stage of
# board/flsunv400/build.sh, in V400_KERNEL_WORK (default
# buildroot/output-flsunv400-linux). Needs depmod (kmod) on the host. The
# toolchain is the uboot stage's (toolchain.sh).
#
# The build is reproducible: the date and the user@host the kernel reports
# are fixed (the newest commit to this folder; kiln@kiln).
#
# Output ($V400_KERNEL_WORK/out, which post-build.sh reads): Image,
# sun50i-a133-flsun-speeder-pad.dtb, kernel.release, modules.tar.gz (the
# modules the image needs: the Wi-Fi driver, brcmfmac; the Bluetooth UART
# driver, hci_uart with btbcm; the codec's sound driver, sun4i-codec, with
# the DMA engine it plays through, sun6i-dma; and what they depend on,
# everything else is built in), BUILD_INFO.txt.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
: "${V400_UBOOT_WORK:=$(cd "$HERE/../../.." && pwd)/output-flsunv400-uboot}"
. "$HERE/../toolchain.sh"
WORK=${V400_KERNEL_WORK:-$(cd "$HERE/../../.." && pwd)/output-flsunv400-linux}
OUT=${OUT:-$WORK/out}
LINUX_VERSION=7.3
LINUX_URL=${LINUX_URL:-https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-$LINUX_VERSION.tar.xz}
LINUX_SHA256=87363c24f10e06321eb362765521094e94471f6bff8bce2d6b3e40f39f004953
DTB=sun50i-a133-flsun-speeder-pad.dtb
JOBS=${V400_JOBS:-$(nproc)}

log() { printf '\n=== %s\n' "$*"; }

tc_fetch
mkdir -p "$WORK"
cd "$WORK"
TAR=$WORK/linux-$LINUX_VERSION.tar.xz
if [ ! -f "$TAR" ]; then
	log "download linux-$LINUX_VERSION"
	curl -fL -o "$TAR.part" "$LINUX_URL"
	echo "$LINUX_SHA256  $TAR.part" | sha256sum -c -
	mv "$TAR.part" "$TAR"
fi
echo "$LINUX_SHA256  $TAR" | sha256sum -c --quiet -

# A clean tree every run: earlier runs' patches go
log "unpack linux-$LINUX_VERSION"
rm -rf src
mkdir src
tar -xJf "$TAR" -C src --strip-components=1
for p in "$HERE"/patches/*.patch; do
	patch -s -p1 -d src < "$p"
	log "patch $(basename "$p")"
done
gzip -dc "$HERE/logo_linux_clut224.ppm.gz" > src/drivers/video/logo/logo_linux_clut224.ppm

KBUILD_BUILD_TIMESTAMP=$(date -u -d "@$(git -C "$HERE" log -1 --format=%ct -- . 2>/dev/null || echo 1767225600)")
export KBUILD_BUILD_TIMESTAMP KBUILD_BUILD_USER=kiln KBUILD_BUILD_HOST=kiln
K=(make -C src -s ARCH=arm64 CROSS_COMPILE="$CROSS" O="$WORK/build")
log "build (flsun_speeder_pad_defconfig)"
rm -rf build
"${K[@]}" flsun_speeder_pad_defconfig
"${K[@]}" -j"$JOBS" Image dtbs modules
R=$(cat build/include/config/kernel.release)

log "modules"
rm -rf mods pkg
"${K[@]}" INSTALL_MOD_PATH="$WORK/mods" INSTALL_MOD_STRIP=1 DEPMOD=/sbin/depmod modules_install
A=mods/lib/modules/$R
need=$(grep -E '(brcm80211/brcmfmac/(brcmfmac|cyw/brcmfmac-cyw|wcc/brcmfmac-wcc|bca/brcmfmac-bca)|bluetooth/(hci_uart|btbcm)|sound/soc/sunxi/sun4i-codec|dma/sun6i-dma)\.ko:' \
	"$A/modules.dep" | tr ' :' '\n\n' | grep '\.ko' | sort -u)
D=pkg/lib/modules/$R
for f in $need; do install -D -m 0644 "$A/$f" "$D/$f"; done
cp "$A"/modules.order "$A"/modules.builtin* "$D/"
/sbin/depmod -b "$WORK/pkg" "$R"

rm -rf "$OUT"
mkdir -p "$OUT"
cp build/arch/arm64/boot/Image "$OUT/"
cp "build/arch/arm64/boot/dts/allwinner/$DTB" "$OUT/"
echo "$R" > "$OUT/kernel.release"
tar -C pkg --sort=name --owner=0 --group=0 --numeric-owner \
	--mtime="$KBUILD_BUILD_TIMESTAMP" -cf - lib | gzip -9n > "$OUT/modules.tar.gz"
{
	echo "Linux $LINUX_VERSION ($LINUX_SHA256) + patches/*.patch, $R"
	echo "toolchain $TC_NAME"
	echo "$(echo "$need" | wc -w) modules"
	(cd "$OUT" && sha256sum Image "$DTB" modules.tar.gz)
} > "$OUT/BUILD_INFO.txt"
cat "$OUT/BUILD_INFO.txt"
