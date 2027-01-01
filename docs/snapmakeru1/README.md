# Kiln OS on the Snapmaker U1 (experimental)

Device id `snapmakeru1`, platform `rk3562` (aarch64, Cortex-A53), status
**experimental**: images build and run in a simulator of the printer (its
eMMC, boot slots and five boards emulated, Snapmaker's own updater and
Klipper in it), and on one real U1 since 2026-12-27 (main board with the
STM32, firmware 2.x in the other slot): see
[Tested on a printer](#tested-on-a-printer). From v1.3.1 on, a release has
an install kit and an update file for it when its notes say so.

- [install.md](install.md): installing it from Snapmaker's firmware, step by
  step, and going back
- [device.md](device.md): the device profile (generated from
  `buildroot/board/snapmakeru1/device.toml`)
- [hardware.md](hardware.md): the board, its MCUs and pins, and where each
  fact comes from
- [updates.md](updates.md): how Kiln OS shares the printer with Snapmaker's
  system, the boot picker, updates, the boards' firmware and the way back to
  stock

## What it is

| Part | From |
|---|---|
| Kernel | Rockchip's `develop-6.1`, `buildroot/board/snapmakeru1/linux/` |
| Klipper | Snapmaker's `u1-klipper` 2.2.0 (GPLv3), built from source, with Kiln's extras |
| The boards' firmware | the same source, Snapmaker's own configs in it (`lava/`) |
| Boot loader, U-Boot | the printer's own, never written by a Kiln OS file |
| Screen | HelixScreen, 480x320 |

Nothing of Snapmaker's closed software is in the image. The first install is
a firmware file in Snapmaker's format, for the printer's own Local Update;
the parts of it that are Snapmaker's come from the file the owner downloaded
from Snapmaker (`tools/u1bin.py` in the install kit, [install.md](install.md)).

## The camera

The case camera (GC2053) is the first camera in Fluidd and on the screen, a
USB camera the second. `/data/ad5x/camera.conf` sets both, as on the other
printers.

Its picture goes through Rockchip's image processor, which needs a program to
set exposure and color. That program, its library and Snapmaker's tuning for
this camera are closed files, so they are not in Kiln OS: `S63u1-camera`
copies them once from Snapmaker's system in the printer's other slot, and only
versions listed in `buildroot/board/snapmakeru1/vendor-files.txt`. Without
them the picture is dark and the colors are wrong; `/var/log/messages` says so
(`u1-camera`).

Timelapses are the timelapse plugin's. G-code made for Snapmaker's firmware
has `TIMELAPSE_START` and `TIMELAPSE_STOP`: they do nothing here.

## Flow calibration

Snapmaker's flow calibration (the print option, `FLOW_CALIBRATE`) measures the
head and hands the numbers to `flow_calc_server`, which works out the K. That
program is closed and not in Snapmaker's GPL source, so it is not in Kiln OS:
`S60u1-flow-calc` copies it once from Snapmaker's system in the other slot, as
the camera's files (`vendor-files.txt`), and runs it. Without it the
calibration is skipped and each head keeps its saved K; `/var/log/messages`
says so (`u1-flow-calc`).

## The tag readers

The heads' RFID readers read Snapmaker's own tags, as with its firmware. A
plugin that reads other tags (LaneTag for Klipper) can have the two reader
chips instead. In `printer.cfg`:

```ini
[fm175xx_reader]
enabled: False
```

Klipper then leaves the chips and their pins alone. When it wants a slot read,
`filament_detect`'s `state` for it is 1, until the plugin answers with
`filament_detect/set` on Klipper's API socket:

```json
{"channel": 0, "info": {"CARD_UID": [4, 17, 34], "CARD_TYPE": "NTAG", "VENDOR": "Generic",
 "MAIN_TYPE": "PLA", "SUB_TYPE": "Basic", "ALPHA": 255, "RGB_1": 16711680,
 "HOTEND_MIN_TEMP": 190, "HOTEND_MAX_TEMP": 220, "BED_TEMP": 60}}
```

Up to `RGB_5` for a spool of several colors, with `MULTI_MODE`; `SKU` is
Snapmaker's. Without a filament (only the card, or no `info`: no tag) the slot
keeps the filament it has. An unknown field or a value of the wrong kind is
refused.

## Tested on a printer

One U1, 2026-12-27 to 2026-12-29, Snapmaker's firmware 2.x kept in the
other slot:

| Test | Result |
|---|---|
| First install: the `.bin` with Snapmaker's Local Update | starts; screen, touch, Wi-Fi settings, Klipper with the five boards, the camera |
| Home, heat, pick up and park each head, load and unload | works |
| Prints: one color, two colors on three heads, flow calibration, bed leveling (10x10 mesh) | complete |
| Pause and resume | parks the head at the back and cools the nozzle; resume reheats and prints on |
| Filament run-out mid-print | pauses at once; auto replenish refuses heads with another filament, as stock |
| Power cut mid-print | Klipper ready about 50 s later, same system, data partition clean |
| Update with `u1-update`, and with the Update button in Fluidd (a test release on the LAN) | installed, started on trial, confirmed; a new kernel goes to the boot partition once |
| Update whose Klipper never starts | back to the system before after 300 s, by itself |
| Recovery copy | slot A's system partition equals the confirmed system, two minutes after its second start |
| Start from a USB stick (`kiln-rescue.squashfs`) | starts from the stick, the eMMC unchanged; without the stick the system before |
| Return to Snapmaker firmware (screen) | Snapmaker's system in the other slot starts, with its changes; the `.bin` brings Kiln OS back |
| `SHAPER_CALIBRATE` | measures and saves (`snapmaker/input_shaper.json`), after the backport of mainline's Python 3.14 fix |
| The heads' offset calibration, plate off | all four heads probed and saved; offsets within 0.06 mm of the last calibration |

Not tested on a printer: `u1-mcu flash` (Kiln OS writing the boards'
firmware; the `.bin`'s own updater did it in the tests), the main board with
the GD32H757.

## Not there yet

- Finding print defects with the camera, as Snapmaker's firmware does.
- The newer main board with a GD32H757: its Klipper config isn't in
  Snapmaker's published source. `u1-mcu` keeps a main board switched off
  unless it knows it, and leaves its firmware alone: that one, one with
  another USB id, or none on USB, as their pins may not be this config's.
  A `.bin` for Local Update without `gd32h757.bin` is refused by Snapmaker's
  updater on that printer before anything is written.
- Kiln OS writing the boards' firmware itself (`u1-mcu flash`) on a
  printer: only in the simulator so far.
