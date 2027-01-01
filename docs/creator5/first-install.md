# First install on a Creator 5 / 5 Pro

**Experimental. Not for a printer you rely on.** Read this whole page before you start.

- **The boards' own firmware is replaced too.** At the first start Kiln OS writes its firmware to
  the printer's four boards, which it needs to print ("Printing", below).
- **There is no known way to repair the storage from outside.** If Kiln's slot fails before
  Kiln's first script runs, the printer tries that slot again at every start and nothing on
  the printer can change it. Every write is read back to make this unlikely
  ([install.md](install.md), section 5). By going on you accept this risk.
- **Never use these files on a Flashforge AD5X**, and never an AD5X file on a Creator 5.

## What was tested on a printer

One printer so far: jolting's Creator 5 Pro, in December 2026, by hand and with test builds.

| Step | Tested |
|---|---|
| Kiln OS written beside Flashforge's system and started from there | yes |
| Recovery OS written over Flashforge's system (part B) | yes, 2026-12-13 |
| One update (`.swu`) through the recovery OS, with `ad5x-update --reboot` | yes, 2026-12-14 |
| The automatic update of the four boards, from older Kiln firmware | yes, 2026-12-30 |
| The automatic update of the four boards, from Flashforge's firmware | yes, 2026-12-30, on a printer put back to Flashforge's firmware, with the install stick made from the source |
| This install bundle, as a release has it | **no** (its parts and the installer: on a computer only) |
| A Creator 5 that isn't a Pro | **no** |
| Going back with `--stock` or `--undo` | **no** (on a computer only) |
| Installing a newer version over an older one with the bundle | **no** (on a computer only) |
| The Update button in Fluidd or Mainsail | **no** (on a computer only) |
| Going back to Flashforge's firmware after part B (Settings > System > Return to Flashforge firmware) | yes, 2026-12-30, started over SSH; not with the button on the recovery page |

## What you need

- A Creator 5 or Creator 5 Pro on Flashforge's own firmware.
- **Root SSH on Flashforge's firmware.** The tested printer had it from zMod. Kiln OS doesn't
  give you this, and a USB stick that needs no SSH can be made from the source
  ([install.md](install.md)); a first install with it is untested. Log in to the
  firmware itself, not into zMod's own environment: the installer refuses that.
- Wi-Fi set up on the printer. It has no network cable port.
- About 150 MB free in `/usr/data`, for the files and the copy of Flashforge's system.
- From the release: `kiln-os-VERSION-flashforge-creator5-install.zip` and `SHA256SUMS`.
- Better: a full backup of the printer's storage, made before you start
  ([emmc-layout.md](emmc-layout.md), "The backup").

The installer stops, with the reason, on a printer it doesn't know: another boot loader
version, Flashforge's system running from the second slot, another partition layout. Then
nothing is changed. Please report what it said.

## Part A: Kiln OS beside Flashforge's firmware

Flashforge's system stays complete in its own slot.

1. On your computer, check the download and unpack it:

   ```
   sha256sum -c --ignore-missing SHA256SUMS
   unzip kiln-os-VERSION-flashforge-creator5-install.zip
   ```

2. Copy the folder to the printer. *(Untested in this form.)*

   ```
   scp -O -r kiln-os-VERSION-flashforge-creator5-install root@<printer-ip>:/usr/data/
   ```

3. Log in to the printer as root and check the copy. Every line must say `OK`:

   ```
   cd /usr/data/kiln-os-VERSION-flashforge-creator5-install
   sha256sum -c SHA256SUMS
   ```

4. Let the installer look, without installing. Go on only if it ends with `CHECK OK`:

   ```
   sh c5-install.sh --check
   ```

5. Install. It saves Flashforge's system to `/usr/data/ad5x/stock` first, then writes Kiln OS
   into the other slot and reads it back. Answer `YES` when it asks. The printer still starts
   Flashforge's firmware after this step:

   ```
   sh c5-install.sh
   ```

   At the end it prints a test start "from RAM". That needs jolting's bring-up kit, which is
   not in the bundle, so an owner with only the bundle can't do it. The installer's own rule
   ([install.md](install.md), section 5) asks for that test before step 7.

6. Copy `/usr/data/ad5x/stock` to your computer and keep it.

7. Switch to Kiln OS and restart. This is the step with the risk described at the top:

   ```
   sh c5-install.sh --set-flag --accept-risk
   reboot
   ```

If Kiln OS doesn't finish starting, switch the printer off and on: it is made to go back to
Flashforge's firmware then.

**Back to Flashforge's firmware** *(untested on a printer)*: on Kiln OS the same folder is in
`/data`. Run this there as root, then restart:

```
sh /data/kiln-os-VERSION-flashforge-creator5-install/c5-install.sh --stock
```

On Flashforge's firmware, `sh c5-install.sh --undo` then also puts back what the other slot
held before.

**A newer version** *(untested on a printer)*: go back with `--stock`, restart, then do part A
again with the newer bundle. When the installer says that an earlier install set the flag,
add `--retry`.

## Part B: the recovery OS, for updates

Only for those who want Kiln's updates. **This removes Flashforge's system from the printer.**
A copy stays in `/data/ad5x/stock`. **Settings > System > Return to Flashforge firmware** puts it
back ([recovery-os.md](recovery-os.md)). The installer's own way back is gone:
`--stock` and `--undo` don't work after this. If you want an easy way back, stop after part A.

1. On Kiln OS, as root. The first command keeps the list of the saved files, which the second
   one writes again without one of them:

   ```
   cp /data/ad5x/stock/SHA256SUMS /data/ad5x/stock-SHA256SUMS
   R=/usr/share/ad5x/recovery
   ad5x-update --install-recovery --replace-stock $R/rootfs.squashfs $(cat $R/rootfs.sha256)
   cp /data/ad5x/stock-SHA256SUMS /data/ad5x/stock/SHA256SUMS
   ```

   The tested printer took the recovery OS from a separate file; taking it from Kiln OS
   itself, as here, is untested.

2. From then on, an update by hand:

   ```
   ad5x-update --reboot kiln-os-VERSION-flashforge-creator5-update.swu
   ```

3. The Update button in Fluidd and Mainsail *(untested on a printer)* is off until you turn it
   on:

   ```
   touch /data/ad5x/os-updates.enable
   ```

   Then restart the printer. It only ever looks for the Creator 5's own file.

## Printing

At the first start Kiln OS writes its own firmware to the four boards. The screen asks you to
switch the printer off and on once. *(Done once, on a printer that had Kiln OS before.)*

Then run **Calibration, Tool docks** on the screen: it checks where the four toolheads sit and
tries each one. The build plate comes off for part of it. After that the printer can print; before
it, a print stops at its start and says so. *(Done once on a Creator 5 Pro set up as a new
owner's, with a four-color print after it. A first install through to a first print, and a plain
Creator 5, are untested.)*

To keep Flashforge's firmware on the boards, create an empty file `/data/ad5x/mcu.disable` before
the first start; Kiln OS can't print then.

Before the first write, Flashforge's own board update is prepared, so that its system can put its
firmware back. That worked once, on 2026-12-30. More:
[board-firmware.md](board-firmware.md), "The automatic update".
