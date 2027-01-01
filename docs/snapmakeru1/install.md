# Installing Kiln OS on a Snapmaker U1 (experimental)

The way from Snapmaker's firmware to Kiln OS and back. Read
[Going back](#7-going-back-to-snapmakers-system) before you begin.

> **Experimental.** Kiln OS runs on one U1, its developer's. The steps
> below were done on that printer, except where a line says "not tested
> yet". Don't do this on a printer you rely on.

How it works: the U1 has room for two systems. Kiln OS goes into one half,
Snapmaker's firmware stays in the other. You install it with the printer's own
**Local Update**, from a firmware file you make on your computer. A part of
that file is Snapmaker's (boot loader, board firmware), so Kiln OS can't offer
it ready to download.

## 1. Check the printer

- **Only the Snapmaker U1.** No other Snapmaker printer.
- **Only the U1 with its first main board.** Snapmaker's firmware also knows a
  newer main board (chip GD32H757), which Kiln OS doesn't support yet. We know
  no way to tell from the outside. The printer checks: it refuses the file
  from step 4 before it writes anything. If yours does, stay on Snapmaker's
  firmware. Not tested yet on a printer with that board.
- **Snapmaker's firmware must be version 2.2.0.262**, on the printer and as
  the file for step 4. The printer's five boards keep the firmware that comes
  with it, and that is the only one Kiln OS was tried with. Look on the
  printer's screen, and update (or go back) to 2.2.0.262 with Snapmaker's file
  first if it has another. With that version in the other half, the boards
  also stay as they are when you change between the two systems.

  Not tested yet: installing from a printer on another version, and going
  back to 2.2.0.262 from a newer one.

## 2. Save what you want to keep

There is no backup of the whole printer: its storage can't be reached from
outside. Kiln OS leaves Snapmaker's half in place, but **Snapmaker's updater
makes the firmware there forget its settings and add-ons**: it starts as new
when you go back. So before you begin:

- Write down your settings, and download the configuration files you changed.
- Copy G-code files you can't make again to your computer. Both systems use
  the same folder and nothing deletes it, but a copy is safer.
- Keep Snapmaker's 2.2.0.262 file: it is also the way back.

Kiln OS takes over the calibration, the heads' positions and the Wi-Fi network
at its first start.

## 3. Get the files

- **Snapmaker's firmware 2.2.0.262** for the U1, a file ending in `.bin`, from
  Snapmaker's own support pages. Take it from nowhere else.
- **The install kit** from the Kiln OS release:
  `kiln-os-VERSION-snapmaker-snapmakeru1-install.zip`. Only releases whose
  notes say so have it, from v1.3.1 on.
- **Python 3** (3.8 or newer, 64-bit), from python.org on Windows and macOS.
  Linux usually has it. Nothing else is needed. The computer should have 4 GB
  of memory or more.
- **A USB stick**, FAT32.

## 4. Make the firmware file

1. Unpack the install kit (all of it, not only one file out of the zip).
2. Put Snapmaker's `.bin` into the same folder.
3. Open a terminal in that folder and type, with your file's name:

   Windows:

       py u1bin.py kit --stock SNAPMAKER-FILE.bin

   macOS and Linux:

       python3 u1bin.py kit --stock SNAPMAKER-FILE.bin

It takes a minute or more. It checks the kit's files, and that Snapmaker's
file is undamaged and the right version, and then writes **`kiln-os-u1.bin`**.
If something is wrong it says what and writes nothing.

It also shows the SHA-256 of Snapmaker's file. We have none on record to
compare it with yet, so it is only shown.

Don't pass `kiln-os-u1.bin` on: Snapmaker's software is in it.

Status: the same program made every file used on the developer's U1, from
Snapmaker's 2.2.0.262, with its longer command
([updates.md](updates.md#the-first-install)). The short `kit` command was
tested on Linux with a made-up firmware file. Windows and macOS: not tested
yet.

> **`--any-stock`** makes the program take another version of Snapmaker's
> file. Don't use it to install Kiln OS. With other firmware on the printer's
> boards, Kiln OS writes its own to all five at its first start, which was
> never tried on a printer. If that goes wrong, a board can be left without working
> firmware. The option is for people who test new versions.

## 5. Install it

1. Stop any print and let the printer cool down.
2. Copy `kiln-os-u1.bin` to the USB stick, not into a folder, and plug the
   stick into the printer.
3. On the printer: **Settings > About > Firmware Version > Local Update**.
   Choose the file and confirm. (The menu is Snapmaker's and may be named
   differently in your version.)
4. Don't switch the printer off. It updates its boards, writes Kiln OS and
   restarts by itself.

If the printer refuses the file, nothing was changed: see step 1, "newer main
board".

Status: tested on one printer.

## 6. The first start

- The printer starts with Kiln OS's screen. Wait until it says it is ready.
  If it was on Wi-Fi before, it is again; otherwise set it up on the screen
  (Settings).
- Open `http://<printer-ip>/` in a browser. The address is in the screen's
  network settings. Fluidd opens.
- If Kiln OS doesn't get to the end of its start, the printer tries it a few
  times and then starts Snapmaker's firmware again.
- Before the first print: home the printer, heat and pick up each head, and
  run a bed mesh. Stay with it.
- The camera and the flow calibration use files that Kiln OS copies from
  Snapmaker's firmware in the other half. Without them the picture is dark and
  flow calibration is skipped ([README.md](README.md#the-camera)).

Status: start, screen, touch, Wi-Fi, heads, bed mesh, camera and prints:
tested on one printer. A first start that fails and goes back to Snapmaker's
firmware: tested in the simulator only.

What doesn't work yet: [README.md](README.md#not-there-yet).

## 7. Going back to Snapmaker's system

On the screen, turn on **Settings > Advanced settings**, then
**Settings > System > Return to Snapmaker firmware**. The printer restarts into
Snapmaker's firmware. It starts as new, without your settings (step 2). Kiln OS
stays in its half and nothing of it is deleted.

Status: tested on one printer, with a Snapmaker 2.x system that keeps its
changes. With Snapmaker's unchanged firmware: not tested yet.

**To Kiln OS again:** install `kiln-os-u1.bin` with Local Update as in step 5.
Status: tested on one printer.

**While you use Snapmaker's firmware, its updates replace Kiln OS:** they are
written to the half that isn't running. Install 2.2.0.262 again before you
come back to Kiln OS.

**If Kiln OS starts but its screen can't be used:** a USB stick with this
release's `...-update.squashfs` as `kiln-rescue.squashfs` starts Kiln OS from
the stick ([updates.md](updates.md#start-from-a-usb-stick)). Tested on one
printer. If neither half starts any more, there is no way in from outside.
That is why Kiln OS never writes both.

## 8. Updating later

Kiln OS updates are off until you turn them on, as root over SSH:

    ssh root@<printer-ip>
    passwd
    touch /data/ad5x/os-updates.enable
    /etc/init.d/S62moonraker restart

The password is `root` until you set your own; `passwd` does that, do it at
the first login. (Taken from Kiln OS's start scripts; the login with it is not
tested yet on a U1.)

After that, Fluidd, Mainsail and the screen's Firmware Update page offer new
Kiln OS releases. Your settings stay. An update that doesn't start goes back to
the system before it by itself. You don't need the install kit or a USB stick
again. Details: [updates.md](updates.md#kiln-os-updates).

Status: tested on one printer, with a test release.

## Where to ask

Questions: the Kiln OS Discord. Bugs: an issue on GitHub
(`kilnos-labs/kiln-os`). Say that it is a Snapmaker U1, and what the screen or
the web page shows.
