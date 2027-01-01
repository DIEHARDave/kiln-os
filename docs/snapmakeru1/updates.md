# Snapmaker U1: slots, updates and the way back

Tested in the simulator, and on a printer (the README's
[Tested on a printer](README.md#tested-on-a-printer)).

## Two systems on one printer

The eMMC keeps Snapmaker's layout. U-Boot knows two slots, A and B, each with
a boot and a system partition. Kiln OS takes one, Snapmaker's system stays in
the other. Snapmaker's U-Boot chooses by the A/B data in `misc`: a slot that
isn't marked successful has a number of tries, and without any left the other
slot starts.

Kiln OS has its own choice inside its slot. Its kernel contains a boot
picker (`package/snapmakeru1-system/initramfs/init`):

| | Where | What |
|---|---|---|
| 1, 2 | `/userdata/kiln/os/1.img`, `2.img` | the systems updates write, in turn |
| recovery | the slot's system partition | what the firmware file installed; later a copy of a system that works |

It starts the newest system, then the one before it, then the recovery. When
none starts, it gives the printer to Snapmaker's slot. `u1-os show` says what
runs. A new system is on trial: `printer-health` confirms it when Moonraker
and Klipper answer, else the printer restarts into the one before it.

Snapmaker's files are left as they are. `/oem` is mounted read-only, Kiln
OS's data is one folder, `/userdata/kiln`, and the G-code folder is the same
for both.

Each start is counted before anything of it is used, so a start that
crashes or hangs on the way counts like one that fails later. The data
partition is checked read-only (`e2fsck -n`, after a mount that replays its
journal) and never repaired by itself: Snapmaker's system shares it.

If the data partition can't be used, the recovery starts with `/data` in RAM:

- **In place of system 1 or 2:** the order stays, and the next start tries the
  data partition again. A new system on trial stays on trial, and Kiln OS
  keeps its slot.
- **When the recovery is the first of the order:** it goes without the data
  partition from then on. It does so too when the check or the mount never
  came back at three starts in a row. A start interrupted after them, by a
  power cut for one, changes nothing.

`u1-os data` checks it again, and when it is fine, the next start uses it.
`u1-os repair --yes` repairs it with `e2fsck -fy`, which may move damaged
files to `lost+found`, Snapmaker's included.

### Start from a USB stick

For a Kiln OS that starts but can't be reached or used: put a Kiln OS update
file on a USB stick (FAT32, exFAT or ext4) as `kiln-rescue.squashfs`, plug it
in and switch the printer on. The boot picker looks for it before it uses
anything on the eMMC, starts that system from memory, and leaves the ones on
the eMMC and the data partition as they are; the stick can come out once the
screen is up. From there `u1-update install FILE` (it mounts the data
partition after the same read-only check), `u1-slot other`, `u1-os data` or
`u1-os repair --yes` repair the printer. Without the stick the next start is
the usual one.

It needs Kiln OS's kernel in the slot that starts. Two broken boot partitions
are beyond it, and Snapmaker's U-Boot has no other way in that is reachable
from outside: the chip's USB loader port goes to the tool heads' hub inside
the printer. That is why Kiln OS never writes both slots.

## The first install

The printer's own Local Update installs a firmware file in Snapmaker's format
(`.bin`) into the slot that isn't running. Its loader, U-Boot and the boards'
firmware must be Snapmaker's, so Kiln OS publishes no such file.
`tools/u1bin.py` makes one from the `.bin` downloaded from Snapmaker, with
Kiln OS's boot image and system in place of Snapmaker's. For owners it is in
the release's install kit (`tools/make_snapmakeru1_install.sh`), with one short
command: [install.md](install.md). From a build of your own:

    python3 tools/u1bin.py build --stock U1_2.2.0.262_..._upgrade.bin \
        -o kiln-os-u1.bin --version 1.3.1-u1 --no-gd32 \
        --set boot.img=kiln-boot-snapmakeru1.img \
        --set rootfs.img=kiln-image-snapmakeru1-snapmakeru1.rootfs.squashfs-zst

Both files come from the build's deploy folder. Everything else in the file
stays Snapmaker's. The stock file must be a version in `STOCK` in `u1bin.py`,
2.2.0.262 today: Kiln OS leaves only that one's board firmware as it is
(`mcu-compatible`, below), and with another it would flash the boards at its
first start, which was never tried on a printer. `--any-stock` takes any
version, at your own risk. `STOCK` has a place for the SHA-256 of Snapmaker's
file; none is recorded yet, so `build` only shows it. `build` refuses board
firmware that doesn't match the
file's `MCU_DESC` (the printer would stop the update half way) and a file
larger than its partition. `--no-gd32` leaves out the newer main board's
firmware, so a printer with that board refuses the file before it writes
anything.

`u1bin.py info FILE.bin` shows what is in a file, `check` unpacks and packs it
in memory and compares, and `unpack` and `pack` take it apart and put it back
together. Nothing in the file is signed: the printer checks sums and MD5s.

## Kiln OS updates

Off by default, as on every experimental printer. As root:

    touch /data/ad5x/os-updates.enable
    /etc/init.d/S62moonraker restart

Then Fluidd, Mainsail and the screen's Firmware Update page offer a Kiln OS
entry when a release has `kiln-os-<version>-snapmaker-snapmakeru1-update.squashfs`:
the system image, with its kernel in it as `boot/kiln-boot.img`. Releases
have one from v1.3.1 on, when their notes say so.

The root agent hands the file to `u1-update`. It checks the SHA-256, the
printer's id and the kernel's hashes, writes the image over the system that
isn't running and reads it back. A kernel that differs is written to the boot
partition with the slot on trial: if it doesn't start, U-Boot takes the other
slot after 7 tries. For that reason a new kernel is refused when the other
slot has no system that works.

By hand:

    u1-update check FILE --sha256=SUM
    u1-update install FILE --sha256=SUM --reboot

Two minutes after the second good start of a system, `u1-update recovery`
copies it over an older recovery, when no print runs.

## The boards' firmware

Both systems use the same five boards, but Snapmaker's flashes its own
firmware at every start when it finds another version. So `S60u1-mcu` looks
before Klipper starts (`u1-mcu sync`):

- a board with Kiln OS's build, or Snapmaker's of the same release
  (`COMPATIBLE`), is left as it is: the usual case, nothing is written;
- one with another version is flashed over its ROM loader, up to three
  tries;
- one whose flash a power cut stopped is flashed again at the next start;
- a build without a version (somebody's own) is left alone;
- a main board Kiln OS doesn't know is switched off, as its pins may be
  others: the GD32H757 one, one with another USB id, or none on USB;
- nothing is flashed while `/data` is in RAM, where the note of a flash
  that a power cut stopped wouldn't stay.

`u1-mcu show` lists the boards. `u1-mcu flash head0` (Klipper stopped) puts
Kiln OS's firmware on a board whatever it has. To turn the check off:
`touch /data/ad5x/board-firmware.disable`.

## Back to Snapmaker's system

On the screen: Settings > System > Return to Snapmaker firmware (with Advanced
settings on). It starts the firmware in the other slot, Snapmaker's or another one,
and writes to neither system. A firmware that keeps its changes in an overlay
on `/oem` keeps its settings and what was installed on it. The same as root is
below.

- For one start, or to stay: `u1-slot other`, then `reboot`. Snapmaker's
  system in the other slot starts, and flashes the boards if it needs to.
  Installing Kiln OS made it forget the changes made to it: a system
  that kept its changes (`/oem/.debug`) would start as new, without add-ons.
  `u1-slot other --keep-changes` puts them back, if used before that system's
  first start.
- With a new firmware file: `u1-update install FILE.bin --reboot` puts
  Snapmaker's `.bin` into the other slot and starts it.
- From Snapmaker's system, Local Update writes the slot that isn't running:
  Kiln OS's.
