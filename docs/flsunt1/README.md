# Kiln OS on the FLSUN T1 Pro (experimental)

Proposed device id `flsunt1`, status **experimental**. Kiln OS runs on
the T1's **Linux board** (a Rockchip RV1109 computer inside the printer's
base) from a **microSD card**; FLSun's system on the board's eMMC is not
written. Optionally, Kiln can be installed on the eMMC instead, after a
full backup of it ([emmc-install.md](../flsun/emmc-install.md)). The T1 needs no files from FLSun at all: its boot code
(Rockchip's U-Boot and loaders), Linux 6.1 kernel and Wi-Fi are built
from source, and `vendor-files.txt` is empty. Unlike the V400 it has
built-in Ethernet, a probe built into the effector, a hotend relay, a box
fan, a runout sensor and a chamber light on the Linux board, and no
buzzer. What works today on one printer (the developer's T1 Pro):
HelixScreen on the printer's screen with touch, Klipper ready with the
stock mainboard, prints with Kiln OS's macros, Fluidd or Mainsail, Wi-Fi
and the built-in Ethernet, a USB camera, the chamber light, A/B updates
that fall back by themselves.

Shared with the V400 ([FLSun deltas](../flsun/README.md)):

- [install.md](../flsun/install.md): **the user guide**: who it is for,
  what you need, writing the card, the first start, and what was tested
- [return-to-stock.md](../flsun/return-to-stock.md): going back to
  FLSun's system (take the card out)
- [wifi.md](../flsun/wifi.md): Wi-Fi and wired networks
- [setup-and-print.md](../flsun/setup-and-print.md): calibration and the
  mesh, the print macros, the light, the relay and the runout sensor
- [updates.md](../flsun/updates.md): the A/B slots, how an update is
  written, tried and kept, the watchdog, and the root agent's `os-update`

The T1's own:

- [hardware.md](hardware.md): the Linux board, the mainboard, the card
  layout and the boot chain
- [bring-up.md](bring-up.md): how the image is built and what is still
  to be done
