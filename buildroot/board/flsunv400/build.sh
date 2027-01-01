#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS for the FLSUN V400 (Speeder Pad): build the kernel, the system,
# the open boot loaders and the microSD card image (EXPERIMENTAL; docs/flsunv400/bring-up.md).
# Buildroot runs as for any Kiln device, from buildroot/src
# (buildroot/README.md).
#
#   buildroot/board/flsunv400/build.sh                all four stages
#   buildroot/board/flsunv400/build.sh system image   only these, in this order
#     kernel   mainline Linux with the pad's patches (linux/build.sh)
#     system   the system (configs/flsunv400_defconfig): rootfs.ext4, the
#              KILNBOOT and KILNLOG partitions, the update
#     uboot    the SPL, TF-A and U-Boot (uboot/build.sh)
#     image    the card image (image/assemble.sh; needs system and uboot)
# system needs a built kernel (its Image, device tree and modules go in
# the rootfs): run kernel first, then again after a change in linux/.
#
# Environment:
#   V400_JOBS=N            make -j (default: the number of CPUs)
#   V400_CONFIG_EXTRA=FILE Buildroot options added to the defconfig (ccache)
# Output: buildroot/output-flsunv400-linux/out/ (the kernel),
# buildroot/output-flsunv400/ (the system),
# buildroot/output-flsunv400-uboot/out/ (the loaders), and the results in
# buildroot/output-flsunv400-image/out/ (flsunv400-sdcard.img.xz,
# flsunv400-system.ext4.xz, SHA256SUMS).
set -euo pipefail
BOARD=$(cd "$(dirname "$0")" && pwd)
BR=$(cd "$BOARD/../.." && pwd)
SRC=$BR/src
export V400_SYSTEM=$BR/output-flsunv400
export V400_UBOOT_WORK=$BR/output-flsunv400-uboot
export V400_KERNEL_WORK=$BR/output-flsunv400-linux
export V400_KERNEL_OUT=$V400_KERNEL_WORK/out
export V400_WORK=$BR/output-flsunv400-image
export V400_OUT=$V400_WORK/out
JOBS=${V400_JOBS:-$(nproc)}

stages=("$@")
[ ${#stages[@]} -gt 0 ] || stages=(kernel system uboot image)
for s in "${stages[@]}"; do
	case "$s" in kernel|system|uboot|image) ;; *) sed -n '3,26p' "$0"; exit 1 ;; esac
done
pin() { sed -n "s/^$1=//p" "$BR/PINS"; }
[ -d "$SRC/.git" ] || { echo "no Buildroot in $SRC (buildroot/README.md)" >&2; exit 1; }
have=$(git -C "$SRC" rev-parse HEAD)
[ "$have" = "$(pin BUILDROOT_COMMIT)" ] ||
	{ echo "Buildroot at $have, buildroot/PINS wants $(pin BUILDROOT_COMMIT)" >&2; exit 1; }
python3 "$BR/../tools/make_defconfig.py" --check flsunv400
# Reproducible: the source commit's date, not the wall clock
SOURCE_DATE_EPOCH=$(git -C "$BR/.." log -1 --format=%ct 2>/dev/null || date +%s)
export SOURCE_DATE_EPOCH

# The system: Buildroot's .config from the defconfig (plus
# V400_CONFIG_EXTRA), redone when either changed (else olddefconfig, for a
# changed Config.in); then the build, its log in
# output-flsunv400/build.log
system() {
	local out=$V400_SYSTEM def=$BR/configs/flsunv400_defconfig
	mkdir -p "$out"
	{ cat "$def"; [ -z "${V400_CONFIG_EXTRA:-}" ] || cat "$V400_CONFIG_EXTRA"; } \
		> "$out/kiln.defconfig.new"
	if ! cmp -s "$out/kiln.defconfig.new" "$out/kiln.defconfig" || [ ! -f "$out/.config" ]; then
		mv "$out/kiln.defconfig.new" "$out/kiln.defconfig"
		make -C "$SRC" O="$out" BR2_EXTERNAL="$BR" BR2_DEFCONFIG="$out/kiln.defconfig" defconfig
	else
		rm -f "$out/kiln.defconfig.new"
		# The same defconfig, but a Config.in may have changed (a package
		# that selects a new one): olddefconfig takes that in
		make -C "$SRC" O="$out" BR2_EXTERNAL="$BR" olddefconfig
	fi
	# Kiln's own packages (sources in this tree) are installed again every
	# time, and what an earlier copy installed is taken out first
	# (board/common/refresh-packages.sh, as on the Neptune 4 Max)
	local refresh=()
	for p in klipper moonraker kiln-system flsun-system flsunv400-system kiln-flsun-mcu; do
		if grep -q "^BR2_PACKAGE_$(echo "$p" | tr a-z- A-Z_)=y" "$out/.config"; then
			refresh+=("$p")
		fi
	done
	[ ${#refresh[@]} -eq 0 ] || "$BR/board/common/refresh-packages.sh" "$out" "${refresh[@]}"
	rm -f "$out/.build-rc"
	{ make -C "$SRC" O="$out" BR2_EXTERNAL="$BR" -j"$JOBS" 2>&1; echo $? > "$out/.build-rc"; } |
		tee "$out/build.log" | grep -aE --line-buffered '>>>|Error|error:' || true
	[ "$(cat "$out/.build-rc")" = 0 ] || { echo "build failed, see $out/build.log" >&2; exit 1; }
}

echo "Kiln OS for the FLSUN V400"
for s in "${stages[@]}"; do
	echo "==== stage: $s"
	case "$s" in
	kernel) "$BOARD/linux/build.sh" ;;
	system) system ;;
	# U-Boot's own date (its commit's), not this tree's: the same loaders
	# from every Kiln commit
	uboot) env -u SOURCE_DATE_EPOCH "$BOARD/uboot/build.sh" ;;
	image) "$BOARD/image/assemble.sh" ;;
	esac
done
echo "==== done"
[ ! -d "$V400_OUT" ] || ls -l "$V400_OUT"
