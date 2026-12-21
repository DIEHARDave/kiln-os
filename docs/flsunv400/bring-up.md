# FLSUN V400: bring-up notes

For maintainers. How the V400 build is made today, what is known about
the mainline kernel, and what is left before the V400 can be an official
Kiln OS device.

## How it is built

The V400 builds in the kiln-os tree, on the same Buildroot as every Kiln
device (`buildroot/PINS`), from `configs/flsunv400_defconfig`
(`tools/make_defconfig.py` makes it from `platform/a133`,
`board/common/common.defconfig` and `board/flsunv400/defconfig.fragment`):

    buildroot/board/flsunv400/build.sh                all three stages
    buildroot/board/flsunv400/build.sh system image   only these

| Stage | What it makes |
|---|---|
| `system` | the system (`output-flsunv400/`): `rootfs.ext4`, the KILNBOOT and KILNLOG partitions, the update `flsunv400-system.ext4.xz` |
| `uboot` | the SPL, TF-A and U-Boot (`board/flsunv400/uboot/build.sh`, pinned commits and the pad's patches; `output-flsunv400-uboot/out/`) |
| `image` | the card image `flsunv400-sdcard.img.xz` (`board/flsunv400/image/assemble.sh`; `output-flsunv400-image/out/`) |

The pieces:

- `buildroot/platform/a133`: armv7 userland (Cortex-A7 tuning, NEON),
  glibc with the 4.9 kernel headers of FLSun's kernel.
- `buildroot/board/flsunv400/`: `device.toml`, the boot scripts
  (`boot.cmd`, `kiln-boot.cmd`), `post-build.sh`, `post-image.sh`,
  `image/` (the card's 9-entry GPT, `mkimage.py`), `vendor-files.txt`,
  `t1-mcu.conf`, the rootfs overlay and the USB installer (`installer/`).
- `buildroot/package/flsunv400-system`: the V400's half of the boot
  layer (card fit, A/B slots and kernel choice in `kiln-slot.txt` and
  `kiln-kernel.txt` through `v400-slot.sh`, the trial watchdog, KILNLOG,
  FLSun's Wi-Fi firmware from the card, DHCP on USB Ethernet adapters,
  the display engine fix, the buzzer's udev rule and shell tool, the
  codec's mixer (`S34kiln-codec`) and default device (`asound.conf`,
  dmix)).
- `buildroot/package/flsun-system`: the half shared with the T1 (the
  data partition, the slot's confirmation, `kiln-flsun-update` with
  `kiln-v400-update` as a link, `os-update`, `card-gpt.py`), see
  docs/flsunt1/bring-up.md.
- `buildroot/patches/flsunv400`: BusyBox init and getty for the pad's
  serial console, the 4.9 headers' `unifdef` with GCC 14.
- `klipper/flsunv400/`: `flsunv400.cfg` (includes `klipper/flsun/flsun.cfg`,
  shared with the T1), the generic `printer.cfg`. Sound is Kiln's
  `[kiln_sound]` with two outputs, the buzzer and the codec
  (`device.toml` "sound.buzzer": `gpio_chip`, `gpio_line`, `card`;
  [sound.md](../sound.md)).

No kernel is built: FLSun's 4.9 kernel and device tree are copied from the
pad's eMMC at the first start. The optional mainline kernel is built
outside the tree and added with `KILN_V400_KERNEL` and
`KILN_V400_MODULES` (`post-build.sh`).

The default root password is Kiln OS's (`root`), set by
`board/common/post-build.sh`.

## What is already in upstream's shape

- `/etc/kiln/device.json` with the id `flsunv400` (kiln_device.py's JSON
  format), and updates go only to the right printer.
- `vendor-files.txt` (PATH, SHA256, WHY) with an install-time and a
  start-up check.
- `/usr/lib/kiln/device/os-update` with upstream's exit codes.
- `umask 022` in the init scripts, SPDX `GPL-3.0-or-later` on Kiln's
  scripts.
- A saved clock at start (Kiln's `ad5x-clock`), so a pad without a
  network doesn't start in 1970.

## Mainline kernel

A mainline Linux 7.3 kernel with a device tree for the pad is in each
slot as an option (`kiln-v400-kernel mainline`). On it: Klipper, the
screen, touch, Wi-Fi (brcmfmac, `roamoff=1` for 802.11r networks), USB
Ethernet and the camera work.

Not ready to be the default:

- **USB stalls under heavy memory load.** The EHCI controller stops (the
  mainboard, Ethernet and the camera are lost together). It passed 25
  minutes of network and camera load, then stalled under memtester.
  FLSun's kernel passes the same test. Parked.
- **No backlight control.** The PWM backlight needs a driver change and a
  check of its polarity on the pad.
- **No codec.** Mainline has no driver for the A133's codec (FLSun's
  kernel drives it; a minimal one would follow the H616's in
  `sun4i-codec.c`), so the EAR jack is silent and the buzzer is the only
  output. The buzzer's GPIO chip number under mainline is not checked.
- **Kernel release string.** It must be built with a fixed `LOCALVERSION`
  so modules keep matching across rebuilds.

## What is left for an official build

1. **Move into the kiln-os tree**: done on the fork's `flsunt1` branch
   (above). Left: U-Boot and TF-A as Buildroot packages instead of the
   `uboot` stage, and the mainline kernel built in the tree.
2. **The root agent in device mode** and printer-health start-up
   confirmation (`[boot] confirm = "printer-stack"`): in the build, to be
   tested on the pad.
3. **Run kiln-checks** on the tree.
4. **Tests on the printer that still need a person there:** the USB stick
   install with the FLSun-files check, going back to stock, Wi-Fi and
   camera on the final build, a whole print and a long one,
   `LOAD`/`UNLOAD_FILAMENT`, `PAUSE`/`RESUME`, the lights, the buzzer
   during a print.
5. **The mainboard firmware prompt on FLSun's firmware**, on the
   printer: put FLSun's v0.10 back (`kiln-flsun-mcu flash-stock` needs a
   backup of it), see the question at start, flash from it.
   `kiln-flsun-mcu` is shared with the T1; on the V400 its settings
   (`board/flsunv400/t1-mcu.conf`, copied to `/data/ad5x/t1-mcu.conf` at
   the first start) name the port by USB path and set `EMMC=no`, and its
   eMMC commands also refuse
   wherever `mmcblk0` is not an eMMC.
6. **Clean commits for the pull request**, after the device issue is
   agreed.
