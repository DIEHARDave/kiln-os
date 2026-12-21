# Installing Kiln OS on FLSun's deltas (T1, V400) (experimental)

Kiln OS goes on a **microSD card**: on the T1 in the slot of its **Linux
board** (in the printer's base), on the V400 in the **Speeder Pad**.
FLSun's system on the eMMC stays as it is. On the T1, Kiln changes nothing
of it and needs nothing from it; it only adds the mainboard firmware tool
and its backups there. On the V400, the installer only reads it.
To go back, switch off and take the card out
([return-to-stock.md](return-to-stock.md)).

> **Who this is for.**
>
> - An **FLSUN T1 Pro** or **T1** with its stock Linux board, screen and
>   mainboard (an STM32F103 board with a microSD slot of its own). The
>   eMMC may hold FLSun's system or DeltaKit.
> - An **FLSUN V400** with its stock **Speeder Pad** and its stock
>   mainboard, the **MKS Robin Nano V2** (STM32F103). The pad's eMMC must
>   still hold FLSun's system (DeltaKit on it is fine).
>
> **Who this is not for.** Other FLSun printers: the S1, S1 Pro and SR
> have other boards, screens, tower drivers or builds and are not
> supported yet. The T1 and the V400 each have their own build and image;
> use the one for your printer. A V400 with another mainboard: the
> GD32F303 "Nano V2.1" clone, an MKS Nano V3 or a BTT SKR 3 have other
> pins, and Kiln's config would drive the wrong ones.
>
> **Experimental.** Kiln OS runs on one T1 Pro and one V400, their
> developer's. Don't use it on a printer you rely on. The regular T1 is
> expected to work the same way as the T1 Pro (same Linux board, screen
> and mainboard) but nobody has tried.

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

At every start on FLSun's firmware, the screen (and Fluidd or Mainsail)
asks whether to flash Kiln's mainboard firmware:

- **Keep stock**: carry on; the question comes back at the next start.
  `AUTOFLASH=no` in `/data/ad5x/t1-mcu.conf` stops it.
- **Flash**: Kiln first reads a backup of the whole mainboard flash
  (about 10 minutes on the T1, about 12 on the V400), kept in
  `/kiln/mcu-backup` on the card; on the T1 it is also copied to the
  eMMC. The backup is the only way back to FLSun's firmware. Then Kiln
  writes `Robin_nano35.bin` to the **microSD card in the mainboard's own
  slot**. Switch the printer off, wait 10 s and switch it on: the
  mainboard's bootloader installs it.
- **When the mainboard's card doesn't answer**, Kiln puts the firmware in
  `mainboard-firmware/Robin_nano35.bin` under Configuration in Fluidd or
  Mainsail. Copy it to the card's root folder on a computer, put the card
  back in the mainboard and switch the printer off and on. The V400's
  notes add: some cards don't work through the mainboard's SPI wiring,
  and nothing is written then; the screen says so; the card must be FAT32,
  32 GB or less; once the mainboard runs the firmware, Kiln removes the
  file.

`KILN_MCU` shows the question again. From a shell: `kiln-flsun-mcu status`,
`kiln-flsun-mcu flash`, and `kiln-flsun-mcu flash-stock` to put FLSun's
firmware back from the backup. The tool has the same name on both
printers; `kiln-t1-mcu`, its name in earlier builds, still works. On the
T1 it is also copied to the eMMC (as `/usr/local/bin/kiln-t1-mcu`), so it
works from FLSun's system or DeltaKit without the Kiln card.

*Tested on one printer (T1 Pro): FLSun's firmware under Kiln (a heat test,
the question at start), the backup, Flash from the question, a power
cycle into Kiln's firmware with the accelerometer back, and
`flash-stock` back to FLSun's. The regular T1 has no bootloader on its
mainboard and is flashed another way: not tested yet.*

*Tested on one printer (V400): Kiln's config against FLSun's v0.10
firmware (Klipper's batch mode, no errors), the backup, the question on
FLSun's firmware, and the by-hand file (the developer's mainboard never
answered on its card: two cards, from v0.10 and v0.13 firmware). Writing
the card from Kiln: tested on the T1 Pro, not on the V400.*

## What you need

- A **microSD card**, 8 GB or more, from a known brand. Everything on it
  is erased. On the V400 Kiln runs the card at 50 MHz (FLSun's system
  asked for 100 MHz, which cheap cards failed).
- **On the T1:** a way to reach the Linux board's card slot (in the
  printer's base, under the bottom cover), and the card image,
  `flsunt1-sdcard.img.xz`, and its SHA-256. The T1 is experimental: no
  release carries it yet; it is built from source
  ([bring-up.md](../flsunt1/bring-up.md)). There is no USB-stick
  installer for the T1: the card is written on a computer.
- **On the V400:** a **USB stick** formatted FAT32, and from the release:
  `update.bin` (the installer), `kiln-v400-<version>.img.xz` and
  `kiln-v400-<version>.img.xz.sha256`.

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

1. Write `flsunt1-sdcard.img.xz` to the card with `dd`, Raspberry Pi
   Imager or balenaEtcher.
2. Switch the printer off. Put the card in the Linux board's slot.
3. Switch on.

The Linux board's boot ROM tries the card first: it finds Kiln's own
loaders on it and starts Kiln. Nothing is copied from the eMMC.

*Tested on one printer (T1 Pro): written with `dd` (from DeltaKit on the
same printer, over SSH). Imager and Etcher: images before the A/B layout
were written that way; this layout not tested yet.*

## On the V400: install from a USB stick

1. Copy `update.bin`, the `.img.xz` and its `.sha256` to the top folder of
   the USB stick.
2. Switch the printer off. Put the blank microSD card in the pad's slot.
3. Plug the stick into the pad and switch on.
4. FLSun's system starts (the card has no boot code yet) and runs the
   installer from the stick. Nothing to press. It takes about 4 minutes:
   - it checks the image against its `.sha256`, that FLSun's system runs
     from the eMMC and that the card is big enough;
   - it reads FLSun's kernel, device tree and Wi-Fi firmware from the
     eMMC (read only) and checks them against the list Kiln was tested
     with ([hardware.md](../flsunv400/hardware.md#flsun-files));
   - it writes the image to the card and reads it back, with the boot
     code written last, so a card that fails part way never boots;
   - it makes the data partition fill the card, copies the FLSun files
     onto the card, renames `update.bin` to `update.bin.done` and
     restarts.
5. The pad starts Kiln OS from the card.

The installer's log is `kiln_install.log` on the stick.

If the pad's FLSun files are not the ones Kiln was tested with (other
FLSun firmware), the installer stops and says so in the log. To install
anyway, put an empty file named `kiln-vendor-any` on the stick and start
again.

If the card already holds a bootable system (an older Kiln card, say),
the pad starts that instead and the installer doesn't run: use a blank
card.

*Tested on one printer (V400; about 4 minutes, nothing to press). The
check of the FLSun files against the list and `kiln-vendor-any` were
added later: not tested from a stick yet.*

## On the V400: or write the card on a computer

Write `kiln-v400-<version>.img.xz` to the card with `dd`, Raspberry Pi
Imager or balenaEtcher, put it in the pad and switch on. On the first
start U-Boot copies the same FLSun files from the eMMC itself (read
only), and Kiln fits the partition table to the card and restarts once.

*Tested on one printer (V400), written with `dd` on a Mac: the files
U-Boot copied were byte for byte the installer's. Imager and Etcher on
Windows: not tested yet (and see the warning above).*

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

## When something doesn't start

- **The printer shows FLSun's system:** the card has no Kiln boot code.
  On the T1: not written, or written badly; write it again. On the V400:
  a blank card with no stick, or the install stopped; read
  `kiln_install.log` on the stick.
- **A Kiln update doesn't start:** the printer goes back to the system it
  ran before by itself ([updates.md](updates.md)).
- **Nothing works:** switch off, take the card out, and the printer
  starts FLSun's system ([return-to-stock.md](return-to-stock.md)).
