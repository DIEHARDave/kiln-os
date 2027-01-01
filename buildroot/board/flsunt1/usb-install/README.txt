Kiln OS USB installer for the FLSUN T1 Pro (EXPERIMENTAL)

This replaces FLSun's system on the printer's eMMC with Kiln OS. A backup of the whole eMMC goes to the USB stick
first: keep it, it is the way back to FLSun's system.

Your settings and files (printer.cfg with the bed meshes, Moonraker's
database, the G-code files, DeltaKit and other add-ons in /home/pi, the
screen's and the Wi-Fi settings) are saved to the stick too, always:
kiln-usb-install/flsun-settings-<time>.tar.gz.

You need:
- a USB stick of 8 GB or more, FAT32, with 5 GB free plus room for the
  settings (up to about 1 GB);
- a microSD card with Kiln OS for this printer (the card image of the same
  release, written as in docs/flsun/install.md). It repairs the printer if
  the install fails half way, so the installer asks for it and stops
  without it. Keep it out of the printer until the installer asks.

1. Copy T1update.zip to the stick (into its top folder, not unpacked).
2. Put the stick in the printer and start the installer over SSH (FLSun's
   system 1.0.9.8 or later, or DeltaKit; user root), with the stick in:

       mkdir -p /tmp/kiln && cd /tmp/kiln
       unzip -o /home/pi/printer_data/gcodes/USB-DISKA/T1update.zip
       bash update.sh

   FLSun's own update button (Settings, About) can't start it: it only
   installs FLSun's online updates.
3. The printer restarts into the installer. When the screen asks, put the
   Kiln OS microSD card into the slot in the printer's base. It backs up the eMMC to the
   stick (about an hour), installs Kiln OS and restarts into it. Leave the
   stick and the card in and don't switch off meanwhile. At the end the
   screen asks to take the card out.
4. Copy the stick's kiln-usb-install folder (the backup and the
   settings) to a computer and keep it.

In a hurry? An empty file KILN-NO-BACKUP.txt next to
T1update.zip skips the eMMC backup: the install takes about 10 minutes
and the stick needs only 1 GB free plus the settings. The way back is
longer then: FLSun's factory image (kiln-flsun-factory), DeltaKit or the
add-ons installed again, then the saved settings put back
(flsun-settings.sh restore).

If the installer stops before it writes anything, it puts everything back
and FLSun's system starts again. kiln-usb-install/install.log on the
stick says what happened.

Back to FLSun's system: start the printer from a Kiln OS microSD card and
run kiln-emmc-install restore with the backup, or write FLSun's factory
image and put the settings back (docs/flsun/emmc-install.md).
