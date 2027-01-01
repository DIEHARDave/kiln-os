# OrcaSlicer profiles for the Creator 5 Pro (Kiln)

Flashforge's own Creator 5 Pro presets, which ship with OrcaSlicer, with only what Kiln OS
needs changed. Each file here inherits its Flashforge preset and lists just the
differences, so Flashforge's speeds, retraction, cooling and filament settings come
straight from OrcaSlicer and follow its updates.

## Import

1. In OrcaSlicer, add Flashforge's **Creator 5 Pro** with the 0.4 nozzle (the printer
   selection, under Flashforge). The Kiln presets build on it; without it OrcaSlicer
   refuses them ("can not find parent").
2. **File > Import > Import Configs...**, pick the five JSON files (or a zip of the
   `machine/`, `process/` and `filament/` folders).
3. Choose the printer **Creator 5 Pro 0.4 nozzle (Kiln)**.

Every Flashforge process and filament made for the Creator 5 Pro 0.4 shows up with it
(PLA, PETG, ABS, TPU...), as well as the Kiln presets below.

## What differs from Flashforge's presets

| Folder | Preset | Inherits | Changed |
|---|---|---|---|
| `machine/` | `Creator 5 Pro 0.4 nozzle (Kiln)` | `Flashforge Creator 5 Pro 0.4 nozzle` | Kiln's G-code: `PRINT_START` (bed, first tool, each used tool's temperature, chamber), `PRINT_END`, `PAUSE`, layer lines for the screen, `T[next_extruder]`. Machine limits as Kiln's config: 600 mm/s, 30,000 mm/s² (Kiln limits each motor, so diagonals run slower than the slicer estimates). Tool change time 20 s (measured with the next tool preheated in its dock). |
| `process/` | `0.20mm Standard @Kiln Creator 5 Pro` | `0.20mm Standard @FF C5` | Object labels on: `PRINT_START` meshes only the objects' area and primes beside them (Flashforge's turn them off). Prime tower off. Everything else, accelerations included (up to 10,000 mm/s²), is Flashforge's. |
| `filament/` | `Flashforge HS PETG @Kiln Creator 5 Pro` | `Flashforge HS PETG @FF C5P` | 245 C (Flashforge's: 235 C), the bed at 85 C for the first layer and 75 C after, pressure advance 0.055 (Flashforge's: 0.0325). |
| `process/` | `0.20mm PETG Slow @Kiln Creator 5 Pro` | `0.20mm Standard @FF C5` | As Kiln's Standard, and slow: walls 40/60 mm/s, first layer 20, accelerations 500-2,000 mm/s², a 5 mm brim, travel kept inside the part where it can be. |
| `filament/` | `Flashforge HS PETG Slow @Kiln Creator 5 Pro` | `Flashforge HS PETG @FF C5P` | As Kiln's PETG, with 230 C (240 C first layer), pressure advance 0.095, at most 6 mm³/s, layers of at least 15 s and 0.8 mm retraction. For the slow process: too cold for the fast ones. |

Flashforge's other processes work too, with their labels off: the mesh then covers the
whole plate and the prime line runs along its edge.

## PETG

Use the two **PETG Slow** presets together when a part has to succeed. They took a small part from
28 to 64 minutes, and are what worked on the bench printer (2026-12-21/22): one tool (T1), one
filament (Flashforge HS PETG, dried), textured plate, about 7 hours of printing.

- **230 C** strung less than 235-245 C.
- **Pressure advance 0.095** (the Slow filament) came from towers at 40/60 mm/s and 230-235 C, on T1.
- **Pressure advance 0.055** (the regular filament) came from towers at the Standard process's
  speeds: outer walls 200 mm/s, inner about 226, 245 C (2026-12-27, T2, red). Corners were good at
  0.050 and sharp at 0.065, and ragged from 0.080 up. The other tools are untested at these speeds.
- **0.8 mm retraction** strung least; longer didn't help.
- The values go with Kiln's extruder driver setup and `rotation_distance` 18.2
  ([../klipper.md](../klipper.md)).

## Things to know

- **Several tools in one print.** `PRINT_START` picks the first tool up cold, heats it over
  the plate where the prime line starts, draws the line and prints; the other tools the file
  uses wait in their docks at an idle temperature (170 C). A tool change
  takes about 20 s: OrcaSlicer's G-code heats the next tool in its dock beforehand. One that
  isn't hot yet heats at the purge spot, about 45 s. The process has the prime
  tower off: each tool keeps its own filament, so there is nothing to flush.
- **The bed mesh covers X 0-242 mm and Y 0-250 mm** of the 256 mm plate; outside it the mesh's
  edge is used.
- Each tool's offset (X/Y and nozzle height) is the printer's (`KILN_Z_OFFSET`,
  `KILN_XY_OFFSET`, the printed alignment); nothing here sets offsets.

Checked with kiln-orca's `validate.py` against OrcaSlicer's option lists (main, after 2.5.4,
2026-12-14): every key known. The PETG presets: sliced with OrcaSlicer 2.5.4 (2026-12-22), every
value in the G-code as set here.
