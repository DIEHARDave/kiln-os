# Kiln OS on FLSun's deltas (experimental)

Kiln OS runs on two FLSun delta printers, the **T1 / T1 Pro** and the
**V400**, from a **microSD card**. FLSun's own system on the printer's
eMMC is left as it is (on the T1 Kiln only adds its mainboard firmware
tool and backups there; on the V400 it never writes the eMMC): take the
card out and the printer starts FLSun's system again.

Both printers have the same kind of mainboard (an STM32F103 board with
FLSun's Klipper v0.10 firmware and a microSD slot of its own), and Kiln
OS's print behavior on them is shared. They differ in the computer Kiln
runs on, the network, the probe, the lights and the buzzer. The pages
here cover both printers and say where they differ; each printer's own
folder has its hardware and its build notes.

## The printers

| Printer | Device id (proposed) | Status | Kiln runs on | Printer page |
|---|---|---|---|---|
| FLSUN T1 / T1 Pro | `flsunt1` | **experimental**, built in the kiln-os tree | the Linux board (Rockchip RV1109) in the printer's base | [flsunt1/](../flsunt1/README.md) |
| FLSUN V400 | `flsunv400` | **experimental**, still built outside the kiln-os tree on Kiln OS v1.2.2 | the Speeder Pad (Allwinner A133), the touch screen unit | [flsunv400/](../flsunv400/README.md) |

Other FLSun printers (the S1, S1 Pro and SR) are not supported yet.

## The pages

Shared by both printers:

- [install.md](install.md): **the user guide**: who it is for, what you
  need, writing the card (or, on the V400, installing from a USB stick),
  the first start, and what was tested
- [return-to-stock.md](return-to-stock.md): going back to FLSun's system
  (take the card out)
- [wifi.md](wifi.md): Wi-Fi and wired networks
- [setup-and-print.md](setup-and-print.md): the config layers, the probe
  (and the V400's probe guard), calibration and the mesh, the print
  macros, the lights, the buzzer, the T1's relay and runout sensor
- [updates.md](updates.md): the A/B slots, how an update is written,
  tried and kept, the watchdog, choosing the kernel (V400), and the root
  agent's `os-update`

Each printer's own:

- T1: [hardware.md](../flsunt1/hardware.md) (the Linux board, the
  mainboard, the card layout and the boot chain) and
  [bring-up.md](../flsunt1/bring-up.md) (how the image is built and what
  is still to be done)
- V400: [hardware.md](../flsunv400/hardware.md) (the pad, the mainboard,
  the card layout, the boot chain and the FLSun files Kiln still uses)
  and [bring-up.md](../flsunv400/bring-up.md) (how the image is built
  today, the mainline kernel and what is still to be done)

## Where it comes from

The userland is Kiln OS's: Buildroot, armv7 glibc, Klipper, Moonraker
with Kiln's patches, Kiln's HelixScreen, Fluidd and Mainsail,
`kiln-system`.

- **On the T1:** built at `buildroot/PINS`' commit on the `rv1126`
  platform from `configs/flsunt1_defconfig`
  ([bring-up.md](../flsunt1/bring-up.md)).
- **On the V400:** built the way the T1 SD-card build is (Buildroot
  2026.02.3). It is still based on Kiln OS v1.2.2 and built outside the
  kiln-os tree; moving it onto current `development` is the next step
  ([bring-up.md](../flsunv400/bring-up.md)).

The printer side comes from DeltaKit's config for each printer (FLSun's
stock `printer.cfg`; on the T1 with the DeltaKit fixes, on the V400 from
Speeder Pad image V1.4), with Kiln OS's macros in place of FLSun's
([setup-and-print.md](setup-and-print.md)).

The boot side is open on both, with two U-Boot scripts for the A/B slots
([updates.md](updates.md)):

- **On the T1:** Rockchip's U-Boot and loaders built from source, and
  Rockchip's Linux 6.1 kernel with a device tree for the T1
  ([hardware.md](../flsunt1/hardware.md)).
- **On the V400:** a mainline U-Boot SPL, TF-A and U-Boot on the card (no
  FLSun boot code), with the DRAM settings read from the pad's own boot0;
  its U-Boot scripts also choose the kernel
  ([hardware.md](../flsunv400/hardware.md)).

## What Kiln still takes from FLSun

| Printer | FLSun files Kiln uses |
|---|---|
| T1 | **None.** `vendor-files.txt` is empty: no FLSun kernel, boot code or firmware file is on the card or copied from the eMMC. Its boot code, kernel and Wi-Fi are built from source. |
| V400 | **Four files**, copied from the printer's own eMMC by the installer and never put in an image or a download ([hardware.md](../flsunv400/hardware.md#flsun-files)): FLSun's Linux 4.9 kernel and its device tree (the default kernel), and the Wi-Fi firmware and its `nvram.txt`. A mainline Linux 7.3 kernel is in the image as an option; it is not ready to be the default yet ([bring-up.md](../flsunv400/bring-up.md#mainline-kernel)). |

On both, FLSun's mainboard firmware stays on the mainboard until you
choose to replace it
([install.md](install.md#before-you-start-the-mainboard-firmware)).
