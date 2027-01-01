# FLSun deltas (T1, V400): back to FLSun's system

Kiln OS runs from the microSD card. The eMMC, where FLSun's system lives
(on the T1's Linux board, in the V400's Speeder Pad), is left as it is.

- **On the T1:** Kiln doesn't read it; it only adds the mainboard
  firmware tool and its backups there
  ([install.md](install.md#before-you-start-the-mainboard-firmware)).
- **On the V400:** Kiln never writes it; the installer and the first start only read FLSun's
  kernel, device tree and Wi-Fi firmware from it.

If Kiln was installed on the T1's eMMC, restore the backup the install
made first, or, without it, write FLSun's factory image and put the saved
settings back ([emmc-install.md](emmc-install.md#back-to-flsuns-system)).
Keep a Kiln card for that: with it the printer still starts if the power is
cut while the eMMC is written.

To go back:

1. Switch the printer off.
2. Take the microSD card out (of the Linux board's slot on the T1, of the
   pad on the V400).
3. Switch on. The boot ROM finds no card and starts FLSun's system (or,
   on the T1, DeltaKit) from the eMMC, as before Kiln.

To use Kiln again, put the card back in and switch on.

What stays where:

- **FLSun's system and its settings** are on the eMMC, unchanged.
- **Kiln's printer config, Moonraker's database, your G-code files and
  the saved Wi-Fi** are on the card's data partition (`KILNDATA`,
  [wifi.md](wifi.md)). They stay on the card while it is out.
- **The mainboard firmware** is not part of either system. Kiln works
  with FLSun's own. If you flashed Kiln's (v0.13):
  - **On the T1:** FLSun's own system can't talk to it. Run
    `kiln-flsun-mcu flash-stock` first from Kiln (from FLSun's system or
    DeltaKit, where Kiln put a copy of the tool and the backup:
    `kiln-t1-mcu flash-stock`), then
    take the card out. DeltaKit works with either. With FLSun's factory
    image (`kiln-flsun-factory write`, [emmc-install.md](emmc-install.md)),
    `write` puts FLSun's firmware back itself, from a backup.
  - **On the V400:** FLSun's system may refuse it. Flash FLSun's mainboard
    firmware back the way FLSun's documents describe (a microSD card in
    the mainboard). `kiln-flsun-mcu flash-stock` from Kiln is the other way
    ([install.md](install.md#before-you-start-the-mainboard-firmware));
    it is not tested on the V400 yet
    ([bring-up.md](../flsunv400/bring-up.md#what-is-left-for-an-official-build)).

*Tested on one printer (T1 Pro): with the card out, the eMMC's system
starts; `flash-stock` from Kiln.*

*Tested on one printer (V400): with the card out, FLSun's system starts.*
