#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS for the FLSUN T1 / T1 Pro: build the system, the open boot
# loaders and the microSD card image (EXPERIMENTAL; docs/flsunt1/bring-up.md).
# Buildroot runs as for any Kiln device, from buildroot/src
# (buildroot/README.md).
#
#   buildroot/board/flsunt1/build.sh                all three stages
#   buildroot/board/flsunt1/build.sh system image   only these, in this order
#     system   the system (configs/flsunt1_defconfig): rootfs.ext4, the
#              kernel, the boot partition's FIT, KILNLOG's files, the update
#     uboot    U-Boot and the Rockchip loader (uboot/build.sh)
#     image    the card image (image/assemble.sh; needs system and uboot)
#
# Environment:
#   T1_JOBS=N            make -j (default: the number of CPUs)
#   T1_CONFIG_EXTRA=FILE Buildroot options added to the defconfig (ccache)
# Output: buildroot/output-flsunt1/ (the system),
# buildroot/output-flsunt1-uboot/out/ (the loaders), and the results in
# buildroot/output-flsunt1-image/out/ (flsunt1-sdcard.img.xz,
# flsunt1-system.ext4.xz, SHA256SUMS).
set -euo pipefail
BOARD=$(cd "$(dirname "$0")" && pwd)
BR=$(cd "$BOARD/../.." && pwd)
SRC=$BR/src
export T1_SYSTEM=$BR/output-flsunt1
export T1_UBOOT_WORK=$BR/output-flsunt1-uboot
export T1_WORK=$BR/output-flsunt1-image
export T1_OUT=$T1_WORK/out
JOBS=${T1_JOBS:-$(nproc)}

stages=("$@")
[ ${#stages[@]} -gt 0 ] || stages=(system uboot image)
for s in "${stages[@]}"; do
	case "$s" in system|uboot|image) ;; *) sed -n '3,21p' "$0"; exit 1 ;; esac
done
pin() { sed -n "s/^$1=//p" "$BR/PINS"; }
[ -d "$SRC/.git" ] || { echo "no Buildroot in $SRC (buildroot/README.md)" >&2; exit 1; }
have=$(git -C "$SRC" rev-parse HEAD)
[ "$have" = "$(pin BUILDROOT_COMMIT)" ] ||
	{ echo "Buildroot at $have, buildroot/PINS wants $(pin BUILDROOT_COMMIT)" >&2; exit 1; }
python3 "$BR/../tools/make_defconfig.py" --check flsunt1
# Reproducible: the source commit's date, not the wall clock
SOURCE_DATE_EPOCH=$(git -C "$BR/.." log -1 --format=%ct 2>/dev/null || date +%s)
export SOURCE_DATE_EPOCH

# The system: Buildroot's .config from the defconfig (plus
# T1_CONFIG_EXTRA), redone when either changed (else olddefconfig, for a
# changed Config.in); then the build, its log in
# output-flsunt1/build.log
system() {
	local out=$T1_SYSTEM def=$BR/configs/flsunt1_defconfig
	mkdir -p "$out"
	{ cat "$def"; [ -z "${T1_CONFIG_EXTRA:-}" ] || cat "$T1_CONFIG_EXTRA"; } \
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
	for p in klipper moonraker kiln-system flsun-system flsunt1-system kiln-flsun-mcu; do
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

echo "Kiln OS for the FLSUN T1 / T1 Pro"
for s in "${stages[@]}"; do
	echo "==== stage: $s"
	case "$s" in
	system) system ;;
	# U-Boot's own date (its commit's), not this tree's: the same loaders
	# from every Kiln commit
	uboot) env -u SOURCE_DATE_EPOCH "$BOARD/uboot/build.sh" ;;
	image) "$BOARD/image/assemble.sh" ;;
	esac
done
echo "==== done"
[ ! -d "$T1_OUT" ] || ls -l "$T1_OUT"
