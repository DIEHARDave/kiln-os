#!/bin/sh
# Kiln OS install stick for the Creator 5 and 5 Pro (tools/make_install_stick.sh
# --printer creator5; docs/creator5/install.md). Goes in the top directory of a
# FAT32 USB stick, next to the folder kiln-install/.
#
# The stock firmware's /usr/prog/app_startup.sh runs /mnt/runFirmwareExe.sh from
# the stick at start-up, as root, before Flashforge's app (and zMod) start, with
# the machine name and id ("Creator5Pro 0029"). This script runs the installer
# (kiln-install/c5-install.sh, the same one as over SSH) and shows its progress
# on the panel. Log: ad5x-install.log here.
#
# - Done: the printer restarts into Kiln OS, or into the recovery OS where that
#   installs it (c5-install.sh). Stock's init ignores a normal reboot while this
#   hook runs, so it is forced, as on the AD5X.
# - Refused or failed: the message stays on the screen and the printer waits
#   here (exit 0: stock then sleeps instead of starting the app). Remove the
#   stick and switch off and on: the printer starts as before. Nothing is
#   written before all checks pass, and the boot flag last.
# - Back on stock although an install switched already: refused, unless a file
#   "ad5x-install-retry" is on the stick (deleted when used: no install loop).
#
# Never put a Creator5*.tgz on this stick: stock would install that as firmware.
# C5_SYSRQ C5_NAP C5_KILN_RELEASE and c5-install.sh's own (tools/test_c5_install.py).
S=$(cd "$(dirname "$0")" && pwd)
B=$S/kiln-install
LOG=$S/ad5x-install.log
SYSRQ=${C5_SYSRQ:-/proc/sysrq-trigger}
U=${C5_USERDATA:-/usr/data}
R=${C5_TMP:-/tmp/c5-install}-stick	# what the parts below tell each other
mkdir -p "$R"
exec >>"$LOG" 2>&1
echo "=== $(date) Kiln OS install stick for the Creator 5, args: $*"
nap() { sleep "${C5_NAP:-$1}"; }

# The ring on a step's screen turns about once a second (cmd_jpeg_display shows
# whole pictures only). It ends with this script
ANIM=
anim_stop() {
	[ -n "$ANIM" ] || return 0
	kill "$ANIM" 2>/dev/null
	wait "$ANIM" 2>/dev/null
	ANIM=
}
anim_loop() {	# OWNER NAME
	trap 'exit 0' TERM
	while :; do
		for f in "$B/screens/$2.jpg" "$B/screens/$2"-[0-9]*.jpg; do
			kill -0 "$1" 2>/dev/null || exit 0
			[ -f "$f" ] && cmd_jpeg_display "$f"
			sleep 1
		done
	done
}
screen() {	# NAME
	anim_stop
	[ -f "$B/screens/$1.jpg" ] || return 0
	if [ -f "$B/screens/$1-1.jpg" ]; then
		anim_loop $$ "$1" >/dev/null 2>&1 &
		ANIM=$!
	else
		cmd_jpeg_display "$B/screens/$1.jpg" >/dev/null 2>&1
	fi
	true
}
trap anim_stop EXIT
hold() {	# SCREEN: it stays; stock then sleeps (exit 0)
	screen "$1"
	sync
	echo "waiting: remove the stick and switch the printer off and on"
	exit 0
}
# The installer's lines, "== step N/6" moving the screen on; its exit status
run() {	# ARGS
	rm -f "$R/rc"
	{ sh "$B/c5-install.sh" --yes --dir "$B" "$@" 2>&1; echo $? > "$R/rc"; } |
		while IFS= read -r l; do
			printf '%s\n' "$l"
			case "$l" in *"== step "[1-6]/6*) l=${l#*== step }; echo "${l%%/*}" > "$R/step" ;; esac
		done
	rc=$(cat "$R/rc" 2>/dev/null || echo 1)
	rm -f "$R/rc" "$R/step"
	return "$rc"
}
# Follows .step, in the background: the pipe above can't change ANIM here
follow() {
	last=
	while [ -f "$R/running" ]; do
		n=$(cat "$R/step" 2>/dev/null)
		# the installer's step 1 (saving stock) is the second screen
		[ "$n" != 1 ] || n=2
		[ -z "$n" ] || [ "$n" = "$last" ] || { last=$n; screen "step$n"; }
		sleep 1
	done
	anim_stop
}
install() {	# ARGS: run with the screens
	screen step1
	first=$ANIM
	: > "$R/running"
	( ANIM=$first; trap anim_stop EXIT; follow ) & fp=$!
	run "$@"; irc=$?
	rm -f "$R/running"
	wait $fp 2>/dev/null
	anim_stop
	return $irc
}

if [ -f "${C5_KILN_RELEASE:-/etc/ad5x-release}" ]; then
	echo "Kiln OS is running: nothing to install (use an update instead)"
	exit 1
fi
rm -f "$R/running" "$R/step" "$R/rc"
if [ ! -f "$B/SHA256SUMS" ] || ! ( cd "$B" && sha256sum -c SHA256SUMS ); then
	echo "the files on the stick are incomplete or damaged (SHA256SUMS); copy them again"
	hold failed
fi
retry=
[ -f "$S/ad5x-install-retry" ] && { retry=--retry; rm -f "$S/ad5x-install-retry"; sync; }

install $retry; rc=$?
echo "installer exit $rc"
state() { sed -n 's/^state=//p' "$U/ad5x/install/state" 2>/dev/null | head -n 1; }
case $rc in
0) ;;
3)	[ "$(state)" = flag-set ] && hold retry
	hold refused ;;
*) hold failed ;;
esac
if [ "$(state)" != via-recovery ]; then
	# slot B is written and read back: the switch, last
	run --set-flag --accept-risk || { echo "the boot flag wasn't moved (exit $?)"; hold failed; }
fi
screen "done"
echo "installed; restarting"
sync; nap 5
reboot -f
nap 5
if [ -e "$SYSRQ" ]; then
	echo "still running: restarting through $SYSRQ"
	for k in s u b; do echo $k > "$SYSRQ"; nap 1; done
	nap 5
fi
hold powercycle
