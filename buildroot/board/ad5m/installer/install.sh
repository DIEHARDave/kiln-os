#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln OS on the Flashforge Adventurer 5M and 5M Pro: install, update,
# remove. It runs on Flashforge's system, with Zmod or without, as root:
#
#   sh install.sh check         look only; says what would stop an install
#   sh install.sh install       put Kiln in place; Kiln is the next start
#   sh install.sh start         an installed Kiln is the next start
#   sh install.sh remove        take Kiln away; its settings, G-code files
#                               and logs (/data/ad5x) stay
#   sh install.sh remove --all  these too
#
# From a USB stick (FAT32): Flashforge's start script unpacks
# Adventurer5M-*.tgz from it (a Pro's: Adventurer5MPro-*.tgz) and runs
# flashforge_init.sh, a link to this, with the model and a number. The file
# "action" says what to do.
# kiln-install.txt on the stick is the log, and kiln-NAME.done says that
# this stick has done its work: left in the printer it does nothing more.
#
# Written: /data/kiln, and the boot loader's settings by kiln-boot. The boot
# loader, Flashforge's system and its kernel stay as they are. Without Zmod
# the installed Kiln writes its firmware to the printer's two boards at its
# first start, and one empty file, Update, into Flashforge's system: with it
# Flashforge's start script writes its own firmware back (ad5m-mcu).
# The new system's own Python checks every file and changes the settings,
# started through its own loader: nothing gets mounted inside /data/kiln.
# SYS and the paths made from it have no spaces
# shellcheck disable=SC2086,SC2015,SC2009
umask 022
PATH=/usr/sbin:/usr/bin:/sbin:/bin
D=${KILN_DIR:-/data/kiln}
SYS=${KILN_SYSROOT:-}		# tests: a folder with this printer's files
MOONRAKER=${KILN_BOOT_MOONRAKER:-http://127.0.0.1:7125}
EMMC=$SYS/opt/config/mod_data/emmc
CONTROL=$SYS/opt/PROGRAM/control
HERE=$(cd "$(dirname "$0")" && pwd)
NEED_MB=600
STICK=
MNT=$SYS/mnt

say() {
	echo "$*"
	[ -z "$STICK" ] || echo "$(cut -d. -f1 /proc/uptime)s $*" >> "$MNT/kiln-install.txt"
}

# show NAME: a picture on the screen (800x480, 32 bit), from a stick only
show() {
	[ -n "$STICK" ] && [ -f "$HERE/screens/$1.raw.gz" ] || return 0
	fb=$SYS/sys/class/graphics/fb0
	[ "$(cat $fb/bits_per_pixel 2>/dev/null)" = 32 ] || return 0
	case $(cat $fb/virtual_size) in
	800,480) gzip -dc "$HERE/screens/$1.raw.gz" ;;
	800,*)	# two pages: either may be the one on the screen
		gzip -dc "$HERE/screens/$1.raw.gz"
		gzip -dc "$HERE/screens/$1.raw.gz" ;;
	esac > $SYS/dev/fb0 2>/dev/null
	echo 0 2>/dev/null > $fb/blank
	return 0
}

# stop TEXT: it didn't work, or it may not be done
stop() {
	say "NOT DONE: $*"
	show failed
	[ -z "$STICK" ] || { sync; sleep "${KILN_SHOW:-20}"; }
	exit 1		# from a stick: Flashforge's start goes on
}

# py SYSTEM PROGRAM ARGS: a program of a Kiln system, without starting it
py() {
	t=$1; p=$2
	shift 2
	PYTHONHOME=$t/usr KILN_DIR=$D "$t/lib/ld-linux-armhf.so.3" \
		--library-path "$t/lib:$t/usr/lib" \
		"$t/usr/bin/python3" -B "$t/usr/sbin/$p" "$@"
}

# good: the system that starts normally, as kiln-update has it
good() {
	g=$(cat "$D/slot" 2>/dev/null)
	g=${g:-root}
	case $g in a|b|root) [ -x "$D/$g/usr/sbin/kiln-boot" ] && echo "$D/$g" ;; esac
}

is_printer() {
	[ "$(id -u)" = 0 ] || stop "this needs root"
	! grep -q " init=/kiln/start" $SYS/proc/cmdline ||
		stop "Kiln is running. Update it from its web page, or start Flashforge's system first (kiln-boot stock, then a restart)"
	MODEL=$(sed -n "s/^MACHINE=//p" $SYS/opt/auto_run.sh 2>/dev/null)
	case $MODEL in
	Adventurer5M|Adventurer5MPro) ;;
	*) stop "this isn't a Flashforge Adventurer 5M or 5M Pro" ;;
	esac
	grep -q "PARTNAME=UDISK" $SYS/sys/class/block/mmcblk0p7/uevent 2>/dev/null &&
		grep -q "PARTNAME=env-redund" $SYS/sys/class/block/mmcblk0p3/uevent ||
		stop "the printer's storage isn't laid out as Kiln knows it"
	grep -q "^/dev/mmcblk0p7 /data ext4 rw" $SYS/proc/mounts ||
		stop "/data isn't mounted"
	! grep -q " $D" $SYS/proc/mounts || stop "something is mounted in $D"
}

has_zmod() {
	case $(readlink $SYS/etc/init.d/S00fix) in *zmod*) return 0 ;; esac
	return 1
}

is_ready() {
	# Without Zmod the way back is Flashforge's own board update
	if ! has_zmod; then
		# the newest, as Flashforge's script picks it
		# shellcheck disable=SC2012
		c=$(ls -1t $CONTROL 2>/dev/null | head -n 1)
		( cd $CONTROL/$c 2>/dev/null && grep -q "NationsCommand" md5sum.list &&
			grep -q "IAPCommand" md5sum.list &&
			grep -v "/Update\$" md5sum.list | md5sum -c >/dev/null 2>&1 ) ||
			stop "Flashforge's firmware for the printer's boards isn't complete in $CONTROL. Install Flashforge's own update first"
	fi
	free=$(df -Pm /data | awk "NR == 2 { print \$4 }")
	[ "${free:-0}" -ge $NEED_MB ] ||
		stop "only ${free:-0} MB free in /data, $NEED_MB MB are needed"
	( cd "$HERE" && sha256sum -c SHA256SUMS >/dev/null 2>&1 ) ||
		stop "the install files are damaged: copy them again"
}

no_print() {
	[ -z "$STICK" ] || return 0	# the printer is just starting
	s=$(wget -T 8 -qO- "$MOONRAKER/printer/objects/query?print_stats=state" 2>/dev/null)
	case $s in
	*\"printing\"*|*\"paused\"*) stop "a print is on" ;;
	*\"state\"*) ;;
	*) [ "$ANYWAY" = 1 ] ||
		stop "nothing says if a print is on. When there is none: ANYWAY=1 sh install.sh $1" ;;
	esac
}

# Zmod writes the same settings once in each start (emmc.sh). Wait until it
# has, so that the two never write at the same time.
zmod_done() {
	has_zmod || return 0
	i=0
	while [ $i -lt "${KILN_ZMOD_WAIT:-300}" ]; do
		if [ "$(cat $EMMC/boot_id.txt 2>/dev/null)" = "$(cat $SYS/proc/sys/kernel/random/boot_id)" ] &&
			! ps | grep -q "[e]mmc.sh"; then
			return 0
		fi
		# its emmc.sh doesn't run at all when both its settings are off
		[ -f $EMMC/disable.txt ] && [ -f $EMMC/disable_extra_ram.txt ] &&
			[ $i -ge 60 ] && return 0
		i=$((i + 2))
		sleep 2
	done
	stop "Zmod didn't finish its start. Kiln is in place but not the next start: try again"
}

arm() {	# SYSTEM
	echo "$MODEL" > "$D/model" || stop "can't write in $D"	# S60ad5m-boards
	zmod_done
	# Zmod counts a start of its own that didn't come as a failure
	armed=
	[ ! -f $EMMC/armed.txt ] || armed=1
	rm -f $EMMC/armed.txt
	if ! out=$(py "$1" kiln-boot arm 2>&1); then
		[ -z "$armed" ] || : > $EMMC/armed.txt
		stop "$out"
	fi
	say "$out"
	rm -f "$D/starts" "$D/asks"	# chosen by hand: the first of its starts
	sync
	py "$1" kiln-boot status | grep -q "^next start: kiln\$" ||
		stop "the boot settings don't say Kiln"
}

do_install() {
	is_ready
	no_print install
	mkdir -p "$D" || stop "can't make $D"
	rm -rf "$D/.new"
	have=$(good)
	if [ -n "$have" ] && [ -x "$have/usr/sbin/kiln-update" ] &&
		py "$have" kiln-update same "$HERE/manifest.json" >/dev/null 2>&1; then
		say "this Kiln is on the printer already, every file is right"
		arm "$have"
		return
	fi
	say "unpacking"
	mkdir -p "$D/.new/root" || stop "can't write in $D"
	gzip -dc "$HERE/rootfs.tar.gz" | tar -xpf - -C "$D/.new/root" &&
		cp "$HERE/manifest.json" "$D/.new/" ||
		{ rm -rf "$D/.new"; stop "unpacking failed"; }
	say "reading every file again"
	out=$(py "$D/.new/root" kiln-update place "$D/.new" 2>&1) ||
		{ rm -rf "$D/.new"; stop "$out"; }
	say "$out"
	rm -rf "$D/.new"
	# After an update the system before it starts the new one, once
	have=$(cat "$D/try" 2>/dev/null)
	have=$D/${have:-$(cat "$D/slot")}
	arm "$have"
}

do_start() {
	no_print start
	have=$(good)
	[ -n "$have" ] || stop "Kiln isn't installed"
	arm "$have"
}

do_remove() {	# [--all]
	no_print remove
	have=$(good)
	if [ -n "$have" ]; then
		zmod_done
		out=$(py "$have" kiln-boot remove 2>&1) || stop "$out. Nothing was deleted"
		say "Kiln's commands are out of the boot settings"
		! py "$have" kiln-boot status | grep -q "^next start: kiln" ||
			stop "Kiln is still the next start. Nothing was deleted"
	elif [ ! -d "$D" ]; then
		stop "Kiln isn't installed"
	else
		stop "$D has no whole system, so the boot settings can't be changed with it. Install Kiln again, then remove it"
	fi
	rm -rf "$D" $SYS/data/ad5x/swapfile || stop "$D could not be deleted"
	if [ "$1" = --all ]; then
		rm -rf $SYS/data/ad5x
		say "Kiln and everything it kept are deleted"
	else
		say "Kiln is deleted. Its settings, G-code files and logs stay in /data/ad5x"
	fi
	sync
}

restart() {
	sync
	reboot
	sleep 60
	reboot -f
}

from_stick() {
	STICK=1
	act=$(cat "$HERE/action")
	name=$(cat "$HERE/name")
	mark=$MNT/kiln-$name.done
	[ ! -e "$mark" ] || exit 1	# done before: a normal start
	echo "Kiln OS $name" > "$MNT/kiln-install.txt" 2>/dev/null &&
		sync || exit 1		# without a mark it would come again
	is_printer
	[ "$1" = "$MODEL" ] || stop "this is for the Adventurer 5M and 5M Pro, not for $1"
	# before the work: a start that fails doesn't do it again
	echo "Delete this file to use the stick again." > "$mark" || stop "can't write on the stick"
	sync
	show "$act"
	case $act in
	install) do_install ;;
	remove) do_remove ;;
	*) stop "unknown action $act" ;;
	esac
	say "done"
	show "$act-done"
	sync
	sleep "${KILN_SHOW:-20}"
	[ "$act" = install ] || exit 1	# Flashforge's start goes on
	restart
	exit 0
}

case ${0##*/} in
flashforge_init.sh) from_stick "$@" ;;
esac
case $1 in
check)
	is_printer
	is_ready
	no_print check
	say "nothing stops an install. $(good | sed "s/.*/Kiln is installed already./")" ;;
install)
	is_printer
	do_install
	say "Kiln starts at the next restart" ;;
start)
	is_printer
	do_start
	say "Kiln starts at the next restart" ;;
remove)
	case $2 in ""|--all) ;; *) stop "remove, or remove --all" ;; esac
	is_printer
	do_remove "$2" ;;
*)
	sed -n "5,12s/^# *//p" "$0" >&2
	exit 2 ;;
esac
