# Snapmaker U1: slots, updates and the way back

Tested in the simulator only.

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

If the data partition can't be mounted, the recovery starts, repairs it, and
the next start is the usual one.

### Start from a USB stick

For a Kiln OS that starts but can't be reached or used: put a Kiln OS update
file on a USB stick (FAT32, exFAT or ext4) as `kiln-rescue.squashfs`, plug it
in and switch the printer on. The boot picker starts that system from memory
and leaves the ones on the eMMC as they are; the stick can come out once the
screen is up. From there `u1-update install FILE` or `u1-slot other` repair
the printer. Without the stick the next start is the usual one.

It needs Kiln OS's kernel in the slot that starts. Two broken boot partitions
are beyond it, and Snapmaker's U-Boot has no other way in that is reachable
from outside: the chip's USB loader port goes to the tool heads' hub inside
the printer. That is why Kiln OS never writes both slots.

## Kiln OS updates

Off by default, as on every experimental printer. As root:

    touch /data/ad5x/os-updates.enable
    /etc/init.d/S62moonraker restart

Then Fluidd, Mainsail and the screen's Firmware Update page offer a Kiln OS
entry when a release has `kiln-os-<version>-snapmaker-snapmakeru1-update.squashfs`:
the system image, with its kernel in it as `boot/kiln-boot.img`. None is
published yet.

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
- the GD32H757 main board, whose pins Kiln OS doesn't know, is switched off.

`u1-mcu show` lists the boards. `u1-mcu flash head0` (Klipper stopped) puts
Kiln OS's firmware on a board whatever it has. To turn the check off:
`touch /data/ad5x/board-firmware.disable`.

## Back to Snapmaker's system

On the screen: Settings > System > Return to Snapmaker firmware (with Advanced
settings on). It starts the firmware in the other slot, Snapmaker's or PAXX's,
and writes to neither system. PAXX keeps its settings and what was installed
on it. The same as root is below.

- For one start, or to stay: `u1-slot other`, then `reboot`. Snapmaker's
  system in the other slot starts, and flashes the boards if it needs to.
  Installing Kiln OS made it forget the changes made to it: a PAXX system
  that kept its changes (`/oem/.debug`) would start as new, without add-ons.
  `u1-slot other --keep-changes` puts them back, if used before that system's
  first start.
- With a new firmware file: `u1-update install FILE.bin --reboot` puts
  Snapmaker's `.bin` into the other slot and starts it.
- From Snapmaker's system, Local Update writes the slot that isn't running:
  Kiln OS's.
