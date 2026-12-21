#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Check the FLSun files in a folder against vendor-files.txt (upstream
# docs/devices.md, "Vendor files": the install copies each file from the
# printer itself and checks its hash).
#
#   vendor-check.sh LIST DIR
#
# LIST: vendor-files.txt (PATH SHA256 WHY a line). DIR: the folder with the
# copies under their flsun/ names: emmc:boot#kernel is Image,
# emmc:toc1#dtb is sun50iw10p1.dtb, a file path is its base name.
# Prints one line for each file that is missing or differs.
# Exit: 0 all match, 1 a file is missing or differs, 2 usage.
# POSIX sh: runs on the pad (BusyBox) and on FLSun's stock system.
[ $# -eq 2 ] && [ -f "$1" ] && [ -d "$2" ] ||
	{ echo "usage: vendor-check.sh LIST DIR" >&2; exit 2; }
list=$1 dir=$2 rc=0
while read -r path sum _; do
	case "$path" in
	''|'#'*) continue ;;
	emmc:boot#kernel) f=Image ;;
	emmc:toc1#dtb) f=sun50iw10p1.dtb ;;
	*) f=${path##*/} ;;
	esac
	if [ ! -f "$dir/$f" ]; then
		echo "$f: missing ($path)"
		rc=1
		continue
	fi
	got=$(sha256sum "$dir/$f" | cut -d' ' -f1)
	if [ "$got" != "$sum" ]; then
		echo "$f: sha256 $got, vendor-files.txt has $sum ($path)"
		rc=1
	fi
done < "$list"
exit $rc
