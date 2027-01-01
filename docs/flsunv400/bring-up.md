# FLSUN V400: bring-up notes

For maintainers. How the V400 build is made today, how its kernel is
built, and what is left before the V400 can be an official Kiln OS
device.

## How it is built

The V400 builds in the kiln-os tree, on the same Buildroot as every Kiln
device (`buildroot/PINS`), from `configs/flsunv400_defconfig`
(`tools/make_defconfig.py` makes it from `platform/a133`,
`board/common/common.defconfig` and `board/flsunv400/defconfig.fragment`):

    buildroot/board/flsunv400/build.sh                all four stages
    buildroot/board/flsunv400/build.sh system image   only these

The stages run in this order: `kernel system uboot image`. `system` needs
a built kernel (its Image, device tree and modules go in the rootfs): run
`kernel` first, and again after a change in `linux/`.

| Stage | What it makes |
|---|---|
| `kernel` | mainline Linux 7.3 with the pad's patches (`board/flsunv400/linux/build.sh`; `output-flsunv400-linux/out/`), see [The kernel](#the-kernel) |
| `system` | the system (`output-flsunv400/`): `rootfs.ext4`, the KILNBOOT and KILNLOG partitions, the update `flsunv400-system.ext4.xz` |
| `uboot` | the SPL, TF-A and U-Boot (`board/flsunv400/uboot/build.sh`, pinned commits and the pad's patches; `output-flsunv400-uboot/out/`) |
| `image` | the card image `flsunv400-sdcard.img.xz` (`board/flsunv400/image/assemble.sh`; `output-flsunv400-image/out/`) |

The pieces:

- `buildroot/platform/a133`: armv7 userland (Cortex-A7 tuning, NEON),
  glibc with Linux 6.12 kernel headers. glibc refuses to start on a
  kernel older than its headers; every kernel this platform starts is
  newer (mainline 7.3). An update on a card from before boot script 3,
  which could still start FLSun's 4.9 kernel, fails its trial start twice
  and goes back to the slot it came from. The headers let NetworkManager
  build (it needs 5.4 or newer), so the V400 runs the network as the
  other printers do ([network.md](../network.md)). The root ext4 has the
  usual features (64bit included), without a journal, as on the T1, and
  the random pool needs no haveged: the kernel's is ready in seconds.
- `buildroot/board/flsunv400/`: `device.toml`, the boot scripts
  (`boot.cmd`, `kiln-boot.cmd`), `post-build.sh`, `post-image.sh`,
  `image/` (the card's 9-entry GPT, `mkimage.py`), `vendor-files.txt`
  (empty), `linux/` (the kernel stage), `uboot/`, `toolchain.sh` (the
  Arm toolchain both share), `t1-mcu.conf`, the rootfs overlay and the
  USB installer (`installer/`).
- `buildroot/package/flsunv400-system`: the V400's half of the boot
  layer (card fit, A/B slots in `kiln-slot.txt` through `v400-slot.sh`,
  the removal of FLSun's files from older cards, the trial watchdog,
  KILNLOG, DHCP on USB Ethernet adapters on the old network way and
  their watchdog, Bluetooth's
  address and pairings, the display engine fix, the buzzer's udev rule
  and shell tool, the codec's mixer (`S34kiln-codec`) and default device
  (`asound.conf`, dmix)).
- `buildroot/package/flsun-system`: the half shared with the T1 (the
  data partition, the slot's confirmation, `kiln-flsun-update` with
  `kiln-v400-update` as a link, `os-update`, `card-gpt.py`), see
  docs/flsunt1/bring-up.md.
- `buildroot/patches/flsunv400`: BusyBox init and getty for the pad's
  serial console.
- `klipper/flsunv400/`: `flsunv400.cfg` (includes `klipper/flsun/flsun.cfg`,
  shared with the T1), the generic `printer.cfg`. Sound is Kiln's
  `[kiln_sound]` with two outputs, the buzzer and the codec
  (`device.toml` "sound.buzzer": `gpio_chip`, `gpio_line`, `card`;
  [sound.md](../sound.md)).

Nothing comes from FLSun's system: `vendor-files.txt` is empty, as on the
T1. The Wi-Fi firmware and NVRAM are linux-firmware's
(`post-build.sh` keeps only the BCM43430 files and links
`brcmfmac43430-sdio.AP6212.txt` as
`brcmfmac43430-sdio.flsun,speeder-pad.txt`).

The default root password is Kiln OS's (`root`), set by
`board/common/post-build.sh`.

## What is already in upstream's shape

- `/etc/kiln/device.json` with the id `flsunv400` (kiln_device.py's JSON
  format), and updates go only to the right printer.
- `vendor-files.txt` (PATH, SHA256, WHY), empty: no vendor files.
- `/usr/lib/kiln/device/os-update` with upstream's exit codes.
- `umask 022` in the init scripts, SPDX `GPL-3.0-or-later` on Kiln's
  scripts.
- A saved clock at start (Kiln's `ad5x-clock`), so a pad without a
  network doesn't start in 1970.

## The kernel

The V400 runs only mainline Linux 7.3, built in the tree by the `kernel`
stage (`board/flsunv400/linux/build.sh`):

- the source is kernel.org's `linux-7.3.tar.xz`, checked against a pinned
  SHA-256;
- `linux/patches/*.patch` (26 patches) are applied in order: the A100/A133
  display series and the IOMMU binding it needs, the pad's device tree and
  `flsun_speeder_pad_defconfig`, Wi-Fi, Bluetooth on `uart1`, the eMMC at
  HS200, CPU frequency scaling with a thermal trip, the PWM backlight, a
  fix that holds back a lone outlier reading of the thermal sensor, DCDC-A
  as the CPU's supply, an EHCI re-probe when the controller wedges, and
  the audio codec (0017-0021: its clocks, binding, driver and device
  tree), and the RTC with the AP6212's 32 kHz clock (0022-0026);
- the boot logo is `linux/logo_linux_clut224.ppm.gz` (the Kiln logo);
- the toolchain is the `uboot` stage's, the Arm GNU Toolchain 14.2.Rel1
  `aarch64-none-elf` (`board/flsunv400/toolchain.sh`);
- the release string is fixed, `7.3.0-kiln-v400`, so the modules keep
  matching across rebuilds; the build date and `user@host` are fixed too.

The output, in `output-flsunv400-linux/out/`, is `Image`,
`sun50i-a133-flsun-speeder-pad.dtb`, `kernel.release` and
`modules.tar.gz`. `post-build.sh` installs them into the rootfs:
`/boot/Image`, `/boot/sun50i-a133-flsun-speeder-pad.dtb` and
`/lib/modules`. Each slot's `kiln-boot.scr` starts its own kernel, and
`boot.scr`'s fallback starts the same one.

FLSun's 4.9 kernel is no longer used: since boot script 3 nothing is
copied from the pad's eMMC and there is no kernel choice (no
`kiln-kernel.txt`, no `kiln-v400-kernel`). On a card from before,
`S99kiln-slot` removes `flsun/` and `kiln-kernel.txt` from `KILNBOOT`
once the card's `boot.scr` is version 3 or newer.

On it: Klipper, the screen with its backlight, touch, USB Ethernet,
Bluetooth and the camera work. Wi-Fi (`brcmfmac`, `roamoff=1` for 802.11r
networks) with linux-firmware's AP6212 NVRAM is being tested.

The codec: mainline has no driver for the A133's, so patches 0017-0021
add one, an A100/A133 variant of `sun4i-codec.c` like the H616's
(playback only): the register map and power-up order come from
Allwinner's GPL sun50iw10 driver, and were checked against FLSun's 4.9
kernel playing a tone (same codec registers, sample count, PH7 high).
The audio clocks may now set pll-audio's rate (24.576 MHz for 48 kHz).
The card is `Codec`; the device tree routes the line and headphone
outputs both to the EAR jack's amplifier (PH7). Heard through the jack
2026-12-23: clean, both channels, at every stage's full gain a little
quiet on amplified speakers (as loud as the hardware goes).

Bluetooth's low-power clock: the AP6212 takes its 32 kHz clock from the
RTC's 32k output (`LOSC_OUT_GATING`, 0x07000060), which is off from reset.
Mainline had no RTC node for the A100/A133, so nothing switched it on:
Bluetooth answered no HCI command ("command 0xfc18 tx timeout") unless an
earlier system (FLSun's kernel) had left it on, because the RTC keeps it
until the power is cut. Wi-Fi works either way. Patches 0022-0026 add the
RTC (the R329's, which mainline supports: `"allwinner,sun50i-a100-rtc",
"allwinner,sun50i-r329-rtc"`), the A100's clock and pin controllers take
`osc32k` and `iosc` from it, and the pad's device tree feeds the output
straight from the 32.768 kHz crystal. It is the Wi-Fi's `mmc-pwrseq`
clock (on before the module is powered) and Bluetooth's `lpo`. The RTC's
own 32k clock stays on the internal oscillator: switched to the crystal
through `LOSC_CTRL` it gets no clock on this board (the counter stops).
So `rtc0` keeps time across warm restarts (about 5 % slow, which chrony
corrects); after a power cut it starts again from 1970 and Kiln's saved
clock takes over.

Known gaps:

- **USB stalls.** The EHCI controller can wedge (the mainboard, Ethernet
  and the camera are lost together); a Realtek RTL8152 adapter does it.
  Patch 0016 re-probes the controller when it happens and
  `kiln-net-watchdog` resets an adapter that stops sending, but an
  RTL8152 adapter is not recommended
  ([hardware.md](hardware.md#usb-ethernet-and-the-rtl8152)).

## What is left for an official build

1. **Move into the kiln-os tree**: done on the fork's `flsunt1` branch
   (above), with the kernel built in the tree (the `kernel` stage). Left:
   the kernel, U-Boot and TF-A as Buildroot packages instead of the
   `kernel` and `uboot` stages.
2. **The root agent in device mode** and printer-health start-up
   confirmation (`[boot] confirm = "printer-stack"`): both run on the
   pad. Tested: printer-health confirming an update's slot, and the
   agent running the mainboard tool (`mcu-flash`) for the screen. A
   printer-health check that fails (2026-12-26): slot B given an update
   whose Klipper doesn't start, both trials logged "klippy not answering
   after 300 s" and rebooted, U-Boot went back to slot A
   (`kiln_failed=b`), and the screen showed "Update didn't start".
   Since `[updates] package = "ext4.xz"` (as on the T1) the agent
   offers system updates once a release has the V400's file
   ([updates.md](../flsun/updates.md), "From the web interface or the
   screen").
3. **kiln-checks** (kiln-port-kit, 2026-12-26, against the pad on
   v0.0.0+dev.g99641ab): 19 passed, 4 skipped, 4 failed. The failures
   aren't the V400's: `kernel.rootfs_slot` (the checker reads only a
   named partition in `root=`, as on the T1), `klipper.config_warnings`
   (Kiln's own note that it replaces `BED_MESH_CALIBRATE`, issue #73) and
   the two `updates` checks (no `[updates] package` then; it has one
   now, item 2). The profile
   now describes the mainline kernel (device tree name, 32 bpp, the goodix
   touch name) and the accelerometer board.
4. **Tests on the printer that still need a person there:** going back
   to stock, a long print (hours), `SHAPER_CALIBRATE`,
   `LOAD`/`UNLOAD_FILAMENT`, `PAUSE`/`RESUME`, the lights, the buzzer
   during a print. The accelerometer board's flash from FLSun's firmware,
   its update and going back were tested on the pad (2026-12-26,
   [accelerometer.md](accelerometer.md)), as was the printer-health check
   failing on a trial slot (below). Done on the pad with a tester
   build from this tree (2026-12-24 and 25): the USB stick install
   (nothing read from the eMMC), its first update and an update that
   didn't start ([updates.md](../flsun/updates.md)), Wi-Fi with
   linux-firmware's AP6212 NVRAM, the camera, and a whole print through
   a real power cut
   ([setup-and-print.md](../flsun/setup-and-print.md#power-loss-resume)).
5. **The mainboard firmware prompt on FLSun's firmware**, on the
   printer: put FLSun's v0.10 back by hand and see the question at start
   (tested from the v0.13 firmware the pad runs). Klipper's card writer
   (`spi_flash`) can't write the V400 mainboard's card, whose slot is
   wired for SDIO, so on the V400 `kiln-flsun-mcu` writes nothing to the
   board: it puts `Robin_nano35.bin` in `mainboard-firmware/` for a
   computer to copy to the card (tested on the pad). The tool is shared
   with the T1; on the V400 its settings (`board/flsunv400/t1-mcu.conf`,
   copied to `/data/ad5x/t1-mcu.conf` at the first start) name the port
   by its USB id and set `EMMC=no` and `CARD_WRITE=no`, and its eMMC
   commands also refuse wherever `mmcblk0` is not an eMMC.
6. **Clean commits for the pull request**, after the device issue is
   agreed.
