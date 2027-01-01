# The Creator 5's screen (HelixScreen)

What HelixScreen 1.2 (Kiln's build, `HELIX_KILN_CREATOR5`) shows on a Creator 5 or 5 Pro that
runs Kiln's Klipper config (`klipper/creator5/`), what Kiln changes for it, how it shows
Kiln's tool change, and what is still open. Patches: `buildroot/patches/creator5/helixscreen/` (Creator 5
only; the AD5X build never applies them). They are in use on one Creator 5 Pro, though not
everything on this page was tried there. A plain Creator 5 has not been tried.

## Upstream's Creator 5 support

HelixScreen already knows the machine:

- **Board identity** (`src/platform/board_identity.cpp`): `Creator5` or `Creator5Pro` from
  `VERSION_CODENAME` in `/etc/os-release`; it sets the panel (480 x 800 turned 90 degrees), the
  touch fit and the cache folder. It does not set the printer type.
- **Printer database** (`assets/config/printer_database.json`): "FlashForge Creator 5" and
  "FlashForge Creator 5 Pro", both `enclosed`, each with its picture and preset (`creator5`,
  `creator5_pro`), and a print start profile for Z-Mod's narration. Detection keys on objects
  Kiln's config doesn't have (`ff_toolchange`, `creator5_toolchanger`,
  `gcode_button extruder_grab1`); Kiln's four extruders score both entries the same.
- **Presets** (`assets/config/presets/creator5*.json`): written for stock Klipper and Z-Mod
  (`fan_generic fanM106`, `heater_fan heat_fan`, `led chamber_led`, `fd_ex0..3`, Park Tool
  `TOOLCHANGE_PARK`, Bed Mesh `BED_MESH_CALIBRATE`).
- **Tool changers** (`src/printer/ams_backend_toolchanger.cpp`, `toolchanger_addon.cpp`,
  `tool_state.cpp`): klipper-toolchanger's `toolchanger` and `tool T<n>` objects, plus three
  add-ons that drive the swap themselves: MedusaHC, Z-Mod's `zmod_color` (`_T_IN T=<n>`,
  `_T_OUT`) and Reforge's `ff_toolchange` (`SELECT_TOOL T=<n>`, a read-only `toolchanger` view
  built from the dock and grab sensors). With one of them the home screen shows the tool switcher
  and the filament screen each tool as a slot.

## What the draft config gets, before Kiln's patches

The first settings (`buildroot/board/creator5/helixscreen-settings.json`) name the `creator5`
preset and the type "FlashForge Creator 5". At the first start HelixScreen merges that preset.

| Area | What showed | Why |
|---|---|---|
| Name and picture | Creator 5 on both models | The seed's type is never revisited: detection runs only while no type is saved, and the board identity (Kiln's `kiln-model` sets `Creator5Pro`) doesn't touch it |
| Home: temperatures | One Nozzle Temperature tile (the active extruder, `extruder`) | No tool changer object, so upstream's layout for a single-nozzle printer |
| Home: bed | Bed Temperature reads 0 (before 2026-12-12) | It reads `heater_bed` only; the draft had `temperature_sensor bed` until the bed heater was enabled |
| Home: chamber | Nothing on a Creator 5; on a Pro no chamber temperature (the filament sensor and the light take the slot's two cells) | Gated on the objects, which follow kiln-model's extras (`creator5-pro.cfg`) |
| Fans | Part and hotend fan roles named objects Kiln lacks (healed at discovery where HelixScreen can guess the replacement) | Stock names in the preset |
| Light | "Configured LED strip not found" on the Creator 5 | The preset names `led chamber_led`, which the Creator 5 lacks (no light): patch 0127 clears it there. The 5 Pro's light is Kiln's `led chamber_led` too, so its preset keeps the name |
| Filament sensors | The preset's four runout switches (`fd_ex0..3`) missing; Kiln's `filament_t0..3` unassigned | Stock names |
| Cool Down | Stopped at "unknown heater" after the four extruders | It names `heater_bed` (and `chamber_heater` on the Pro), neither in the draft |
| Macro buttons | Hidden | The preset's Park Tool and Bed Mesh entries aren't read at run time; the quick buttons follow macros the printer has, and the draft defines none |
| Tool switching | Refused until the guided run has checked the docks and tools | `[creator5_toolchange]` `enable: auto` ([klipper.md](klipper.md#tool-change)) |
| Filament screen | No slots (no filament system, no tool changer) | Same |
| Chamber heater | No controls | Disabled in the draft |

## What Kiln changes (creator5 patches)

| Patch | Change |
|---|---|
| `0122-creator5-type-follows-kiln-model` | While the saved type is one of the two Creator 5 names, it follows the board identity (os-release, from `kiln-model`), and the preset with it: a Pro shows its name and picture and gets `creator5_pro` |
| `0123-creator5-home-layout-nozzle-temps` | Home layout for the 800 x 480 panel (`panel_widgets/creator5*/home.json`), below |
| `0124-creator5-kiln-toolchange-provider` | Kiln's tool change as a tool changer of its own ([below](#the-tool-change)): a provider row in `toolchanger_addon.cpp` and a read-only row in `tool_offsets.cpp`, both detected by the `creator5_toolchange` object, under `HELIX_KILN_CREATOR5` |
| `0127-creator5-presets-kiln-objects` | Both presets name Kiln's objects: part fan `fan`, hotend fan `heater_fan hotend_fan`, no LED strip on the Creator 5 (it has no light; the Pro's preset keeps `led chamber_led`), runout switches `filament_t0..3`, Cool Down `TURN_OFF_HEATERS` (whatever heaters the config has), no stock macro entries. The Pro's chamber names stay: they are Kiln's, and a missing one falls back to what discovery finds |
| `0128-creator5-purge-location` | Settings > Printing > Purge Location, on a printer with Kiln's `purge_box` ([klipper.md](klipper.md#purge-location)): the spot, the X and Y offsets, 1 mm steps, Move There (X and Y homed) and Factory, all through `TRASH_OFFSET`; the status parse and the command line in `purge_box.cpp`, with a unit test |
| `0130-creator5-printer-manager-exact-size-image` | The Printer Manager shows the printer picture through upstream's `ExactSizeImage`, as the home panel does: a copy cut for its box, made once and cached, instead of the full PNG (718 x 800 for the Pro), which with the image cache at 0 was decoded and scaled down on every repaint, so its scroll was slow |
| `0132-creator5-z-offset-kiln-paper-test` | Calibration > Z offset runs Kiln's per-tool paper test where `creator5_nozzle_floor` is present: a head chooser on the start page (arrows, "Tool 4 (T3)", the mounted head first) with its saved offset read from Kiln, Start sends `KILN_Z_OFFSET_CALIBRATE T=<n>` (no approach move, no probe preparation), the steps `TESTZ`, Accept `ACCEPT` with no `SAVE_CONFIG` (Kiln saves it). The test starts at the saved offset, so the first feel checks it; the readout and the result show the head's offset, not the raw Z; Next beside Done calibrates the next head. Upstream's gcode-offset run would lower the empty carriage's pin and set the offset to the jog |
| `0131-creator5-fbdev-page-flip` | Against tearing: where the framebuffer has two pages (480 x 2400 virtual on the X2600), the fbdev backend composes each frame in memory and pans to the hidden page once it is complete, instead of LVGL drawing into the page on screen. The page just left is written again one refresh after the pan. The X2600's `FBIO_WAITFORVSYNC` isn't used: it waits for an interrupt that doesn't come in the driver's RDMA mode, so each call times out after 3 s. At exit the display goes back to page 0. `HELIX_FBDEV_PAGEFLIP=0` turns it off |
| `0142-creator5-travel-speed-and-board-fan` | Settings > Printing gets Travel Speed (every 50 mm/s from `[kiln_travel]`'s `min_speed` to `max_speed`, `SET_TRAVEL_SPEED`), Board Fan Speed (every 10 % from `[kiln_board_fan]`'s `min_speed` to 100, `SET_BOARD_FAN`) and Test Board Fan (`SET_BOARD_FAN TEST=10`: the fan for 10 s even with the printer idle), each on a printer with its object ([klipper.md](klipper.md#settings)). A speed set from the console between two choices shows as the nearest. Strings in shared `0142-...-strings` (English, Russian) |
| `0151-creator5-power-supply-fan` | Settings > Printing gets Power Supply Fan Speed (every 10 % from `[kiln_board_fan psu]`'s `min_speed` to 100, `SET_PSU_FAN`) and Test Power Supply Fan (`SET_PSU_FAN TEST=10`) |
| `0153-creator5-first-setup-on-the-bowl` | The first setup's calibration page and Calibration > Guided calibration start with Kiln's own runs where `[creator5_tool_align]` and the tool change are on: `KILN_NOZZLE_BOWL` (no question about the docks: their switches and the bowl tell; a carriage that homes more than 0.25 mm off gets them corrected first), then `KILN_MOTOR_RIPPLE`, then HelixScreen's bed mesh and input shaper. Elsewhere the page names the Z offset page. The paper test isn't in the guided run any more. What a run saved shows as "Done" on its tile. The load prompt names the hole; a pressure advance result says to enter it in OrcaSlicer's filament. Shared `0154-kiln-extruder-drive-known-and-plainer-tuning`: pressure advance tuning asks for Direct drive or Bowden only on a printer whose `extruder_drive` HelixScreen's printer database doesn't have (the AD5X, both Creator 5 and the Neptune 4 Max are direct drive); Keep after a ramp is the value from before the test. The tools are T0 to T3 on every page. Shared `0155-kiln-finished-print-how-to-take-it-off`: the build plate's temperature and what to do under Print Complete. Shared `0152-kiln-first-setup-clearer`: the greeting's language, STOP on the emergency stop, room for it in the footers Clean on the Filament page and Clean the nozzles under Advanced, Maintenance open `KILN_NOZZLE_CLEAN`. |
| `0176-creator5-where-a-nozzle-has-plastic` | Beside "T0 couldn't be measured": the nozzle from below, with the sides marked that met the bowl's rim too early (`creator5_carriage`'s `plastic`). Its strings are in `shared/`. |
| shared `0159`, `0160` | The Z offset shown is the adjustment without the mounted tool's height; Print Tune says whose it is ("only T2"). The first-layer coach sets the bed's height for all toolheads (`KILN_Z_OFFSET ALL=1 ADJUST=`), printed with any one of them; one toolhead that is off is its nozzle height (Calibration > Z offset) |

The shared patch `0138-settings-no-guessed-led-strip` (both printers) stops
HelixScreen guessing an LED strip: a settings file without a `leds` block
used to get `neopixel chamber_light`, which neither printer has, so the
light buttons did nothing. Now no strip is selected until one is chosen in
Settings or set by the printer's preset.

Home layout (tracks of half a cell, 12 x 8):

```
printer | nozzle | bed      | fans  | notifications
picture | temps  | filament | light | chamber temp
print status                | temperature graph
```

Nozzle Temperatures lists the four hotends. The light and chamber cells are gated on their
objects, so a Creator 5 leaves them empty. A home layout the owner has edited is kept. Once a
tool changer object is there (`creator5_toolchange`, in `creator5.cfg`), upstream's tool changer arrangement
takes over (tool switcher, no temperature tiles).

The chamber controls already follow the hardware: the chamber sensor, heater and fans are
Klipper objects only where `kiln-model` included `creator5-pro.cfg`, and HelixScreen shows a
chamber control only for an object it found. No change was needed for that.

## The screen in Fluidd

Fluidd's "screen" camera is `ad5x-fbstream` (kiln-system, `/screen/`), the touch screen with
touch, shared with the AD5X. The Creator 5's panel is portrait (480x800) and HelixScreen
draws the landscape screen into it on its side (`display.rotate` 90); the streamer reads that
setting, turns each frame upright and turns a click on it back into the panel's pixel before
the touch. Checked on our unit (2026-12-14): upright, touch lands where clicked.

## The tool change

Kiln's tool change is `[creator5_toolchange]` (`klipper/creator5/extras/creator5_toolchange.py`,
[klipper.md](klipper.md#tool-change)), loaded by `creator5.cfg` (it
offers `TOOL_RECOVER` on the screen); `print.cfg` has `T0`-`T3`. It
publishes `toolchanger` (`status`, `tool_number`, `tool_numbers`, `tool_names`, `head_z_offset`) and
`tool T0`..`tool T3` (`active`, `mounted`, `detect_state`, `extruder`, `fan`), the fields
upstream's tool changer backend reads, so HelixScreen shows the tool switcher, a slot per tool
and the mounted tool. The tool number comes from the dock and grip switches. Mainsail and
Fluidd read the same objects.

With only those objects HelixScreen would take it for klipper-toolchanger and offer commands
Kiln doesn't have: Reset and Recover (`INITIALIZE_TOOLCHANGER`), tool mapping (`ASSIGN_TOOL`)
and the per-tool offset editor (`SET_TOOL_PARAMETER`). Patch 0124 adds:

- a "Kiln Creator 5" row in `toolchanger_addon.cpp` (as upstream's Reforge row): detected by
  the `creator5_toolchange` object; it owns the swap (`SELECT_TOOL T=<n>`, `UNSELECT_TOOL`);
  its `toolchanger` is a view (no `INITIALIZE_TOOLCHANGER`); filament feeds through the
  mounted tool (one extruder motor on the carriage), so a load mounts the tool first;
- a read-only row in `tool_offsets.cpp` ahead of klipper-toolchanger's: Kiln keeps each tool's
  offset itself (`tool_offset_t<n>`), set on the Calibration page, so that editor offers none.

A change from the screen is refused with the module's message until the guided run (Calibration,
Tool docks) has passed on this printer (`enable: auto`, [klipper.md](klipper.md)).

**Still open on the screen side:**

- The `creator5` print start profile parses Z-Mod's console text. Kiln's `PRINT_START`
  ([klipper.md](klipper.md) "Print start and end") doesn't need it: it sends HelixScreen's own
  step signal (`HELIX:PLAN`, `HELIX:PHASE`, through `_KILN_HELIX_PHASE`). Nothing to do here.
- Per-tool offsets: Kiln's tool objects publish none and 0124's offset row is read-only. The
  offsets are set under Calibration (Z offset, Nozzle X/Y: patches 0132, 0148, 0150). To show
  them in the tool changer's editor too, publish `gcode_x/y/z_offset` on the tool objects (the
  row reads them) and give the row a setter.
- Printer database: its Creator 5 detection keys on Reforge's and Z-Mod's objects, not
  `creator5_toolchange`; not needed while 0122 sets the type from `kiln-model`.
- Per-tool filament: the four runout switches already carry their lanes; the motion sensors
  (`motion_t0..3`) all follow `extruder`, which is only right for the mounted tool, so the tool
  change enables only that tool's sensor. The screen doesn't map them to tools.
- Bed Temperature: right since `heater_bed` is enabled (2026-12-12), with no screen change.
- `enclosed`: the database marks the Creator 5 enclosed; Kiln treats the enclosure as a Pro
  extra. It only decides whether a chamber tile is offered (the tile still needs a sensor) and
  the bed drying wording. Change it in the database if it matters.
- Macro buttons: `LOAD_FILAMENT` and `UNLOAD_FILAMENT` are in `print.cfg` now, and the quick
  buttons find them by name; nothing to seed. There is no `CLEAN_NOZZLE` macro (Kiln's guided run
  is `KILN_NOZZLE_CLEAN`).

## Test on the printer

After an install on a fresh data partition (or with `/data/ad5x/helixscreen/config/settings.json`
removed so the seed is copied again):

1. In `settings.json`, `printers.default`: `type` "FlashForge Creator 5" and `preset`
   `creator5` on a Creator 5, "FlashForge Creator 5 Pro" and `creator5_pro` on a Pro. With the
   screen's log at info or debug, `helixscreen.log` has `Kiln OS: printer type ... (kiln-model)`
   on a Pro's first start and `Applied preset`.
2. Home: the Creator 5 (or 5 Pro) picture and name; Nozzle Temperatures with four rows beside
   it; on a Pro the filament, light and chamber cells, on a Creator 5 the filament cell only.
3. `settings.json`: `fans.part` is `fan`, `fans.hotend` `heater_fan hotend_fan`, `leds.strip`
   empty, the sensors `filament_switch_sensor filament_t0..3`; no "LED strip not found" toast.
4. Heat one hotend from Nozzle Temperatures, then Cool Down: all heaters go to 0 with no
   "unknown heater" error in the console.
5. `kiln-model set model Creator5Pro` on a Creator 5 (and back with `auto`), restart
   HelixScreen: the type and picture follow.
6. The home screen shows the tool switcher and the filament screen four tools; the mounted tool
   follows the dock and grip switches. Until the guided run (Calibration, Tool docks) has passed,
   a tool tap is refused and says what is missing (`enable: auto`); after it, the tool changes.
   Reset and the offset editor are not offered.
