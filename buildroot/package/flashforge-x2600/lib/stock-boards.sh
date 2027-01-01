# Stock's own board update (Flashforge's X2600 printers): where it is, whether
# its files are whole, and arming it, so that Flashforge's system writes its
# firmware back to the boards at its next start. Kiln OS never runs it.
# Shared by ad5x-return-stock and ad5x-restore-stock (recovery OS) and
# creator5-mcu (main OS). BusyBox sh; needs lib/stock-ifs.sh for the AD5X.
#
# Stock keeps it in PROGRAM/control/VERSION/ on usershare and runs the newest
# version's run.sh at its start while the file Update is there. What the
# folder holds says which printer's it is:
#   ad5x      AD5X.bin: Update and UpdateM (the main board), its IFS step as
#             lib/stock-ifs.sh says
#   creator5  mainBoardGD.hex: Update alone; run.sh writes the toolhead,
#             heater, level and main board, and makes Update again when one
#             of them fails, so the next power-on tries again
# (docs/ad5x/mcu-flashing.md, docs/creator5/board-firmware.md)

# stock_boards_dir USERSHARE: the newest version's folder (none: 1)
stock_boards_dir() {
	sbd=$(ls -d "$1"/PROGRAM/control/[0-9]* 2>/dev/null | awk -F/ '{ split($NF, v, ".");
		printf "%06d%06d%06d %s\n", v[1], v[2], v[3], $0 }' | sort | tail -n 1 | cut -d' ' -f2)
	[ -n "$sbd" ] && echo "$sbd"
}

# stock_boards_kind DIR: ad5x or creator5 (neither: 1)
stock_boards_kind() {
	if [ -f "$1/AD5X.bin" ]; then echo ad5x
	elif [ -f "$1/mainBoardGD.hex" ]; then echo creator5
	else return 1; fi
}

# stock_boards_bad DIR: the Creator 5's files that are missing or don't match
# the folder's md5sum.list, each with a space in front; nothing when whole
stock_boards_bad() {
	for sbf in run.sh IAPCommand ISPCommand heaterBoard.hex eBoard.hex levelBoard.hex mainBoardGD.hex; do
		sbs=$(sed -n "s|^\([0-9a-fA-F]\{32\}\)[ *]*\(\./\)\{0,1\}$sbf\$|\1|p" "$1/md5sum.list" 2>/dev/null | head -n 1)
		if [ ! -f "$1/$sbf" ]; then printf ' %s(missing)' "$sbf"
		elif [ -z "$sbs" ] || [ "$(md5sum < "$1/$sbf" | cut -d' ' -f1)" != "$sbs" ]; then printf ' %s' "$sbf"
		fi
	done
}

# stock_boards_arm DIR DATA: arm it (0). Prints what was done about the
# AD5X's IFS (nothing on the Creator 5). DATA as stock_ifs_skip takes it
stock_boards_arm() {
	case $(stock_boards_kind "$1") in
	ad5x)
		touch "$1/Update" "$1/UpdateM" || return 1
		stock_ifs_skip "$1" "$2" || true ;;
	creator5) touch "$1/Update" ;;
	*) return 1 ;;
	esac
}
