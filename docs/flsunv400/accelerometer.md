# FLSUN V400: the accelerometer board

The V400's ADXL345 is not on the mainboard. It sits on a small USB board
of its own, which runs Klipper too: FLSun's v0.10.0-455. Klipper needs
the same version on every MCU, so Kiln OS's Klipper can't use that board
until it runs Kiln's firmware. Kiln OS puts Kiln's firmware on the board over its own USB
cable, with no bootloader, no ST-Link and no power cycle, in about two
minutes. Hardware-tested on one V400 on 2026-12-26, along with going back
to FLSun's firmware.

## What you see

At every start, before Klipper, `kiln-flsun-adxl boot`
(`S60kiln-flsun-mcu`) looks for the board on USB:

- **Kiln's firmware on it:** it writes the board's config to
  `/run/kiln/adxl/adxl.cfg`, which `flsunv400.cfg` includes
  (`[include /run/kiln/adxl/*.cfg]`): `[mcu adxl]` by its by-id name,
  `[adxl345]` (cs `adxl:PA4`, `spi1`) and `[resonance_tester]` (probe
  point 0, 0, 20). `ACCELEROMETER_QUERY`, `MEASURE_AXES_NOISE` and
  `SHAPER_CALIBRATE` work.
- **FLSun's firmware on it:** no config, so Klipper starts as before. On
  the screen (HelixScreen, Fluidd, Mainsail) a prompt **Accelerometer
  firmware** offers **Flash** or **Keep stock**. It comes after the
  start's other questions (a failed update, an interrupted print, the
  mainboard's firmware). Keep stops it at start until a Kiln OS update ships another
  firmware for the board.
- **Not plugged in:** nothing, and Klipper starts without it.
- **Unplugged while Kiln runs:** Klipper stops ("Lost communication with
  MCU 'adxl'"), as with any MCU it loses. `kiln-flsun-adxl hotplug`
  (udev, `66-kiln-adxl.rules`) takes the board's config away, so Klipper
  doesn't wait for it, and restarts Klipper's firmware connection when it
  stopped over the board. A print that was running stops either way.
- **Plugged in while Kiln runs:** with Kiln's firmware the config is
  written again and the console asks for a `RESTART` (not done by itself:
  the heaters would go off); with FLSun's it points to `KILN_ADXL`.

`KILN_ADXL` (a macro in the screens' lists) shows the prompt again; when
the board wasn't plugged in at start it offers **Check** instead. Flash
or Check is `KILN_ADXL_FLASH`: it asks the root agent (`adxl-flash`,
`/usr/lib/kiln/device/adxl-flash`), which runs `kiln-flsun-adxl flash
--yes` with its output on the touchscreen and in `/kiln/adxl-flash.out`,
then restarts Klipper. On a board that runs Kiln's firmware already it
only writes the config. It is refused while a print runs.

Your own `[adxl345]` in `printer.cfg` or `local.cfg` turns this off:
nothing is written. `ADXL=no` in `/data/ad5x/t1-mcu.conf` turns off the
check and the prompt.

## How the flash works

The board is a GD32-type STM32F103 clone (the CPUID says Cortex-M4, the
density word 128 KB flash and 32 KB RAM), 8 MHz crystal, USB on
PA11/PA12, with **read protection on** and no bootloader: FLSun's
firmware starts at 0x08000000 and ends below 0x6000. Read protection
write-locks the first 4 KB, so page 0 can never change. FLSun's reset
handler in page 0 only sets the stack and jumps to 0x08001538, which is
in page 2 and can be written.

`kiln-flsun-adxl flash` (in `kiln-flsun-mcu`; root):

1. Checks the board: the firmware's version, the flash and RAM size,
   FLSun's reset handler bytes, and that the firmware has `debug_write`.
2. **Backup:** reads the whole 128 KB with Klipper's `debug_read` into
   `/data/kiln-mcu-backup/adxl-<first 8 of the chip UID>/`
   (`adxl_flash_128k.bin` and `info.json` with its sha256), about 30 s.
   Kept on the card; copy it off too.
3. Writes Kiln's image (`mcu/adxl/klipper.bin`, built from Kiln's
   Klipper with `flsun-adxl.config`, at 0x08007000) with `debug_write`
   to the flash controller while FLSun's firmware runs from below, and
   reads it back.
4. Loads `mcu/adxl/ramflash.bin` into RAM the firmware doesn't use
   (0x20005000 to 0x20008000) and points VTOR at a RAM vector table
   there. The next interrupt runs it: it erases page 2, writes the
   16-byte `shim.bin` (stack and jump to 0x08007000) at 0x08001538, and
   resets the board. If the erase is refused or the page isn't blank
   after it, it writes nothing and resets into FLSun's firmware.

The board comes back on USB under the same by-id name (the serial number
is still the chip ID) running Kiln's Klipper. Only a power cut during
step 4 (a few milliseconds) would leave it unable to start. An ST-Link on
its SWD pads would then be needed: removing read protection erases the
chip, then write the backup or Kiln's image with the shim.

A later Kiln OS with another Klipper version: the board runs Kiln's
older firmware (the shim is there), so it isn't in Klipper's config and
the prompt offers the new one. The flash writes the new image at
0x08013800 while the old one runs, then the RAM flasher copies it over
0x08007000. That takes about 2 s, the only window a power cut would
matter.

**Back to FLSun's firmware:** `kiln-flsun-adxl rollback` (root, over
SSH; asks `ROLL BACK ADXL`, `--yes` skips it). It writes FLSun's pages
0x1800 to 0x6000 back from the backup while Kiln's firmware runs, then
page 2 with the RAM flasher, and resets the board. It refuses while
Klipper is connected to the board: take the board's config away first
(set `ADXL=no`, restart). Tested: the board came back on v0.10.0-455.

`kiln-flsun-adxl status` (`--json`) shows the board, its firmware and the
config. `/run/kiln/adxl.json` is what the boot check found; Klipper's
module reads it for the prompt.
