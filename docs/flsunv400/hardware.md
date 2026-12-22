# FLSUN V400: hardware

Kiln OS runs on the **Speeder Pad**, the V400's touch screen unit. The
pad is a small Linux computer that talks to the printer's mainboard over
USB.

## The pad

| Part | What it is | Under Kiln OS |
|---|---|---|
| SoC | Allwinner A133 (sun50iw10), 4 x Cortex-A53 | 32-bit armv7 userland, 64-bit kernel |
| Memory | 1 GiB DDR4 | DRAM set up by Kiln's SPL with the pad's own boot0 settings |
| PMIC | X-Powers AXP806 | DCDC-D (DDR4 supply) at 1.2 V, as FLSun's boot0 |
| Storage | eMMC (FLSun's system), microSD slot | Kiln runs from the microSD card at 50 MHz; the eMMC is only read |
| Screen | 1024x600 panel | Kiln OS logo at start, then HelixScreen |
| Touch | Goodix GT911 (I2C) | works |
| Wi-Fi | BCM43438 (SDIO) | works, with FLSun's firmware file ([wifi.md](../flsun/wifi.md)) |
| Ethernet | an on-board RTL8152 with no jack fitted (`eth0`) | a USB adapter works: on FLSun's kernel only RTL8152 ([wifi.md](../flsun/wifi.md#wired)) |
| USB | host ports behind an on-board hub | mainboard, camera, Ethernet |
| Buzzer | active buzzer on PL11 | one of the two sound outputs: `M300`, `BEEP`, print event sounds ([setup-and-print.md](../flsun/setup-and-print.md#sound)) |
| Audio | A133 codec (card `audiocodec` under FLSun's kernel), its amplifier (enabled by PH7) to the EAR jack | a speaker in the EAR jack is the other output (`SOUND_SETUP OUTPUT=codec`); FLSun's kernel only, mainline has no driver for it |
| Clock | A133 RTC, no battery | keeps time over a restart, not over power-off; Kiln restores a saved time at start, then NTP |

## The mainboard

The stock V400 mainboard is an **MKS Robin Nano V2** (STM32F103, 72 MHz),
on the pad's USB through its CH341 serial chip at 250000 baud. The CH341
has no unique serial number, so Kiln names the mainboard by its USB port
(`/dev/serial/by-path/...-usb-0:1.4:1.0-port0`, FLSun's value), which
another USB-serial device can't take.

Its layout is the T1 Pro's: FLSun's MKS Robin Nano bootloader at the
start of the flash, Klipper from 0x08007000, and a microSD slot on the
mainboard from which the bootloader installs `Robin_nano35.bin` at power-on.
FLSun's stock firmware (Klipper v0.10.0-439) is byte for byte the T1
Pro's. Kiln works with it, and ships `kiln-flsun-mcu` (shared with the T1) to offer its
own firmware (v0.13)
([install.md](../flsun/install.md#before-you-start-the-mainboard-firmware)).

Pins Kiln's config uses beyond the motion system: light strip PE12, lit
logo PD11, level switch (probe) PA11 (inverted).

## The card

| Partition | Name | Size | Holds |
|---|---|---|---|
| (before p1) | | | SPL, TF-A and U-Boot at 8 KiB |
| p1 | `KILNBOOT` (FAT) | 64 MiB | `boot.scr`, `flsun/`, `kiln-slot.txt`, `kiln-kernel.txt` |
| p5 | slot A (ext4) | 1 GiB | system |
| p6 | slot B (ext4) | 1 GiB | system |
| p8 | `KILNDATA` (ext4) | rest of the card | `/data`, `printer_data` |
| p9 | `KILNLOG` (FAT) | 128 MiB | saved Wi-Fi, Klipper's and Moonraker's logs |

p2, p3, p4 and p7 are 1 MiB placeholders, so the partition numbers are
the ones FLSun's kernel expects. On the first start Kiln makes `KILNDATA`
fill the card.

## The boot chain

The A133's boot ROM tries the microSD card before the eMMC. Kiln's card
starts with its own boot code, built from source, with no FLSun boot code
on it:

- **U-Boot SPL** (mainline U-Boot with Kiln's patches for the pad): sets
  the AXP806 and the DDR4 the way FLSun's boot0 does, read from the pad's
  own boot0;
- **TF-A** (mainline, BL31);
- **U-Boot**, which runs `boot.scr` from `KILNBOOT`
  ([updates.md](../flsun/updates.md#the-boot-script)).

The default kernel is FLSun's Linux 4.9 with its own device tree, which
U-Boot patches at boot (the card at 50 MHz, the eMMC hidden from it). A
mainline Linux 7.3 kernel is in each slot as an option
([bring-up.md](bring-up.md#mainline-kernel)).

## FLSun files

Kiln still needs four files from FLSun's system. They are never put in a
repository, an image or a download: the USB installer (or, on a card
written on a computer, the first start of `boot.scr`) copies them from the
pad's own eMMC into `flsun/` on `KILNBOOT`. The eMMC is only read.

| File | Where it comes from | What for |
|---|---|---|
| `Image` | the kernel in the eMMC partition `boot` | FLSun's 4.9 kernel, the default kernel |
| `sun50iw10p1.dtb` | the `dtb` item of the boot package at 12 MiB of the eMMC | its device tree |
| `fw_bcm43438a1.bin` | `/lib/firmware` on FLSun's rootfs | Wi-Fi firmware (4.9 kernel) |
| `nvram.txt` | `/lib/firmware` on FLSun's rootfs | the Wi-Fi module's board settings (both kernels) |

`vendor-files.txt` in the board folder lists them with the SHA-256 of the
files Kiln was tested with. The USB installer stops when the pad's files
differ (`kiln-vendor-any` on the stick installs anyway), and at each start
Kiln writes a warning to the console and the kernel log when the files
on the card differ.
