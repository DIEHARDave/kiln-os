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
| Storage | eMMC (FLSun's system), microSD slot | Kiln runs from the microSD card at 50 MHz; Kiln doesn't read or write the eMMC |
| Screen | 1024x600 panel, PWM backlight | Kiln OS logo at start, then HelixScreen |
| Touch | Goodix GT911 (I2C) | works |
| Wi-Fi | AP6212 module: BCM43430 (SDIO) | linux-firmware's firmware and the AP6212's NVRAM, no FLSun file; being tested ([wifi.md](../flsun/wifi.md)) |
| Bluetooth | the AP6212's BCM43430A1 on `uart1`; its 32 kHz low-power clock is the RTC's 32k output (from the 32.768 kHz crystal) | works: the kernel's RTC driver feeds that clock from the crystal (kernel patches 0022-0026) |
| Ethernet | an on-board RTL8152 with no jack fitted (`eth0`) | a USB adapter works; not an RTL8152 one ([wifi.md](../flsun/wifi.md#wired)) |
| USB | host ports behind an on-board hub | mainboard, camera, Ethernet |
| Buzzer | active buzzer on PL11 (R_PIO: `gpiochip1`, line 11) | the sound output: `M300`, `BEEP`, print event sounds ([setup-and-print.md](../flsun/setup-and-print.md#sound)) |
| Audio | A133 codec, its amplifier (enabled by PH7) to the EAR jack | works: card `Codec` (kernel patches 0017-0021); quiet at full gain on its own ([sound.md](../sound.md#the-flsun-v400)) |
| Clock | A133 RTC, no battery | keeps time over a restart, not over power-off; Kiln restores a saved time at start, then NTP |

## The mainboard

The stock V400 mainboard is an **MKS Robin Nano V2** (STM32F103, 72 MHz),
on the pad's USB through its CH341 serial chip at 250000 baud. The CH341
has no serial number; Kiln names the mainboard by its USB id
(`/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0`, as on the T1), so it
works in any of the pad's USB ports. A second CH341 on the pad (a PN532
reader, say) would make that name ambiguous; then use the
`/dev/serial/by-path/` name of the mainboard's port in `local.cfg`.

Its layout is the T1 Pro's: FLSun's MKS Robin Nano bootloader at the
start of the flash, Klipper from 0x08007000, and a microSD slot on the
mainboard from which the bootloader installs `Robin_nano35.bin` at power-on.
FLSun's stock firmware (Klipper v0.10.0-439) is byte for byte the T1
Pro's. Kiln works with it, and ships `kiln-flsun-mcu` (shared with the T1) to offer its
own firmware (v0.13)
([install.md](../flsun/install.md#before-you-start-the-mainboard-firmware)).

Pins Kiln's config uses beyond the motion system: light strip PE12, lit
logo PD11, level switch (probe) PA11 (inverted).

The ADXL345 is not on the mainboard but on a USB board of its own, with
FLSun's Klipper v0.10 on it. Kiln OS flashes its own firmware onto that
board in place, over USB ([accelerometer.md](accelerometer.md)).

## The card

| Partition | Name | Size | Holds |
|---|---|---|---|
| (before p1) | | | SPL, TF-A and U-Boot at 8 KiB |
| p1 | `KILNBOOT` (FAT) | 64 MiB | `boot.scr`, `kiln-slot.txt` |
| p5 | slot A (ext4) | 1 GiB | system |
| p6 | slot B (ext4) | 1 GiB | system |
| p8 | `KILNDATA` (ext4) | rest of the card | `/data`, `printer_data` |
| p9 | `KILNLOG` (FAT) | 128 MiB | the health log, the mainboard firmware's backups and logs |

p2, p3, p4 and p7 are 1 MiB placeholders, so the partition numbers are
the ones FLSun's kernel expected (kept so that existing cards stay
valid). On the first start Kiln makes `KILNDATA` fill the card.

A card from before boot script 3 also has `flsun/` and `kiln-kernel.txt`
on `KILNBOOT` (FLSun's kernel and the kernel choice). Once the card's
`boot.scr` is version 3 or newer (`kiln-v400-bootscript install`),
`S99kiln-slot` removes them at the next start.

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

`boot.scr` hands over to the slot's `/boot/kiln-boot.scr`, which starts
the slot's kernel: mainline Linux 7.3 (release `7.3.0-kiln-v400`) with
the pad's device tree (`sun50i-a133-flsun-speeder-pad.dtb`), built from
source with the system, so each slot carries its own and an update
changes both together ([bring-up.md](bring-up.md#the-kernel)). There is
no other kernel to choose.

## FLSun files

None. `vendor-files.txt` in the board folder is empty, as on the T1: the
boot code, the kernel and its device tree are built from source, and the
Wi-Fi firmware and the AP6212 module's NVRAM come from linux-firmware.
Nothing is copied from the pad's eMMC.

The Wi-Fi NVRAM is linux-firmware's `brcmfmac43430-sdio.AP6212.txt`,
linked as `brcmfmac43430-sdio.flsun,speeder-pad.txt` (the name `brcmfmac`
looks for on this board). Against FLSun's `nvram.txt` it differs only in
the TX power and PA calibration values; the chip, the 26 MHz crystal and
the board flags are the same.

## USB Ethernet and the RTL8152

A Realtek RTL8152 adapter (`0bda:8152`, "USB 10/100 LAN") is not
recommended. Under mainline it wedges the pad's USB host controller
(EHCI): the mainboard, the camera and the network stop together. The
kernel re-probes the controller when that happens (patch 0016), and
`kiln-net-watchdog` resets an adapter that stops sending, but these are a
safety net: use an RTL8153 or an ASIX (AX88179) adapter
([wifi.md](../flsun/wifi.md#wired)).
