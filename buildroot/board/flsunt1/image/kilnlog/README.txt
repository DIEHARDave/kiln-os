Kiln OS for the FLSUN T1 / T1 Pro (experimental)

This card runs Kiln OS on the printer's Linux board. It never writes to
the printer's internal storage (eMMC): take the card out and switch on to
go back to FLSun's system.

This drive (KILNLOG) holds:
- wifi.conf: a Wi-Fi network to join at the next start (optional; or
  join one on the screen's network page).
- boot.scr: the card's boot script. Leave it alone.
- Kiln's logs and the mainboard firmware backups (mcu-backup).

The rest of the card (the system and your printer's data) is not readable
on a computer. Documentation: docs/flsunt1 in Kiln OS.
