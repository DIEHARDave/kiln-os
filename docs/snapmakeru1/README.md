# Kiln OS on the Snapmaker U1 (experimental)

Device id `snapmakeru1`, platform `rk3562` (aarch64, Cortex-A53), status
**experimental**. The port runs in a simulator of the printer (its eMMC,
boot slots and five boards emulated, Snapmaker's own updater and Klipper in
it), and on one real U1 since 2026-12-27. No files are published.

This part of the port is the kernel, the device tree and the boot picker.
Klipper, the screen, the boards' firmware, updates and the way back to
Snapmaker's firmware follow.

- [device.md](device.md): the device profile (generated from
  `buildroot/board/snapmakeru1/device.toml`)
- [hardware.md](hardware.md): the board, its MCUs and pins, and where each
  fact comes from
- [updates.md](updates.md): how Kiln OS shares the printer with Snapmaker's
  system, and the boot picker

## What it is

| Part | From |
|---|---|
| Kernel | Rockchip's `develop-6.1`, `buildroot/board/snapmakeru1/linux/` |
| Boot loader, U-Boot | the printer's own, never written by a Kiln OS file |

Nothing of Snapmaker's closed software is in the image.
