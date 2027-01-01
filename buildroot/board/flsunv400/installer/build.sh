#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds update.bin from update.sh, card-gpt.py and screen-log.py: a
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
# card-gpt.py and screen-log.py are the FLSun boot layer's
# (package/flsun-system)
pkgs="$here/../../../package"
cp "$here/update.sh" "$pkgs/flsun-system/rootfs/usr/lib/kiln/card-gpt.py" \
	"$pkgs/flsun-system/rootfs/usr/lib/kiln/screen-log.py" "$stage/tmpdat/"
chmod 755 "$stage/tmpdat/update.sh" "$stage/tmpdat/card-gpt.py" \
	"$stage/tmpdat/screen-log.py"

tar --numeric-owner --owner=0 --group=0 --mtime='2020-01-01 UTC' --sort=name \
	-C "$stage" -cf - tmpdat | gzip -n > "$out/update.bin"

if grep -qa zzcat "$out/update.bin"; then
	echo "ERROR: the gzip output contains 'zzcat'; cfgguard would corrupt it. Change a source and rebuild." >&2
	rm -f "$out/update.bin"
	exit 1
fi

echo "built $out/update.bin"
sha256sum "$out/update.bin"
