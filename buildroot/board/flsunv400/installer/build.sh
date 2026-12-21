#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds update.bin from update.sh, flsun-extract.py, card-gpt.py and the
# vendor-files check (the board's vendor-files.txt and vendor-check.sh): a
# gzipped tar of tmpdat/, which FLSun's /sbin/cfgguard unpacks to /root and
# runs (tmpdat/update.sh).
#
# cfgguard first runs  sed -i 's/zzcat/\x00\x00\x00\x00\x00\x00/g'  on the
# copied file, so the gzip bytes must not contain "zzcat" (checked here).
# gzip -n and a fixed mtime: the same sources always give the same update.bin.
#
#   ./build.sh [out-dir]     (default: this folder)
set -e
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:-$here}"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

mkdir -p "$stage/tmpdat"
# card-gpt.py is the FLSun boot layer's (package/flsun-system),
# vendor-check.sh the V400's (package/flsunv400-system), vendor-files.txt
# the board's
pkgs="$here/../../../package"
cp "$here/update.sh" "$here/flsun-extract.py" "$pkgs/flsun-system/rootfs/usr/lib/kiln/card-gpt.py" "$stage/tmpdat/"
cp "$here/../vendor-files.txt" "$pkgs/flsunv400-system/rootfs/usr/lib/kiln/vendor-check.sh" "$stage/tmpdat/"
chmod 755 "$stage/tmpdat/update.sh" "$stage/tmpdat/flsun-extract.py" "$stage/tmpdat/card-gpt.py" "$stage/tmpdat/vendor-check.sh"

tar --numeric-owner --owner=0 --group=0 --mtime='2020-01-01 UTC' --sort=name \
	-C "$stage" -cf - tmpdat | gzip -n > "$out/update.bin"

if grep -qa zzcat "$out/update.bin"; then
	echo "ERROR: the gzip output contains 'zzcat'; cfgguard would corrupt it. Change a source and rebuild." >&2
	rm -f "$out/update.bin"
	exit 1
fi

echo "built $out/update.bin"
sha256sum "$out/update.bin"
