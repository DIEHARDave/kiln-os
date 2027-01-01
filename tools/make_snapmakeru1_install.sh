#!/bin/bash
# Build the Snapmaker U1 install kit: what an owner needs to make the
# firmware file (.bin) of a first install from Snapmaker's own download
# (docs/snapmakeru1/install.md), as one zip for a release:
#   u1bin.py                makes the .bin (tools/u1bin.py)
#   rootfs.squashfs    the system image, the release's update file
#   kiln-boot.img           the boot partition's image, from the same build
#   VERSION, README.txt, SHA256SUMS
# Nothing of Snapmaker's is in it: its loader, U-Boot and board firmware
# come from the file the owner downloads.
#
# usage: tools/make_snapmakeru1_install.sh -r SYSTEM [-b BOOT] -V VERSION -o OUT.zip
#   -r SYSTEM   the U1's system image (squashfs)
#   -b BOOT     the build's kiln-boot-snapmakeru1.img: must be the one in
#               SYSTEM (boot/kiln-boot.img), which is what the kit gets
#   -V VERSION  the release (vX.Y.Z...): must be SYSTEM's own
#   -o OUT.zip  the kit
# Its folder is kiln-os-VERSION-snapmaker-snapmakeru1-install/, the
# maker and model from device.toml [release] asset_prefix
# (docs/releasing.md, "File names"). UNSQUASHFS: the unsquashfs to use
# (default: PATH's).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
die() { echo "make_snapmakeru1_install: $*" >&2; exit 1; }
usage() { sed -n '12,18p' "$0" >&2; exit 2; }
SYSTEM='' BOOT='' VERSION='' OUT=''
while getopts r:b:V:o: o; do
	case $o in
	r) SYSTEM=$OPTARG ;;
	b) BOOT=$OPTARG ;;
	V) VERSION=$OPTARG ;;
	o) OUT=$OPTARG ;;
	*) usage ;;
	esac
done
[ -n "$SYSTEM" ] && [ -n "$VERSION" ] && [ -n "$OUT" ] || usage
command -v zip > /dev/null || die "zip not installed"
US=${UNSQUASHFS:-$(command -v unsquashfs || true)}
[ -n "$US" ] || die "unsquashfs not installed"
[ -s "$SYSTEM" ] || die "no $SYSTEM"
# u1bin.py puts VERSION without its v, and -u1, in the .bin's 24 bytes
v=${VERSION#v}-u1
[ ${#v} -le 24 ] || die "$v: the .bin's version holds 24 bytes"

TOML=$REPO/buildroot/board/snapmakeru1/device.toml
PRE=$(python3 "$REPO/buildroot/board/common/kiln_device.py" get "$TOML" asset_prefix) &&
	[ -n "$PRE" ] || die "no [release] asset_prefix in $TOML"
NAME=kiln-os-$VERSION-$PRE-install
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
K=$W/$NAME
mkdir "$K"

# The image is this release's, for this printer, and has its kernel in it
inside() { "$US" -cat "$SYSTEM" "$1" 2> /dev/null; }
got=$(inside etc/kiln-version | sed -n 's/^VERSION=//p') || true
[ "$got" = "$VERSION" ] || die "$SYSTEM is ${got:-unversioned}, not $VERSION"
got=$(inside etc/kiln/device.json |
	python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])' 2> /dev/null) || true
[ "$got" = snapmakeru1 ] || die "$SYSTEM is for ${got:-no printer}, not snapmakeru1"
inside boot/kiln-boot.img > "$K/kiln-boot.img" && [ -s "$K/kiln-boot.img" ] ||
	die "$SYSTEM has no boot/kiln-boot.img"
[ -z "$BOOT" ] || cmp -s "$BOOT" "$K/kiln-boot.img" ||
	die "$BOOT is not the boot image in $SYSTEM: from another build?"

install -m 644 "$SYSTEM" "$K/rootfs.squashfs"
install -m 755 "$REPO/tools/u1bin.py" "$K/u1bin.py"
echo "$VERSION" > "$K/VERSION"
cat > "$K/README.txt" <<TXT
Kiln OS $VERSION: install kit for the Snapmaker U1 (EXPERIMENTAL)

ONLY for the Snapmaker U1 with its first main board. The newer main board
(chip GD32H757) is not supported: the printer then refuses the file you
make here. Leave it at that, there is no way around it.

The guide, every step in order, with what was and wasn't tested, and the
way back to Snapmaker's firmware. Read it first:
  https://github.com/kilnos-labs/kiln-os/blob/$VERSION/docs/snapmakeru1/install.md

There is no ready firmware file to download: a part of it is Snapmaker's.
You make it on a computer from Snapmaker's own firmware file, version
2.2.0.262. In short:

  1. The printer itself must run Snapmaker's firmware 2.2.0.262.
  2. Install Python 3 (python.org, 64-bit). Nothing else is needed.
  3. Put Snapmaker's 2.2.0.262 .bin file into this folder. Open a terminal
     in this folder and type, with that file's name:
       Windows:       py u1bin.py kit --stock SNAPMAKER-FILE.bin
       macOS, Linux:  python3 u1bin.py kit --stock SNAPMAKER-FILE.bin
     It checks everything and writes kiln-os-u1.bin.
  4. Install kiln-os-u1.bin with the printer's own Local Update.

In this kit:
  u1bin.py               makes the file (needs only Python 3)
  rootfs.squashfs        Kiln OS
  kiln-boot.img          its kernel
  VERSION, SHA256SUMS    u1bin.py checks the files with them

Nothing of Snapmaker's is in this kit. kiln-os-u1.bin has Snapmaker's boot
loader and board firmware in it: it is for your own printer, don't pass it on.
TXT
(cd "$K" && sha256sum README.txt VERSION kiln-boot.img rootfs.squashfs u1bin.py > SHA256SUMS)
find "$K" -exec touch -h -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" {} +
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
(cd "$W" && find "$NAME" | LC_ALL=C sort | TZ=UTC zip -q -X "$(realpath -m "$OUT")" -@)
echo "make_snapmakeru1_install: $OUT ($(stat -c %s "$OUT") bytes)"
