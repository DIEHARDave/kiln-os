# Printers with several heads (tool changers)

Some printers swap whole print heads: the Flashforge Creator 5, the Snapmaker U1. Some have more
than one carriage: the Sovol M1D has a fixed head and a second carriage that changes. Kiln OS has
one copy of what they share, and a small module per printer for what they don't. This page is for
someone adding such a printer. A starting point for the U1 is in this folder.

**State:** the Creator 5 runs on the shared code. Its plans, messages and measurements were
compared with the code before the split (random cases on stand-in printers, no difference), and
its homing and tool changes run in kiln-sim. The shared version has not run on a real Creator 5
yet. The U1 files have never run on a U1.

## The parts

| File | What it does |
|---|---|
| [`kiln_multihead_change.py`](../../klipper/common/extras/kiln_multihead_change.py) | Changing heads: `SELECT_TOOL`, `UNSELECT_TOOL`, the checks before anything moves, the plan, dry runs, the switches checked on the way, the stop on a failure, retries, the head's offset, its motion sensor, and the `toolchanger` and `tool T<n>` objects the screens read |
| [`kiln_multihead_align.py`](../../klipper/common/extras/kiln_multihead_align.py) | Measuring where each nozzle is: touch down, touch around a circle, fit it, check it, work out the offsets from T0, save them (`TOOL_ALIGN_*`) |
| [`kiln_multihead_offsets.py`](../../klipper/common/extras/kiln_multihead_offsets.py) | Keeps each head's X, Y, Z (`tool_offset_t<n>` in `[save_variables]`) |
| [`kiln_tools.py`](../../klipper/common/extras/kiln_tools.py) | Heating several hotends (`KILN_TOOL_TEMP`, idle temperatures, the limit on heating at once). It asks the change module which head is on |
| [`test_kiln_multihead.py`](../../tools/test_kiln_multihead.py) | The shared code on a simulated U1-like machine, and on machines with one to four carriages |

What a printer brings:

| | Creator 5 | U1 |
|---|---|---|
| Module | [`creator5_toolchange.py`](../../klipper/creator5/extras/creator5_toolchange.py) | [`u1_toolchange.py`](u1_toolchange.py) (starting point) |
| Docks | Along Y at the far end of X | Along X at the back |
| Lock | A grip motor on the carriage | The carriage slides sideways |
| Extruder | One motor on the carriage for all heads | One per head |
| Module | [`creator5_tool_align.py`](../../klipper/creator5/extras/creator5_tool_align.py) | [`u1_tool_align.py`](u1_tool_align.py) (starting point) |
| Touch sensor | One, under the bowl | A coil in each head |
| T0's height | From the probe pin | T0 homes Z itself |

## Adding the U1

1. Give the printer its folder and `device.toml` as any other ([devices.md](../devices.md)), with
   `"tool.multi" = { present = true, count = 4, kind = "docked_head", ... }`.
2. Copy `u1_toolchange.py` and `u1_tool_align.py` into `klipper/<printer>/extras/`.
3. Make the switches from its `[park_detector]` pins, for each head:

   ```ini
   [gcode_button dock_t0]      # parked: its "pin"
   pin: PB0
   analog_range: 0, 470
   press_gcode:
   [gcode_button grip_t0]      # contacts reach the carriage: "active_pin"
   pin: e0:PB1
   analog_range: 0, 47000
   press_gcode:
   [gcode_button seated_t0]    # latched: "grab_valid_pin"
   pin: e0:PA3
   analog_range: 0, 390
   press_gcode:
   ```

   These are T0's values in Snapmaker's `printer.cfg`. Move each head by hand and compare what
   `TOOLCHANGE_INFO` says.
4. Add `[u1_toolchange]` with the values in the head of `u1_toolchange.py`, `[save_variables]`
   and `[kiln_multihead_offsets]`. Leave `dry_run: True`, set `enable: True`, home, and read what
   `SELECT_TOOL T=0` would do.
5. The first real change: heaters off, low speeds (`dock_speed`, `slow_speed`), a hand on the
   power switch.
6. The nozzle measurement needs a driver for the U1's coil first. Any object with Klipper's
   endstop interface will do for `contact()`; `creator5_rise_trigger.py` is one that watches a
   frequency.

If the shared code gets in the way, change the shared code. `tools/test_creator5_toolchange.py`,
`tools/test_creator5_tool_align.py` and `tools/test_kiln_multihead.py` say whether the other
printer still does the same.

## What a printer's change module answers

Subclass `MultiheadChange`, set `NAME` (the config section), and give:

| Method | Needed | Says |
|---|---|---|
| `docks()` | yes | The dock positions, or None when not set |
| `in_lane(pos)` | yes | Whether the head can go straight to in front of a dock from here |
| `lane_return(pos)` | yes | Where to go back to after the change |
| `drop_steps(docks, n, lane)` | yes | The steps that put head n back |
| `pick_steps(docks, n, released, lane)` | yes | The steps that pick head n up |
| `activate_steps(n)` | no | The extruder: `ACTIVATE_EXTRUDER` by default |
| `check_setup()`, `check_docks()` | no | A reason not to start |
| `dock_moves()` | no | A context, for a printer that keeps other moves out of its docks |
| `tool_floor(n)`, `tool_offset(n)` | no | The lowest Z for a head; its offset |
| `after_failure()` | no | Clean-up without moves, such as a lock motor's current |
| `retry_steps(target, error, rest)` | no | With `RETRIES = True`: how to try again, or None |

Steps are tuples: `('move', x, y, z, speed)`, `('check', n, state)`, `('gcode', line)`. The
class's description lists them all. Put a `check` after every point where a head could be left
behind.

A failed change stops where it is and turns the heaters off. Retrying is off until the owner sets
`change_retries`, and only happens when `retry_steps` returns steps.

## One head on one carriage

Any ordinary printer is the simplest case of the same model, and the AD5X is one. It needs no module
of its own: `[kiln_multihead_change]` alone means one head, T0, that is always in use.

- `FIXED` isn't needed: the only head never has a dock. There are no switches or docks to set.
- `SELECT_TOOL T=0` and `UNSELECT_TOOL` answer, and nothing ever moves.
- No `toolchanger` object is published, so screens don't show a tool changer. `kiln_tools` then goes
  by the active extruder and says the same: T0.

The AD5X's `T0` to `T3` are **filaments** for its one head (the IFS), not heads. Heads and filaments are
counted separately: a printer can have several of both. The AD5X's config doesn't load this section,
since it has nothing to change; its test in kiln-sim passes the same with it and without it.

| Printer | Heads | `CARRIAGES` | `FIXED` |
|---|---|---|---|
| AD5X | 1 | one, the default | always |
| Creator 5, U1 | 4 | one, the default | none |
| Sovol M1D | 7 | `((0,), (1, 2, 3, 4, 5, 6))` | `(0,)` |

## Several carriages

A printer may have any number of carriages, each with its own heads. Say which:

```python
class M1dToolchange(MultiheadChange):
    TOOLS = 7
    CARRIAGES = ((0,), (1, 2, 3, 4, 5, 6))   # T0 alone, T1 to T6 on the changer
    FIXED = (0,)                             # T0 has no dock
```

Without `CARRIAGES` all heads share one. A `FIXED` head is alone on its carriage and never leaves
it: it needs no switches (`-` in `dock_buttons` and `grip_buttons`, the default).

One carriage is **active**. Its head is the one **in use**: temperatures, the offset, the motion
sensor and `mounted()` follow it. The other carriages keep the heads they hold, parked.

`SELECT_TOOL T=<n>` then does only what is needed:

1. If head n belongs to another carriage: `switch_steps`, and a check that the switch happened.
2. If that carriage holds another head: put it back, pick n up. If it holds n already, nothing
   goes to the docks.

`UNSELECT_TOOL` puts back the head in use. `UNSELECT_TOOL T=<n>` puts back one that another carriage
holds, and the head in use stays in use.

A printer with several carriages also gives:

| Method | Says |
|---|---|
| `active_carriage()` | Which carriage works now, as Klipper has it (its `dual_carriage` status) |
| `switch_steps(docks, old, new, lane)` | Park carriage `old` with what it holds, make `new` the active one, end in the lane. This is where the printer keeps its carriages from meeting |

`drop_steps` and `pick_steps` are always for the active carriage. `toolchanger`'s status then also has
`carriage` (the active one) and `carriages` (the head each holds, -1 none). Measuring works on
every carriage: each head must be the one in use, and the offsets are all from T0.

No real printer with several carriages has run on this yet.

## What a printer's measuring module answers

Subclass `MultiheadAlign`, set `NAME`, `DEFAULTS` (sizes) and `FEATURE` (its name in messages),
and give:

| Method | Needed | Says |
|---|---|---|
| `nominal(target)` | yes | Roughly where the round target is |
| `contact()` | yes | The endstop for the head being measured (`self.target`) |
| `contacts()` | with one per head | All of them, so that X, Y and Z stop on each |
| `setup(config)` | no | Its own options and sensor |
| `check_carriage(target)`, `check_ready(...)` | no | What must be true before anything moves |
| `before_touches(...)` | no | A check over the target, such as "is the build plate off" |
| `side_touches(cx, cy, reach, n)` | no | Where the sideways touches start and head for |
| `zone(cx, cy, radius)`, `lowest_z(target)` | no | How low it may go |
| `t0_height(off, store)` | no | T0's own height |

## Not shared yet

- The tool change macros in `klipper/creator5/print.cfg` (`_KILN_TOOL_CHANGE`, preheating the next
  head, the purge) and the print start's pick-up.
- `TOOL_RECOVER` (a head left on after a restart), `TOOLS_PID_CALIBRATE` and `TOOL_DOCK_LOOK`: in
  the Creator 5's module.
- The guided steps on the screen (`creator5_carriage.py`).
