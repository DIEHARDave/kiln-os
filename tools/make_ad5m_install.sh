#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the Adventurer 5M's install bundle: the USB stick files as one zip
# for a release (docs/ad5m/README.md; tools/release.sh --printer ad5m):
#   Adventurer5M-kiln-VERSION.tgz   installs or updates Kiln OS
#   Adventurer5M-kiln-remove.tgz    takes it away
#   README.txt, SHA256SUMS
#
# usage: tools/make_ad5m_install.sh -r ROOTFS.tar -V VERSION -o OUT.zip
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
die() { echo "make_ad5m_install: $*" >&2; exit 1; }
usage() { sed -n '10p' "$0" >&2; exit 2; }
IMG='' VERSION='' OUT=''
while getopts r:V:o: o; do
	case $o in
	r) IMG=$OPTARG ;;
	V) VERSION=$OPTARG ;;
	o) OUT=$OPTARG ;;
	*) usage ;;
	esac
done
[ -n "$IMG" ] && [ -n "$VERSION" ] && [ -n "$OUT" ] || usage
command -v zip > /dev/null || die "zip not installed"
PRE=$(python3 "$REPO/buildroot/board/common/kiln_device.py" get \
	"$REPO/buildroot/board/ad5m/device.toml" asset_prefix) && [ -n "$PRE" ] ||
	die "no [release] asset_prefix in buildroot/board/ad5m/device.toml"
NAME=kiln-os-$VERSION-$PRE-install
OUT=$(realpath -m "$OUT")
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
mkdir "$W/$NAME"
"$REPO/buildroot/board/ad5m/installer/make_package.py" "$IMG" "$W/$NAME" > /dev/null
rm -f "$W/$NAME"/kiln-os-*	# the update file: the same bytes as the .tgz
[ -f "$W/$NAME/Adventurer5M-kiln-$VERSION.tgz" ] || die "$IMG is not $VERSION"
cat > "$W/$NAME/README.txt" <<TXT
Kiln OS $VERSION for the Flashforge Adventurer 5M (EXPERIMENTAL)

ONLY for the Adventurer 5M and 5M Pro. Nobody has tested the 5M Pro yet. Not
for a printer you rely on.

Read the guide first:
  https://github.com/kilnos-labs/kiln-os/blob/$VERSION/docs/ad5m/README.md

  Adventurer5M-kiln-$VERSION.tgz    installs Kiln OS, or updates it
  Adventurer5M-kiln-remove.tgz      takes it away

For a 5M Pro, use the files that start with Adventurer5MPro instead.

Copy ONE file to a USB stick (FAT32), not this folder and not two files.
Flashforge's system stays on the printer. No Flashforge files are in here.
TXT
(cd "$W/$NAME" && sha256sum README.txt ./*.tgz | sed 's# \./# #' > SHA256SUMS)
find "$W/$NAME" -exec touch -h -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" {} +
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
(cd "$W" && find "$NAME" | LC_ALL=C sort | TZ=UTC zip -q -X "$OUT" -@)
echo "make_ad5m_install: $OUT ($(stat -c %s "$OUT") bytes)"
