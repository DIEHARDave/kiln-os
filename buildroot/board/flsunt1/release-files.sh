#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The folder an FLSUN printer's maintainer hands over for a Kiln OS release
# (docs/devices.md, "Release files from a port's maintainer"), from what
# build.sh made: the T1 (buildroot/board/flsunt1/build.sh) or the V400
# (buildroot/board/flsunv400/build.sh).
#
#   buildroot/board/flsunt1/release-files.sh flsunt1|flsunv400 FOLDER
#
# Build first, with the release's version and from the release's commit:
#   AD5X_VERSION=v1.3.1 buildroot/board/flsunv400/build.sh
# (the T1: buildroot/board/flsunt1/build.sh). Then this writes FOLDER/ID/:
#   release.toml, device.toml       id, version, commit, kernel = true
#   kiln-os-VERSION-PREFIX-update.ext4.xz    the system (the update)
#   kiln-os-VERSION-PREFIX-install.img.xz    the microSD card image
#   sources.csv, sources/, licenses/          every package in the files:
#       Buildroot's legal-info (make legal-info in the system's output),
#       and what build.sh builds outside Buildroot (the V400's kernel; both
#       printers' boot loaders), Fluidd's and Mainsail's source (the image
#       has their built web files), Buildroot itself, and this repository
#       (build-scripts: the board folders, patches and configs)
#   SHA256SUMS
# and runs tools/release_device.py check on it. A package whose source is
# one plain upstream download that still answers is a url row (the release
# downloads and checks it); anything with patches, made from a git
# checkout, or whose download is gone, is an archive in sources/.
#
# Refuses a build whose /etc/kiln-version isn't a release version
# (vX.Y.Z[-suffix]) or whose commit isn't this checkout's HEAD.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BR=$(cd "$HERE/../.." && pwd)
REPO=$(cd "$BR/.." && pwd)
SRC=$BR/src
die() { echo "release-files: $*" >&2; exit 1; }
[ $# -eq 2 ] || { sed -n '3,30p' "$0"; exit 2; }
ID=$1 DEST=$2
case "$ID" in
flsunt1) OUT=$BR/output-flsunt1-image/out SYS=$BR/output-flsunt1
	UB=$BR/output-flsunt1-uboot ;;
flsunv400) OUT=$BR/output-flsunv400-image/out SYS=$BR/output-flsunv400
	UB=$BR/output-flsunv400-uboot ;;
*) die "$ID: flsunt1 or flsunv400" ;;
esac
TOML=$BR/board/$ID/device.toml
for f in "$OUT/$ID-system.ext4.xz" "$OUT/$ID-sdcard.img.xz" "$SYS/.config"; do
	[ -f "$f" ] || die "no $f: build first (buildroot/board/$ID/build.sh)"
done
command -v debugfs > /dev/null || die "needs debugfs (e2fsprogs)"
TARX=(tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner)
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT

# --- the version and commit the image says ---------------------------------
xz -dc "$OUT/$ID-system.ext4.xz" > "$work/root.ext4"
debugfs -R "cat /etc/kiln-version" "$work/root.ext4" 2>/dev/null > "$work/kiln-version"
VERSION=$(sed -n 's/^VERSION=//p' "$work/kiln-version")
COMMIT=$(sed -n 's/^COMMIT=//p' "$work/kiln-version")
rm -f "$work/root.ext4"
[[ $VERSION =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]] ||
	die "the image is $VERSION, not a release version: build with AD5X_VERSION=vX.Y.Z"
[[ $COMMIT =~ ^[0-9a-f]{40}$ ]] || die "the image's commit is '$COMMIT', not a whole commit"
[ "$COMMIT" = "$(git -C "$REPO" rev-parse HEAD)" ] ||
	die "the image was built from ${COMMIT:0:12}, this checkout is at $(git -C "$REPO" rev-parse --short=12 HEAD)"
python3 "$BR/board/common/kiln_device.py" json "$TOML" > "$work/device.json"
PREFIX=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("release", {}).get("asset_prefix", ""))' "$work/device.json")
PACKAGE=$(python3 "$BR/board/common/kiln_device.py" get "$TOML" package)
[ -n "$PREFIX" ] && [ "$PACKAGE" = ext4.xz ] ||
	die "$TOML: [release] asset_prefix and [updates] package = \"ext4.xz\""

D=$DEST/$ID
rm -rf "$D"; mkdir -p "$D/sources" "$D/licenses"
base=kiln-os-$VERSION-$PREFIX
printf 'id = "%s"\nversion = "%s"\nkiln_os_commit = "%s"\nkernel = true\n' \
	"$ID" "$VERSION" "$COMMIT" > "$D/release.toml"
cp "$TOML" "$D/device.toml"
cp "$OUT/$ID-system.ext4.xz" "$D/$base-update.ext4.xz"
cp "$OUT/$ID-sdcard.img.xz" "$D/$base-install.img.xz"

CSV=$D/sources.csv
echo "package,version,licence,archive,url,sha256" > "$CSV"
row() {	# PACKAGE VERSION LICENCE ARCHIVE [URL SHA256]
	python3 - "$@" >> "$CSV" <<'EOF'
import csv, sys
a = sys.argv[1:] + [""] * (6 - len(sys.argv[1:]))
csv.writer(sys.stdout, lineterminator="\n").writerow(a)
EOF
}
lic() {	# NAME FILE...: licence texts into licenses/NAME/
	local n=$1; shift
	mkdir -p "$D/licenses/$n"
	cp "$@" "$D/licenses/$n/"
}

# --- Buildroot's legal-info -----------------------------------------------------
echo "release-files: make legal-info in $SYS"
make -C "$SRC" O="$SYS" BR2_EXTERNAL="$BR" legal-info > "$work/legal.log" 2>&1 ||
	{ tail -20 "$work/legal.log" >&2; die "legal-info failed ($SYS)"; }
LI=$SYS/legal-info
python3 - "$LI/manifest.csv" > "$work/pk" <<'EOF'
import csv, sys
for r in csv.DictReader(open(sys.argv[1])):
    print("\t".join([r["PACKAGE"], r["VERSION"], r["LICENSE"],
                     r["SOURCE ARCHIVE"], r["SOURCE SITE"]]))
EOF
while IFS=$'\t' read -r pkg ver licence arc site; do
	[ -n "$licence" ] || licence=unknown
	case "$site" in
	/*) row "$pkg" "${ver:--}" "$licence" kiln-os; continue ;;	# local: this repository
	esac
	d=$LI/sources/$pkg-$ver
	[ -d "$d" ] || die "legal-info has no $d"
	files=$(ls -A "$d")
	# A url only while it answers (zlib.net, for one, drops old releases)
	if [ "$files" = "$arc" ] && [[ $site == https://* ]] && [[ $site != *.git ]] &&
			[[ $arc == *.tar.* || $arc == *.tgz || $arc == *.zip ]] &&
			curl -fsIL --max-time 30 -o /dev/null "${site%/}/$arc"; then
		sum=$(sha256sum "$d/$arc" | cut -d' ' -f1)
		row "$pkg" "$ver" "$licence" "$arc" "${site%/}/$arc" "$sum"
	else
		# Patches with it, or made from a git checkout: the folder as it is
		a=$pkg-$ver.tar
		"${TARX[@]}" -cf "$D/sources/$a" -C "$LI/sources" "$pkg-$ver"
		row "$pkg" "$ver" "$licence" "$a"
	fi
	[ ! -d "$LI/licenses/$pkg-$ver" ] || cp -r "$LI/licenses/$pkg-$ver" "$D/licenses/"
done < "$work/pk"

# --- built outside Buildroot (build.sh's stages) -------------------------------
gitarc() {	# NAME DIR COMMIT LICENCE: an archive of DIR at COMMIT into sources/
	local n=$1 dir=$2 c=$3 l=$4
	[ -d "$dir/.git" ] || die "no git checkout $dir (build.sh's uboot stage makes it)"
	git -C "$dir" cat-file -e "$c^{commit}" || die "$dir has no commit $c"
	git -C "$dir" archive --format=tar --prefix="$n-${c:0:12}/" "$c" | xz -T0 -6 > "$D/sources/$n-${c:0:12}.tar.xz"
	row "$n" "$c" "$l" "$n-${c:0:12}.tar.xz"
}
pinned() { sed -n "s/^$2=\${$2:-\(.*\)}$/\1/p" "$1"; }
case "$ID" in
flsunv400)
	kb=$BR/board/flsunv400/linux/build.sh
	kv=$(sed -n 's/^LINUX_VERSION=//p' "$kb")
	ks=$(sed -n 's/^LINUX_SHA256=//p' "$kb")
	# shellcheck disable=SC2016  # a literal ${...} in build.sh
	ku=$(sed -n 's/^LINUX_URL=\${LINUX_URL:-\(.*\)}$/\1/p' "$kb")
	ku=${ku//\$LINUX_VERSION/$kv}
	[ -n "$kv" ] && [ -n "$ks" ] && [[ $ku == https://* ]] || die "$kb: no LINUX_VERSION/URL/SHA256"
	row linux "$kv" GPL-2.0 "linux-$kv.tar.xz" "$ku" "$ks"	# + board/flsunv400/linux/patches
	ubb=$BR/board/flsunv400/uboot/build.sh
	gitarc u-boot "$UB/u-boot" "$(pinned "$ubb" UBOOT_COMMIT)" GPL-2.0+
	gitarc trusted-firmware-a "$UB/tf-a" "$(pinned "$ubb" TFA_COMMIT)" BSD-3-Clause
	lic "u-boot" "$UB/u-boot/Licenses/gpl-2.0.txt"
	lic "trusted-firmware-a" "$UB/tf-a/docs/license.rst"
	# The kernel's COPYING (the same text in every version's tree)
	lic "linux-$kv" "$LI"/licenses/linux-headers-*/COPYING
	;;
flsunt1)
	ubb=$BR/board/flsunt1/uboot/build.sh
	gitarc u-boot-rockchip "$UB/u-boot" "$(pinned "$ubb" UBOOT_COMMIT)" GPL-2.0+
	# rkbin: Rockchip's DDR init and loader blobs (no source; their licence
	# allows redistribution): the commit's files the loader is made from
	gitarc rkbin "$UB/rkbin" "$(pinned "$ubb" RKBIN_COMMIT)" "Rockchip-proprietary-redistributable"
	lic "u-boot-rockchip" "$UB/u-boot/Licenses/gpl-2.0.txt"
	lic "rkbin" "$UB/rkbin/LICENSE"
	;;
esac

# --- web interfaces: the image has their built files --------------------------
webui() {	# NAME MK VARIABLE URL-WITH-@V@
	local n=$1 v u f
	v=$(sed -n "s/^$3 = //p" "$BR/package/$n/$2")
	[ -n "$v" ] || die "no $3 in buildroot/package/$n/$2"
	if grep -q "^BR2_PACKAGE_$(echo "$n" | tr a-z- A-Z_)=y" "$SYS/.config"; then
		u=${4//@V@/$v}
		f=$n-source-$v.tar.gz
		curl -fsSL -o "$D/sources/$f" "$u" || die "downloading $u"
		row "$n-source" "$v" GPL-3.0 "$f"
		mkdir -p "$D/licenses/$n-$v"
		python3 - "$D/sources/$f" "$D/licenses/$n-$v/LICENSE" <<'EOF2'
import sys, tarfile
with tarfile.open(sys.argv[1]) as t:
    m = next(m for m in t.getmembers() if m.name.count("/") == 1
             and m.name.endswith("/LICENSE"))
    open(sys.argv[2], "wb").write(t.extractfile(m).read())
EOF2
	fi
}
webui fluidd fluidd.mk FLUIDD_VERSION "https://github.com/fluidd-core/fluidd/archive/refs/tags/v@V@.tar.gz"
webui mainsail mainsail.mk MAINSAIL_VERSION "https://github.com/mainsail-crew/mainsail/archive/refs/tags/v@V@.tar.gz"

# --- Buildroot, and this repository ---------------------------------------------
bc=$(git -C "$SRC" rev-parse HEAD)
git -C "$SRC" archive --format=tar --prefix="buildroot-${bc:0:12}/" "$bc" | xz -T0 -6 > "$D/sources/buildroot-${bc:0:12}.tar.xz"
row buildroot "$bc" GPL-2.0+ "buildroot-${bc:0:12}.tar.xz"
lic buildroot "$SRC/COPYING"
row build-scripts "$COMMIT" GPL-3.0 kiln-os
lic kiln-os "$REPO/LICENSE"

# --- checksums, and Kiln's own check ---------------------------------------------
# shellcheck disable=SC2094  # find leaves SHA256SUMS out
(cd "$D" && find . -type f ! -name SHA256SUMS -printf '%P\0' | sort -z | xargs -0 sha256sum > SHA256SUMS)
echo "release-files: $D ($(du -sh "$D" | cut -f1)), $VERSION from ${COMMIT:0:12}"
python3 "$REPO/tools/release_device.py" check "$D"
