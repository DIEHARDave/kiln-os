# FLSun deltas (T1, V400): setting up and printing

## The config

The printer's config is in three layers:

- **The factory config**, read only, replaced by each update:
  - **On the T1:** `/usr/share/kiln/klipper/flsunt1/flsunt1.cfg` (the
    T1's hardware and macros). It includes
    `/usr/share/kiln/klipper/flsun/flsun.cfg`, Kiln OS's print behavior
    shared by the FLSun deltas, and sets the T1's values in
    `[gcode_macro _FLSUN_MODEL]`. (A `printer.cfg` from before Kiln OS 1.3
    includes it by its old name, `/usr/share/ad5x/config/kiln-t1.cfg`,
    which still works.)
  - **On the V400**: `/usr/share/kiln/klipper/flsunv400/flsunv400.cfg`
    (the hardware), which includes the same `flsun.cfg` and sets the
    V400's values in `_FLSUN_MODEL`. (A `printer.cfg` from before Kiln OS
    1.3 includes it by its old name,
    `/usr/share/ad5x/config/kiln-v400.cfg`, which still works.)
- `printer.cfg` (in `printer_data/config`): this printer's values, the
  ones `SAVE_CONFIG` writes (the probe's Z offset, delta geometry, PID,
  input shaper, meshes). The values it starts with are the printer's
  nominal ones (the T1 Pro's on a T1).
- `local.cfg`: your lasting changes. Updates never touch it.

The printers' own values in `_FLSUN_MODEL`:

| Value | What it is | T1 | V400 |
|---|---|---|---|
| `prime_radius` | the prime line's arc, mm from the bed's center | 128 | 145 |
| `park_x` | print start's park position after homing | -130 | -140 |
| `probe_radius` | the largest circle print start meshes, mm | 115 | 148 |
| `load_fast` | `LOAD_FILAMENT`'s fast feed, mm | 70 | 50 |

The editable macros (`macros/*.cfg` in `printer_data/config`, from
`klipper/flsun/macros`) are shared by both printers too. A setting in
them left at 0 means the printer's own value from `_FLSUN_MODEL`. Kiln
copies them when missing; an update with a changed template replaces
them and keeps an edited copy as `<name>.cfg.bak-<date>`
([config-layout.md](../config-layout.md)). Changes that must survive
updates go in `local.cfg`.

## The probe

**On the T1:** the printer probes with a sensor built into the effector
(Klipper pin `!PA3`), always fitted, so the probe guard (`_KILN_PROBE`,
below) stays on. The bed's rim gives a little under the probe: Kiln
takes the median of 3 samples with a 0.15 mm tolerance, and keeps the
adaptive mesh's circle within 115 mm of the center.

### The V400's probe guard: read this first

The V400 probes with a level switch that clips onto the effector. An open
or missing switch reads "not triggered", so Klipper would drive the nozzle
into the bed. So probing is off until you turn it on. Only with the switch
fitted, and after `QUERY_PROBE` answered "TRIGGERED" while you pressed it
by hand and "open" when you let go, put this in `local.cfg`:

```ini
[gcode_macro _KILN_PROBE]
variable_enabled: True
```

While it is off, `PROBE`, `PROBE_CALIBRATE`, `PROBE_ACCURACY`, `DELTA_CALIBRATE` and
`BED_MESH_CALIBRATE` refuse with an error, and prints use the saved mesh
(`KILN_Z_MODE` shows `none`).

## Before the first print

With the bed empty (and, on the V400, the level switch plugged in):

1. `AUTO_DELTA_CALIBRATE`: delta calibration (bed 60 C, nozzle 140 C
   unless set), then saved.
2. `AUTO_FULL_BED_LEVEL`: a full bed mesh, then saved. Make a new mesh
   after every delta calibration.
3. `PID_CALIBRATE HEATER=extruder TARGET=220`, then `SAVE_CONFIG`.
4. `PID_CALIBRATE HEATER=heater_bed TARGET=60`, then `SAVE_CONFIG`.
5. Set the Z offset with HelixScreen's Z offset page.

*T1: probing and meshes tested on one printer (T1 Pro; adaptive meshes
before prints). `AUTO_DELTA_CALIBRATE` on Kiln: not tested yet (the
developer's delta calibration came from DeltaKit).*

*V400: not tested yet on Kiln: the developer's printer has no level
switch fitted; its delta calibration and mesh came from FLSun's system.*

## Printing

Slicer start G-code: `PRINT_START
BED=[bed_temperature_initial_layer_single]
EXTRUDER=[nozzle_temperature_initial_layer]` (Orca's names); end G-code:
`PRINT_END`.

- `PRINT_START` heats the bed while homing, soaks, makes a mesh of the
  print area (when `KILN_Z_MODE` is `mesh` and probing is on) and draws a
  prime line at the edge of the bed. On the T1 it first switches the
  hotend relay on.
- `KILN_Z_MODE MODE=mesh|none` chooses what happens to Z before each
  print: a new mesh of the print area, or the saved mesh and Z offset.
- `TEMP_MESH_SWEEP` saves a whole-bed mesh for each bed temperature, for
  `PRINT_START TEMP_MESH=1`.
- `PAUSE`, `RESUME`, `CANCEL_PRINT` and `M600` (pause for a filament
  change) are Kiln OS's. On the T1, `PAUSE` parks the head at the left
  edge (X-110, Y0), clear of the print.
- `LOAD_FILAMENT` and `UNLOAD_FILAMENT` heat (220 C unless set) and feed
  or pull the filament (on the T1, 100 mm); not while a print is running.
- `KILN_POWER_OFF_WHEN_COOL` shuts the printer (on the V400, the pad)
  down after the print once the nozzle has cooled.
- On the T1, `PRINT_END` and `CANCEL_PRINT` lift the head and home; they
  never switch the tower motors off (on a delta the head would slide down
  onto the print).

*T1: tested on one printer (T1 Pro): whole prints, adaptive meshes,
`PAUSE`/`RESUME`. `M600`, `LOAD`/`UNLOAD_FILAMENT` and
`KILN_POWER_OFF_WHEN_COOL`: not tested yet.*

*V400: tested on one printer: whole prints. `PAUSE`/`RESUME`, `M600`
and `LOAD`/`UNLOAD_FILAMENT`: not tested yet. Klipper reaches ready
with the stock mainboard.*

### Power-loss resume

After a power cut during a print, Kiln offers to continue it, with Kiln's
own resume (`[kiln_resume]`, as on the AD5X). While printing, the print's
state is saved at every new layer, once the nozzle is there, and every 10 s;
nothing to set in the slicer. At the next start the console says which print was interrupted
and at what height, and Mainsail, Fluidd and HelixScreen ask: Resume or
Discard. `RESUME_INTERRUPTED` shows it again,
`RESUME_INTERRUPTED CONFIRM=1` continues it, `CLEAR_INTERRUPTED` (or
FLSun's `PLR_DISCARD`) forgets it. Starting another print forgets it too.

The question comes once Moonraker is connected to Klipper, which after a
power cut can be a few seconds after Klipper is ready. If Moonraker is
restarted before it is answered, it asks again, and Mainsail opened later
still shows it. A notice about an update that didn't start comes first;
the mainboard firmware question, if there is one, comes after Discard.

The carriages of a delta don't hold their place without power, so the
resume first heats the bed back up (a cooled bed lets the part go) and
warms the nozzle to 140 C (anything stuck to the print comes loose instead
of tearing it off). It then lifts the nozzle 3 mm, slowly and straight up,
and homes all three towers (up, away from the print). It heats the nozzle,
primes a short line at the front edge of the bed, lifts to just above the
highest thing printed, crosses to where the print stopped and goes down
onto it. A print so tall that the nozzle can't reach the edge at that
height is primed above the middle of the bed instead. The resume goes on in
the layer the nozzle was in, so at most about 10 s of that layer is printed
twice. Objects printed one after the other work too. The part must still be stuck to the bed. A layer count the
slicer sent (`SET_PRINT_STATS_INFO`) is restored too.

On the T1 this replaces FLSun's resume, which saved only at the layer
changes the slicer reported and printed the whole interrupted layer again.

*V400: tested on one printer with four real power cuts, 10 to 25 minutes
without power; every print resumed and finished. Three were a 40 x 40 x 25
mm block cut at about 4.5 mm. The fourth was two blocks printed one after
the other, cut at 1.65 mm in the second, lower than the finished first,
which stayed untouched. The parts looked at show one thin, even ridge at
the cut and no shift. HelixScreen showed the question after a power cut.
Not tested yet: cuts higher up and tall, narrow parts.*

*T1: tested on one printer with two real power cuts (the same 40 mm block,
cut at about 4 mm, 10 minutes without power): both prints resumed and
finished, with one thin ridge at the cut and no shift seen on the printer's
camera. After the second, strings from the prime line stuck to a corner of
the block. HelixScreen showed the question after the cut. Not tested yet:
cuts higher up and tall, narrow parts.*

## What only the T1 has

- **Hotend relay** (pin PD6): powers the hotend heater. Kiln switches it
  on before any extruder heating (`M104`, `M109`,
  `SET_HEATER_TEMPERATURE`, `PID_CALIBRATE`) and at `PRINT_START`;
  `relay_on` / `relay_off` by hand.
- **Box fan** (PE2): `boxfan_on` / `boxfan_off`.
- **Part fan kick-start**: from below 10 %, a speed above 100/255 starts
  at 60 first and goes up 2 s later (FLSun's fix; the fan doesn't start
  from a stop at high speed).
- **Filament runout** (PE7): pauses only when the switch still reads empty
  a second later. `SET_FILAMENT_SENSOR SENSOR=filament_sensor ENABLE=0`
  turns it off (put it in `local.cfg` for good) if yours is faulty.

*Relay, box fan and fan kick-start: tested on one printer (T1 Pro).
Runout: not tested yet on Kiln.*

## Lights

`LED_ON` / `LED_OFF` switch the light on both printers.

- **On the T1:** the chamber light hangs off the **Linux board** (GPIO
  108, `F106 S1` / `F106 S0`), not the mainboard; there is no lit logo.

  *Tested on one printer (T1 Pro).*

- **On the V400:** `LED_ON` / `LED_OFF` switch the light strip (mainboard
  pin PE12) and `LOGO_ON` / `LOGO_OFF` the lit logo (PD11), as FLSun's
  config did.

  *Not tested yet on Kiln.*

## Sound

**The T1 has no buzzer** and no sound output: `M300`, `BEEP` and the
printer sounds are not in the T1's config.

**The V400's pad** has two sound outputs:

- **the buzzer**, a small active buzzer on the pad: it sounds at its own
  pitch for as long as it is on;
- **the EAR jack**, the A133's audio output: with a small speaker plugged
  in it plays real notes, any pitch ([sound.md](../sound.md)). It is
  quiet even at full volume: amplified speakers work best.

Every sound goes to one of them, the buzzer unless you pick the jack:

- On the screen: **Settings > Sound > Printer Sounds > Sound Output**,
  Buzzer or Speaker. From the console: `SOUND_SETUP OUTPUT=codec` sends
  the sounds to the EAR jack, `SOUND_SETUP OUTPUT=buzzer` back to the
  buzzer. The setting is kept, and HelixScreen's own sounds follow it.
- `M300 S2500 P200` beeps for 200 ms at 2500 Hz (the buzzer keeps its own
  pitch; `S0` is a rest). Beeps sent together play one after the other,
  so slicers' and macros' `M300` tunes work.
- `BEEP DURATION=200 COUNT=3 PAUSE=150` beeps 3 times, 200 ms each (each
  beep at most 5 s).
- Print events play short tunes (print started, complete, error,
  paused): `SOUND_SETUP` lists them and the volume, `SOUND_SETUP
  VOLUME=100` is the loudest on the jack, `SOUND_SETUP ENABLE=0` turns
  the printer's sounds off ([sound.md](../sound.md)).
- `kiln-v400-beep [MS] [COUNT]` beeps the buzzer from a shell.

On the jack a small speaker is loudest with high notes (2 to 3 kHz).
FLSun's own system used neither the buzzer nor the jack.

*Tested on one printer (V400 with a passive speaker in the EAR jack: the
buzzer, the jack, `M300` tunes, `BEEP`, an event tune), the jack under
FLSun's 4.9 kernel; HelixScreen's sounds and sound during a print: not
tested yet.*

## The web interface

Fluidd on port 80. `KILN_WEBUI NAME=mainsail` switches to Mainsail,
`KILN_WEBUI NAME=fluidd` back.

*Tested on one printer (T1 Pro).*

## Camera

A USB (UVC) camera on the printer's USB port (on the V400, the pad's USB
ports) appears as `/webcam/` in Fluidd, Mainsail and HelixScreen; its
settings are in `/data/ad5x/camera.conf` (on the T1, kept on the data
partition over updates).

*Tested on one printer (T1 Pro); tested on one printer (V400).*
