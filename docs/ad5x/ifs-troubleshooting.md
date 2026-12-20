# IFS troubleshooting

The IFS (4-colour filament system) talks to the printer over a serial link.
If the link drops, for example from a loose cable or after a replug, the
printer keeps trying to reconnect on its own, every 10 seconds, so no restart
is needed for a brief drop.

The IFS is shown as **not available** (`printer.ifs.error` and the IFS panel
show the reason) until it answers again.

## If the IFS does not come back in line

1. Check the cable between the IFS and the printer. Make sure it is seated at
   both ends.
2. Wait about 30 seconds after reseating the cable. The printer retries on its
   own.
3. If it still does not come back, reboot the printer.
4. If it is still not connected after a reboot, check the error text in the
   IFS panel. It gives the port and the reason. Report it with the Klipper log
   (`klippy.log`).

## The light on the IFS

With the IFS on Klipper firmware, the light shows what the IFS does:
green when it is ready, blinking green while it works, red after a
problem. Red stays until the next load or unload works, or until
`IFS_RESET`. Off means Klipper is still starting, the touch screen is
asleep and no print runs, or the light was switched off with
`IFS_LED ENABLE=0` (`IFS_LED ENABLE=1` turns it on again). See
`docs/ad5x/mcu-flashing.md`, "Status light".

## Cut

Before each colour change the toolhead pushes the cutter lever on the
left (at about X -2.5, Y -7.5) and the blade cuts the filament. Each
printer's lever sits a little differently. Stock keeps a per-printer
correction (`CutXOffset`/`CutYOffset`), which Kiln reads once into
`unit.cfg` (`cut_x_offset`, `cut_y_offset`; the cut is at X
`cut_x_offset` - 2.5).

**The head jerks back at the cut, or the lever stays down after it**
(issue #120): the head pushes past the point where the lever bottoms
out, and the X motors skip. Find where the lever really bottoms out on
your printer:

1. Unload the filament from the toolhead (the blade would cut it), with
   no print running. Check that the nozzle is empty: the toolhead sensor
   is not always right.
2. With the head away from the lever, run `GET_CUT_VALUE`, then press
   the lever slowly by hand, to half way and all the way down, with a
   `GET_CUT_VALUE` at each. The value should change clearly (by much
   more than 0.03) and keep changing until the lever is fully down. If
   it stops changing before that, don't save a calibration: the cut it
   finds would be too shallow to go through.
3. `KILN_CUT_CALIBRATE SHOW=1` shows the cut X in use (normally -2.50).
4. Run `KILN_CUT_CALIBRATE SAVE=0 VERBOSE=1`: it measures without
   saving. The printer homes if needed, moves to X 20 by the lever, reads
   the cutter sensor there, then steps into the lever at 10 mm/s, 0.2 mm
   at a time until the reading starts to change, then 0.1 mm at a time.
   Where the reading stops changing, the lever has bottomed out. The cut
   X is that point 0.2 mm deeper (`MARGIN=` 0 to 0.5 changes it). It
   takes about a minute; each step prints its X and reading. It ends at
   Y 10 and homes X again. A clunk or a jerk means the motors skipped:
   don't save, report it.
5. The reading where it bottomed out should be the one you saw with the
   lever fully down in step 2. Run step 4 again: the two results should
   agree within 0.1 mm.
6. `KILN_CUT_CALIBRATE VERBOSE=1` saves it (`cut_calibration` in
   `variables.cfg`), and every cut uses it from then on. It stays through
   updates and isn't reset by the setup wizard. If you change
   `cut_x_offset` in `unit.cfg` later, the cut goes back to that one
   until you calibrate again.
7. Load a slot and change colour once outside a print: the strand should
   be cut through and the head should not jerk. If not,
   `KILN_CUT_CALIBRATE RESET=1` goes back to `unit.cfg`'s cut.

For a careful first run, `SET_GCODE_VARIABLE MACRO=_KILN_CUT_CAL
VARIABLE=past VALUE=0.5` before step 4 keeps the scan within 0.5 mm of
the cut X in use (until Klipper restarts).

It stops, backs the head off the lever and saves nothing when:

- the reading never changes up to the cut X the printer already uses
  (the sensor does not see the lever; it never pushes deeper than that
  in this case);
- the lever keeps moving 1.5 mm past that cut X without bottoming out;
- the lever is already touched at the start (X 4);
- the cut X it finds is more than 1.5 mm deeper or 0.5 mm shallower than
  that cut X;
- the reading has not gone back to where it was at X 20 after the head
  left the lever (the lever may be stuck down: check it by hand).

It is refused with filament in the toolhead, during a print or a pause,
while the IFS is busy, and when a `_KILN_CUT_CAL` setting in `local.cfg`
is out of range. `RESET=1` is refused during a print or a pause. The X
and Y motor currents are not changed, and the speed factor is 100 % for
the run (yours comes back after it).
The settings (start X, steps, margin, limits, thresholds) are the
variables of `[gcode_macro _KILN_CUT_CAL]` in `ad5x.cfg`; `local.cfg`
can change them.
