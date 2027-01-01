# Colour changes: less purge, less time

For the AD5X with the IFS, on either IFS firmware. Everything here is off
by default: without settings a colour change purges as Flashforge's firmware
does. Settings go into `local.cfg` (`docs/config-layout.md`), then
`FIRMWARE_RESTART`. None of it is on the touch screen.

It only matters for changes that purge at the box. With a prime tower (purge
mode 0) the printer primes 12 mm and the slicer's tower does the purging:
the lengths, speeds and flush settings below don't apply to those changes.

## What a change purges today

One round is a 90 mm push (IFS and extruder together) and a 90 mm flush
(extruder alone), 180 mm of filament, about 0.54 g of PLA. A change needs
one round when the colours' flush volume is 400 or less, else two (360 mm).
The volume comes from the two slot colours, with the formula Bambu Studio and
OrcaSlicer use. Black to white needs 559, white to black 79, and both get at
least 180 mm.

## Purge by colour

```
[ifs]
purge_by_color: True
#purge_multiplier: 0.7
#purge_head_length: 85
```

A change then purges

    purge_head_length + volume x purge_multiplier / 2.405   (mm, rounded up)

and never more than it would without the setting. `purge_head_length` is the
way from the toolhead sensor to the nozzle tip: until that much is fed, only
the old colour comes out. 2.405 mm² is the cross-section of 1.75 mm filament.
At least 20 mm follow the head length.

| Change | Volume | Without | With |
|---|---|---|---|
| White to black | 79 | 180 mm | 108 mm |
| Black to white | 559 | 360 mm | 248 mm |
| Red to blue | 237 | 180 mm | 154 mm |
| The same colour in another slot | 60 | 180 mm | 105 mm |

The full length stays for:

- a slot without a colour or a material set,
- a change to another material (type as set for the slot),
- the print's first colour, and a change when Kiln OS doesn't know what is in
  the nozzle: the first one after a start of Klipper, the one after a change
  that stopped halfway or only primed, or when the loaded slot was given
  another colour or material since its purge,
- a load into an empty toolhead, unless it is an auto-refill from a known slot,
- `IFS_SWAP` with `FLUSH=` or `ROUNDS=`, and `sensor_purge: True`.

The console says at each change what it does: "IFS: purge 108 mm for slot 1
to 2 by colour (180 mm without purge_by_color)", or the full length and why.

The slots' colours must be right: black set for a slot that holds white gives
a purge that is too short. `purge_multiplier` 0.7 is an estimate, not a
measurement on a printer. OrcaSlicer's own flush volumes are not used
(`docs/orcaslicer.md`).

### Measure it

Use your darkest and your lightest slot, the same material in both, colours
and types set. Example: black in slot 2, white in slot 1.

1. `IFS_PURGE_TEST FROM=2 TO=1 COUNT=20`. It heats, changes from slot 2 to
   slot 1 with the push only (90 mm) and puts 20 dots of 10 mm each on the
   front of the bed, left to right, row by row. Filament: about 1 g, and a
   normal purge more when slot 2 isn't loaded yet.
2. Find the first dot without any black in it, under a bright light, next to
   the last one. Dot 9, for example.
3. Clean after: 90 + 9 x 10 = 180 mm.
4. New multiplier = (clean after - 85) x 2.405 / volume. Here
   (180 - 85) x 2.405 / 559 = 0.41. Add a margin: 0.5.
5. Do it again with another pair (red to white has volume 586) and keep the
   larger number.

Don't run `IFS_PURGE_RESULT` after it: that saves one length for every
change. If you did, `IFS_SET_FLUSH RESET=1` forgets it. With a saved length,
purge by colour can only make a purge shorter than that length.

## Push and flush speed

The push and the flush run at 300 mm/min of filament, 12 mm³/s. A nozzle that
melts more can go faster:

```
[ifs]
purge_flow_pla: 19
purge_flow_petg: 10
purge_nozzle: 0.4
```

The values are mm³/s, 4 to 40; mm/min = value x 60 / 2.405. A change runs at
the slower of its two materials; one without a value counts with the usual
speed. `purge_nozzle` is the nozzle the values were measured with: with a
smaller one they never make a purge faster.

There is no default because the right value depends on the nozzle, the
filament and the temperature. For comparison, OrcaSlicer's own AD5X profiles
have a max flow of 21 mm³/s for PLA with the 0.4, 0.6 and 0.8 nozzles and 8
with the 0.25, PETG 10 to 12, silk PLA 12, TPU about 3.5. Those are slicer
limits, not measurements of a purge. Stay below them.

### Measure it

Load the filament and note its temperature. Then, in the console:

```
G28
G90
G1 X110 Y110 Z150 F6000
M109 S220
M83
G1 E20 F300
```

Pull the string off. Then one of these at a time, taking the piece off and
naming it before the next (100 mm each, about 0.3 g of PLA):

| Command | Flow |
|---|---|
| `G1 E100 F300` | 12 mm³/s |
| `G1 E100 F480` | 19 mm³/s |
| `G1 E100 F600` | 24 mm³/s |
| `G1 E100 F720` | 29 mm³/s |

`TURN_OFF_HEATERS` at the end. Stop at the first one where the extruder
clicks, or where the string comes out rough, with bubbles or in jerks. Weigh
the pieces if you have a scale that shows 0.01 g: one that is more than 3 %
lighter than the first was too fast too. Set the last good flow less 20 %,
not above the value in OrcaSlicer's profile, and set `purge_nozzle` to your
nozzle.

## Pauses

Each purge round has three pauses of 3 s, taken over from Flashforge's
firmware. After the push and after the flush the fan blows on the blob, which
hardens and lets go of the nozzle. Between them the fan is off and the nozzle
gets back to its temperature before the flush. (Flashforge doesn't say what
they are for; this is what the moves around them show.)

```
[gcode_macro _KILN_IFS_PURGE]
variable_cool_time: 1.5
variable_heat_time: 1
```

0 to 10 s each. `heat_time` below 3 stays 3 s when the nozzle is more than
3 °C under its target. Try it without a restart, until the next one:

```
SET_GCODE_VARIABLE MACRO=_KILN_IFS_PURGE VARIABLE=cool_time VALUE=1.5
SET_GCODE_VARIABLE MACRO=_KILN_IFS_PURGE VARIABLE=heat_time VALUE=1
IFS_SWAP CHANNEL=2
IFS_SWAP CHANNEL=1
```

Watch the box: the blob has to fall into it at every wipe and the nozzle has
to leave without a string. If one stays, go back up by 0.5 s.

## The rest of a change

Most of the time is the filament's way out of and back into the toolhead.
With Flashforge's IFS firmware `IFS_TUNE` finds the fastest feed speed for
your tubes (saved as `ifs_speed`, used instead of `load_speed`); with
Klipper firmware on the IFS the speed stays at `load_speed`, unless an
`ifs_speed` was saved before.
