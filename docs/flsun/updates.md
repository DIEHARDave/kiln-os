# FLSun deltas (T1, V400): updates

Two system slots on the card, A and B. An update is written into the slot
that isn't running and tried; the running slot is never touched, so an
update that doesn't start costs one or two restarts, not the printer.

What an update keeps: the printer's config, Moonraker's database, G-code
files and timelapses, the saved Wi-Fi, HelixScreen's settings and
Kiln's settings in `/data/ad5x` (the mainboard firmware state, camera and
screen settings), all on the data partition (`KILNDATA`), and the logs
on `KILNLOG`. What an update replaces: one system slot.

Both printers are built from the kiln-os tree, and both confirm a new
slot with printer-health at start. Where they differ (where the slot
state is kept, the watchdog that guards a new slot), the page says so.

## Installing an update

On the printer (SSH as root):

| | T1 | V400 |
|---|---|---|
| The file | the build's `flsunt1-system.ext4.xz` | the build's `flsunv400-system.ext4.xz` |
| Its SHA-256 | of the uncompressed file (`flsunt1-system.ext4.sha256`) | of the uncompressed file (`flsunv400-system.ext4.sha256`) |
| The command | `kiln-flsun-update --reboot flsunt1-system.ext4.xz <sha256>` | `kiln-flsun-update --reboot flsunv400-system.ext4.xz <sha256>` |

It:

1. refuses before start-up has finished, while a slot is still on trial,
   and while Klipper is printing or paused (`--force` skips only the
   printing check);
2. writes the rootfs into the other slot and reads it back against the
   SHA-256;
3. checks, through a read-only mount of the written slot, that it is a
   whole Kiln system for **this printer**: its `/etc/kiln/device.json`
   must carry the printer's id (`flsunt1` or `flsunv400`), and it must
   also carry its own kernel, device tree and boot script. Anything
   else (on the V400: a rootfs for another printer, or one without an id)
   is refused and the slot is left unstartable (`--force` does not skip
   this);
4. asks U-Boot to try the new slot and restarts.

Exit codes: 0 written, 1 failed, 2 usage, 3 refused (the last line says
why).

Where the slot state is kept:

- **On the T1:** not in a file but as text in one raw sector of the
  card's `misc` partition (`kiln_slot`, `kiln_try`, `kiln_tries`,
  `kiln_failed`): this U-Boot's FAT writing is too old to trust.
  `kiln-flsun-update` and U-Boot read and write it; nothing else needs to.
- **On the V400:** in `kiln-slot.txt` on the boot partition.

*Tested on one printer (T1 Pro): an update into the other slot, its trial
and confirmation.*

*Tested on one printer (V400): install, wrong-id and no-id refusals.*

## Trying a slot, and going back

On both printers U-Boot starts the new slot at most **twice**, and
printer-health decides when the start counts as working. The watchdog
that guards the start differs.

### On the T1

- The start counts as working once the printer stack does, as on the
  other Kiln printers ([../boot-slots.md](../boot-slots.md), "Boot
  confirmation"): at the end of start-up `S99kiln-slot` runs
  `printer-health try`, which confirms the slot when Moonraker and Klipper
  answer within 5 minutes, and Klipper is ready if it was ready with the
  same config before. Then that slot is the one that starts from then on.
- If it never gets there (a kernel panic restarts after 10 s; a check
  that fails reboots; a start that hangs is reset by the watchdog), U-Boot
  goes back to the old slot after the second try by itself and notes
  `kiln_failed`; the old slot's start-up then says so (below). A failed
  check is kept in `/data/ad5x/health/log` and on the card's KILNLOG
  partition as `health.log`, which a computer can read.
- `/data/ad5x/health.off` (create it, also during a check) confirms
  without the printer stack; `HEALTH_REQUIRE_READY=yes` or `no` in
  `/data/ad5x/health.conf` always or never requires Klipper ready.

Two tries, not one as on the AD5X: the second absorbs a first start that
is only slow (a Moonraker migration, a plugin's first install) at the
cost of one more failed start for a release that is broken.

*Tested on one printer (T1 Pro, 2026-12-21): a trial confirmed by
printer-health (56 s after power-on; again with Klipper ready required),
and a trial whose Klipper never started: two checks failed after 300 s
each, both logged, then back to the old slot with `kiln_failed`.*

While a slot is on trial the RV1109's watchdog guards the start: the
slot's boot script arms it (about 21.7 s, whole-system reset) and adds
`kiln_guard=1` to the kernel command line, and `S00kiln-boot-wdt` keeps it
alive until the start is confirmed (at most 10 minutes;
`KILN_GUARD_SECONDS` in `/etc/default/kiln-boot-wdt`). This watchdog
can't be switched off once it is on, so after a good start the kernel
keeps it alive until the next restart (a kernel that hangs later is reset
too).

*Tested on one printer (T1 Pro): a good trial, and a slot whose start
never finishes (two watchdog resets, then back to the old slot).*

### On the V400

- The start counts as working as on the T1: printer-health confirms it
  once Moonraker and Klipper answer (above), and then that slot is the
  one that starts from then on.
- If it never gets there (a kernel panic restarts after 10 s; a check
  that fails reboots; a start that hangs is reset by the watchdog),
  U-Boot goes back to the old slot after the second try by itself and
  notes `kiln_failed` in `kiln-slot.txt`; the old slot's start-up then
  says so (below).

While a slot is on trial, the A133's watchdog guards the
start: the slot's boot script arms it (16 s, whole-system reset),
`S00kiln-boot-wdt` keeps it alive until the start is confirmed (at most
10 minutes), and then it is switched off.

*Tested on one printer (V400): an update confirmed by printer-health,
and a slot that hangs (reset, then back to the old slot). A check that
fails: not tested yet on the V400.*

### When an update didn't start

Back on the old slot, start-up (`S99kiln-slot`) finds `kiln_failed`, on
both printers:

- It adds one line naming both versions to the health log
  (`/data/ad5x/health/log`, and `health.log` on `KILNLOG`) and clears
  `kiln_failed`.
- It leaves a notice (`/home/klipper/printer_data/.kiln-slot-notice`)
  that Mainsail, Fluidd and HelixScreen show as "Update didn't start":
  which version didn't start and which one runs, with a Close button
  (`KILN_SLOT_NOTICE_CLOSE`). Until it is closed it is shown at every
  start, and the console keeps it for a browser opened later.
- The notice comes before the other questions at start: an interrupted
  print's, then the mainboard firmware's
  ([setup-and-print.md](setup-and-print.md#power-loss-resume)).

*Tested on one printer each: the V400 with a real failed start (a slot
that couldn't start, two tries, back to the old slot): the notice,
Close, then the next question; the T1 Pro with `kiln_failed` set by
hand: the log line, `kiln_failed` cleared, the notice, Close.*

## The root agent's `os-update`

Kiln OS's root agent installs system updates with
`/usr/lib/kiln/device/os-update install FILE SHA256` (upstream's device
contract), here a wrapper around `kiln-flsun-update` (both printers):

- it refuses while start-up hasn't finished or a slot is on trial
  (exit 3);
- it checks FILE against SHA256 (the file as given, compressed or not),
  then installs it;
- exit 0: written, the agent restarts the printer; 3: refused; 1: failed;
  2: usage. The last line on stdout says why.

*Tested on one printer by hand, on the T1 Pro and on the V400. The root
agent runs in device mode on both printers (on the V400 it runs the
mainboard tool for the screen).*

## From the web interface or the screen

Both printers' `device.toml` say `[updates] package = "ext4.xz"`, so
Kiln OS's update check (Moonraker's `kiln_os`) looks for
`kiln-os-VERSION-flsun-flsunt1-update.ext4.xz` or
`kiln-os-VERSION-flsun-flsunv400-update.ext4.xz` in a Kiln OS release
and offers it in Fluidd, Mainsail and on the screen, as on the other
printers. It hands the file to the root agent, which runs `os-update`
(above): the slot that isn't running, tried once. Two conditions:

- the release has the printer's file. Both printers are experimental, so
  that is the owner's decision for each release ([devices.md](../devices.md),
  "Release files from a port's maintainer");
- the owner turned updates on: `touch /data/ad5x/os-updates.enable`
  (off on every printer that isn't an AD5X, [updates.md](../updates.md)).

For a release without the file, updates go in as above
(`kiln-flsun-update`, or the USB stick).

## Release files

`buildroot/board/flsunt1/release-files.sh flsunt1|flsunv400 FOLDER` makes
the folder a port's maintainer hands over for a release
([devices.md](../devices.md), "Release files from a port's maintainer"),
from a build made with the release's version and from its commit:

```
AD5X_VERSION=v1.3.1 buildroot/board/flsunv400/build.sh
buildroot/board/flsunt1/release-files.sh flsunv400 /tmp/release
```

It writes `release.toml`, the profile, the update
(`...-update.ext4.xz`), the microSD card image as the install file
(`...-install.img.xz`), `sources.csv` with `sources/` and `licenses/`
(Buildroot's legal-info, plus what `build.sh` builds outside Buildroot:
the V400's kernel, both printers' boot loaders, and the source of
Fluidd's and Mainsail's built files), and `SHA256SUMS`, then runs
`tools/release_device.py check` on it. `tools/check_vendor_free.sh`
opens the card image partition by partition, so the install file is
checked like the update.

## The boot script

Starting takes two U-Boot scripts:

- `boot.scr` chooses the slot, then runs the chosen slot's own script. It is on the card's `KILNLOG`
  partition on the T1, on the boot partition on the V400. **Updates
  never change it.** When a release brings a newer one, start-up says so.
  - **On the T1** there is no command to install it yet: write the card
    again.
  - **On the V400** `kiln-v400-bootscript install` puts it in place; the
    old one is kept as `boot/boot.scr`, which U-Boot runs if `boot.scr`
    fails. `kiln-v400-bootscript` with no argument shows the installed
    version and the release's.
- `/boot/kiln-boot.scr` in each slot starts that slot's kernel. It comes
  with the rootfs, so an update tries it along with the rest.

On the T1, when neither starts a kernel, U-Boot starts the kernel on the
card's `boot` partition with slot A, as the image was written. On the
V400, when the slot's script starts no kernel, `boot.scr` starts the
slot's kernel itself.

## The kernel

There is nothing to choose on either printer: each has one kernel, built
from source, and each slot carries its own, so an update brings a new
kernel together with the new system and tries them together.

- **On the T1:** Rockchip's Linux 6.1.
- **On the V400:** mainline Linux 7.3
  ([bring-up.md](../flsunv400/bring-up.md#the-kernel)). FLSun's 4.9
  kernel and the `kiln-v400-kernel` choice are gone; on a card from
  before, `S99kiln-slot` removes what they left on the boot partition
  (`flsun/`, `kiln-kernel.txt`) once `kiln-v400-bootscript install` has
  put boot script 3 or newer in place.

## What an update does not change

- **On the T1:** the loaders and U-Boot at the start of the card, the
  partition table, `boot.scr` and the `boot` partition. A release that
  needs new boot code says so; for now that means writing the card again
  ([install.md](install.md)), after saving `KILNDATA`'s contents.
- **On the V400:** the SPL, TF-A and U-Boot at the start of the card and
  the partition table are written only by the USB installer
  ([install.md](install.md)). A release that needs new boot code says so
  and is installed with the stick.

## No recovery system on the T1

The AD5X and the Neptune 4 Max have a small recovery system next to Kiln,
which starts when Kiln doesn't. The T1 has none (`recovery = false`,
`recovery_location = "none"` in `device.toml`), because the card already
covers what one would do:

| When | On the T1 |
|---|---|
| An update doesn't start | The other slot starts by itself ([Trying a slot](#on-the-t1)) |
| The settings and files are gone after a start, and the start log says `/data is in RAM` | The data partition could not be read, or its file system is damaged. Kiln left it as it is. Switch off and on once; if it stays, read the card on a computer (Linux) and save the files before writing the card again |
| Neither slot starts, or the card is damaged | Write the card again on a computer ([install.md](install.md)). That erases `KILNDATA`: copy it first on a computer that reads ext4 (Linux) |
| The printer is needed now | Take the card out: FLSun's system (or DeltaKit) starts from the eMMC ([return-to-stock.md](return-to-stock.md)) |
| FLSun's mainboard firmware back | `kiln-flsun-mcu flash-stock`, also from FLSun's system or DeltaKit (as `kiln-t1-mcu`), where Kiln copied the tool and the backup ([install.md](install.md#before-you-start-the-mainboard-firmware)) |
| What went wrong | `KILNLOG` is FAT: `health.log` and the other logs read on any computer |

FLSun's system on the eMMC is left as it is (on the T1 Kiln only adds its
mainboard firmware tool and backups there), so it is always there to start
the printer, and it never needs a Kiln update of its own. A recovery
system on the card would need its own partition, kernel and screen, and
would cover only the first two rows. With Kiln on the T1's eMMC
([emmc-install.md](emmc-install.md)), a Kiln card is the rescue: the
printer starts from it, whatever the eMMC holds.

The V400 has no recovery system either (`recovery_location = "none"`
in its `device.toml`).

## For developers: over the network

- **On the T1** there is no `net-flash.sh` yet. To send a build to a
  running printer, copy its `flsunt1-system.ext4.xz` over and run
  `os-update` or `kiln-flsun-update` there. To rewrite the whole card from
  the eMMC's system: blank the card's `uboot` partition from Kiln (the
  printer then starts the eMMC), and from there write the image to
  `/dev/mmcblk2` and read it back.
- **On the V400** the same: copy its `flsunv400-system.ext4.xz` over and
  run `os-update` or `kiln-flsun-update` there. A change before slot A
  (boot code, partition table, the KILNBOOT partition's `boot.scr`)
  needs `kiln-v400-bootscript install` or the USB stick.
