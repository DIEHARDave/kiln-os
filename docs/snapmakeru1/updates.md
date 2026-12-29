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

If the data partition can't be mounted, the recovery starts, repairs it, and
the next start is the usual one.
