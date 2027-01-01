# FLSUN T1 Pro: hardware

Kiln OS runs on the T1's **Linux board**, in the printer's base: a small
Linux computer that talks to the printer's mainboard over USB. The screen
is a separate panel on the printer's front.

## The Linux board

| Part | What it is | Under Kiln OS |
|---|---|---|
| SoC | Rockchip RV1109 (the dual-core RV1126; FLSun calls it RV1126), 2 x Cortex-A7 | 32-bit armv7 kernel and userland |
| Memory | 1 GiB DDR3 (about 715 MiB for Linux) | DRAM set up by Rockchip's loader (rkbin) |
| PMIC | Rockchip RK809 (RK817 family) | its RTC is the clock |
| Storage | eMMC (FLSun's system), microSD slot | Kiln runs from the microSD card; FLSun's system on the eMMC is left as it is (Kiln adds only the mainboard firmware tool and backups); optionally Kiln goes on the eMMC instead ([emmc-install.md](../flsun/emmc-install.md)) |
| Screen | 480x272 RGB panel | Kiln OS logo at start, then HelixScreen |
| Touch | tlsc6x (FT5x06-compatible, I2C) | works, with the mainline `edt-ft5x06` driver |
| Wi-Fi | AP6212 (BCM43430) or AIC8800D80 (SDIO) | open drivers; open firmware for the AP6212, the AIC8800D80's from the owner ([wifi.md](../flsun/wifi.md)) |
| Ethernet | AX88179B USB adapter on the board's USB hub | works |
| USB | host port on the printer, behind the hub | mainboard, camera |
| Chamber light | Linux GPIO 108 | `LED_ON` / `LED_OFF` ([setup-and-print.md](../flsun/setup-and-print.md#lights)) |
| Buzzer | none | |
| Clock | RK809 RTC; kept in step by NTP | Kiln also restores a saved time at start (whether the RTC keeps time over a power-off: not tested) |
| Debug UART | UART2, 1500000 baud | the kernel console; pads not found yet |

## The mainboard

An **STM32F103** board with FLSun's layout,
on the Linux board's USB through its CH340 serial chip
(`/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0`). Four TMC5160
drivers on software SPI, a hotend relay (PD6), a box fan (PE2), a runout
switch (PE7), the probe (PA3) and an ADXL345 on the board.

- **T1 Pro:** FLSun's MKS Robin Nano bootloader at the start of the flash,
  Klipper from 0x08007000, and a microSD slot on the mainboard from which
  the bootloader installs `Robin_nano35.bin` at power-on. FLSun's stock
  firmware is Klipper v0.10.0-439.
- **T1 (regular):** no bootloader. Not supported: Kiln OS never flashes it.

Kiln works with FLSun's firmware and offers its own (v0.13) with
`kiln-flsun-mcu` ([install.md](../flsun/install.md#before-you-start-the-mainboard-firmware)).

## The card

| Partition | Name | Size | Holds |
|---|---|---|---|
| (before p1) | | | Rockchip's loader (idblock: DDR init + SPL) at 32 KiB |
| p1 | `uboot` | 4 MiB | U-Boot + OP-TEE (FIT) |
| p2 | `misc` | 4 MiB | the slot state, in the sector 1 MiB in |
| p3 | `boot` | 32 MiB | the kernel as written (FIT), the fallback |
| p4 | `KILNLOG` (FAT) | 64 MiB | `boot.scr`, `wifi.conf`, logs, mainboard firmware backups |
| p5 | slot A (ext4) | 1 GiB | system |
| p6 | slot B (ext4) | 1 GiB | system |
| p7 | `KILNDATA` (ext4) | rest of the card | `/data`: `printer_data`, `/data/ad5x` (Kiln's settings), HelixScreen's settings |

p1 to p3 start where they do on the eMMC (8, 12 and 16 MiB). The image
holds only up to slot A; on the first start Kiln fits the partition table
to the card (adding the backup table) and makes `KILNDATA` fill it.

## The boot chain

The RV1109's boot ROM tries the microSD card before the eMMC. Kiln's card
carries its own boot code, all built from source, with no FLSun code:

- **Rockchip's loader** from rkbin (DDR init and SPL), as the stock one;
- **U-Boot** (Rockchip's `next-dev` branch, with two Kiln patches: run
  `boot.scr` from `KILNLOG` first, and keep U-Boot's console in the
  kernel's pstore area) and **OP-TEE** from rkbin;
- **Linux 6.1** (Rockchip's BSP, with Kiln's device tree for the T1 and
  three patches: backlight levels, framebuffer mmap after a DRM grab,
  the RK817 clock output for Wi-Fi), started by the slot's
  `kiln-boot.scr` ([updates.md](../flsun/updates.md#the-boot-script)).

The loaders and U-Boot build reproducibly (`uboot/build.sh`), the kernel
with `kernel/build.sh`. FLSun's U-Boot and kernel are not used; FLSun
published no kernel source for the T1.

Two things this U-Boot does differently from upstream U-Boot, for anyone
writing its scripts: a script image must end its list of part lengths
with `0xffffffff` (`mkscript.py` writes that; an upstream `mkimage`
script runs nothing), and a single quote anywhere outside a comment is a
syntax error that skips the rest of the script.

## FLSun files

None. `vendor-files.txt` is empty, and nothing is copied from the eMMC.
