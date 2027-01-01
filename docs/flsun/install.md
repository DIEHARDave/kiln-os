# Installing Kiln OS on FLSun's deltas (T1, V400) (experimental)

Kiln OS goes on a **microSD card**: on the T1 in the slot of its **Linux
board** (in the printer's base), on the V400 in the **Speeder Pad**.
FLSun's system on the eMMC stays as it is. On the T1, Kiln changes nothing
of it and needs nothing from it; it only adds the mainboard firmware tool
and its backups there. On the V400, Kiln neither reads nor writes it:
FLSun's system there only runs the USB stick installer.
To go back, switch off and take the card out
([return-to-stock.md](return-to-stock.md)). On the T1, Kiln can later be
moved from the card to the eMMC ([emmc-install.md](emmc-install.md),
optional).

> **Who this is for.**
>
> - An **FLSUN T1 Pro** with its stock Linux board, screen and
>   mainboard (an STM32F103 board with a microSD slot of its own). The
>   eMMC may hold FLSun's system or DeltaKit.
> - An **FLSUN V400** with its stock **Speeder Pad** and its stock
>   mainboard, the **MKS Robin Nano V2** (STM32F103). For the USB stick
>   install the pad's eMMC must still hold FLSun's system (DeltaKit on it
>   is fine): it runs the installer.
>
> **Who this is not for.** The regular **T1**: its mainboard has no
> bootloader and Kiln OS was never tried on it. It is not supported, and
> Kiln OS never flashes its mainboard. Other FLSun printers: the S1, S1 Pro and SR
> have other boards, screens, tower drivers or builds and are not
> supported yet. The T1 Pro and the V400 each have their own build and image;
> use the one for your printer. A V400 with another mainboard: the
> GD32F303 "Nano V2.1" clone, an MKS Nano V3 or a BTT SKR 3 have other
> pins, and Kiln's config would drive the wrong ones.
>
> **Experimental.** Kiln OS runs on one T1 Pro and one V400, their
> developer's. Don't use it on a printer you rely on.

## What was tested

Each step below ends with one of these lines. They are meant literally.

| Line | Means |
|---|---|
| tested on one printer | done on the developer's T1 Pro or V400; the line says which |
| not tested yet | written from how it is built; nobody has done it |

## Before you start: the mainboard firmware

Nothing to do first. Kiln works with FLSun's own mainboard firmware
(Klipper v0.10) on both printers. The V400's mainboard has the same layout
as the T1 Pro's and the same stock firmware
([V400 hardware](../flsunv400/hardware.md#the-mainboard)).

What FLSun's firmware lacks differs in what it costs each printer:

- **On the T1:** its ADXL345 accelerometer is on the mainboard, and
  FLSun's firmware can't drive it under Kiln's Klipper. On FLSun's
  firmware Kiln leaves the accelerometer and `TEST_RESONANCES` out of the
  config; everything else works. Kiln's own firmware (v0.13) brings them
  back. What else FLSun's firmware lacks (load cells, eddy-current
  probes, Klipper's finer hardware PWM) Kiln's T1 config doesn't use.
- **On the V400:** FLSun's firmware lacks newer sensor drivers on the
  mainboard (load cells, eddy-current probes, accelerometers other than
  the ADXL345) and Klipper's finer hardware PWM. Kiln's V400 config uses
  none of them: it configures on FLSun's firmware without an error. The
  V400's ADXL345 is on its own USB board with its own firmware, not on
  the mainboard.

At start on FLSun's firmware, the screen (and Fluidd or Mainsail) asks
whether to flash Kiln's mainboard firmware:

- **Keep stock**: carry on. The question doesn't come at start again
  until a Kiln OS update ships another mainboard firmware (the choice is
  kept in `printer_data/.kiln-mcu-keep`). The `KILN_MCU` macro, also in
  the screen's macro list, asks again. `AUTOFLASH=no` in
  `/data/ad5x/t1-mcu.conf` stops the question at start altogether.
- **Flash** (the T1): the touchscreen shows the flash's progress (the
  screen's program is stopped meanwhile); the log is
  `/kiln/mcu-flash.out`. Kiln first reads a backup of the whole mainboard
  flash (about 10 minutes), kept in `/kiln/mcu-backup` and also copied to
  the eMMC. The backup is the only way back to FLSun's firmware. A backup
  of the same board (its chip ID) and firmware on a USB stick, in
  `kiln-factory/mcu-backup/` or a USB installer's settings backup, is
  taken instead of the read. Then Kiln writes `Robin_nano35.bin` to the
  **microSD card in the mainboard's own slot**. Switch the printer off,
  wait 10 s and switch it on: the mainboard's bootloader installs it.
- **Prepare file** (the V400): Kiln can't write the V400 mainboard's
  card. Its slot is wired for SDIO, which Klipper's card writer
  (`spi_flash`) can't drive. So the first time Kiln reads the same
  backup (about 12 minutes, kept in `/kiln/mcu-backup`; a backup on a USB
  stick is taken as on the T1), and then it only puts the firmware in
  `mainboard-firmware/Robin_nano35.bin` under Configuration in Fluidd or
  Mainsail: nothing is written to the board. The screen (and Fluidd or
  Mainsail) then says what to do: copy the file to the card's root
  folder on a computer (FAT32, 32 GB or less), put the card back in the
  mainboard and switch the printer off and on.
- **When the T1's card doesn't answer**, Kiln puts the firmware in the
  same place and the screen says so: copy it by hand, as on the V400.

Once the mainboard runs the new firmware, Kiln removes the file.

The `KILN_MCU` macro shows the question again. From a shell: `kiln-flsun-mcu status`,
`kiln-flsun-mcu flash`, and `kiln-flsun-mcu flash-stock` to put FLSun's
firmware back from the backup (on the V400 both prepare the file for a
copy by hand). The tool has the same name on both
printers; `kiln-t1-mcu`, its name in earlier builds, still works. On the
T1 it is also copied to the eMMC (as `/usr/local/bin/kiln-t1-mcu`), so it
works from FLSun's system or DeltaKit without the Kiln card.

*Tested on one printer (T1 Pro): FLSun's firmware under Kiln (a heat test,
the question at start), the backup, Flash from the question, a power
cycle into Kiln's firmware with the accelerometer back, and
`flash-stock` back to FLSun's.*

**Only the T1 Pro's and the V400's mainboard is ever flashed.** The
regular T1's has no bootloader. Kiln OS knows it by FLSun's firmware
version (v1.0.6.3) or, on another firmware, by the first 28 KB of the
board's flash, read once at start. On such a board there is no question at
start, `KILN_MCU` says that it isn't flashed, and `kiln-flsun-mcu flash`
and `flash-stock` refuse before they write anything.

*Tested on one printer (V400): Kiln's config against FLSun's v0.10
firmware (Klipper's batch mode, no errors), the backup, the question on
FLSun's firmware, the by-hand file, and Prepare file (with a backup
already there the file was ready in about a second, Klipper stayed
ready and the screen came back). Klipper's card writer never got an
answer from the V400 mainboard's card, with two cards that work, which
is why the V400 only prepares the file.*

## What you need

- A **microSD card**, 8 GB or more, from a known brand. Everything on it
  is erased. On the V400 Kiln runs the card at 50 MHz (FLSun's system
  asked for 100 MHz, which cheap cards failed).
- The **card image** of your printer, from the
  [releases](https://github.com/kilnos-labs/kiln-os/releases) (VERSION is
  the release's, for example v1.3.1), and `SHA256SUMS`, which has its
  checksum:
  - T1 Pro: `kiln-os-VERSION-flsun-flsunt1-install.img.xz`
  - V400: `kiln-os-VERSION-flsun-flsunv400-install.img.xz`
- A computer with a card reader, to write the image to the card
  (Raspberry Pi Imager, balenaEtcher or `dd`). For the V400: on Linux or a
  Mac.
- **On the T1:** a way to reach the Linux board's card slot (in the
  printer's base, under the bottom cover).

A release with no file for your printer has no Kiln OS for it. The images
can also be built from source ([T1](../flsunt1/bring-up.md),
[V400](../flsunv400/bring-up.md)): they are `flsunt1-sdcard.img.xz` and
`flsunv400-sdcard.img.xz` there.

> **Card readers on Windows.** The two cards behave differently.
>
> - **T1:** the card has a plain GPT that Kiln fits to the card at the
>   first start; whether Windows leaves it alone is not tested yet.
>   Writing it with Raspberry Pi Imager or balenaEtcher is fine either
>   way; just don't let Windows "repair" or format it afterwards.
> - **V400: never put a Kiln card in a Windows computer.** Windows
>   rewrites the card's partition table when it sees it, and the pad then
>   can't find its partitions. Read the card on Linux or a Mac if you have
>   to.

## On the T1: write the card

1. Write the card image to the card with `dd`, Raspberry Pi
   Imager or balenaEtcher.
2. Switch the printer off. Put the card in the Linux board's slot.
3. Switch on.

The Linux board's boot ROM tries the card first: it finds Kiln's own
loaders on it and starts Kiln. Nothing is copied from the eMMC.

*Tested on one printer (T1 Pro): written with `dd` (from DeltaKit on the
same printer, over SSH). Imager and Etcher: images before the A/B layout
were written that way; this layout not tested yet.*

## On the V400: write the card

Switch the printer off. Write the card image to the card with `dd`,
Raspberry Pi Imager or balenaEtcher on Linux or a Mac, put it in the pad
and switch on. On the first
start Kiln fits the partition table to the card and restarts once.
Nothing is copied from the eMMC, so this works whatever the eMMC holds.

*Tested on one printer (V400), written with `dd` on a Mac, with the
earlier image that copied FLSun's files from the eMMC at the first
start. Imager and Etcher on Windows: not tested yet (and see the warning
above).*

## On the V400: or install from a USB stick

This way needs no card reader, but its installer, `update.bin`, is not in
the releases yet: build it
([installer/README.md](../../buildroot/board/flsunv400/installer/README.md)).
You need a USB stick formatted FAT32.

1. Copy `update.bin`, the `.img.xz` and its `.sha256` to the top folder of
   the USB stick.
2. Switch the printer off. Put the blank microSD card in the pad's slot.
3. Plug the stick into the pad and switch on.
4. FLSun's system starts (the card has no boot code yet) and runs the
   installer from the stick. Nothing to press. It takes about 4 minutes:
   1. it checks the image against its `.sha256`, that FLSun's system
      runs from the eMMC and that the card is big enough;
   2. it writes the image to the card and reads it back, holding back the
      boot code, so a card that fails part way never boots;
   3. it makes the data partition (`KILNDATA`) fill the card;
   4. it writes the boot code, renames `update.bin` to `update.bin.done`
      and restarts.

   Nothing is read from the eMMC: Kiln needs no file from FLSun's system.
5. The pad starts Kiln OS from the card.

The installer's log is `kiln_install.log` on the stick.

If the card already holds a bootable system (an older Kiln card, say),
the pad starts that instead and the installer doesn't run: use a blank
card.

*Tested on one printer (V400; about 4 minutes, nothing to press), with
the earlier installer that also read FLSun's files from the eMMC. This
one, without that step: not tested from a stick yet.*

## The first start

On the first start from a card written on a computer, Kiln fits the
partition table to the card (the data partition grows to the card's end)
and restarts once. On the T1 it also makes the data file system then.
After that:

- **Screen:** a Kiln OS logo, then HelixScreen.
- **Network:** on the T1, the built-in Ethernet works at once (DHCP); on
  the V400, plug a USB Ethernet adapter into the pad. Or join Wi-Fi on
  HelixScreen's network page ([wifi.md](wifi.md)).
- **Web interface:** `http://<the printer's address>/` (Fluidd;
  `KILN_WEBUI NAME=mainsail` switches to Mainsail).
- **SSH:** user `root`, password `root`, Kiln OS's default. Change it
  with `passwd` once you're in.
- **Calibration:** read [setup-and-print.md](setup-and-print.md) before
  the first print. On the V400, read
  [its probe guard](setup-and-print.md#the-v400s-probe-guard-read-this-first)
  before the first calibration.

*Tested on one printer (T1 Pro); tested on one printer (V400).*

## Updates

Kiln OS looks for updates only after you turn that on:
[updates.md](updates.md) says how, and how to install one by hand.

## When something doesn't start

- **The printer shows FLSun's system:** the card has no Kiln boot code.
  On the T1: not written, or written badly; write it again. On the V400:
  a blank card with no stick, or the install stopped; read
  `kiln_install.log` on the stick.
- **A Kiln update doesn't start:** the printer goes back to the system it
  ran before by itself ([updates.md](updates.md)).
- **Nothing works:** switch off, take the card out, and the printer
  starts FLSun's system ([return-to-stock.md](return-to-stock.md)).
