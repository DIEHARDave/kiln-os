#!/bin/bash
# Build the Creator 5's install bundle: what a first install from
# Flashforge's firmware needs (docs/creator5/first-install.md), as one zip
# for a release (tools/release.sh --printer creator5):
#   c5-install.sh, c5-emmc-inspect.sh, install-lib.sh
#                    the installer, run as root on the stock firmware
#   rootfs.squashfs  the main OS for slot B; it carries the recovery OS
#   VERSION          the release
#   README.txt       what is what, the steps in short
#   SHA256SUMS       every file above; c5-install.sh checks the image by it
# No Flashforge files: the kernel in slot B is a copy of the printer's own.
#
# usage: tools/make_creator5_install.sh -r ROOTFS -V VERSION -o OUT.zip
#   -r ROOTFS   the Creator 5 build's rootfs.squashfs
#   -V VERSION  the release (vX.Y.Z...); the image must be that version
#   -o OUT.zip  the bundle
# Its folder is kiln-os-VERSION-flashforge-creator5-install/, the maker and
# model from device.toml [release] asset_prefix (docs/releasing.md, "File
# names"). UNSQUASHFS: the unsquashfs to use (default: PATH's).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
die() { echo "make_creator5_install: $*" >&2; exit 1; }
usage() { sed -n '2,19p' "$0"; exit 2; }
IMG= VERSION= OUT=
while [ $# -gt 0 ]; do
	case "$1" in
	-r) shift; IMG=${1:?-r needs a file} ;;
	-V) shift; VERSION=${1:?-V needs a version} ;;
	-o) shift; OUT=${1:?-o needs a file} ;;
	*) usage ;;
	esac
	shift
done
[ -n "$IMG" ] && [ -n "$VERSION" ] && [ -n "$OUT" ] || usage
command -v zip > /dev/null || die "zip not installed"
US=${UNSQUASHFS:-$(command -v unsquashfs || true)}
[ -n "$US" ] || die "unsquashfs not installed"
[ -f "$IMG" ] && [ "$(head -c 4 "$IMG")" = hsqs ] || die "$IMG is not a squashfs image"
# c5-install.sh refuses these on the printer: refused here first
size=$(stat -L -c %s "$IMG")
[ "$size" -le 104857600 ] || die "$IMG is $size bytes; slot B's root holds 104857600"
incat() { "$US" -cat "$IMG" "$1" 2>/dev/null || true; }
id=$(incat etc/kiln/device.json | python3 -c 'import json, sys
try: print(json.load(sys.stdin)["id"])
except Exception: pass')
[ "$id" = creator5 ] || die "$IMG is for ${id:-an unknown printer}, not creator5"
cn=$(incat usr/lib/os-release | sed -n 's/^VERSION_CODENAME=//p' | tr -d '"')
[ "$cn" = Creator5 ] || die "$IMG has VERSION_CODENAME ${cn:-none}, not Creator5"
ver=$(incat etc/kiln-version | sed -n 's/^VERSION=//p')
[ "$ver" = "$VERSION" ] || die "$IMG is ${ver:-unversioned}, not $VERSION"

PRE=$(python3 "$REPO/buildroot/board/common/kiln_device.py" get \
	"$REPO/buildroot/board/creator5/device.toml" asset_prefix) && [ -n "$PRE" ] ||
	die "no [release] asset_prefix in buildroot/board/creator5/device.toml"
NAME=kiln-os-$VERSION-$PRE-install
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
mkdir "$W/$NAME"
install -m 755 "$REPO/tools/install/creator5/c5-install.sh" \
	"$REPO/tools/install/creator5/c5-emmc-inspect.sh" "$W/$NAME/"
install -m 644 "$REPO/tools/install/install-lib.sh" "$W/$NAME/"
install -m 644 "$IMG" "$W/$NAME/rootfs.squashfs"
echo "$VERSION" > "$W/$NAME/VERSION"
cat > "$W/$NAME/README.txt" <<TXT
Kiln OS $VERSION: first install on a Flashforge Creator 5 / Creator 5 Pro
(EXPERIMENTAL)

ONLY for the Creator 5 and the Creator 5 Pro, never for a Flashforge AD5X
or any other printer. Not for a printer you rely on.

  - At its first start Kiln OS writes its own firmware to the printer's four
    boards, which it needs to print. The screen asks you to switch the
    printer off and on once.
  - This install bundle has not been tried on a printer yet.
  - Nobody has found a way to repair the Creator 5's storage from outside.
    In one rare case the printer can't start again (docs/creator5/
    install.md, section 5).

Read the guide first. It has every step in order, and says what was tested
on a printer and what wasn't:
  docs/creator5/first-install.md
in the Kiln OS repository, at the release $VERSION.

In this folder:
  c5-install.sh       the installer; it runs as root on Flashforge's firmware
  c5-emmc-inspect.sh  reads what is on the printer's storage (used by it)
  install-lib.sh      shared parts of the installer
  rootfs.squashfs     Kiln OS
  VERSION, SHA256SUMS

In short, as root on the printer, in this folder:
  1. sha256sum -c SHA256SUMS
  2. sh c5-install.sh --check       only checks, writes no system
  3. sh c5-install.sh               saves Flashforge's system, writes Kiln OS
                                    beside it
  4. sh c5-install.sh --set-flag --accept-risk    then restart the printer
Back to Flashforge's firmware: sh c5-install.sh --stock, then restart.
TXT
(cd "$W/$NAME" && sha256sum README.txt VERSION c5-emmc-inspect.sh \
	c5-install.sh install-lib.sh rootfs.squashfs > SHA256SUMS)
find "$W/$NAME" -exec touch -h -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" {} +
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
(cd "$W" && find "$NAME" | LC_ALL=C sort | TZ=UTC zip -q -X "$(realpath -m "$OUT")" -@)
echo "make_creator5_install: $OUT ($(stat -c %s "$OUT") bytes)"
