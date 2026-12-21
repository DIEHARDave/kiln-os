# Kiln OS on the FLSUN V400 (experimental)

Proposed device id `flsunv400`, status **experimental**. Kiln OS runs on
the V400's **Speeder Pad** (the touch screen unit, an Allwinner A133
computer) from a **microSD card**; FLSun's system on the pad's eMMC is
never written. The V400's build is still based on Kiln OS v1.2.2 and
built outside the kiln-os tree ([bring-up.md](bring-up.md)). Its boot code
is a mainline U-Boot SPL, TF-A and U-Boot, with the DRAM settings read
from the pad's own boot0; it still uses four files copied from the pad's
eMMC at install (FLSun's Linux 4.9 kernel and device tree, the Wi-Fi
firmware and its `nvram.txt`), and has a mainline Linux 7.3 kernel as an
option ([hardware.md](hardware.md#flsun-files),
[bring-up.md](bring-up.md#mainline-kernel)). Unlike the T1 it installs
from a USB stick, has no Ethernet port of its own (a USB adapter works),
probes with a level switch that may not be fitted, and has a buzzer, an
EAR jack for a speaker and a lit logo. What works today on one printer
(the developer's, with the level switch not fitted): HelixScreen on the
pad's screen with touch, Klipper ready with the stock mainboard, Fluidd or
Mainsail, Wi-Fi and USB Ethernet, a USB camera, the pad's buzzer and a
speaker in its EAR jack, A/B updates that fall back by themselves. A whole
print is not tested yet.

Shared with the T1 ([FLSun deltas](../flsun/README.md)):

- [install.md](../flsun/install.md): **the user guide**: who it is for,
  what you need, installing from a USB stick (or writing the card on a
  computer), the first start, and what was tested
- [return-to-stock.md](../flsun/return-to-stock.md): going back to
  FLSun's system (take the card out)
- [wifi.md](../flsun/wifi.md): Wi-Fi and wired networks
- [setup-and-print.md](../flsun/setup-and-print.md): the probe guard,
  delta calibration and the mesh, the print macros, the lights and
  sound
- [updates.md](../flsun/updates.md): the A/B slots, how an update is
  written, tried and kept, the watchdog, choosing the kernel, and the
  root agent's `os-update`

The V400's own:

- [hardware.md](hardware.md): the pad, the mainboard, the card layout, the
  boot chain and the FLSun files Kiln still uses
- [bring-up.md](bring-up.md): how the image is built today, the mainline
  kernel and what is still to be done
