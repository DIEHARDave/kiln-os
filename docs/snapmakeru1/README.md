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

## Not there yet

- The built-in camera (GC2053 on MIPI): it needs Rockchip's image processor.
  A USB camera works as on the other printers.
- The newer main board with a GD32H757: its Klipper config isn't in
  Snapmaker's published source. `u1-mcu` recognizes that board and leaves it
  alone.
- Everything only a printer can show: U-Boot with Kiln's kernel, Wi-Fi,
  touch, the boards' real flashing, print quality.
