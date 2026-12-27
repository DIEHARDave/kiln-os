# Creator 5: the tool lock

A tool can be on the carriage without being pulled all the way in. No switch shows it. Kiln
closes the lock in two steps since 2026-12-26: stock's fast turn, then a slow squeeze. This page
has the symptoms, what we measured, the settings, and what to do after changing them.

Everything here comes from one printer, a Creator 5 Pro, after its toolhead had been taken apart
and put back together. We don't know yet how other printers compare.

## What to do

- **After an update that changes the lock, or after setting `squeeze_move` yourself:** measure
  the nozzle heights and X/Y again (screen: Calibration, Z offset, Option 2) before you print.
  They belong to the lock they were measured with.
- **Going back to a version without the squeeze:** the same. On our unit the tools then hang
  0.2 mm lower than the saved heights say, so the nozzle starts the first layer that much too
  close to the plate.
- **After the carriage or toolhead was apart:** Calibration, Tool docks first. It checks the
  docks and can measure the heights and X/Y at its end.

## Symptoms

- Nozzle heights that all read about the same amount too low, or one tool that reads lower than
  its paper test.
- X/Y that comes out differently at each calibration.
- First-layer lines that land beside where they should, depending on the direction they are
  printed in.
- A nozzle that gives a little when it is pushed sideways.

## Why nothing reports it

Each tool has two switches, and the lock has one:

| Switch | Says | Doesn't say |
|---|---|---|
| Dock (`dock_t<n>`) | the tool is in its dock | |
| Grip (`grip_t<n>`) | the tool touches the carriage. It closes on arrival, before the lock motor turns, and opened only about 8 mm out on the way back | whether the lock is closed |
| Lock endstop (PC15) | the lock is open | whether it is fully closed |

So a tool that is half locked and one that is fully locked read the same.

## What we measured

On the alignment bowl ([tool-alignment.md](tool-alignment.md)), 2026-12-26 and 27, all cold. The
probe pin is fixed to the carriage and doesn't go through the lock, so it serves as the control:
its center stayed within 0.005 mm across four tool changes, and its eight rim touches always
fitted the same circle.

**T2 picked up again and again.** Centers and floor heights as measured, in mm:

| Lock | X | Y | Floor |
|---|---|---|---|
| fast only | 16.070 | 213.562 | 1.514 |
| fast only | 15.966 | 213.632 | 1.501 |
| with squeeze | 15.521 | 213.535 | 1.313 |
| with squeeze | 15.519 | 213.533 | 1.315 |
| with squeeze | 15.521 | 213.538 | 1.311 |
| with squeeze | 15.516 | 213.543 | 1.322 |

With the fast turn alone, T2 also moved while the rim pushed on it: in one pass the first touch
came 0.17 mm early and the last one 0.29 mm late.

**All four nozzle heights** (mm below the pin):

| Tool | Fast only | With squeeze | Change |
|---|---|---|---|
| T0 | 3.182 | 2.976 | −0.206 |
| T1 | 3.314 | 3.100 | −0.215 |
| T2 | 3.439 | 3.216 | −0.223 |
| T3 | 3.190 | 2.999 | −0.192 |

T1's and T2's new heights are within 0.02 mm of their last paper tests, from before the toolhead
was apart (3.119 and 3.225).

**X/Y from T0**, three runs with the squeeze, one of them in reverse order, with a restart between
the first and the second: T1, T2 and T3 repeated within about 0.02 mm.

**In print.** T1 used to lay lines printed forward and backward beside each other. Six patches
of spaced 45° lines, one layer, the same file, measured on photos of the plate:

| Patch | 2026-12-23 | 2026-12-27 |
|---|---|---|
| 1 | 0.086 mm | 0.018 mm |
| 2 | 0.069 mm | 0.004 mm |
| 3 | 0.062 mm | 0.001 mm |
| 4 | 0.037 mm | 0.002 to 0.006 mm |
| 5 | 0.025 mm | 0.005 mm |
| 6 | 0.044 mm | 0.006 mm |

T0 measured 0.005 to 0.011 mm on December 22. Between T1's two tests the toolhead was
reassembled *and* the squeeze was added, so this shows that the offset is gone, not how much of
it was the lock.

## The likely cause

Stock's fast turn runs the small geared lock motor at 0.25 mm/s, more than 100 motor turns a
second by its configured gearing. A stepper has little torque at that speed, so it can stall
before the lock is fully closed. The slow squeeze runs at a twelfth of the speed with the same
current. We haven't measured the motor's torque, and nobody has looked inside the lock.

Stock has a slow turn too: its `MOTOR_GRAB2` macro moves 0.03 mm at 0.02 mm/s, and its app uses
it when it calibrates the docks ([stock-klipper.md](stock-klipper.md), "The tool changer").
Kiln's squeeze has the same travel and speed, at every pick-up.

## Settings

In `[creator5_toolchange]`; the values are `creator5.cfg`'s:

| Option | Value | Without it | What |
|---|---|---|---|
| `squeeze_move` | 0.03 | 0 (no squeeze) | travel of the slow turn, mm, at most 0.1 |
| `squeeze_speed` | 0.02 | 0.02 | mm/s, at most `grip_speed` |
| `squeeze_vref` | `grip_vref` (0.25) | the same | motor current for the squeeze only, at most 0.35 |
| `release_move` | 0.15 | 0.1 | travel to open; it stops at the endstop. At least 0.02 more than `grip_move` + `squeeze_move`, else Klipper doesn't start |
| `release_speed` | 0.1 | 0.5 | mm/s: slower to open, for more torque |

A tool change takes about 2.5 s longer with them (calculated from the travel and speeds).

`SELECT_TOOL T=<n> SQUEEZE=0` leaves the squeeze out once, to compare. **To check a printer:**
plate off, nozzles clean and cold, home, `TOOL_ALIGN_MEASURE TARGET=PROBE`; then pick the same
tool up with `SQUEEZE=0` and without it, a few times each, with `TOOL_ALIGN_MEASURE TARGET=T<n>`
after each pick-up. The two should give the same center and height. If they don't, the fast turn
alone doesn't close the lock.

## When the lock doesn't open

It happened once: `No trigger on manual_stepper gear_stepper after full movement`, after a pick-up
without the squeeze, with `release_speed` still at 0.5. The change stops there, with the tool in
its dock and the carriage still in front of it. Moments later the endstop read open, and the
carriage came out without the tool. The slower release has opened all 20 times since.

The lock motor used to stay at its release current after such an error. Now it goes back to
`rest_vref` by itself.

## Open

- Whether other Creator 5s need the squeeze, or whether reassembling the toolhead caused it here.
- Whether the nozzles also line up between tools in print: the printed cylinders
  ([klipper.md](klipper.md), "Printed cylinders measured with the pin") haven't been repeated with
  the squeeze. The 0.33 mm they once found on T3 was with the fast turn alone.
- A height check of one tool as a test of the lock, as part of the calibration.
- Along each 45° line the two directions still drift apart by about 0.03 mm, the same in every
  patch. The cause isn't known.
