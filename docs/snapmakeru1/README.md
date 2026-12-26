# Kiln OS on the Snapmaker U1 (experimental)

Device id `snapmakeru1`, platform `rk3562` (aarch64, Cortex-A53), status
**experimental**: images build and run in a simulator of the printer (its
eMMC, boot slots and five boards emulated, Snapmaker's own updater and
Klipper in it). **Nothing here has run on a real U1 yet**, and no files are
published.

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
from Snapmaker.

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

## Not there yet

- Finding print defects with the camera, as Snapmaker's firmware does.
- The newer main board with a GD32H757: its Klipper config isn't in
  Snapmaker's published source. `u1-mcu` recognizes that board, leaves its
  firmware alone and keeps it switched off, as its pins aren't this config's.
  A `.bin` for Local Update without `gd32h757.bin` is refused by Snapmaker's
  updater on that printer before anything is written.
- Everything only a printer can show: U-Boot with Kiln's kernel, Wi-Fi,
  touch, the camera, the boards' real flashing, print quality.
