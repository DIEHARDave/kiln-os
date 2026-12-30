# SPDX-License-Identifier: GPL-3.0-or-later
# Snapmaker U1: its own steps of S05ad5x-data (sourced; docs/layers.md).
# The first start takes this printer's calibration over from Snapmaker's
# settings (/oem, read-only): the U1's Klipper keeps it in files of its own
# next to printer.cfg, snapmaker/ (PID values, input shaper, bed mesh, the
# filaments set for the four heads) and persistent/ (the heads' positions),
# not in printer.cfg. Copied once, never written back.
kiln_data_from_stock() {
	stock=/oem/printer_data/config
	mark=/data/ad5x/calibration-from-stock
	[ -e "$mark" ] || [ -e /run/kiln/data.degraded ] && return 0
	[ -d "$stock/snapmaker" ] || return 0
	for d in snapmaker persistent; do
		[ -d "$stock/$d" ] && [ ! -e "$1/config/$d" ] || continue
		cp -R "$stock/$d" "$1/config/$d.new" && mv "$1/config/$d.new" "$1/config/$d" &&
			echo "ad5x-data: this printer's $d/ settings taken over from Snapmaker's system"
	done
	: > "$mark"
}
