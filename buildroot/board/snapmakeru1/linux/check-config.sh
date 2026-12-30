#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Fail the build if the final kernel .config lacks a line of the fragments
# given: an option that a dependency switched off, or one the BSP renamed.
# usage: check-config.sh .config FRAGMENT...
cfg=${1:?usage: check-config.sh .config FRAGMENT...}
shift
fail=0
for f; do
	while read -r l; do
		case $l in
		CONFIG_*=y)
			# built in where a module was asked for is fine, not
			# the other way round
			grep -qxF "$l" "$cfg" && continue ;;
		CONFIG_*=m)
			grep -qx "${l%=m}=[ym]" "$cfg" && continue ;;
		CONFIG_*=*)
			grep -qxF "$l" "$cfg" && continue ;;
		'# CONFIG_'*' is not set')
			s=${l#\# }; s=${s% is not set}
			grep -q "^$s=" "$cfg" || continue ;;
		*) continue ;;
		esac
		echo "kernel config: not in the result: $l (${f##*/})" >&2
		fail=1
	done < "$f"
done
exit $fail
