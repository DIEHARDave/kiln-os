# Recovery OS on the Creator 5 (slot A)

Goal: the AD5X's layout (`docs/recovery-os.md`) on the Creator 5. Kiln OS runs in
slot B, the recovery OS in slot A, and stock no longer starts. Since 2026-12-13 the
first unit has it: a start that fails lands in the recovery OS.

Status: **steps 1-4 done on the first unit, by hand** (installed 2026-12-13, one `.swu`
update 2026-12-14). A release has the update file for it; how an owner gets here from
Flashforge's firmware: [first-install.md](first-install.md).

## What stays the same

- **The slots, the flag and the try-once.** The Creator 5's SPL reads the same table as
  the AD5X's, except for `userdata`, which is shorter (11935744 sectors, not 12238848).
  `RC_SPL_TABLE` follows the printer.
- **The recovery tools.** SWUpdate (port 8080), `ad5x-boot-main`, `ad5x-backup`,
  `ad5x-restore`, the USB update, the network scripts, the watchdog and SSH.
- **The kernel in p1.** It stays the printer's own stock 5.10. The SPL starts it, and
  the recovery OS then chainloads Kiln's 6.6 from its own image, as the main OS does.

## What differs

| Part | AD5X | Creator 5 |
|---|---|---|
| Kernel | stock 5.10 (Flashforge SPL) | chainload to 6.6 at once (`S00ad5x-recovery-kernel`, `lib/chainload.sh` shared with the main OS), with `root=/dev/mmcblk0p2` |
| 6.6 doesn't start | - | a marker on userdata (`/data/ad5x/recovery/kernel-pending`) finds it at the next start; whenever the start stays on 5.10 (no screen or network there), the flag goes to slot B and the printer restarts, if slot B holds a system. The AD5X's recovery never writes the flag at start-up |
| 6.6 in the image | no | yes (`/usr/lib/ad5x/kernel66`, about 6 MB) |
| Content ID | the whole tree | the tree, but the kernel's inputs stand in for `xImage` and `chainload.ko` (their build isn't reproducible) |
| Heartbeat | PC11 | none (no PC11 on the Creator 5) |
| Screen | 800x480 | 480x800 panel turned 90 degrees: the logo is drawn turned, the UI turns its display 90 degrees (LVGL), so the screens stay 800x480 |
| Touch | tsc2007, calibrated | Goodix, its own range 0-479 x 0-799 (`/usr/share/ad5x/recovery-ui-panel`, read by the UI: rotation, touch name and range) |
| `/etc/hwrevision` | `ad5x 1.0` | `creator5 1.0` |
| Return to Flashforge firmware | yes | yes, with its own rules (below) |
| Boot loader install | yes | refused (not tried on this printer) |

## Return to Flashforge firmware

The AD5X's tool, `ad5x-return-stock` (its header has every step), shared by both printers. From
Kiln OS: Settings > System > Return to Flashforge firmware, which restarts into the recovery OS;
there it waits for a tap. It writes Flashforge's root into slot B and its kernel into kernel2,
prepares Flashforge's own board update, and points the boot flag at slot B last. If it is stopped
anywhere before that, the recovery OS starts again and finishes it. Kiln OS's settings stay in
`/data/ad5x` unless you tick the box that removes them.

**Then switch the printer off and on**, not just restart it: the heater, toolhead and level board
take new firmware only right after power-on. Flashforge's system writes its firmware to all four
boards at that start, before its own screen comes up. If one fails, it says so on the screen and
tries again at the next power-on.

What differs from the AD5X (the image has `/usr/lib/ad5x-recovery/stock-known`):

- **Where Flashforge's files come from.** The copy saved when Kiln OS was installed
  (`/data/ad5x/stock`), or its second copy on `usershare`, which Kiln OS now makes on this printer
  too where at least 64 MiB stay free there (`S99ad5x-stock-copy`; on the unit it was tried on
  there is no room, so `/data/ad5x/stock` is the only copy). From a USB stick only a copy whose root is on the list of known
  Creator 5 roots (`board/creator5/stock-files.txt`): the AD5X's files look the same and would
  otherwise be taken. Flashforge's own update packages aren't read yet: none has been opened.
- **The board update has to be whole.** Without its own firmware on the boards Flashforge's system
  can't do anything, so the files in `PROGRAM/control` are checked against Flashforge's
  `md5sum.list` first. If one is missing or damaged, nothing is written and Kiln OS keeps working.

**Don't switch the printer off while Flashforge's system updates the boards.** Its flasher removes the
update flag after the first board, so after a power cut there the others may keep Kiln's firmware or
half of Flashforge's, and nothing on its side tries again. The last page of the return says so too. Then go back to the recovery OS (below) and
run the return once more: it prepares the board update again.

The recovery OS stays in slot A. To come back to Kiln OS, point the boot flag at slot A as root on
Flashforge's system (`echo ota:kernel > /dev/mmcblk0p5; sync`) and restart: the recovery OS starts and
installs an update file from a USB stick.

Tested twice on one Creator 5 Pro (2026-12-30), once from the recovery OS over SSH
(`ad5x-return-stock --yes`), once with the button on its page. Flashforge's system wrote all four
boards both times. The first time, after switching off and on, Flashforge's update wrote all four boards in under a minute and removed its
flag, and Flashforge's Klipper connected to all four. Every stop in between is tested on a made-up eMMC only
(`tools/test_return_stock.py`). Not tested: a plain Creator 5.

## Steps

1. The recovery image: `creator5_recovery_defconfig` and `board/creator5-recovery`,
   gates on the printer in the recovery scripts, the chainload shared with the main
   OS's `S00ad5x-kernel`. Laptop tests.
2. A test start of the recovery root on the printer, without writing slot A.
3. Install into slot A, AD5X style (`S99ad5x-install-recovery`): stock's root and kernel
   are saved first (`/data/ad5x/stock`, done 2026-12-13). This replaces stock and needs
   the user's go-ahead.
4. The main image carries the recovery image; `S99ad5x-update-recovery` keeps slot A
   current. Updates through the recovery OS (`.swu` for the Creator 5).

## Files

| File | What |
|---|---|
| `board/creator5-recovery/defconfig.fragment` | the differences from `ad5x_recovery_defconfig` (`tools/make_defconfig.py creator5-recovery`) |
| `board/creator5-recovery/post-build.sh` | os-release's codename; no `S06ad5x-modules`; the refusal (`ad5x-only`) for `ad5x-bootloader-install`; the list of known stock roots (`stock-known`); `lib/chainload.sh`; the SPL table's shorter userdata; the kernel's source ID, the content ID again |
| `board/creator5-recovery/rootfs-overlay` | its `S07ad5x-board`, the turned logo frame (`tools/make_logo.py --raw-turned`), the UI's panel file |
| `package/flashforge-x2600-recovery/kernel66/S00ad5x-recovery-kernel` | the chainload of the image's 6.6, the platform's, installed with the 6.6; the Creator 5's settings from `board/creator5/device.toml` (`chainload_cmdline = "fbcon=rotate:3"`, `runs_recovery_os = false`) in `/usr/lib/ad5x-recovery/kernel.conf` |
| `board/creator5-recovery/ad5x-only` | the refusal installed as `ad5x-bootloader-install`; only the Creator 5's build has this file, so the AD5X's recovery image stays the same (`tools/test_ad5x_identity.py`) |
| `board/common/recovery/content-id.sh` | the content ID, shared; the Creator 5's leaves out `xImage` and `chainload.ko` and counts `kernel66/source-id` (every file in `kernel-ingenic66/` and the SDK pin) instead |

Tests: `tools/test_c5_recovery_kernel.py`.

## Test start without writing slot A (step 2)

The bring-up initramfs (`kernel-ingenic66/creator5/c5-init.c`) takes `c5.src=mmcblk0p7`:
the root image comes from userdata's `kiln-c5/` instead of a USB stick. A 6.6 built
with it (`INITRAMFS=`) is chainloaded from stock (slot A, as in the install rehearsal)
with slot A's command line plus
`rdinit=/init c5.src=mmcblk0p7 c5.root=recovery.squashfs c5.stick=/mnt c5.init=/mnt/kiln-c5/rtest-init.sh`.
`rtest-init.sh` sets `noauto` and starts the recovery OS's `/linuxrc`. Its scripts see
`root=/dev/mmcblk0p2` and act as in slot A; nothing writes a slot. `ad5x-boot-main`
then points the flag at slot B and restarts into Kiln.

Result (2026-12-13, image 67f9f52121c4f895): ready 8.5 s after the jump, every start
script rc=0; the logo and the UI upright, taps landing where pressed (the panel file:
rotate 90, Goodix 0..479 x 0..799); Wi-Fi, SSH, SWUpdate's page and the watchdog up;
`ad5x-boot-main` then put the flag on slot B and Kiln r17 started from it. Only in this
test, `ad5x-status` showed no slot: `rc_root` takes the last `root=` word, which here is
the initramfs's `c5.root=`; a start from slot A has none. Not tested yet: an `.swu`
install (its preinst needs slot A), the start from p1's 5.10, the 6.6 fall-back.

## Install on the first unit (2026-12-13)

From Kiln in slot B, flag on B throughout:
`ad5x-update --install-recovery --replace-stock /data/kiln-c5/recovery.squashfs SHA256`.
It saved stock again to `/data/ad5x/stock` (the same files), wrote p2 superblock last,
read it back and mounted it; p1 and p3 were already the same stock 5.10, so no kernel was
written. Its stock save rewrites `SHA256SUMS` without `kernel2.img`, which
`c5-install.sh --undo` uses: the file was copied aside first and put back.
Then the flag to A and a restart: Flashforge's SPL, p1's 5.10, `S00ad5x-recovery-kernel`'s
chainload, the recovery OS on 6.6 ready at 7.6 s (`slot=A`), the menu on the screen;
`ad5x-boot-main` back to Kiln.
Not tested yet: the 6.6 fall-back to slot B.

**Back to stock from here** is "Return to Flashforge firmware" above. `c5-install.sh --undo`
doesn't do it: it runs on stock only and writes p3, p4 and the flag, never p1 or p2.

## Updates (step 4)

A release has `kiln-os-VERSION-flashforge-creator5-update.swu` (`tools/release.sh
--printer creator5`). Moonraker's Update button looks for that file only, once the owner has made
`/data/ad5x/os-updates.enable`: the root agent hands it to `/usr/lib/kiln/device/os-update`
(`board/creator5/os-update`), which runs `ad5x-update --no-wait` as below. The button is
tested on a computer only (`tools/test_c5_release.py`), not on a printer yet.

The main image carries the Creator 5's recovery OS: build `creator5_recovery_defconfig`
first, then the main image with `AD5X_RECOVERY_IMAGE=.../output-creator5-recovery/images/
rootfs.squashfs`. The recovery build writes `rootfs.hwrevision` next to its image
(`board/flashforge-x2600-recovery/post-image.sh`) and the main build refuses a recovery image made
for another printer (`board/common/post-build.sh`). `S99ad5x-update-recovery` runs on an
installed Creator 5 (a `flashforge-x2600` script): slot A gets the carried recovery OS when
its content ID differs; its kernel comes from slot B's stock 5.10 (Flashforge's SPL), and
kernel2 stays the AD5X's, and the boot loader notice needs `os.own_bootloader` in the
printer's description (the AD5X's only). Updates: `tools/make_swu.sh -r
buildroot/output-creator5/images/rootfs.squashfs` (device `creator5`, no kernel), then
`ad5x-update --reboot FILE.swu` on the printer, or the recovery's own upload page.

Result (2026-12-14, first unit): `c5-step4.swu` (v1.3.0-rc3+252.gdddf8b6, 96 MB) staged
from Kiln, the recovery OS took it (hardware `creator5 1.0` verified, kernel2 kept,
slot B written and verified, flag `ota:kernel2`) and restarted into Kiln from slot B
(`last-ok` 1.93 s slot B 6.6.18-rt23-c5, Klipper ready). Slot A's ID `67f9f52121c4f895`
equals the carried one: `S99ad5x-update-recovery` left it alone (no update log, no tries).
