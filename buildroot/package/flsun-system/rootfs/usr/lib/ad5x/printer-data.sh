# shellcheck shell=sh
# SPDX-License-Identifier: GPL-3.0-or-later
# FLSun printers' steps in Kiln's S05ad5x-data (sourced; docs/layers.md).
# /data is the card's data partition, mounted by S04kiln-data.

# After the first-boot copies: the editable macros (macros/*.cfg, from
# klipper/flsun/macros, docs/config-layout.md), as on the AD5X: copied
# when missing; an update with a changed template replaces them, keeping
# an edited copy as <name>.cfg.bak-<date> (config-updates.txt,
# CONFIG_BACKUPS in Klipper).
kiln_data_after_defaults() {
	ad5x-config-templates /usr/share/ad5x/defaults $1/config
}
