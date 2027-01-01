# Kiln OS on the Flashforge Adventurer 5M (experimental)

Device id `ad5m`, status **experimental**, install files in
releases whose notes say so (from v1.3.1). Kiln
OS is installed on the data partition, beside Flashforge's system, and runs
on the printer's own 5.4 kernel. The boot loader and Flashforge's kernel file
are never written, and its root partition gets one empty file at most
("Board firmware", below). The hardware is described in
[device.md](device.md).

It installs on Flashforge's own system, with
[zMod](https://github.com/ghzserg/zmod) or without. Without zMod Kiln writes
its firmware to the printer's two boards. Most results below are from a
printer with zMod; "stock printer" marks the ones without.

**The Adventurer 5M Pro** should work too, and the installer is made for it,
but it hasn't been tried on one yet. zMod runs both models on the same board
pins; the Pro adds two filter fans (`klipper/ad5m/pro.cfg`). Its stick files
start with `Adventurer5MPro-`. `M106 P3` runs the filter fans and opens the air
outlet. HelixScreen shows the printer as a 5M. For the first start and the
first print, stay at the power switch.

Tested on one AD5M (not a Pro) from 2026-12-27 to 2026-12-30:

| What | Result |
|---|---|
| First install over SSH | 96 seconds, confirmed 51 seconds into its first start |
| Install from a USB stick, over an installed Kiln | passed |
| Start from power-on | Klipper ready after 43 seconds |
| Prints in PLA | several, the longest 95 minutes (that one on an earlier image, started by hand); at least 21 MB of memory free |
| Pause, resume and cancel on the screen | passed, with an earlier version of the macros |
| USB camera at 640x480 during a print | passed, at least 24 MB free |
| Update on the running Kiln | 44 seconds, kept after one restart |
| Update whose start never ends | cut after 600 seconds, the system before it came back |
| System that worked, then crashed, hung, froze or lost its `init` | the other system started |
| Both systems crashing | zMod started |
| Power switched off in a start, and while an update was unpacked | no harm |
| Stock printer: install from a USB stick, zMod and its board firmware removed before | both boards written at the first start |
| Stock printer: a PLA print on Kiln's board firmware | passed, 557 seconds, at least 25 MB free |
| Back to Flashforge's system from there (`kiln-boot stock`, restart) | it started with no power cycle |
| Toolhead board half written, and with firmware that doesn't start | written again after the power was off once |

## The image

`buildroot/board/ad5m/build.sh` makes `rootfs.ext4` and `rootfs.tar`: the
system, without a kernel. It is built with Linux 5.4 headers, because the C
library otherwise uses system calls the printer's 5.4 kernel doesn't have
(`posix_spawn` with `addclosefrom`, `faccessat` with `AT_EACCESS`).
`post-build.sh` refuses an image whose C library needs a newer kernel.

Whatever starts this system mounts the data partition at `/data` first.
Without it `S05ad5x-data` keeps `/data` in RAM.

## Install, update, remove

The build also makes these files in `buildroot/output-ad5m/images/`
(`installer/make_package.py`):

| File | For |
|---|---|
| `Adventurer5M-kiln-VERSION.tgz` | install or update, from a USB stick or over SSH |
| `kiln-os-VERSION-flashforge-ad5m-update.tar` | the same bytes, under the name a running Kiln looks for |
| `Adventurer5M-kiln-remove.tgz` | remove, from a USB stick |
| `Adventurer5MPro-kiln-VERSION.tgz`, `Adventurer5MPro-kiln-remove.tgz` | the same two files, under the name a 5M Pro looks for |

On a printer without zMod the installer first checks Flashforge's own
firmware for the two boards (`/opt/PROGRAM/control/`): it is the way back,
and without all of it nothing is installed.

**From a USB stick** (FAT32): copy one of the `Adventurer5M-` files to it
(a Pro: `Adventurer5MPro-`), nothing else with such a name, put it in and switch the printer on.
Flashforge's start script unpacks it and runs it. Kiln's start doesn't look at
the stick: when Kiln is on the printer, run `kiln-boot stock` on it first (as
root, over SSH), then restart with the stick in. Take the stick out when the
screen says so. `kiln-install.txt` on the stick is the log. The stick does its
work once: `kiln-VERSION.done` on it says so. Delete that file to use it again.

**Over SSH**, from Flashforge's system: unpack the file (`tar -xf`, it is a plain tar) in a
folder on `/data` and run

    sh install.sh check        # looks only
    sh install.sh install      # then restart the printer
    sh install.sh start        # Kiln is the next start again, after a visit there
    sh install.sh remove       # --all: with settings, G-code files and logs

**On a running Kiln**: `kiln-update install FILE SHA256`, then a restart.
Moonraker offers a published update when the owner has made
`/data/ad5x/os-updates.enable` (`docs/devices.md`, "Root agent").

How it works (`buildroot/board/ad5m/kiln-update`, `kiln-start.c`):

- Kiln's systems are the folders `/data/kiln/a` and `b`. An update is unpacked
  beside them, every file is read back from the chip and compared with the
  list in the package, and only then does it get the name of the unused one.
- `slot` names the system that works, `try` one that is tried once.
  Before `kiln-start` starts an update, the system before it sets itself as
  the next start. So an update that crashes, hangs, never gets Klipper ready
  or loses power is followed by that system, not by Flashforge's.
- Every start of Kiln is armed for one time only. A system that worked before
  counts its starts in `starts` and sets Kiln as the next start again, a few
  seconds after Linux has started. When Kiln confirms itself (about 45
  seconds) the count is gone. Without that, one after the other:
  the same system once more (a crash, a freeze, or only the power switch), the
  other system once, and then Flashforge's system. A start that
  hangs for 600 seconds goes to the other system directly. A system that
  never worked gets one start.
- Right before Flashforge's system comes one more short start. It runs no
  Kiln, it only puts the toolhead board into its boot loader ("Board
  firmware", below). Its log is `/data/kiln/release.log`.
- The other system stays when it is confirmed. The one that stopped is noted in
  `bad` and isn't started by itself any more, its logs are in
  `/data/kiln/failed-update/`, and the next update replaces it.
- When Klipper isn't ready but Kiln runs, for example after a mistake in
  `printer.cfg`, Kiln stays on, so the mistake can be corrected. Such a start
  counts as one that wasn't confirmed: after the correction, restart.
- To leave Kiln by the power switch alone: switch off early in four starts (the
  last one is the short one), or in the first seconds of one. `kiln-boot stock` and a restart do the same.
  `sh install.sh start` in Flashforge's system brings Kiln back.
- An update that was confirmed becomes the system in `slot`. `kiln-update
  status` shows both. The logs of one that failed are in
  `/data/kiln/failed-update/`.
- `remove` first takes Kiln's commands out of the boot loader's settings, and
  deletes nothing when that fails. zMod stays the next start if it was.
  Flashforge's start script gives both boards its own firmware back in the
  start of its system that the removal needs.
- Not signed: the list and the sha256 find damage, not a forged file.

## Setting up and printing

`printer.cfg` starts with one AD5M's values. Before the first print, with the
bed empty: `PID_CALIBRATE` for the nozzle and the bed, `SAVE_CONFIG`, and
check the Z offset on a first layer. The input shaper is that printer's too.

Slicer start and end G-code (OrcaSlicer's names; X0 Y0 is the middle of the
bed):

    PRINT_START BED_TEMP=[bed_temperature_initial_layer_single] EXTRUDER_TEMP=[nozzle_temperature_initial_layer]
    PRINT_END

`START_PRINT` and `END_PRINT`, zMod's names, do the same. Turn on the
slicer's "label objects": the bed mesh then covers only the print's area.
Without it the whole bed is probed, which takes about 3.5 minutes.
`PAUSE` cools the nozzle to 175 C and holds the position for 12 hours. The
runout switch pauses the print.

## What differs from other printers

- **Memory.** 128 MB, about 108 MB of it for Linux. `S04ad5m-memory` caps
  the RAM file systems and adds swap: zram where the kernel has it,
  otherwise a 128 MiB file on `/data`.
- **No inotify.** Moonraker's file observer is off, so a G-code file copied
  in over SSH shows up only after a refresh. udevd is patched to run without
  it (`buildroot/patches/ad5m/eudev/`): as it comes it exits at start, and
  the network never comes up.
- **Load cells as the probe.** The probe pin works only after a tare.
  `[ad5m_weight]` (`klipper/ad5m/extras/ad5m_weight.py`) tares before every
  probing move, refuses to start one when something presses on the bed, and
  shuts Klipper down when the force gets too high or the readings stop.
- **Board firmware.** Klipper on the boards is Kiln's own build or zMod's
  (next section).

## Board firmware

`ad5m-mcu` (`buildroot/board/ad5m/ad5m-mcu`) looks at both boards at every
start, before Klipper. It writes Kiln's firmware
(`klipper/mcu-firmware/ad5m/`, from `tools/build_mcu.sh --printer ad5m`) to a
board that runs Flashforge's, an older one of Kiln's, or half of one. Any
other Klipper stays, so zMod's does: zMod's system needs its own. The first
start of Kiln takes about two minutes longer for it.

- **The way back.** Before the first byte is written, Kiln puts an empty file
  `Update` into Flashforge's `/opt/PROGRAM/control/VERSION/`. Flashforge's
  start script then writes its own firmware to both boards at its next start,
  deletes the file and restarts. When the file can't be written, or
  Flashforge's firmware isn't complete there, Kiln writes no board.
- **At a shutdown** with Flashforge's system next, Kiln puts the toolhead
  board into its boot loader: Flashforge's program finds it only there.
- **After a crash or a hang** the short start before Flashforge's system
  does it. When that start fails too, or the boot loader never got as far as
  Kiln, nobody has done it. When Flashforge's system
  starts then without the power having been off, its program doesn't find
  the toolhead board, and its start script restarts the printer over and
  over. **Switch the printer off, wait 10 seconds and switch it on**: the
  boot loader waits after every power-on.
- **"Switch the printer off and on" on the screen** means that Kiln couldn't
  reach the toolhead board's boot loader, or that writing it stopped half
  way. Kiln goes on at the next power-on. Up to five such starts in a row
  don't count as starts that weren't confirmed. If the board still isn't
  ready after that, Flashforge's system comes back and writes its firmware.
- The toolhead board's boot loader ignores a block that arrives incomplete
  and gives no answer. `ad5m-mcu` sends such a block again, up to three
  times. A block that was stored isn't sent again: the boot loader would
  store it twice.
- The main board is written through its chip's ROM boot loader, and the
  toolhead board's boot loader isn't written, so a board that lost power
  while it was written can be written again.
- `/data/ad5x/mcu/last-write.txt` is the log of the last write.
  `ad5m-mcu status`, with Klipper stopped, says what the boards run.

The main board's firmware has a driver for the board that weighs the bed
(`klipper/mcu-patches/ad5m/`), with the commands zMod's has.

## Choosing what starts

`kiln-boot` (`buildroot/board/ad5m/kiln-boot`) changes the boot loader's
settings: `status`, `arm`, `confirm`, `stock`, `remove`. The kernel then
starts `/kiln/start` (`buildroot/board/ad5m/kiln-start.c`) on the data
partition, and that makes one of the folders there Kiln's read-only
root, with the partition at `/data`. `kiln-boot stock`
and a restart bring Flashforge's system (or zMod) back.

- Kiln starts once per arming. The loader saves Flashforge's command first,
  and `kiln-start` sets the next start again only a few times without a
  confirmed one ("Install, update, remove", above).
- The loader keeps two copies of its settings. `kiln-boot` writes only the
  copy not in use. With both damaged the loader starts nothing: its built-in
  default runs a command it doesn't have.
- If the loader can't write its settings, it tries again forever and starts
  nothing. That is in Flashforge's U-Boot, and zMod's command meets it too.
- `S99kiln-boot` runs `kiln-boot confirm`: only when Klipper, the web page,
  and the screen work is Kiln started again next time. The network counts
  only until a system was confirmed once, so a router that is off doesn't
  send a working Kiln away.
- Until one start was confirmed (`/data/kiln/confirmed`), a start that isn't
  restarts the printer after five minutes, unless it prints. So do an
  update's first start and the other system's turn. Later ones stay on.
- `kiln-start` restarts the printer when the start scripts haven't finished
  after 600 seconds. It also feeds the chip's watchdog until the start is
  confirmed or given up, so a Linux that hangs restarts too. After that the
  watchdog is off, and a hang needs the power switched off and on.
- A shutdown that hangs is cut after 90 seconds, and the printer restarts.
  `/data/kiln/shutdown-hung.txt` has the programs that ran then.
- `/data/kiln/start.log` says what happened at the last start, and
  `/data/kiln/last-start/` keeps its logs: they can be read from
  Flashforge's system.
- The loader has U-Boot's simple parser: no `&&` and no `if`. The first try
  on a printer (2026-12-28) used `&&`, and the loader stopped at its prompt
  at every power-on, with only its logo on the screen. Kiln never started.
- The loader stops at the first command that fails, so nothing after it can
  be a fallback. Its prompt is on the serial connector next to the processor
  (UART3, 115200 baud, 3.3 V). `run setargs_mmc boot_dsp0 boot_uImage`
  starts Flashforge's system from there.

`S39ad5m-mac` gives Ethernet the address Flashforge's system uses
(`/etc/MAC` on its root partition), so the printer keeps its IP address.

Flashforge's programs normally get the two boards ready, so Kiln does it when
it starts first (`S60ad5m-boards`, before Klipper):

- Toolhead board: its boot loader waits after power-on (115200 baud on
  `/dev/ttyS1`, "Ready"). `ad5m-mcu` sends `A` and gets 0x06, as
  `firmwareExe` does. A board that already runs Klipper gets nothing.
- Main board: restarted with its reset pin (GPIO 205), with BOOT0 (GPIO 206)
  low. `NationsCommand -r`, which zMod runs, does it through the chip's ROM
  boot loader instead.

## Not done

Not tried on a printer: `remove --all`, an update from the web page, a nozzle
over 220 C or a bed over 55 C in a print, Wi-Fi, and the accelerometer. Not at
all: an AD5M Pro and Kiln's own kernel.

## Tests

`python3 tools/test_ad5m_start.py` runs `kiln-start.c`'s choice of the system
through starts that work, crash, hang or lose power.
`python3 tools/test_ad5m_update.py` goes through installs and updates on
folders, with a power cut before every change on the disk.
`python3 tools/test_ad5m_boards.py` and `test_ad5m_mcu.py` run the board step
and `ad5m-mcu` against pretend boards on pseudo-terminals.
`python3 tools/test_ad5m_weight.py KLIPPY` with `KLIPPY` the image's
`/usr/lib/klipper/klippy` (it needs Klipper's extras with Kiln's in them).
