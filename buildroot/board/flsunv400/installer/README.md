# Kiln OS USB installer for the FLSUN V400

Puts Kiln OS on an SD card in the Speeder Pad, from a USB stick. No PC
flashing tool is needed, and the pad's own system on the eMMC is not changed:
take the card out and the printer starts its stock system again.

Kiln OS still uses three FLSun files: the 4.9 kernel, its device tree and the
Wi-Fi firmware. They are not in the Kiln image. The installer copies them
from the pad's own eMMC onto the card.

## Use

1. On a FAT32 USB stick, top folder:
   - `update.bin`
   - `flsunv400-sdcard.img.xz` and `flsunv400-sdcard.img.xz.sha256`
2. Switch the printer off. Put a blank SD card (8 GB or more) in the pad's
   slot. **Everything on the card is erased.**
3. Plug in the stick and switch on.
4. The stock system starts and the installer runs. It takes a few minutes.
   When it is done the pad restarts into Kiln OS.

The log is `kiln_install.log` on the stick (and in the stock system's
`gcode_files`, readable from Mainsail/Fluidd). When the installer is done it
renames `update.bin` to `update.bin.done`, so it doesn't run again.

The card must be blank, or at least hold no boot code. If it already holds a
bootable system (for example an older Kiln card), the pad starts that system
instead and the installer does not run.

## Or: write the card on a computer

The same image works without the stick. Write `flsunv400-sdcard.img.xz`
to the card with Raspberry Pi Imager, balenaEtcher or `dd`, put it in the
pad and switch on. The pad's eMMC must still hold FLSun's stock system (or
DeltaKit on it), as for the stick.

On the first start:
1. U-Boot (`boot.cmd`) finds no `flsun/` on the card and copies the same
   FLSun files from the eMMC itself: the kernel from the `boot` partition
   (Android header), the `dtb` item of the boot package at 12 MiB, and the
   Wi-Fi firmware from `/lib/firmware` on the eMMC's `rootfs` (`ext4load`).
   The eMMC is only read.
2. `S00kiln-card` sees the image's flag file `kiln-card-fit` on `KILNBOOT`,
   fits the partition table to the card (`card-gpt.py`, as the installer
   does), clears the start of the data partition and restarts once.
3. `S00kiln-data` makes `KILNDATA` on the second start.

On a card the stick wrote, the table already fits: `S00kiln-card` only
removes the flag. Tested 2026-12-19 (v13): the files U-Boot copied are
byte-identical to the installer's.

## How it works

FLSun's stock system runs `/sbin/cfgguard` as root at every boot. If a USB
stick holds `update.bin`, cfgguard unpacks it and runs `tmpdat/update.sh`.
`update.bin` is a gzipped tar of [`update.sh`](update.sh),
[`flsun-extract.py`](flsun-extract.py) and [`card-gpt.py`](card-gpt.py).
[`build.sh`](build.sh) makes it.

The installer:
1. checks the image (its `.sha256`), that the stock system runs from the eMMC
   and that the card is big enough;
2. reads the kernel (eMMC partition `boot`), the device tree (the boot
   package at 12 MiB) and `/lib/firmware/fw_bcm43438a1.bin` + `nvram.txt`.
   The eMMC is only read;
3. fits the partition table to the card (`card-gpt.py`: the data partition
   runs to the card's end), writes the image and reads it back, holding back
   the boot code at 8 KiB so that a card that fails part way never boots;
4. makes the data file system (`KILNDATA`, ext4) and copies the FLSun files
   to `flsun/` on the card's first partition (`KILNBOOT`);
5. writes the boot code and restarts.

At boot, U-Boot loads `flsun/Image` and `flsun/sun50iw10p1.dtb`
(`board/flsunv400/kiln-boot.cmd`, which also caps the SD slot at 50 MHz). Kiln's
`S02kiln-flsun` copies the Wi-Fi firmware into `/lib/firmware`.

## Card layout and updates

| Partition | Name | Size | Holds |
| --- | --- | --- | --- |
| p1 | `KILNBOOT` (vfat) | 64 MiB | `boot.scr`, `flsun/`, `kiln-slot.txt`, `kiln-kernel.txt` |
| p9 | `KILNLOG` (vfat) | 128 MiB | Kiln's logs |
| p5 | slot A (ext4) | 1 GiB | rootfs |
| p6 | slot B (ext4) | 1 GiB | rootfs |
| p8 | `KILNDATA` (ext4) | rest of the card | `/data`, `printer_data` |

p2, p3, p4 and p7 are 1 MiB placeholders, so the partition numbers match the
ones FLSun's kernel expects.

`kiln-v400-update` (on the pad) writes a new rootfs into the slot that isn't
running, reads it back and asks U-Boot to try it. `S99kiln-slot` keeps the
new slot once start-up finishes. If the new slot fails to start twice, U-Boot
goes back to the old one (`panic=10` restarts after a kernel panic).
`kiln-v400-update` (or `os-update`) writes a build's `flsunv400-system.ext4.xz` into the other slot.

Starting takes two U-Boot scripts (since v19):

- `boot.scr` on p1 (`board/flsunv400/boot.cmd`) copies the FLSun files on a new card,
  chooses the slot and the kernel (`kiln-slot.txt`, `kiln-kernel.txt`: a new
  one is tried twice), then runs the chosen slot's own script. Updates never
  touch p1: `kiln-v400-bootscript install` puts a newer `boot.scr` there and
  keeps the old one as `boot/boot.scr`, which U-Boot runs if `boot.scr`
  fails. `S99kiln-slot` says when a release brings a newer one.
- `/boot/kiln-boot.scr` in each slot (`board/flsunv400/kiln-boot.cmd`) starts that
  slot's kernel (FLSun's, or the mainline one in the slot's `/boot`). It
  comes with the rootfs, so an update tries it along with the rest. A slot
  without one (v18 and older) is started by `boot.scr` itself.

While a slot or a kernel is on trial, the SoC watchdog guards the start:
`kiln-boot.scr` arms it (16 s, whole-system reset), `S00kiln-boot-wdt`
keeps it alive until start-up finishes (at most 10 minutes) and
`S99kiln-slot` switches it off. A trial start that hangs is reset and counts
as a failed start. The SPL and U-Boot (the boot code at 8 KiB) are only
written by this installer.

## Test without a stick

Over SSH on the stock system, with the files in a folder:

```sh
KILN_STICK=/home/pi/kiln-test KILN_NO_REBOOT=1 bash update.sh
```
