# T1: Kiln OS on the eMMC (optional, experimental)

Kiln OS normally runs from the microSD card ([install.md](install.md)).
On the **T1 Pro** it can also be installed on the Linux board's
eMMC, in place of FLSun's system (or DeltaKit). Then the printer runs
Kiln without a card, the way Kiln runs from the AD5X's own storage.

The V400 has no eMMC install.

**Not in the releases yet.** `flsunt1-emmc.tar` and `T1update.zip`, which
this page uses, are not release files: the install changed after the tests
below and has to be tested on a printer again first. A build from source
makes both ([bring-up.md](../flsunt1/bring-up.md)). The releases have the
card image only.

*Status: tested on one printer (T1 Pro): installed over DeltaKit, Kiln
starts from the eMMC with the card out, with the card's printer config;
with the card back in, the printer starts from the card and the eMMC is
left as it is; `restore` put the backup back (the whole eMMC read back
with the backup's sha256) and DeltaKit started again with the card out.*

## What it does

`kiln-emmc-install` runs from Kiln OS on the card. It:

1. checks the bundle (`flsunt1-emmc.tar` from the build) against its
   `SHA256SUMS`, unpacks the system in it once and checks that it is for
   this printer, and refuses while the printer prints or is paused;
2. backs up the **whole eMMC** to the card's data partition
   (`/data/kiln-emmc-backup/<time>/`, about 3 GB compressed), with its
   sha256, and reads the backup back to check it. Then it looks at the
   print state again and stops, with nothing written, if a print was
   started meanwhile;
3. writes Kiln's partition table: `uboot`, `misc` and `boot` stay where
   FLSun has them; `kilnlog`, `rootfs` (slot A), `rootfs_b` (slot B) and
   `userdata` (`KILNDATA`, about 5 GB) follow, the same layout as on the
   card;
4. writes Kiln's U-Boot, its kernel, `boot.scr` and the system (slot A),
   and copies the card's `KILNDATA` (printer config, Moonraker's
   database, G-code files) to the eMMC's. Klipper stops for that copy; if
   a print runs by then, it waits for the print's end first;
5. reads every part back.

It never writes **sector 0** (the protective MBR) or **sectors 34 to
16383**, where the boot ROM finds FLSun's first-stage loader. It checks
both before and after it writes. That loader is what lets the boot ROM
choose the microSD card first, so a Kiln card always starts the printer,
whatever the eMMC holds.

## Install

1. Start Kiln OS from the card, as usual. The card needs about 4 GB free
   on `KILNDATA` for the backup (`df -h /data`).
2. Copy `flsunt1-emmc.tar` to the printer, into `/data` (for example with
   `scp`).
3. Over SSH, as root:

   ```sh
   kiln-emmc-install install /data/flsunt1-emmc.tar
   ```

   It shows the new partition table and asks you to type `yes`. The
   backup takes about an hour (written, then checked), the install about
   10 minutes more.
4. **Copy the backup folder off the card** (`/data/kiln-emmc-backup/…`,
   to a PC): it is the only copy of FLSun's system.
5. Switch off, take the card out, switch on: Kiln starts from the eMMC.

Options: `--no-backup` (you already have a full backup of this printer's
eMMC), `--backup-dir DIR`, `--no-data` (start with an empty `KILNDATA`),
`--yes` (no question). The log is in `/kiln/emmc-install.log`.

After `yes` it works in the background and the terminal only shows it: a
lost SSH connection or Ctrl-C doesn't stop it. Log in again and follow it
with `tail -f /kiln/emmc-install.log`. Don't switch the printer off until
the log says `done`.

Run `kiln-emmc-install status` to see what the eMMC holds and how the last
install or restore ended.

## Install from FLSun's system with a USB stick

*Tested on one T1 Pro (2026-12-22), started over SSH from DeltaKit and
from FLSun's system 1.0.9.8: backup to a 16 GB FAT32 stick, install,
Kiln OS from the eMMC; and with `KILN-NO-BACKUP.txt`.*

*Changed since that test, and not tested on a printer yet: the installer
asks for a Kiln OS microSD card and checks it before it writes.*

For a T1 Pro that runs FLSun's system and should run only Kiln OS.

**You need a Kiln OS card too.** Write the release's card image to a
microSD card ([install.md](install.md)) and keep it out of the printer
until the installer asks for it: with it in, the printer starts from the
card. It is the only way to repair an install that fails half way, so the
installer refuses without it, before anything is written.

`T1update.zip` from the build goes onto a FAT32 USB stick (8 GB or more,
5 GB free). With the stick in, start it over SSH as root (FLSun's system
opens SSH from 1.0.9.8; DeltaKit has it too):

```sh
mkdir -p /tmp/kiln && cd /tmp/kiln
unzip -o /home/pi/printer_data/gcodes/USB-DISKA/T1update.zip
bash update.sh
```

FLSun's screen can't start it. Its update button (Settings, the arrow at
the right end of the tabs, **About**, the arrow next to the version) only
installs FLSun's online updates: it stays grey without Wi-Fi, and with
Wi-Fi it asks FLSun's server for a newer version. The stick is offered
only when a newer FLSun version is there and its download fails.

1. **Stage 1** (`update.sh` in the zip, run by FLSun's system): copies
   Kiln OS to the stick (`kiln-usb-install/`), saves FLSun's `recovery`
   partition there (`flsun-recovery.img`), writes the installer into that
   partition and restarts into it ("reboot recovery", for that one start).
   Its steps show on the touchscreen (FLSun's screen program is stopped
   meanwhile, and started again if stage 1 stops with an error).
2. **Stage 2** (Kiln's kernel with a small ramdisk, in RAM): mounts Kiln's
   system from the stick and runs `kiln-emmc-install` from it. It asks for
   the Kiln OS card, waits up to 30 minutes for it and checks it (Kiln's
   partition table, the boot script, a system for this printer), and looks
   again before it writes. The backup
   of the whole eMMC goes to the stick (`kiln-usb-install/kiln-emmc-backup/`,
   in 1 GiB parts on FAT32), then Kiln OS goes onto the eMMC, with an empty
   `KILNDATA`; the screen asks to take the card out, and the printer
   restarts into Kiln OS. The screen shows each
   step; `kiln-usb-install/install.log` on the stick keeps them.

The stock layout has one system partition that fills the eMMC, so Kiln
OS replaces FLSun's system: the backup is the simplest way back. An empty
`KILN-NO-BACKUP.txt` next to `T1update.zip` skips it (about 10 minutes
instead of an hour, 1 GB free on the stick plus the settings backup).

Stage 1 always saves FLSun's settings and files to the stick too, with or
without `KILN-NO-BACKUP.txt` (`flsun-settings.sh`, in
`kiln-usb-install/flsun-settings-<time>.tar.gz`; under 1 GB for a T1 with
DeltaKit and a few add-ons):

- `/home/pi/printer_data`: `printer.cfg` with the bed meshes and the other
  `SAVE_CONFIG` values, the add-ons' configs, Moonraker's database (print
  history and the rest), the G-code files, timelapses;
- the rest of `/home/pi`: every file there (FLSun's `savedVariables1.cfg`
  and `wlan.ini`, backups, files copied by hand) and the add-ons' folders
  (DeltaKit, plugins, anything installed by hand), without their Python
  environments;
- the screen's settings (`qt/out_linux`: `*.ini`, `*.json`, `Config`,
  `UserData`), and Wi-Fi and network settings (`/etc/wpa_supplicant.conf`,
  `/etc/hostname`, `/etc/network/interfaces`).

It is the way back without the full backup: FLSun's factory image (below),
DeltaKit or the other add-ons installed again as before, then the restore.

If stage 2 stops before it writes the eMMC (no stick or no Kiln OS card
found, the backup fails), it puts FLSun's `recovery` partition back and FLSun's system
starts again. If it doesn't start at all, switch off and on: "reboot
recovery" lasts one start only. After the eMMC was written, a failure
needs a Kiln microSD card (restore the backup from the stick, or install
again).

Without FLSun's screen (DeltaKit, or over SSH): unzip `T1update.zip`
into a folder and run `bash update.sh` as root, with the stick in.

## Updates

The same as on the card ([updates.md](updates.md)): `os-update` writes
the slot that is not running, and a slot that does not start falls back
to the other. Running Kiln from the eMMC, an update goes to the eMMC.

## Rescue

Put a Kiln card in and switch on: the printer starts from the card,
whatever the eMMC holds. From there, run the install again, or restore
the backup.

## Back to FLSun's system

From Kiln OS on a card:

```sh
kiln-emmc-install restore /data/kiln-emmc-backup/<time>/mmcblk0.img.gz <sha256>
```

The sha256 is in the backup's `mmcblk0.img.sha256` and `README.txt`. It
checks that the backup's sector 0 and loader equal the eMMC's, that its
size and sha256 are right, then writes it and reads the whole eMMC back.
Then switch off, take the card out, switch on: FLSun's system (or
DeltaKit) starts, as it was before the install.

### Without the full backup: FLSun's factory image

*Tested on one T1 Pro (2026-12-22) with FLSun's T1_1.0.9.8.img, from
Kiln OS on the eMMC (through the RAM tool): `prepare` took 22 minutes on
a 16 GB FAT32 stick, the RAM tool 8 minutes to FLSun's system answering;
FLSun's system grew its file system and runs. From a Kiln card: tested on
a loop device only.*

*Changed since that test, and not tested on a printer yet: the work in the
background, `status`, the checks of the partition table and of the cleared
partitions, and going on after a power cut (tested on files, with the
power cut in every step).*

FLSun's factory image (`T1_x.y.z.img`, from FLSun) is what FLSun's own
flashing tool writes over the OTG port. `kiln-flsun-factory` writes the
same partitions from a USB stick (FAT32, 8 GB or more, the image plus
3.5 GB free), with no computer (`prepare` takes about 20 minutes, `write`
about 10):

```sh
kiln-flsun-factory prepare /mnt/usb/sda1/T1_1.0.9.8.img
kiln-flsun-factory write
```

`prepare` checks the image (its MD5, and that its partition layout is
the T1's), unpacks `uboot`, `boot`, `recovery` and `rootfs` into
`kiln-factory/` on the stick and makes FLSun's partition table for this
eMMC. It writes nothing to the eMMC. Both show their progress on the
touchscreen (HelixScreen is stopped meanwhile and started again after
`prepare`). `write` asks before it erases the
eMMC, then writes FLSun's table, clears `misc` and `backup` and writes the
four partitions, U-Boot last. Each is read back from the eMMC and checked.
FLSun's loader and sector 0 are never
written. From a Kiln card it writes right away: then switch off, take the
card out and switch on. Kiln OS on the eMMC can't write the eMMC it runs
from: there it restarts into the RAM tool (the USB installer's ramdisk,
started once by the boot script), which writes from the stick and then
starts FLSun's system. FLSun's system grows its file system at its first
start, which takes longer.

**A lost connection.** Both work in the background, and the terminal only
shows it: a lost SSH connection or Ctrl-C doesn't stop them. Log in again
and look:

```sh
kiln-flsun-factory status
```

It says whether one is running, how the last one ended, and shows the end
of the log (`/kiln/flsun-factory.log`). A second start is refused while one
runs, and so is `kiln-emmc-install`. Don't switch the printer off while it
says `Running`. The RAM tool has no SSH: it shows its steps on the
touchscreen and keeps them in `kiln-factory/factory.log` on the stick.

**A power cut, or `FAILED`, while it writes** leaves no whole system on the
eMMC. Nothing is lost on the stick, and FLSun's loader, which is never
written, still starts a Kiln card:

1. Switch the printer off. Put a Kiln OS microSD card in (the release's
   card image, [install.md](install.md); any computer can write it) and
   leave the stick in.
2. Switch on: Kiln OS starts from the card. `kiln-flsun-factory status`
   says at which step the last write stopped.
3. Run `kiln-flsun-factory write` again. It starts from the beginning;
   `prepare` isn't needed again.
4. When it is done: switch off, take the card out, switch on.

A power cut before it writes (while it checks the files) changes nothing:
the printer starts as before, and you run `write` again. After a power cut
during `prepare`, run `prepare` again.

Then install DeltaKit (or other add-ons) again as before, and put the
settings back from the Kiln installer's stick, as root on FLSun's system:

```sh
bash /path/to/stick/kiln-usb-install/flsun-settings.sh restore \
    /path/to/stick/kiln-usb-install/flsun-settings-<time>.tar.gz
```

The current `printer_data` is kept as `printer_data.before-restore-<time>`
and the saved one takes its place; settings files that differ are kept
as `<name>.before-restore`; of the add-ons only what is missing comes
back, so a freshly installed one keeps its new files. Restart the
printer after it.

**The mainboard firmware.** FLSun's Klipper talks only to FLSun's own
mainboard firmware; with Kiln OS's (or DeltaKit's) it stops with "MCU
Protocol error". So `write` checks the mainboard first:

- It saves Kiln OS's firmware backups (`/kiln/mcu-backup`, on the eMMC
  that is about to be erased) to `kiln-factory/mcu-backup/` on the stick,
  and imports the backups that DeltaKit made (`mcu_backup`, inside the
  settings backups in `kiln-usb-install/`).
- The mainboard runs FLSun's firmware: nothing to do.
- It runs another one and a backup of FLSun's is there: `write` puts it
  back first (`kiln-flsun-mcu flash-stock`). The mainboard
  installs it at the next power-on: once FLSun's system has started,
  switch off, wait 10 seconds and switch on. If the mainboard's microSD
  card doesn't answer, the file is left in `kiln-factory/mainboard-firmware/`
  on the stick for a computer to copy to that card.
- No backup of FLSun's firmware, or the mainboard doesn't answer: `write`
  refuses. A backup copied off the printer earlier can be imported with
  `kiln-flsun-mcu import FOLDER` (a deltakit-klipper backup folder) or
  `kiln-flsun-mcu import FILE` (a settings backup). `--keep-mcu` writes
  anyway and leaves the mainboard as it is; DeltaKit, installed again,
  talks to Kiln OS's firmware.

*Tested on one T1 Pro (2026-12-22): the imports from a DeltaKit backup
folder and from settings backups, then `write` from Kiln OS on the eMMC:
FLSun's firmware onto the mainboard's card, the RAM tool, FLSun's system,
a power cycle, and FLSun's Klipper ready with the mainboard on
v0.10.0-439.*

## What is different from the card

| | Card | eMMC |
| --- | --- | --- |
| FLSun's system | on the eMMC, starts with the card out | replaced (in the backup) |
| Kiln's partition UUIDs | `4b494c4e-000N-…` | `4b494c45-000N-…`, so a card and the eMMC never match each other's `root=` |
| `KILNDATA` | the rest of the card | about 5 GB |
| Copy of the mainboard firmware tool on the eMMC | yes | no (Kiln runs there itself) |
