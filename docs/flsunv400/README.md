# Kiln OS on the FLSUN V400 (experimental)

Proposed device id `flsunv400`, status **experimental**. Kiln OS runs on
the V400's **Speeder Pad** (the touch screen unit, an Allwinner A133
computer) from a **microSD card**; FLSun's system on the pad's eMMC is
never written. It is built in the kiln-os tree, on Kiln OS v1.3.1-rc4,
with the T1 ([bring-up.md](bring-up.md)). Its boot code is a mainline
U-Boot SPL, TF-A and U-Boot, with the DRAM settings read from the pad's
own boot0, and its kernel is mainline Linux 7.3, all built from source.
No file from FLSun's system is used, and nothing is read from the pad's
eMMC ([hardware.md](hardware.md#flsun-files),
[bring-up.md](bring-up.md#the-kernel)); a hash comparison of every file
against the pad's stock system found only shared open-source files.
Unlike the T1 it installs from a USB stick, has no Ethernet port of its
own (a USB adapter works), probes with a level switch that may not be
fitted, keeps its ADXL345 on a USB board of its own, and has a buzzer, an
EAR jack for a speaker and a lit logo.

What works today on one printer (the developer's, with the level switch
not fitted): HelixScreen on the pad's screen with touch and backlight,
Klipper with FLSun's or Kiln's mainboard firmware, Fluidd or Mainsail,
Wi-Fi (NetworkManager, linux-firmware's AP6212 firmware) and USB
Ethernet, a USB camera, Bluetooth, the buzzer and a speaker on the EAR
jack, A/B updates that fall back by themselves, whole prints, power-loss
resume through a real power cut, and the accelerometer once Kiln's
firmware is on its board, flashed in place over USB from an on-screen
prompt ([accelerometer.md](accelerometer.md)). Not tried yet: a long
print (hours), `SHAPER_CALIBRATE`, and going back to stock
([bring-up.md](bring-up.md#what-is-left-for-an-official-build)).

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
  written, tried and kept, the watchdog, and the root agent's `os-update`

The V400's own:

- [hardware.md](hardware.md): the pad, the mainboard, the card layout and
  the boot chain
- [accelerometer.md](accelerometer.md): the ADXL345's USB board, Kiln's
  firmware onto it in place over USB (the on-screen prompt, KILN_ADXL),
  and back
- [bring-up.md](bring-up.md): how the image and the kernel are built,
  and what is still to be done
