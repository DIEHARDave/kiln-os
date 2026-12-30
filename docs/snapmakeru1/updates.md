# Snapmaker U1: slots and the boot picker

Tested in the simulator and on a printer.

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
| recovery | the slot's system partition | what the firmware file installed |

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
