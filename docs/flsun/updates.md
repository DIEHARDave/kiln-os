# FLSun deltas (T1, V400): updates

Two system slots on the card, A and B. An update is written into the slot
that isn't running and tried; the running slot is never touched, so an
update that doesn't start costs one or two restarts, not the printer.

What an update keeps: the printer's config, Moonraker's database, G-code
files and timelapses (the data partition, `KILNDATA`), the saved Wi-Fi
(on `KILNDATA` on the T1, on `KILNLOG` on the V400) and the logs on
`KILNLOG`. On the T1 `KILNDATA` also holds HelixScreen's settings and
Kiln's settings in `/data/ad5x` (the mainboard firmware state, camera and
screen settings). What an update replaces: one system slot.

The T1's build is in the kiln-os tree, with printer-health confirmation
at start; the V400 is on an older build with its own scheme
([bring-up.md](../flsunv400/bring-up.md)). Where they differ, the page
says so.

## Installing an update

On the printer (SSH as root):

| | T1 | V400 |
|---|---|---|
| The file | the build's `flsunt1-system.ext4.xz` | the release's `rootfs.ext4.xz` |
| Its SHA-256 | of the uncompressed file (`flsunt1-system.ext4.sha256`) | of the uncompressed `rootfs.ext4` |
| The command | `kiln-flsun-update --reboot flsunt1-system.ext4.xz <sha256>` | `kiln-flsun-update --reboot rootfs.ext4.xz <sha256>` |

It:

1. refuses before start-up has finished, while a slot (on the V400, or a
   kernel) is still on trial, and while Klipper is printing or paused
   (`--force` skips only the printing check);
2. writes the rootfs into the other slot and reads it back against the
   SHA-256;
3. checks, through a read-only mount of the written slot, that it is a
   whole Kiln system for **this printer**: its `/etc/kiln/device.json`
   must carry the printer's id (`flsunt1` or `flsunv400`); on the T1 it
   must also carry its own kernel, device tree and boot script. Anything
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

On both printers U-Boot starts the new slot at most **twice**. When the
start counts as working, and what guards it, differ.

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
  `kiln_failed`. Start-up reports it until the next update. A failed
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

- When start-up finishes (`S99kiln-slot`), that slot becomes the one that
  starts from then on.
- If it never gets there (a kernel panic restarts after 10 s; a start that
  hangs is reset by the watchdog), U-Boot goes back to the old slot by
  itself and notes `kiln_failed` in `kiln-slot.txt`.

While a slot or a kernel is on trial, the A133's watchdog guards the
start: the slot's boot script arms it (16 s, whole-system reset),
`S00kiln-boot-wdt` keeps it alive until start-up finishes (at most 10
minutes) and `S99kiln-slot` switches it off.

*Tested on one printer (V400), including a slot that hangs (reset, then
back to the old slot).*

## The root agent's `os-update`

Kiln OS's root agent installs system updates with
`/usr/lib/kiln/device/os-update install FILE SHA256` (upstream's device
contract), here a wrapper around `kiln-flsun-update` (both printers):

- it refuses while start-up hasn't finished or a slot (on the V400, or a
  kernel) is on trial (exit 3);
- it checks FILE against SHA256 (the file as given, compressed or not),
  then installs it;
- exit 0: written, the agent restarts the printer; 3: refused; 1: failed;
  2: usage. The last line on stdout says why.

*Tested on one printer by hand, on the T1 Pro and on the V400. The root
agent itself (device mode) is not in either image yet:
[T1 bring-up.md](../flsunt1/bring-up.md),
[V400 bring-up.md](../flsunv400/bring-up.md).*

## The boot script

Starting takes two U-Boot scripts:

- `boot.scr` chooses the slot (on the V400, the slot and the kernel),
  then runs the chosen slot's own script. It is on the card's `KILNLOG`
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
card's `boot` partition with slot A, as the image was written.

## Choosing the kernel

- **On the T1** there is nothing to choose: there is one kernel,
  Rockchip's Linux 6.1 built from source, and each slot carries its own.
- **On the V400** `kiln-v400-kernel` shows the kernel state;
  `kiln-v400-kernel mainline` or `kiln-v400-kernel flsun` tries that
  kernel from the next start, with the same two tries, the same watchdog
  and the same way back as a slot. FLSun's 4.9 kernel is the default; the
  mainline kernel is not ready to be
  ([bring-up.md](../flsunv400/bring-up.md#mainline-kernel)).

## What an update does not change

- **On the T1:** the loaders and U-Boot at the start of the card, the
  partition table, `boot.scr` and the `boot` partition. A release that
  needs new boot code says so; for now that means writing the card again
  ([install.md](install.md)), after saving `KILNDATA`'s contents.
- **On the V400:** the SPL, TF-A and U-Boot at the start of the card, the
  partition table and the boot partition's FLSun files are written only
  by the USB installer ([install.md](install.md)). A release that needs
  new boot code says so and is installed with the stick.

## No recovery system on the T1

The AD5X and the Neptune 4 Max have a small recovery system next to Kiln,
which starts when Kiln doesn't. The T1 has none (`recovery = false`,
`recovery_location = "none"` in `device.toml`), because the card already
covers what one would do:

| When | On the T1 |
|---|---|
| An update doesn't start | The other slot starts by itself ([Trying a slot](#on-the-t1)) |
| Neither slot starts, or the card is damaged | Write the card again on a computer ([install.md](install.md)). That erases `KILNDATA`: copy it first on a computer that reads ext4 (Linux) |
| The printer is needed now | Take the card out: FLSun's system (or DeltaKit) starts from the eMMC ([return-to-stock.md](return-to-stock.md)) |
| FLSun's mainboard firmware back | `kiln-flsun-mcu flash-stock`, also from FLSun's system or DeltaKit (as `kiln-t1-mcu`), where Kiln copied the tool and the backup ([install.md](install.md#before-you-start-the-mainboard-firmware)) |
| What went wrong | `KILNLOG` is FAT: `health.log` and the other logs read on any computer |

FLSun's system on the eMMC is left as it is (on the T1 Kiln only adds its
mainboard firmware tool and backups there), so it is always there to start
the printer, and it never needs a Kiln update of its own. A recovery
system on the card would need its own partition, kernel and screen, and
would cover only the first two rows.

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
