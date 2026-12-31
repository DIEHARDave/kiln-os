#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS for the Flashforge Adventurer 5M: build the system
# (EXPERIMENTAL; docs/ad5m/README.md). No kernel and no boot loader: it
# runs on the printer's own kernel. Buildroot runs as for any Kiln device,
# from buildroot/src (buildroot/README.md).
#
#   buildroot/board/ad5m/build.sh
#
# Environment:
#   AD5M_JOBS=N            make -j (default: the number of CPUs)
#   AD5M_CONFIG_EXTRA=FILE Buildroot options added to the defconfig
# Output: buildroot/output-ad5m/ (images/rootfs.ext4, images/rootfs.tar)
set -euo pipefail
BOARD=$(cd "$(dirname "$0")" && pwd)
BR=$(cd "$BOARD/../.." && pwd)
SRC=$BR/src
out=$BR/output-ad5m
JOBS=${AD5M_JOBS:-$(nproc)}

want=$(sed -n 's/^BUILDROOT_COMMIT=//p' "$BR/PINS")
[ -d "$SRC/.git" ] || { echo "no Buildroot in $SRC (buildroot/README.md)" >&2; exit 1; }
have=$(git -C "$SRC" rev-parse HEAD)
[ "$have" = "$want" ] ||
	{ echo "Buildroot at $have, buildroot/PINS wants $want" >&2; exit 1; }
python3 "$BR/../tools/make_defconfig.py" --check ad5m
# Reproducible: the source commit's date, not the wall clock
SOURCE_DATE_EPOCH=$(git -C "$BR/.." log -1 --format=%ct 2>/dev/null || date +%s)
export SOURCE_DATE_EPOCH

mkdir -p "$out"
cat "$BR/configs/ad5m_defconfig" ${AD5M_CONFIG_EXTRA:+"$AD5M_CONFIG_EXTRA"} \
	> "$out/kiln.defconfig.new"
if ! cmp -s "$out/kiln.defconfig.new" "$out/kiln.defconfig" || [ ! -f "$out/.config" ]; then
	mv "$out/kiln.defconfig.new" "$out/kiln.defconfig"
	make -C "$SRC" O="$out" BR2_EXTERNAL="$BR" BR2_DEFCONFIG="$out/kiln.defconfig" defconfig
else
	rm -f "$out/kiln.defconfig.new"
	make -C "$SRC" O="$out" BR2_EXTERNAL="$BR" olddefconfig
fi
# Kiln's own packages (sources in this tree) are installed again every
# time, and what an earlier copy installed is taken out first
"$BR/board/common/refresh-packages.sh" "$out" klipper moonraker kiln-system
make -C "$SRC" O="$out" BR2_EXTERNAL="$BR" -j"$JOBS" 2>&1 |
	tee "$out/build.log" | { grep -aE --line-buffered '>>>|Error|error:' || true; }
ls -l "$out/images"
