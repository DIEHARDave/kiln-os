#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The FLSUN T1's settings and files on FLSun's system (stock or DeltaKit),
# saved and put back (EXPERIMENTAL). Runs on FLSun's system, as root.
#
#   bash flsun-settings.sh backup DIR       saves to DIR/flsun-settings-<time>.tar.gz
#   bash flsun-settings.sh restore FILE [--yes]
#   bash flsun-settings.sh size             MB the backup's files take
#
# The USB installer (update.sh) makes the backup on the stick before it
# installs Kiln OS, with or without KILN-NO-BACKUP.txt. The way back to
# FLSun's system without the full eMMC backup: FLSun's factory image
# (kiln-flsun-factory, or FLSun's own tool), DeltaKit or other add-ons
# installed again as before, then restore.
#
# Saved (paths kept, from /):
#   /home/pi/printer_data: config (printer.cfg with the bed meshes in its
#     SAVE_CONFIG block, the add-ons' configs), Moonraker's database (print
#     history and the rest), G-code files, timelapses, the add-ons' data
#   the rest of /home/pi: every file, the add-ons' folders (DeltaKit,
#     plugins, anything copied there by hand), FLSun's
#     savedVariables1.cfg and wlan.ini, the screen's settings
#     (qt/out_linux: *.ini, *.json, Config, UserData)
#   Wi-Fi and network: /etc/wpa_supplicant.conf, /etc/hostname,
#     /etc/network/interfaces, NetworkManager's connections
# Not saved (put back by FLSun's image or by installing the add-ons
# again): Python environments (*-env*), .cache, the screen's programs,
# reset_bak, update_bak, upgrade, the USB stick under gcodes/USB-DISK*.
#
# restore: unpacks the saved printer_data next to the current one (a
# failed unpack changes nothing), stops Klipper and Moonraker, moves the
# current printer_data's contents to printer_data.before-restore-<time>
# (not the USB stick mounted in it) and the saved ones in their place;
# the settings files replace the current ones (each one that differs is
# kept as <name>.before-restore): the files at the top of /home/pi
# (savedVariables1.cfg and the rest; not Tsystemfirewareversion, the
# installed system's), the screen's settings and the network files; of the
# rest of /home/pi only what is missing now (an add-on installed again
# keeps its new files). Then restart the printer.
#
# With screen-log.py next to this (T1update.zip has it), backup and
# restore show their progress on the touchscreen too.
set -u
# FLSUN_SETTINGS_ROOT: another root (tests on a build host)
R=${FLSUN_SETTINGS_ROOT:-}
H=home/pi
ETC="etc/wpa_supplicant.conf etc/hostname etc/network/interfaces etc/NetworkManager/system-connections"
EXCL=(
	"--exclude=$H/printer_data/gcodes/USB-DISK*"
	"--exclude=$H/*-env*" "--exclude=$H/klippy-env*" "--exclude=$H/.cache"
	"--exclude=$H/reset_bak" "--exclude=$H/update_bak" "--exclude=$H/upgrade"
	"--exclude=$H/temp"
	"--exclude=$H/qt/arm_*" "--exclude=$H/qt/fonts"
	"--exclude=$H/qt/out_linux/TUI*" "--exclude=$H/qt/out_linux/TestApp"
	"--exclude=$H/qt/out_linux/lib" "--exclude=$H/qt/out_linux/dict"
	"--exclude=$H/qt/out_linux/platforminputcontexts"
	"--exclude=$H/qt/out_linux/log" "--exclude=$H/qt/out_linux/upgrade"
)

die() { echo "flsun-settings: $*" >&2; exit 1; }

# tar's progress (every ~100 MB): reads tar's messages on stdin, shows its
# progress lines as "  WORD 1.2GiB[ TAIL]", puts the other messages in ERRFILE
PROGRESS=(--checkpoint=10000 "--checkpoint-action=echo=%T")
progress() {  # WORD ERRFILE [TAIL]
	local l n
	: > "$2"
	while IFS= read -r l; do
		case "$l" in
		"tar: "[RW]": "[0-9]*" ("*)
			n=${l#*(}
			echo "  $1 ${n%%,*}${3:-}" ;;
		*) echo "$l" >> "$2" ;;
		esac
	done
}

# does a mount point sit at DIR or under it? (FLSun mounts USB sticks at
# printer_data/gcodes/USB-DISK*, and the archive is usually on one)
holds_mount() {
	awk -v p="$1" '$2 == p || index($2, p "/") == 1 { f = 1 } END { exit !f }' /proc/mounts
}

# move SRC's contents into DST, leaving mount points (and the folders
# that lead to them) where they are
aside() {
	local s=$1 d=$2 e
	mkdir -p "$d" || return 1
	for e in "$s"/* "$s"/.[!.]* "$s"/..?*; do
		[ -e "$e" ] || [ -L "$e" ] || continue
		if [ -d "$e" ] && [ ! -L "$e" ] && holds_mount "$e"; then
			awk -v p="$e" '$2 == p { f = 1 } END { exit !f }' /proc/mounts && continue
			aside "$e" "$d/${e##*/}" || return 1
		else
			mv "$e" "$d/" || return 1
		fi
	done
}

# move SRC's contents into DST, going into folders DST still has
merge() {
	local s=$1 d=$2 e t
	for e in "$s"/* "$s"/.[!.]* "$s"/..?*; do
		[ -e "$e" ] || [ -L "$e" ] || continue
		t="$d/${e##*/}"
		if [ -d "$t" ] && [ ! -L "$t" ] && [ -d "$e" ] && [ ! -L "$e" ]; then
			holds_mount "$t" && awk -v p="$t" '$2 == p { f = 1 } END { exit !f }' /proc/mounts && continue
			merge "$e" "$t" || return 1
		elif [ -e "$t" ] || [ -L "$t" ]; then
			echo "flsun-settings: $t is in the way, kept"
		else
			mv "$e" "$t" || return 1
		fi
	done
}

[ "$(id -u)" = 0 ] || die "run as root"
[ -d "$R/$H" ] || die "no $R/$H: this is not FLSun's system"

etc_present() {
	for e in $ETC; do [ -e "$R/$e" ] && echo "$e"; done
}

# the size in MB the backup's files take (before compression)
size_mb() {
	# shellcheck disable=SC2046
	tar -cf - -C "$R/" --one-file-system "${EXCL[@]}" "$@" $(etc_present) 2>/dev/null |
		wc -c | awk '{ print int($1 / 1000000) + 1 }'
}

backup() {
	d=$1
	mkdir -p "$d" || die "can't write to $d"
	out=$d/flsun-settings-$(date +%Y%m%d-%H%M%S).tar.gz
	extra=()
	mb=$(size_mb $H)
	# a file on a FAT stick stays under 4 GiB: without the G-code files then
	if [ "$mb" -gt 3900 ]; then
		extra=("--exclude=$H/printer_data/gcodes")
		echo "flsun-settings: $mb MB is too much for one file: the G-code files are left out"
	fi
	echo "flsun-settings: saving the settings and files ($mb MB before compression)"
	# shellcheck disable=SC2046
	tar -czpf "$out.part" -C "$R/" --one-file-system "${EXCL[@]}" "${extra[@]}" "${PROGRESS[@]}" \
		$H $(etc_present) 2>&1 | progress "saved so far:" /tmp/flsun-settings.err " (of about $mb MB)"
	rc=${PIPESTATUS[0]}
	# 1: a file changed while it was read (a log): still a good backup
	[ $rc -le 1 ] || { rm -f "$out.part"; cat /tmp/flsun-settings.err >&2; die "saving failed"; }
	sync
	gzip -t "$out.part" || { rm -f "$out.part"; die "the backup does not read back"; }
	mv "$out.part" "$out"
	(cd "$d" && sha256sum "$(basename "$out")" > "$(basename "$out").sha256")
	cp "$0" "$d/flsun-settings.sh" 2>/dev/null
	[ -f "$(dirname "$0")/screen-log.py" ] && cp "$(dirname "$0")/screen-log.py" "$d/" 2>/dev/null
	echo "flsun-settings: saved: $out ($(du -m "$out" | cut -f1) MB)"
}

restore() {
	f=$1
	yes=${2:-}
	[ -f "$f" ] || die "no $f"
	if [ -f "$f.sha256" ]; then
		(cd "$(dirname "$f")" && sha256sum -c --quiet "$(basename "$f").sha256") ||
			die "$f does not match its sha256"
	fi
	gzip -t "$f" || die "$f is damaged"
	tar -tzf "$f" "$H/printer_data" >/dev/null 2>&1 || die "$f has no printer_data"
	echo "Restoring $f:"
	echo "  /home/pi/printer_data is replaced (the current one is kept as"
	echo "  printer_data.before-restore-<time>); of the rest of /home/pi only"
	echo "  what is missing; the Wi-Fi and network settings are replaced."
	if [ "$yes" != --yes ]; then
		read -r -p 'Type "yes" to go on: ' a
		[ "$a" = yes ] || die "nothing changed"
	fi
	t=$(date +%Y%m%d-%H%M%S)
	# printer_data is unpacked next to the current one first; only then is
	# the current one moved aside, so a failed unpack changes nothing
	st="$R/$H/.printer_data.restoring-$t"
	mkdir -p "$st" || die "no room for $st"
	echo "flsun-settings: unpacking printer_data"
	tar -xzpf "$f" -C "$st" --strip-components=3 "${PROGRESS[@]}" "$H/printer_data" 2>&1 |
		progress "read so far:" /tmp/flsun-settings.err
	if [ "${PIPESTATUS[0]}" != 0 ]; then
		cat /tmp/flsun-settings.err >&2
		rm -rf "$st"
		die "unpacking printer_data failed; nothing changed"
	fi
	[ -n "$R" ] || systemctl stop klipper moonraker 2>/dev/null
	if [ -d "$R/$H/printer_data" ]; then
		aside "$R/$H/printer_data" "$R/$H/printer_data.before-restore-$t" ||
			die "moving printer_data aside failed (see printer_data.before-restore-$t)"
	fi
	mkdir -p "$R/$H/printer_data" && merge "$st" "$R/$H/printer_data" ||
		die "putting printer_data in place failed (the restored files are in $st)"
	rm -rf "$st"
	echo "flsun-settings: putting back what is missing in /home/pi"
	tar -xzpf "$f" -C "$R/" --skip-old-files --exclude="$H/printer_data" --exclude='etc/*' \
		"${PROGRESS[@]}" $H 2>&1 | progress "read so far:" /tmp/flsun-settings.err
	if [ "${PIPESTATUS[0]}" != 0 ]; then
		cat /tmp/flsun-settings.err
		echo "flsun-settings: some of /home/pi was not restored (see above)"
	fi
	echo "flsun-settings: putting back the settings files"
	# the settings files: replace, keeping the current ones that differ
	tmp=$(mktemp -d) || die "no temporary folder"
	tar -tzf "$f" | grep -E "^etc/|^$H/[^/]+\$|^$H/qt/out_linux/([^/]+\.(ini|json)\$|Config/|UserData/)" | grep -v '/$' |
		grep -v "^$H/Tsystemfirewareversion\$" > "$tmp.list"
	tar -xzpf "$f" -C "$tmp" -T "$tmp.list" || echo "flsun-settings: some settings files were not read"
	while IFS= read -r p; do
		[ -e "$tmp/$p" ] || [ -L "$tmp/$p" ] || continue
		if [ -L "$tmp/$p" ] && [ -L "$R/$p" ]; then
			[ "$(readlink "$tmp/$p")" = "$(readlink "$R/$p")" ] && continue
		elif [ -e "$R/$p" ] || [ -L "$R/$p" ]; then
			[ -d "$R/$p" ] && [ ! -L "$R/$p" ] && continue
			cmp -s "$tmp/$p" "$R/$p" && continue
		fi
		if [ -e "$R/$p" ] || [ -L "$R/$p" ]; then
			cp -a "$R/$p" "$R/$p.before-restore"
		fi
		mkdir -p "$(dirname "$R/$p")"
		rm -f "$R/$p"
		cp -a "$tmp/$p" "$R/$p" || echo "flsun-settings: /$p was not restored"
	done < "$tmp.list"
	rm -rf "$tmp" "$tmp.list"
	# the stick's mount point is FLSun's, not the backup's
	mkdir -p "$R/$H/printer_data/gcodes"
	sync
	echo "flsun-settings: restored. Restart the printer now."
}

# backup and restore on the touchscreen too (screen-log.py next to this,
# from T1update.zip; not when update.sh runs this, it shows its own)
case "${1:-}" in
backup|restore)
	sl="$(cd "$(dirname "$0")" && pwd)/screen-log.py"
	if [ -z "${KILN_SCREEN_LOG:-}" ] && [ -z "$R" ] && [ -f "$sl" ] && command -v python3 >/dev/null; then
		exec python3 "$sl" --title "FLSun settings: $1 - do not switch off" -- bash "$0" "$@"
	fi ;;
esac

case "${1:-}" in
size) size_mb $H ;;
backup) [ $# = 2 ] || die "usage: flsun-settings.sh backup DIR"; backup "$2" ;;
restore) [ $# -ge 2 ] || die "usage: flsun-settings.sh restore FILE [--yes]"; restore "$2" "${3:-}" ;;
*) die "usage: flsun-settings.sh backup DIR | restore FILE [--yes]" ;;
esac
