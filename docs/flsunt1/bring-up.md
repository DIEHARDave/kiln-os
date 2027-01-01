# FLSUN T1 Pro: bring-up notes

For maintainers. How the T1 image is built and what is left before the T1
can be an official Kiln OS device.

## How it is built

As the Neptune 4 Max: Buildroot from `buildroot/src` at `buildroot/PINS`'
commit (buildroot/README.md), then

```sh
buildroot/board/flsunt1/build.sh                 # system, uboot, image
buildroot/board/flsunt1/build.sh system          # only the system
```

| Stage | What | Output |
|---|---|---|
| `system` | `configs/flsunt1_defconfig`: the root file system, Rockchip's 6.1 kernel with the T1's device tree, the boot partition's FIT, KILNLOG's files and the update | `buildroot/output-flsunt1/images/` |
| `uboot` | `uboot/build.sh`: Rockchip's U-Boot next-dev with Kiln's two patches, rkbin's DDR init, SPL and OP-TEE, Arm's GNU toolchain 10.3 (sha256-checked) | `buildroot/output-flsunt1-uboot/out/` |
| `image` | `image/assemble.sh`: the card image with genimage (`image/genimage.cfg`) | `buildroot/output-flsunt1-image/out/` |

The results: `flsunt1-sdcard.img.xz` (the card),
`flsunt1-system.ext4.xz` (the update for the other slot, with the
`.sha256` of the uncompressed file), `SHA256SUMS`. The build host needs
what CONTRIBUTING.md lists, plus Python's Pillow for its own
`/usr/bin/python3` (`python3-pil`: the boot logo; Buildroot has no host
Pillow, so `post-image.sh` uses the host's Python when Buildroot's can't
import it) and `curl` (the U-Boot toolchain). HelixScreen's link-time
optimization writes large temporary files to `$TMPDIR`: on a host whose
`/tmp` is a small tmpfs, run the build with `TMPDIR` on a disk.

The parts:

- `buildroot/platform/rv1126/platform.defconfig`: armv7 (Cortex-A7,
  NEON-VFPv4, hard float), glibc, GCC 14, 6.1 kernel headers.
- `buildroot/board/flsunt1/`: `device.toml`, `defconfig.fragment`, the
  kernel (`linux/`: config fragment and patches for Rockchip's
  `develop-6.1`, pinned by commit; `dts/`), the boot scripts (`boot.cmd`
  on KILNLOG chooses the slot, each slot's `kiln-boot.cmd` starts its own
  kernel; `mkscript.py` writes Rockchip's script format), `boot-image/`
  (the boot partition's FIT: kernel, device tree, resource image with the
  logo), `uboot/`, `image/`, `probe-features/` (the
  `camera` and `motion.accelerometer` runtime features, as the Neptune 4
  Max's: docs/devices.md, "Features found at start"), `post-build.sh`,
  `post-image.sh`, `vendor-files.txt` (empty).
- `buildroot/package/flsunt1-system`: the T1's half of the card's boot
  layer, and `buildroot/package/flsun-system`, the half shared with the
  V400 (below).
- `buildroot/package/kiln-flsun-mcu` (`kiln-t1-mcu` before it served the
  V400 too): the mainboard's firmware (check,
  backup, flash from its own microSD, the on-screen prompt).
- `buildroot/package/aic8800-sdio`: the driver for the regular T1's
  AIC8800 Wi-Fi, built against the image's kernel (its firmware comes
  from the owner: [wifi.md](../flsun/wifi.md#the-aic8800d80s-firmware)).
- `klipper/flsunt1/`: `printer.cfg` (first-boot template), `flsunt1.cfg`
  (the factory config, read-only: the T1's hardware and its
  `_FLSUN_MODEL` values), the mainboard's feature configs, the T1's
  Klipper modules (`extras/`).
- `klipper/flsun/`, shared with the V400: `flsun.cfg` (Kiln OS's print
  behaviour on FLSun's deltas, which `flsunt1.cfg` includes first), the
  editable macros' templates (`macros/`) and `local.cfg`'s template
  (`defaults/`); `post-build.sh` installs them.

## The boot layer (flsunt1-system, flsun-system)

The T1 runs Kiln's own start scripts (`kiln-system`) and adds, before
them:

| Script | What |
|---|---|
| `S00kiln-boot-wdt` | feeds the SoC watchdog a trial start armed (`kiln-boot.scr`), until the start is done |
| `S00kiln-card` | fits the partition table to the card at the first start |
| `S01kilnlog` | KILNLOG (FAT) on `/kiln`: logs, `wifi.conf`, `boot.scr`, the mainboard backups |
| `S04kiln-data` (shared) | the card's data partition on `/data` (made at the first start); `/data/ad5x/printer_data` links to `/data/printer_data` |
| `S05splash` | the boot picture on the panel |
| `S36wifi` | the Wi-Fi driver for the board's chip (AP6212 or AIC8800) |
| `S39kiln-wifi` | a network from KILNLOG's `wifi.conf` into Kiln's saved networks |
| `S99kiln-slot` (shared) | the slot state: a slot's trial start is confirmed by printer-health (`[boot] confirm = "printer-stack"`, `flsun-system/health.conf`), any other start at once |

`/usr/lib/kiln/device/own-boot-layer` tells Kiln's `S05ad5x-watchdog` to
leave the watchdog to these. Kiln's `S05ad5x-data` then lays out
`printer_data` on the mounted `/data`, with `lib/printer-data.sh` (shared)
for the editable macros.

The shared scripts (`flsun-system`: `S04kiln-data`, `S99kiln-slot`,
`kiln-flsun-update`, `os-update`, `card-gpt.py`, `printer-data.sh`) read
the board's slot state and partitions through
`/usr/lib/kiln/flsun-board.sh`, a link to the T1's `t1-slot.sh` (the
V400's `v400-slot.sh`). `kiln-t1-update` is a link to
`kiln-flsun-update`, the name earlier builds had.

Cards made before Kiln OS 1.3 (the T1's earlier test builds) keep their
data: the data partition was named `data` (it is `userdata` now; the
scripts find either), printer_data was already `/data/printer_data`, and
the first start moves the saved networks, HelixScreen's settings and
kiln-flsun-mcu's settings from `/data/kiln` to `/data/ad5x`.

## What is in upstream's shape

- `device.toml` (profile v2, id `flsunt1`, platform `rv1126`), which
  `kiln_device.py check` passes; `/etc/kiln/device.json` from it.
- `vendor-files.txt` (empty: nothing from FLSun is needed).
- `/usr/lib/kiln/device/os-update` with upstream's exit codes.
- `umask 022` in the start scripts, SPDX `GPL-3.0-or-later` on Kiln's
  files.
- Kiln's start scripts, network (NetworkManager), saved clock, web
  interfaces, camera and screen mirror; the `kiln_` object names.
- SSH keys in `/data/ad5x/ssh/authorized_keys` (`/root/.ssh` links there,
  as on the AD5X).
- kiln-port-kit's `kiln-checks` with this `device.toml` (2026-12-21, a T1
  Pro on slot B): 20 pass. The failures left: `kernel.rootfs_slot` (the
  checker reads the first `root=` and knows `PARTLABEL=` and `/dev/`
  paths only; the T1's command line has the FIT's `root=PARTUUID=` of slot
  A, then the running slot's, and the kernel takes the last; a
  `PARTLABEL=` would also match the eMMC's partitions of the same names),
  `updates.kiln_os` and `updates.update_manager` (item 1 below), and
  plugin warnings from the owner's own plugins that don't name the T1.

## What is left for an official build

1. **The update format: done.** The profile format took `ext4.xz` as
   `[updates] package` (this U-Boot, 2017-based next-dev, can't read a
   kernel from a squashfs slot, so the slots stay ext4), and the T1's
   `device.toml` says `package = "ext4.xz"`. Kiln OS offers the update
   in Fluidd, Mainsail and on the screen once a release has the file
   and the owner turned updates on
   ([updates.md](../flsun/updates.md), "From the web interface or the
   screen"). The release file comes from
   `buildroot/board/flsunt1/release-files.sh` ([updates.md](../flsun/updates.md),
   "Release files").
2. **kiln-checks' `kernel.rootfs_slot`** for a `root=PARTUUID=` command
   line (above): a change to kiln-port-kit, or the T1's FIT without a
   `root=`.
3. **Tests on the printer that still need a person there:** a new card
   written from `flsunt1-sdcard.img.xz` with Imager or Etcher (the first
   start's partition fit, the data partition, `wifi.conf`), going back to
   stock by taking the card out, the nozzle screen (the T1's HelixScreen
   patch was dropped for upstream's), a full print, the AIC8800 Wi-Fi
   (with the owner's firmware), runout and power-loss
   resume on Kiln, `AUTO_DELTA_CALIBRATE`, a power-off long enough to test
   the clock.

Done: the first build in this tree, installed on a T1 Pro with
`os-update` into slot B (2026-12-21): the slot started and confirmed,
Klipper ready, no Moonraker warnings, HelixScreen up, the mainboard on the
firmware this system ships.

Also done: no recovery system, and why ([updates.md](../flsun/updates.md#no-recovery-system-on-the-t1));
the AD5X's `ad5x_config`, `ad5x_soak`, `ad5x_log` and `ad5x_mlock`, which
`flsunt1.cfg` uses, moved to `klipper/common/extras` (every image has
them), and the Neptune 4 Max's `refresh-packages.sh` to
`buildroot/board/common`, which both builds run.
