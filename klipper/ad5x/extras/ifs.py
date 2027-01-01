# Support for the Flashforge AD5X IFS (4-channel filament switcher), and
# boards that chain several IFS units into one link of 4 x n channels
#
# Written from docs/ad5x/ifs-protocol.md and docs/ifs-swap-sequence.md, which
# describe the IFS controller's behavior. No vendor code is used.
# Status fields, the ifs_materials object, save variable ifs_loaded and the
# IFS_LOAD/IFS_UNLOAD/IFS_EJECT/IFS_MAP_TOOL/IFS_SET_MATERIAL/IFS_STOP/
# IFS_RESET_DRIVER/IFS_FEED/IFS_RETRACT names follow the interface of the
# HelixScreen author's standalone IFS module (github.com/prestonbrown/ff5m,
# feat/ad5x-support, GPLv3), so HelixScreen's IFS panel works; see
# docs/helixscreen-integration.md. Interface and its material temperature
# table (MATERIAL_TEMPS) only; no code copied.
#
# Copyright (C) 2026  ad5x-open contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import colorsys
import logging
import math
import os
import re
import termios
from .kiln_materials import (  # noqa: F401
    BED_TEMP_MAX, MATERIAL_TEMPS, SPOOL_FIELDS, SPOOL_ID_MAX, SPOOL_TEXT_BAD,
    SPOOL_TEXT_MAX, MaterialError, empty_material, format_color,
    load_material, material_args, material_status, material_temp,
    material_temps, parse_bed_temp, parse_color, parse_material,
    parse_slot_text, parse_spool_id, set_material_type, spool_text,
    update_material)

# Channels on one IFS unit. A splitter board (IFS Jacker,
# github.com/ninjamida/ifs-jacker; protocol only, no code used) puts up to
# four units on one link and shows them as one IFS with channels 1-16: it
# sends a command for channel c to unit (c - 1) // 4 as channel
# (c - 1) % 4 + 1, merges the units' F13 bitmasks 4 bits per unit, and adds
# "channel_count: n" to F13. Commands without C go to the unit used last.
UNIT_CHANNELS = 4
MAX_CHANNELS = 16
# Slicer tools past one unit's T0-T3 (macros in ifs.cfg): the module's own
# commands, registered while the channel count covers them (_sync_tools)
TOOL_COMMANDS = ("T4", "T5", "T6", "T7", "T8", "T9", "T10", "T11", "T12",
                 "T13", "T14", "T15")
# F13 replies in a row that must report a lower channel count before it is
# used (a splitter's reply without channel_count reads as 4); never in a
# print
SHRINK_REPLIES = 2

# IFS controller state byte (F13 "FFS_state"). The controller accepts
# F10/F11/F39 only in STATE_READY and returns to it when a move finishes.
# TODO(phase4): confirm on the wire that every move ends back in STATE_READY.
STATE_READY = 5
STATE_FAULT = 0x7f     # a move faulted (stall); F15 clears it
STATE_HOMING = 0x7e    # stuck here = the IFS can't home (stock error E0114)

# Reply phrases that mean the command was refused.
REFUSALS = ("not ready", "not exist", "no channel selected", "no chan",
            "error")

BAUDS = {9600: termios.B9600, 57600: termios.B57600,
         115200: termios.B115200, 230400: termios.B230400}

# Board activity, decoded from FFS_state for printer.ifs.activity (the names
# HelixScreen's AD5X backend reads in "module" mode). Channel moves report
# base + 11 * (channel - 1). 3, 7, 11, 12, 15 and 127 are the values the
# HelixScreen author's standalone IFS module saw on the wire (FX:
# github.com/prestonbrown/ff5m, branch feat/ad5x-support,
# .py/klipper/plugins/ifs_status.py, GPLv3); 1, 10, 14 and 0x7e are the
# values F24/F10/F11 and a failed home set (docs/ad5x/ifs-protocol.md).
ACTIVITY_STRIDE = 11
WHOLE_BOARD_ACTIVITY = {1: "selecting", 3: "polling", STATE_READY: "ready",
                        STATE_HOMING: "homing", STATE_FAULT: "driver_error"}
CHANNEL_ACTIVITY = {7: "clamped", 10: "loading", 11: "loading",
                    12: "unclamping", 14: "unloading", 15: "unloading"}
# Host-tracked progress (printer.ifs operation, phase): the command that
# runs and the step of its choreography. activity/activity_channel come from
# the step too while the board itself reads ready (MCU mode always does).
# IFS_RELEASE counts as "select"; an auto-refill's pre-feed and swap as
# "refill".
OPERATIONS = ("load", "unload", "swap", "eject", "prefeed", "refill", "tune",
              "select", "feed", "retract")
# homing: the IFS selector; homing_printer: G28 before a toolhead
# operation started with HOME=1 (_require_homed)
PHASES = ("heating", "cutting", "unloading", "homing", "selecting", "feeding",
          "purging", "priming", "homing_printer")

# Nozzle temperature to move each material at (handling, not printing),
# as FX's ifs_materials.py uses: MATERIAL_TEMPS (kiln_materials.py, shared
# with the tools' materials). Override or add with temp_<type> in [ifs].

# Auto-refill colour matching (IFS_AUTO_REFILL MATCH=)
REFILL_MATCHES = ("exact", "similar", "any")
# Tool map (one slicer tool per channel, T0..T<n-1>): "fixed" = tool t ->
# slot t + 1; "loaded" = tools use the slots that have filament, in slot
# order (one loaded slot: every tool uses it)
MAP_MODES = ("fixed", "loaded")

# print_stats states that end a print (and the tool map with it). Not
# "paused": the print resumes with the same map.
# Orca and PrusaSlicer write '; filament_type' and '; filament_colour' in the
# config block at the end of the file (13-22 KB from the end in the files
# checked); print start reads only this much of each end (PR #24).
FILAMENT_SCAN_BYTES = 128 * 1024
# IFS_FILE_FIRST_TOOL: the file's first tool change (T<n>) is looked for in
# this many G-code lines from the top (zMod's find_t_code reads 3000 lines;
# comment lines, the thumbnails among them, aren't counted here) and never
# past this many bytes (the read runs on the reactor, issue #22)
FIRST_TOOL_SCAN_LINES = 3000
FIRST_TOOL_SCAN_BYTES = 1024 * 1024
FIRST_TOOL_RE = re.compile(r'[Tt](\d+)$')
# The slicer's own settings in the file ('; key = value', OrcaSlicer's and
# PrusaSlicer's names) that the print start's "nobody purges" warning reads
# (_warn_no_flush): the G-code run at a filament change, the start G-code,
# the prime tower and the number of changes
CHANGE_CODE_KEYS = ('change_filament_gcode', 'toolchange_gcode')
FILAMENT_CODE_KEYS = ('filament_start_gcode', 'filament_end_gcode',
                      'start_filament_gcode', 'end_filament_gcode')
START_CODE_KEYS = ('machine_start_gcode', 'start_gcode')
TOWER_KEYS = ('enable_prime_tower', 'wipe_tower')
CHANGE_COUNT_KEYS = ('total filament change', 'total toolchanges')
SLICER_KEYS = frozenset(
    CHANGE_CODE_KEYS + FILAMENT_CODE_KEYS + START_CODE_KEYS + TOWER_KEYS
    + CHANGE_COUNT_KEYS + ('purge_in_prime_tower',))
# In that G-code (code_flushes): zMod's purge box macros flush; these
# extrude nothing, nor does a G or M code but G0-G3 (E) and the pauses and
# changes by hand; any other macro may
FLUSH_MACROS = ('_GOTO_TRASH', '_SBROS_TRASH')
NO_FLUSH_RE = re.compile(
    r'SET_\w+|SAVE_VARIABLE|SAVE_GCODE_STATE|RESTORE_GCODE_STATE|RESPOND'
    r'|TEMPERATURE_WAIT|EXCLUDE_OBJECT\w*|TIMELAPSE_TAKE_FRAME'
    r'|_(?:DIS|EN)ABLE_SENSOR|BED_MESH_PROFILE|T\d*|[GM]\d+(?:\.\d+)?')
MAY_FLUSH_CODES = ('M0', 'M1', 'M25', 'M226', 'M600', 'M601', 'M701', 'M702')
MOVE_RE = re.compile(r'G[0-3](?:\.\d+)?')
E_WORD_RE = re.compile(r'\bE\s*([-+]?)\s*(\d*\.?\d+|[\[{(]\s*-?)', re.I)
# A slicer's template tags, and its lines that only set a variable
TEMPLATE_TAG_RE = re.compile(r'\{\s*(?:if|elsif|else|endif)\b[^}]*\}')
TEMPLATE_SET_RE = re.compile(
    r'\{\s*(?:(?:local|global)\s+)?\w+(?:\[\w+\])?\s*=[^=]')
PRINT_END_STATES = ("complete", "cancelled", "error", "standby")

# prime_at_print: the print position must be at least this far (mm) outside
# every labelled object's outline (its bounding box), so the prime bead
# lands on the prime tower and not on a part.
PRIME_AT_PRINT_MARGIN = 5.

# Seconds between tries while the IFS is not answering (at start, or after
# the link drops, e.g. a loose cable). The link comes back by itself.
RECONNECT_INTERVAL = 10.
# So many idle status polls in a row without an answer (the cable out: the
# port stays open): printer.ifs says not connected until the next answer
MISSED_POLLS = 3
# MCU mode: length of one feeder move, in seconds at the feed speed (the
# overshoot past a sensor is at most two of them)
MCU_FEED_STEP_TIME = .5
# MCU mode: a slot's strand turns a magnet wheel in the IFS, its reading (raw
# counts, one a WHEEL_REPORT) goes through its range every 10.5 mm. An unload
# whose wheel turned (WHEEL_TURNS counts) until the toolhead was clear and then
# stood still (under WHEEL_STILL) for the whole tube pull is looked at
# (_check_pulled) WHEEL_STEP mm apart, a third of a turn
WHEEL_TURNS = 600.
WHEEL_STILL = 100.
WHEEL_REPORT = .3
WHEEL_STEP = 3.5
# Toolhead runout sensor stays off this long after a pre-feed (seconds)
RUNOUT_SETTLE_TIME = 2.
# The loaded slot's IFS sensor and the toolhead sensor both read empty this
# long (seconds) while idle: nothing is loaded any more (_check_loaded_gone)
LOADED_GONE_TIME = 12.
# The loaded slot read empty at the IFS this long (seconds), its strand in
# the toolhead: the strand's end has left the feeder (_watch_loaded_end).
# Until then it is looked at every LOADED_END_POLL: a new spool goes in soon
LOADED_END_TIME = 2.
LOADED_END_POLL = 1.
# "T0 and T1 both use slot n" waits this long (seconds) for the file's own map
# lines (_look_shared)
SHARED_WARN_TIME = 1.
# A pre-feed's back-off leaves this much (mm) of a strand fed less than
# prefeed_backoff in the feeder until it is known not to be behind an old end
PREFEED_KEEP = 25.
# After klippy:ready, new filament in the loaded slot (in any slot with
# nothing loaded) waits this long
# (seconds) for the toolhead sensor's first report (_await_head)
HEAD_REPORT_TIME = 10.
# Purge-out of a strand whose slot ran empty at the IFS (_purge_out): how
# much more than the slot's tube (its tuned load distance, else
# load_length) the extruder may push out before the swap gives up
PURGE_OUT_MARGIN = 100.
# Loaded-slot map (_map_loaded): the distance of a colour nobody knows, above
# that of any two colours; how much a difference in hue or saturation counts
# next to one in lightness (plain Oklab, 1, takes a wrong hue of the right
# lightness: sky blue for green); and how much further from its nearest slot a
# tool may go so that two filaments don't share one (0.02: one just noticeable
# difference in lightness in Oklab, CSS Color 4; less in hue, by the weight)
UNKNOWN_COLOR_DISTANCE = 2.
HUE_WEIGHT = 1.5
MAX_EXTRA_DISTANCE = .02
# mm2 of 1.75 mm filament: mm3 (flush volume, flow) to mm
FILAMENT_AREA = 2.405
# purge_by_color: at least this much (mm) after the new colour has reached
# the nozzle, and no single push or flush shorter than PURGE_MIN_PIECE (a
# few mm stay on the nozzle instead of dropping into the box)
PURGE_COLOR_MIN = 20.
PURGE_MIN_PIECE = 15.
# MCU mode: the IFS's status light, two output pins of
# generic-flashforge-ifs.cfg (a leading "_" keeps them out of Fluidd's and
# Mainsail's outputs). Green while ready, blinking while an operation runs,
# red after a failure (IFS_LED). Seconds between updates: one blink half,
# so green blinks at 1 Hz.
LED_RED = "output_pin _ifs_led_red"
LED_GREEN = "output_pin _ifs_led_green"
LED_INTERVAL = .5
# IFS_FIND_HEAD_SLOT: the extruder-only retract goes in steps this long
# (mm), the toolhead sensor read after each (it reports about every 0.3 s)
FIND_STEP = 5.
# IFS_FIND_HEAD_SLOT outcomes (printer.ifs find_result, the wizard's prompt):
# found: the slot, unloaded; pick: the extruder alone clears the toolhead
# sensor on this printer, so pulling a lane can't tell the slot: the strand
# was put back, the user names the slot; tube: a strand sits in the tube
# above the sensor (as pick, but it did not come back; or the find failed
# or was stopped after the strand had left the sensor): loads are refused
# until the slot is named (SLOT=n) or IFS_SET_CHANNEL CHANNEL=0 says it was
# pulled out; none: no slot cleared the sensor (pull it out by hand);
# error: anything else stopped it (IFS_STOP, a fault); "" none run, or a
# refusal before anything moved
FIND_RESULTS = ("found", "pick", "tube", "none", "error")

# Swap tuning (IFS_TUNE, QuickSwap-like; ideas from ninjamida/quickswap-5x,
# MIT, no code used). Feed speeds tried, in mm/min; the sweep starts at
# load_speed and stops at tune_max_speed.
TUNE_SPEEDS = (300., 600., 900., 1200., 1500., 1800., 2100., 2400., 2700.,
               3000.)
# Pull-backs tried for the tube test (mm past the point where the toolhead
# sensor clears), from stock's 70 down.
TUNE_TUBE_STEPS = (70., 50., 35., 25.)
# Save variables holding the tuned values (variables.cfg).
# (ifs_load_dist_<n> per channel, see load_dist_var)
TUNE_VARS = ("ifs_speed", "ifs_unload_dist", "ifs_tube_unload", "ifs_flush")

def load_dist_var(chan):
    return "ifs_load_dist_%d" % (chan,)

def slicer_lines(value):
    """A slicer setting's G-code (one line in the file: newlines as
    backslash n, a list as "..";"..") as its lines."""
    value = re.sub(r'\\(.)', lambda m: {'n': '\n', 'r': '\n', 't': ' '}.get(
        m.group(1), m.group(1)), value.replace('";"', '"\\n"'))
    return [line.strip().strip('"').strip() for line in value.split('\n')]
def code_flushes(lines):
    """Whether the G-code of a filament change (still with the slicer's
    placeholders) flushes: True (a purge box macro, or a move with a
    positive E), False (nothing in it extrudes), None (a macro or a
    placeholder that may)."""
    known = False
    for line in TEMPLATE_TAG_RE.sub('\n', '\n'.join(lines)).split('\n'):
        line = line.split(';', 1)[0].strip()
        if not line or TEMPLATE_SET_RE.match(line):
            continue
        m = re.match(r'[A-Za-z_][\w.]*', line)
        cmd = m.group(0).upper() if m else ''
        if cmd in FLUSH_MACROS:
            return True
        if MOVE_RE.fullmatch(cmd):
            e = E_WORD_RE.search(line, len(cmd))
            if e is None or e.group(1) == '-':
                continue
            amount = e.group(2)
            if amount[0] in '[{(':
                if not amount.endswith('-'):
                    return True
            elif float(amount) > 0.:
                return True
        elif cmd in MAY_FLUSH_CODES or not NO_FLUSH_RE.fullmatch(cmd):
            known = None
    return known
def file_purge_mode(slicer, variable):
    """The purge mode a file's start G-code sets, as text: its first
    SAVE_VARIABLE of variable (or zMod's SAVE_ZMOD_DATA) in the G-code read
    from the top, else the one in the slicer's start G-code setting. ''
    when it sets none, None when that isn't clear (two values)."""
    q = r'["\\\']*'
    pats = [r'SAVE_VARIABLE\b.*\bVARIABLE\s*=\s*%s%s%s\s+VALUE\s*=\s*%s'
            r'([^\s"\\\';]+)' % (q, re.escape(variable), q, q)]
    if variable == 'use_trash_on_print':
        pats.append(r'SAVE_ZMOD_DATA\b.*\bUSE_TRASH_ON_PRINT\s*=\s*%s'
                    r'([^\s"\\\';]+)' % (q,))
    def values(lines):
        for line in lines:
            for pat in pats:
                m = re.match(pat, line.strip(), re.I)
                if m:
                    yield m.group(1)
    for value in values(slicer.get('saves', [])):
        return value
    for key in START_CODE_KEYS:
        found = set(values(slicer_lines(slicer.get(key, ''))))
        if found:
            return found.pop() if len(found) == 1 else None
    return ''

class IfsError(Exception):
    """fault: a motor, homing or feed failure (printer.ifs.activity reads
    driver_error until a reset or the next success). False for a refusal
    before anything moved, a link failure or IFS_STOP."""
    def __init__(self, msg, fault=True):
        Exception.__init__(self, msg)
        self.fault = fault

class IfsFault(IfsError):
    """The IFS reads its fault state (127) where it should be ready."""

class SlotEmpty(IfsError):
    """A tuning feed failed because the slot's filament is gone from the
    IFS (it came out mid-run): reported as such, never read as a speed or
    tube limit. Not a fault: nothing to reset, put it back and retry."""
    def __init__(self, chan):
        IfsError.__init__(self, "slot %d: no filament at the IFS (did it "
                          "come out?): put it back, then Retry" % (chan,),
                          fault=False)
        self.chan = chan

class HeadNotClear(IfsError):
    """A lane pulled back its whole unload length and the toolhead sensor
    still sees filament (_retract_until_clear)."""

# printer.ifs.loaded_source: how Kiln knows the slot in the nozzle. "kiln":
# a load or swap of Kiln's own (also a channel saved before this field
# existed); "user": named (IFS_SET_CHANNEL CHANNEL=n, IFS_FIND_HEAD_SLOT
# SLOT=n); "adopted": only a guess at startup (_adopt_loaded), or maybe cut
# (_settle_strand_open, _note_maybe_cut); "" nothing loaded. Saved as
# ifs_loaded_source, only "user" and "adopted" (absent or None: "kiln")
LOADED_SOURCES = ("kiln", "user", "adopted")
SAVED_SOURCES = ("user", "adopted")

def decode_activity(state, count=UNIT_CHANNELS, active=0):
    """FFS_state -> (activity name, channel or 0); (None, None) if unknown.
    A splitter passes the active unit's state on, shifted to its channels
    for some states only (IFS Jacker: 7, 11, 12, 15), so a channel move is
    put on the unit of the active channel (F13 chan) when there is one."""
    if state is None:
        return None, None
    if state in WHOLE_BOARD_ACTIVITY:
        return WHOLE_BOARD_ACTIVITY[state], 0
    for base, name in CHANNEL_ACTIVITY.items():
        off = state - base
        if off >= 0 and off % ACTIVITY_STRIDE == 0 \
                and off // ACTIVITY_STRIDE < count:
            chan = off // ACTIVITY_STRIDE + 1
            if active and active <= count:
                chan = ((chan - 1) % UNIT_CHANNELS + 1
                        + (active - 1) // UNIT_CHANNELS * UNIT_CHANNELS)
            return name, chan
    return "unknown(%d)" % (state,), 0

def mask_channels(mask, count=UNIT_CHANNELS):
    """Bitmask (bit 0 = channel 1) -> list of 1-based channels."""
    return [c for c in range(1, count + 1) if (mask or 0) >> (c - 1) & 1]

# The material helpers (parse_color, format_color, parse_material, the
# spool's details: SPOOL_FIELDS, parse_slot_text, parse_spool_id,
# parse_bed_temp, ...) are in kiln_materials.py, shared with the tools'
# materials ([kiln_materials]) on a printer with several hotends.

def flush_volume(old, new):
    """Purge volume for a colour change, in the slicer's units (60..800).

    The published formula slicers use (Bambu Studio's flush volume
    calculator, also in OrcaSlicer), which the stock AD5X app uses too: hue
    and saturation distance in HSV, plus a brightness term that is larger
    when going from dark to light. old and new are (r, g, b) 0..255.
    """
    def hsv_xy(rgb):
        h, s, v = colorsys.rgb_to_hsv(*rgb)
        a = h * 2. * math.pi
        return v, v * s * math.cos(a), v * s * math.sin(a)
    def lum(rgb):
        return rgb[0] * .3 + rgb[1] * .59 + rgb[2] * .11
    src = [c / 255. for c in old]
    dst = [c / 255. for c in new]
    v1, x1, y1 = hsv_xy(src)
    v2, x2, y2 = hsv_xy(dst)
    hs_dist = math.hypot(x1 - x2, y1 - y2)
    l1, l2 = lum(src), lum(dst)
    if l2 >= l1:
        lumi_flush = (l2 - l1) ** .7 * 560.
    else:
        lumi_flush = (l1 - l2) * 80.
        hs_dist = min(.67 * v2 + .33 * v1, hs_dist)
    hs_flush = 230. * hs_dist
    # Third side of a triangle with a 120 degree angle between the two terms
    vol = math.sqrt(hs_flush ** 2 + lumi_flush ** 2
                    + hs_flush * lumi_flush)
    return 60 if vol < 60. else min(int(vol), 800)

# The loaded-slot map's colour matching (kiln-host PR #3 by marianomd). Its
# Rust side, rust/kiln-host/src/extras/ifs/matching.rs, does the same float
# operations in the same order, so both choose the same slots: no sum() here
# (it compensates rounding since Python 3.12), and change both together.

def color_oklab(rgb):
    """(r, g, b) 0..255 as Oklab (L, a, b), where distance is about how
    different two colours look (bottosson.github.io/posts/oklab)."""
    def linear(x):
        x = x / 255.
        return x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4
    r, g, b = [linear(x) for x in rgb]
    cbrt = 1. / 3.
    l = (.4122214708 * r + .5363325363 * g + .0514459929 * b) ** cbrt
    m = (.2119034982 * r + .6806995451 * g + .1073969566 * b) ** cbrt
    s = (.0883024619 * r + .2817188376 * g + .6299787005 * b) ** cbrt
    return (.2104542553 * l + .7936177850 * m - .0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + .4505937099 * s,
            .0259040371 * l + .7827717662 * m - .8086757660 * s)

def slot_costs(mtype, lab, slots):
    """What each of the slots (type, Oklab or None) costs a filament: the
    distance of the colours, hue weighted. Another material is out of the
    question (infinite) while one of the slots has the right one."""
    same = mtype is not None and any(t == mtype for t, _ in slots)
    costs = []
    for slot_type, slot_lab in slots:
        if same and slot_type != mtype:
            costs.append(math.inf)
        elif lab is None or slot_lab is None:
            costs.append(UNKNOWN_COLOR_DISTANCE)
        else:
            dl, da, db = [x - y for x, y in zip(lab, slot_lab)]
            da, db = HUE_WEIGHT * da, HUE_WEIGHT * db
            costs.append(math.sqrt(dl * dl + da * da + db * db))
    return costs

def nearest_slot(costs):
    """Index of the lowest cost, the first of equal ones."""
    return min(range(len(costs)), key=costs.__getitem__)

def minimum_assignment(costs):
    """A column of its own for each row at the lowest total cost (the
    Hungarian algorithm), or None if there is no such choice. An infinite
    cost forbids the pair; of equal choices the first columns win."""
    n = len(costs)
    if not n:
        return []
    m = len(costs[0])
    if n > m:
        return None
    u, v = [0.] * (n + 1), [0.] * (m + 1)
    p, way = [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        best, visited = [math.inf] * (m + 1), [False] * (m + 1)
        while True:
            visited[j0] = True
            i0, delta, j1 = p[j0], math.inf, 0
            for j in range(1, m + 1):
                if visited[j]:
                    continue
                cur = costs[i0 - 1][j - 1] - u[i0] - v[j]
                if cur < best[j]:
                    best[j] = cur
                    way[j] = j0
                if best[j] < delta:
                    delta = best[j]
                    j1 = j
            if delta == math.inf:
                return None
            for j in range(m + 1):
                if visited[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    best[j] -= delta
            j0 = j1
            if not p[j0]:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    result = [0] * n
    for j in range(1, m + 1):
        if p[j]:
            result[p[j] - 1] = j - 1
    return result

def bounded_assignment(costs):
    """minimum_assignment with only the slots that are at most
    MAX_EXTRA_DISTANCE further than the row's nearest one. None: sharing the
    nearest slot is better than a colour that is off."""
    bounded = []
    for row in costs:
        limit = min(row) + MAX_EXTRA_DISTANCE
        bounded.append([c if c <= limit else math.inf for c in row])
    return minimum_assignment(bounded)

def stock_color_quirk(rgb):
    """The colour the stock app actually feeds the formula: its call passes
    the bytes one place off (alpha=R, r=G, g=B, b=255), and a zero 'alpha'
    turns the colour white. Black to white comes out as 60 this way."""
    if rgb[0] == 0:
        return (255, 255, 255)
    return (rgb[1], rgb[2], 255)

def parse_fields(reply):
    """Parse 'key: value' pairs from a status reply into ints."""
    fields = {}
    for key, val in re.findall(r"([A-Za-z_]+):\s*([0-9A-Fa-f]+)", reply):
        base = 16 if key.endswith("GCONF") else 10
        try:
            fields[key] = int(val, base)
        except ValueError:
            pass
    return fields

def parse_counts(reply, key, count=UNIT_CHANNELS):
    """Parse 'key: a b ...' (one number per channel, of one unit on a
    splitter) from a reply."""
    pat = key + r":\s*" + r"\s+".join([r"(-?\d+)"] * count)
    m = re.search(pat, reply)
    return [int(v) for v in m.groups()] if m else None

class IFS:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        self.name = config.get_name()
        # Link
        self.mode = config.getchoice('mode', {'auto': 'auto', 'mcu': 'mcu',
                                              'serial': 'serial'}, 'auto')
        self.is_mcu_mode = False
        # MCU mode: inlet sensors at the last poll, and the channels whose
        # spool went in since (the stock firmware's ffs_channels_insert)
        self.mcu_present = None
        self.mcu_inserted = 0
        # MCU mode: slot the selector points at (printer.ifs.active_channel),
        # 0 = unknown (not homed since start or since a reset)
        self.mcu_selected = 0
        # MCU mode: seconds between reads of the inlet sensors for slot
        # presence (they report about every 0.3 s; read also while an
        # operation runs). Pre-feed, refill and adopt keep status_interval.
        self.presence_interval = config.getfloat('presence_interval', .25,
                                                 above=0.)
        self.presence_timer = None
        self.feeder_name = config.get('feeder_stepper', 'ifs_feeder')
        self.selector_name = config.get('selector_stepper', 'ifs_selector')
        self.selector_channel_dist = config.getfloat('selector_channel_dist', 10.24, above=0.)
        self.selector_release_offset = config.getfloat('selector_release_offset', 5.12, above=0.)
        self.selector_homed = False
        self.serial_port = config.get('serial', '/dev/ttyS4')
        self.baud = config.getint('baud', 115200)
        if self.baud not in BAUDS:
            raise config.error("ifs: unsupported baud %d" % (self.baud,))
        self.reply_timeout = config.getfloat('reply_timeout', 2., above=0.)
        self.poll_interval = config.getfloat('poll_interval', .5, above=0.)
        self.status_interval = config.getfloat('status_interval', 5.,
                                               minval=0.)
        # Channels: auto = what the board reports in F13 (channel_count, a
        # splitter of several units), else 4; or a number, 1-16, for a
        # splitter that doesn't report it. Slicer tools T0..T<n-1> follow.
        channels = config.get('channels', 'auto').strip().lower()
        if channels == 'auto':
            self.channels_fixed = None
        else:
            try:
                self.channels_fixed = int(channels)
            except ValueError:
                self.channels_fixed = 0
            if not 1 <= self.channels_fixed <= MAX_CHANNELS:
                raise config.error("ifs: channels must be auto or 1-%d"
                                   % (MAX_CHANNELS,))
        self.board_channels = None    # channel_count in F13, None = absent
        self.tool_cmds = set()        # TOOL_COMMANDS registered by the module
        self.shrink_to = None         # a lower count seen, not used yet
        self.shrink_seen = 0          # ... in this many F13 replies in a row
        self.count_checked = False    # the loaded slot checked against it
        # Moves (lengths and speeds in IFS units, see docs/ad5x/ifs-protocol.md)
        self.load_length = config.getfloat('load_length', 1000., above=0.)
        self.load_speed = config.getfloat('load_speed', 1200., above=0.)
        self.unload_length = config.getfloat('unload_length', 60., above=0.)
        self.unload_speed = config.getfloat('unload_speed', 600., above=0.)
        self.backoff_length = config.getfloat('backoff_length', 50., above=0.)
        # After the unload clears the toolhead, stock pulls the strand back
        # further (F11 L70 S1200, "UnloadIFSSpace"). 0 turns it off.
        self.retract_length = config.getfloat('retract_length', 70., minval=0.)
        self.retract_speed = config.getfloat('retract_speed', 1200., above=0.)
        # Purge rounds per swap: each is push, release, purge_gcode, F23.
        # 0 = size from the two spool colours like stock: 2 rounds when the
        # flush volume is over purge_volume_threshold, else 1. Colours come
        # from IFS_SET_COLOR; with either colour unknown, 2 rounds. A load
        # into an empty toolhead gets 1, like stock.
        self.purge_rounds = config.getint('purge_rounds', 0, minval=0)
        self.purge_threshold = config.getint('purge_volume_threshold', 400,
                                             minval=0)
        # Reproduce the stock app's colour mix-up (see stock_color_quirk)
        self.stock_color_quirk = config.getboolean('stock_color_quirk', False)
        self.load_retries = config.getint('load_retries', 3, minval=0)
        # Toolhead filament sensor (an ADC registered with query_adc, value
        # 0..1). Stock reads filament as present when the value is at or
        # below 0.30 or at or above 0.72, empty in between. During a load the
        # module sends F112 (stop) as soon as it sees filament, as stock
        # does. Without it the load runs until the IFS finishes load_length.
        self.head_sensor = config.get('head_sensor', None)
        self.head_below = config.getfloat('head_sensor_present_below', .30,
                                          minval=0., maxval=1.)
        self.head_above = config.getfloat('head_sensor_present_above', .72,
                                          minval=0., maxval=1.)
        # First purge stage: the IFS and the extruder feed the same length
        # at the same speed (mm/min), so the new strand is pushed through
        # the hotend before the IFS releases it. 0 turns it off.
        self.push_length = config.getfloat('push_length', 90., minval=0.)
        self.push_speed = config.getfloat('push_speed', 300., above=0.)
        # Second purge stage: purge_gcode extrudes flush_length at
        # flush_speed (stock 90 mm at 300 mm/min). IFS_PURGE_TEST measures
        # the flush a colour change really needs (ifs_flush in
        # variables.cfg); with that, swaps purge one round of it.
        self.flush_length = config.getfloat('flush_length', 90., minval=0.)
        self.flush_speed = config.getfloat('flush_speed', 300., above=0.)
        # Purge length from the colours (not stock, off by default): a
        # change between two slots of the same material, both colours
        # known, feeds purge_head_length (toolhead sensor to nozzle tip:
        # until then only the old colour comes out) plus the flush volume
        # x purge_multiplier, in as few pushes and flushes as it takes;
        # never more than without it (_color_plan).
        self.purge_by_color = config.getboolean('purge_by_color', False)
        self.purge_multiplier = config.getfloat('purge_multiplier', .7,
                                                above=0., maxval=3.)
        self.purge_head_length = config.getfloat('purge_head_length', 85.,
                                                 minval=0.)
        # Push and flush speed by material (not stock, none by default):
        # purge_flow_<type> in mm3/s, e.g. purge_flow_pla: 19. A change
        # runs at the slower of its two materials; one without a value
        # counts with push_speed / flush_speed. purge_nozzle: the nozzle
        # size the values are for; a smaller one is never purged faster
        # than push_speed / flush_speed (_purge_speed).
        self.purge_flows = {}
        for opt in config.get_prefix_options('purge_flow_'):
            self.purge_flows[opt[len('purge_flow_'):].upper()] = \
                config.getfloat(opt, minval=4., maxval=40.)
        self.purge_nozzle = config.getfloat('purge_nozzle', .4, above=0.)
        # Pre-feed, as stock at power-on: each channel the IFS flags as
        # newly inserted is fed up to prefeed_length (stopped when the IFS
        # goes idle or the toolhead sensor sees it; then backed off
        # prefeed_backoff), acknowledged (F23) and released. Runs when
        # Klipper is ready and whenever the status poll sees a new spool,
        # never while printing. The loaded channel is only acknowledged.
        # MCU mode: short moves up to prefeed_length, stopped by the toolhead
        # sensor (no sensor: not fed), toolhead runout off meanwhile, only after ready, with no print running or
        # paused and no G-code command running (other commands wait for it).
        self.prefeed = config.getboolean('prefeed_on_insert', True)
        self.prefeed_length = config.getfloat('prefeed_length', 600.,
                                              above=0.)
        self.prefeed_speed = config.getfloat('prefeed_speed', 1200., above=0.)
        self.prefeed_backoff = config.getfloat('prefeed_backoff', 100.,
                                               minval=0.)
        # Eject (IFS_EJECT): pull a lane back out of the IFS for a spool
        # change. The IFS ends the move; TODO(phase4): measure the length.
        self.eject_length = config.getfloat('eject_length', 1000., above=0.)
        self.eject_speed = config.getfloat('eject_speed', 1200., above=0.)
        self.eject_timeout = config.getfloat('eject_timeout', 120., above=0.)
        # Heating for IFS_LOAD/IFS_UNLOAD/IFS_EJECT/IFS_SWAP when the nozzle
        # target is below [extruder] min_extrude_temp (idle, cold): the
        # slot material's temperature (MATERIAL_TEMPS, temp_<type>), else
        # default_temp. The old target is restored afterwards.
        self.default_temp = config.getfloat('default_temp', 220., above=0.)
        # IFS_FIND_HEAD_SLOT (filament in the toolhead from a slot Kiln doesn't
        # know, e.g. loaded by the stock firmware before the install): the
        # nozzle temperature when not every slot it may try has a material.
        # 240 suits PLA and PETG: the find cuts the strand and pulls only the
        # cold part above the cutter, so the nozzle needs to be past
        # min_extrude_temp (the extruder backs off and retracts with the
        # lane) and soft enough that the extruder's back-off doesn't tear a
        # PETG tip (PETG prints at 230-250); for PLA, 240 is the top of its
        # range for the minute the find takes. Slots with a material use
        # their temperature (the hottest of them, as a swap heats).
        self.find_temp = config.getfloat('find_temp', 240., above=0.)
        self.find_settle = config.getfloat('find_settle', .4, minval=0.)
        self.material_temps = material_temps(config)
        # Swap tuning (IFS_TUNE). Tuned values live in variables.cfg and
        # replace the lengths/speeds above; without them nothing changes.
        # The head sensor is polled every sensor_poll seconds while a tuned
        # or measured feed runs (the ADC itself updates about every 0.3 s).
        self.sensor_poll = config.getfloat('sensor_poll', .05, above=0.)
        self.tune_max_speed = config.getfloat('tune_max_speed', 3000.,
                                              above=0.)
        # A tuned load feeds fast to this far short of the measured distance
        # (at least tune_load_margin mm, or 15 %), then at load_speed.
        self.tune_load_margin = config.getfloat('tune_load_margin', 20.,
                                                minval=0.)
        # Sensor-checked purge (not stock, off by default): one round; after
        # the push the extruder feeds purge_confirm mm in purge_step steps,
        # each checked against the head sensor, then purge_gcode flushes
        # purge_finish mm (params.FLUSH). Lengths scale with nozzle/0.4.
        self.sensor_purge = config.getboolean('sensor_purge', False)
        self.purge_step = config.getfloat('purge_step', 5., above=0.)
        self.purge_confirm = config.getfloat('purge_confirm', 15., minval=0.)
        self.purge_finish = config.getfloat('purge_finish', 15., minval=0.)
        # Swaps in a print whose slicer does the purge (zMod's
        # use_trash_on_print: 0 = prime tower, "nopoop"; 2 = the slicer's
        # own flush at the purge box; 1 = the printer purges, as stock).
        # purge_mode_variable names the save variable holding that mode
        # (the nopoop plugin sets it); unset, swaps always purge. Without a
        # purge a swap only primes: IFS and extruder feed prime_length past
        # the head sensor to fill the nozzle (zMod's 12 mm; QuickSwap's
        # insert_base_distance), then prime_gcode. IFS_SWAP PURGE=0|1 sets
        # it for one swap, in a print or not.
        self.purge_mode_variable = config.get('purge_mode_variable', None)
        # prime_at_print (not stock, off by default; the nopoop plugin sets
        # it): in a print in mode 0 (prime tower) from layer 2 on, a swap
        # without purge stays at the print, as zMod's: cut_gcode (AT_PRINT=1)
        # cuts and goes back to where the print stopped, at print Z (the
        # prime tower); unload, load and the prime_length prime happen
        # there, then prime_at_print_gcode (flattens the bead) instead of
        # prime_gcode. The box as before for layer 1, no layer info
        # (SET_PRINT_STATS_INFO), mode 2, no cut, no object labels, or a
        # print position within PRIME_AT_PRINT_MARGIN of an object.
        self.prime_at_print = config.getboolean('prime_at_print', False)
        # Auto-refill (not stock, off by default; Bambu's AMS "auto refill",
        # zMod's infinite spool): when the slot in use runs empty during a
        # print, another slot with filament of the same material and colour
        # (refill_color_tolerance: RGB distance, 0-441) takes over. Slot
        # types must be set (IFS_SET_MATERIAL or the screen). zMod's
        # timing: the status poll (every refill_poll s while printing) sees
        # the slot's IFS sensor go empty and only arms the refill
        # (printer.ifs.refill_pending); the print goes on and uses up the
        # strand still in the tube. By then its tail is past the IFS
        # feeder, so it can't be pulled back: a swap there cut the strand
        # and its unload stopped with "filament still in the toolhead"
        # (Discord report #13). When the tail passes the toolhead sensor,
        # its runout pauses the print and runs IFS_RUNOUT
        # ([adc_filament_sensor toolhead] runout_gcode): the toolhead is
        # empty now, so the swap only loads the new slot (no cut, no
        # unload), points the tools at it and resumes. Without a backup
        # nothing is armed and that runout pause is the old pause. A print
        # tool change away from such a slot before the runout (armed or
        # not) purges the rest of the strand out at the box first
        # (_purge_out, issue #117) and then loads with no cut.
        # IFS_AUTO_REFILL ENABLE=0|1 switches it (saved: ifs_auto_refill);
        # MATCH= picks how close the colour must be: exact (the same colour
        # code), similar (within refill_color_tolerance) or any (the
        # material decides).
        self.auto_refill = config.getboolean('auto_refill', False)
        self.refill_color_tolerance = config.getfloat(
            'refill_color_tolerance', 40., minval=0.)
        self.refill_match = config.getchoice(
            'refill_match', {m: m for m in REFILL_MATCHES}, 'similar')
        self.refill_poll = config.getfloat('refill_poll', 1., above=0.)
        self.refill_busy = False
        # (old slot, backup slot) between the slot's IFS sensor going empty
        # and the toolhead runout (IFS_RUNOUT), else None
        self.refill_pending = None
        # A tool change (IFS_SWAP, IFS_LOAD, T0-T3) from its start, queued
        # moves waited for included, to its end: no refill arms meanwhile
        self.changing = False
        self.refill_note = ""
        self.refill_warned = 0        # slot already reported as unmatched
        # Slots this print loaded without a backup, told once each
        self.refill_noticed = set()
        self.refill_notice = ""
        self.prime_length = config.getfloat('prime_length', 12., minval=0.)
        # Pre-cut retract (experimental, off by default; PR #99, after
        # QuickSwap and zMod's filament_unload_before_cutting): in a mode 2
        # swap (the slicer flushes at the box) in a print, the extruder
        # pulls the old strand back this many mm before the cut, so less of
        # it is left below the cutter; the prime then feeds as much more.
        # Only PLA to PLA, the loaded slot Kiln's own, the toolhead sensor
        # seeing filament, the nozzle hot, flow and speed at 100 %; any
        # other swap as before. 0 = off.
        self.pre_cut_retract_length = config.getfloat(
            'pre_cut_retract_length', 0., minval=0., maxval=20.)
        self.pre_cut_retract_speed = config.getfloat(
            'pre_cut_retract_speed', 600., above=0., maxval=600.)
        self.select_timeout = config.getfloat('select_timeout', 30., above=0.)
        self.load_timeout = config.getfloat('load_timeout', 60., above=0.)
        self.unload_timeout = config.getfloat('unload_timeout', 60., above=0.)
        self.release_timeout = config.getfloat('release_timeout', 30.,
                                               above=0.)
        # Machine-specific moves around a swap
        gcode_macro = self.printer.load_object(config, 'gcode_macro')
        self.gcode_macro = gcode_macro
        self.before_template = gcode_macro.load_template(
            config, 'before_gcode', '')
        self.cut_template = gcode_macro.load_template(config, 'cut_gcode', '')
        self.unload_template = gcode_macro.load_template(
            config, 'unload_gcode', '')
        self.purge_start_template = gcode_macro.load_template(
            config, 'purge_start_gcode', '')
        self.purge_template = gcode_macro.load_template(
            config, 'purge_gcode', '')
        self.prime_template = gcode_macro.load_template(
            config, 'prime_gcode', '')
        self.prime_at_print_template = gcode_macro.load_template(
            config, 'prime_at_print_gcode', '')
        self.after_template = gcode_macro.load_template(
            config, 'after_gcode', '')
        self.abort_template = gcode_macro.load_template(
            config, 'abort_gcode', '')
        self.swap_open = None     # (old, new) between before_gcode and after_gcode
        # Runtime state
        self.fd = None
        self.fd_handle = None
        self.rx_buf = b""
        self.rx_lines = []
        self.rx_event = None
        self.mutex = self.reactor.mutex()
        self.status_timer = None
        self.retry_timer = None
        self.version = None
        self.channel = 0          # channel loaded to the toolhead, 0 = none
        self.channel_source = ""  # LOADED_SOURCES, "" with channel 0
        self.saved_source = None  # ifs_loaded_source as variables.cfg has it
        # Channels in use (1-based) and slicer tools (0-based); see
        # _set_channel_count. Per-slot lists below hold MAX_CHANNELS, so
        # a count change keeps the slots' materials and tuning.
        self.channels = tuple(range(1, (self.channels_fixed or UNIT_CHANNELS)
                                    + 1))
        self.tools = tuple(c - 1 for c in self.channels)
        # Per slot: material type, colour '#RRGGBB', temperature override,
        # the spool's details (SPOOL_FIELDS)
        self.materials = [empty_material() for c in range(MAX_CHANNELS)]
        self.tool_map = list(self.channels)     # slicer tool n -> channel
        self.map_mode = "fixed"                 # see MAP_MODES
        # Set by a zMod-compat START_PRINT (IFS_MAP_MODE ZMOD=1): the map mode
        # from before its print, put back when the print ends (_zmod_restore)
        self.zmod_prev = None
        self.last_status = {}
        self.last_reply = ""      # the last F13 reply, as the board sent it
        self.silk = [0] * MAX_CHANNELS
        self.stall = [0] * MAX_CHANNELS
        self.busy = False
        # MCU mode: the slot recorded as loaded at klippy:ready, until the
        # toolhead sensor sees filament or a slot is recorded (0: none)
        self.start_slot = 0
        self.head_due = 0.      # wait for the toolhead sensor until then
        self.is_ready = False     # klippy:ready seen (MCU mode pre-feeds after it)
        # MCU mode: the status light (LED_RED, LED_GREEN). led_enabled:
        # IFS_LED ENABLE= (saved: ifs_led); led_pins: (red, green) output_pin
        # objects, None without them (stock firmware, a config without the
        # pins); led_sent: the value last sent to each, so only a change is
        # sent to the IFS; led_sleep: the screen sleeps (IFS_LED SLEEP=,
        # from HelixScreen; not saved, off at start)
        self.led_enabled = True
        self.led_sleep = False
        self.led_pins = None
        self.led_sent = [None, None]
        self.led_blink = False
        self.led_timer = None
        self.error = None         # last failure, for printer.ifs.error
        self.missed_polls = 0
        self.error_channel = 0    # slot it concerns, 0 = none or unknown
        self.driver_fault = False  # a motor fault: activity driver_error
        # Host-tracked progress (OPERATIONS, PHASES): set by _run and the
        # steps, cleared when the operation ends
        self.operation = ""
        self.phase = ""
        self.step_activity = None   # activity of the step running now
        self.step_channel = 0       # slot that step moves, 0 none
        self.target_channel = 0
        self.stop_requested = False
        self.print_state = None
        # Startup check for a lane loaded before Kiln (see _adopt_loaded)
        self.adopt_pending = False
        # (slot, since when) its filament is seen gone (_check_loaded_gone)
        self.gone_since = None
        # Filaments named in the printing file, read once per print (cleared
        # at print start and end): ((path, size, mtime_ns), (types, colours))
        self.file_filaments_cache = None
        # Path already warned about as unreadable in this print
        self.file_filaments_warned = None
        # IFS_FILE_FIRST_TOOL's last answer: the tool, -1 = none found
        self.file_first_tool = -1
        # Swap heating: the target set by _heat, waited for (M109) just
        # before the first extruder move of the operation (_ensure_hot)
        self.heat_wait = None
        # Tuned values (None = use the [ifs] option) and tuning progress
        self.tuned = {'speed': None, 'unload_dist': None, 'tube_unload': None,
                      'flush': None,
                      'load_dist': [None for c in range(MAX_CHANNELS)]}
        self.tune_progress = None     # 0..1 while IFS_TUNE runs
        self.first_swap_pending = False  # next swap in a print is its first
        self.first_purge = False         # the swap running is (_swap_purges)
        # (slot, type, colour) whose filament a finished purge left in the
        # nozzle, for the next purge's length and speed; None: not known (no
        # purge since the start, only primed, or a change that stopped
        # halfway: the old colour is still in there)
        self.nozzle = None
        # "Both use slot n" (_warn_shared_slots): when to look (0. not), and
        # what this print's console has already
        self.shared_due = 0.
        self.shared_said = set()
        # The toolhead sensor has seen no filament since this print started:
        # no runout is on its way that a load in the print would meet
        self.print_empty = False
        self.tune_unloaded = 0        # lane the last IFS_TUNE cut out of the head
        self.head_found = 0           # slot the last IFS_FIND_HEAD_SLOT found
        self.find_result = ""         # FIND_RESULTS of the last one, "" none
        # A find started and has not ended with the toolhead's slot known
        # (saved: ifs_find_open): the selected lane is then the last one
        # tried, not the loaded one, so the startup check adopts nothing
        self.find_open = False
        # A strand of an unknown slot sits in the tube above the toolhead
        # sensor (find result "tube", a find or unload that failed after
        # the strand left the sensor; saved: ifs_tube_blocked): loads,
        # unloads, tuning and pre-feeds are refused until the slot is named
        # (IFS_FIND_HEAD_SLOT SLOT=n pulls it back) or IFS_SET_CHANNEL
        # CHANNEL=0 says it was pulled out by hand
        self.tube_blocked = False
        # Its slot when known (a failed unload, a find that had found it;
        # not saved: after a restart the refusal asks for the slot), 0 not
        self.tube_slot = 0
        # During a find: None before the cut, then the slot whose strand
        # moved (0 not known yet); after a failure it says whether a strand
        # may be left above the toolhead sensor
        self.find_strand = None
        # During an unload (IFS_UNLOAD, a swap's first half): the slot
        # whose strand the cut and unload are moving, 0 none; after a
        # failure it says whether that strand may be left in the tube
        self.unload_strand = 0
        # The loaded slot's strand is maybe cut (_note_maybe_cut): how the
        # slot was known before (LOADED_SOURCES), "" not cut
        self.cut_source = ""
        # The strand a swap or unload is moving, saved before it moves
        # (ifs_strand_move): (slot taken out, slot loaded), 0 none; with
        # ifs_loaded it tells after a power cut how far that got
        # (_load_strand_move). strand_open: the slot whose strand the last
        # session left moving, until the toolhead sensor has reported
        self.strand_move = None
        self.strand_open = 0
        # That slot, with the toolhead empty: its strand may sit in the tube
        # above the toolhead. The next load or unload pulls it back first
        # (_pull_tube_left)
        self.tube_left = 0
        # The loaded slot, once its strand's end has left the IFS feeder (it
        # ran out; saved: ifs_loaded_end): new filament in the slot doesn't
        # hold that strand, so it is pushed out, not pulled (_purge_out)
        self.loaded_end = self.saved_end = 0
        # That end was pushed up to the toolhead sensor by the pre-feed of a
        # new spool (saved: ifs_loaded_end negative): the extruder doesn't
        # grip it yet. pushed_end: such a slot, not recorded yet
        self.end_loose, self.pushed_end = False, 0
        # mm between that end and the new strand behind it
        self.end_gap = self.prefeed_backoff
        self.end_since = None       # (slot, since when) it reads empty
        # During a load (_load): the IFS has fed the lane (an F10 it
        # accepted, or the feeder moved); after a failure it says the
        # lane's tip may sit in the merge (_pull_back_failed_load)
        self.load_fed = False
        # Slots (a mask) whose pre-feed didn't end at the toolhead sensor:
        # the tip may sit where the tubes meet, in every other slot's way
        # (_clear_way). Not saved: where a strand is after a power cycle,
        # nobody knows
        self.prefeed_short = 0
        self.tune_message = ""
        self.last_feed = 0.           # mm fed by the last measured feed
        self.mcu_stop_at = None       # MCU: mm moved when the stop fired
        self.wheel_seen = []          # MCU: the wheel's readings in the last
                                      # feeder move: the lowest, the highest
        # _runout_off: operations holding the toolhead runout off now, and
        # the timer that switches it back on after the last one
        self.runout_holds = 0
        self.runout_timer = None
        # A swap or load that failed in a print (printing or paused): the
        # slot it was loading. RESUME (_KILN_RESUME's _IFS_RESUME_CHECK)
        # is refused until that slot is in the toolhead, so the print can't
        # go on with the old, maybe already cut, strand (issue #133). 0
        # none; cleared by a later load, the print's end and FORCE=1.
        self.resume_needs = 0
        # Events and commands
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        self.printer.register_event_handler("klippy:disconnect",
                                            self._handle_disconnect)
        self.printer.register_event_handler("klippy:ready",
                                            self._handle_ready)
        self.printer.register_event_handler("gcode:request_restart",
                                            self._handle_request_restart)
        # Slot materials as their own status object (printer.ifs_materials),
        # the shape FX publishes and HelixScreen reads.
        self.printer.add_object('ifs_materials', IfsMaterials(self))
        for cmd in ("IFS_SEND", "IFS_STATUS", "IFS_SELECT", "IFS_FEED",
                    "IFS_RETRACT", "IFS_RELEASE", "IFS_RESET",
                    "IFS_RESET_DRIVER", "IFS_STOP", "IFS_SET_CURRENT",
                    "IFS_SWAP", "IFS_LOAD", "IFS_UNLOAD", "IFS_EJECT",
                    "IFS_MAP_TOOL", "IFS_SET_CHANNEL", "IFS_SET_COLOR",
                    "IFS_SET_MATERIAL", "IFS_MATERIALS", "IFS_PREFEED",
                    "IFS_TUNE", "IFS_TUNE_SPEED", "IFS_TUNE_LOAD",
                    "IFS_TUNE_UNLOAD", "IFS_TUNE_RESET", "IFS_SET_FLUSH",
                    "IFS_AUTO_REFILL", "IFS_RUNOUT", "IFS_MAP_MODE",
                    "IFS_FIND_HEAD_SLOT", "IFS_LED", "IFS_FILE_FIRST_TOOL"):
            self.gcode.register_command(cmd, getattr(self, "cmd_" + cmd),
                                        desc=getattr(self, "cmd_%s_help" % cmd))
        # Internal: ifs.cfg's IFS_PURGE_TEST, ad5x.cfg's _KILN_RESUME,
        # print_start.cfg's PRINT_START
        self.gcode.register_command("_IFS_HEAT_GUARD", self.cmd_HEAT_GUARD,
                                    desc=self.cmd_HEAT_GUARD_help)
        self.gcode.register_command("_IFS_RESUME_CHECK",
                                    self.cmd_RESUME_CHECK,
                                    desc=self.cmd_RESUME_CHECK_help)
        self.gcode.register_command("_IFS_FIRST_LOADED",
                                    self.cmd_FIRST_LOADED,
                                    desc=self.cmd_FIRST_LOADED_help)
    def _sync_tools(self):
        """T4..T<n-1> while the channel count covers them (T0-T3 are macros
        in ifs.cfg): registered when the count grows, removed when it
        shrinks. A name a macro or plugin already has (registered at config
        time, or by another module before this) is left to it; only the
        module's own are ever removed. A plain IFS registers none."""
        for name in TOOL_COMMANDS:
            tool = int(name[1:])
            if tool in self.tools and name not in self.tool_cmds:
                try:
                    self.gcode.register_command(
                        name, lambda gcmd, t=tool: self._cmd_tool(gcmd, t),
                        desc="Load the slot the tool map names for %s"
                        % (name,))
                except self.printer.config_error:
                    logging.info("ifs: %s is defined elsewhere, left to it",
                                 name)
                    continue
                self.tool_cmds.add(name)
            elif tool not in self.tools and name in self.tool_cmds:
                self.gcode.register_command(name, None)
                self.tool_cmds.discard(name)
    def _cmd_tool(self, gcmd, tool):
        if tool not in self.tools:
            raise gcmd.error("T%d: the IFS has %d channels (T0-T%d)" % (
                tool, len(self.channels), self.tools[-1]))
        # The file's first line: this print's map, as T0-T3 get it from
        # printer.ifs
        self._catch_print_start(self.reactor.monotonic())
        self._tool_change(gcmd, self.tool_map[tool])
    def _set_channel_count(self, count):
        """Channels in use: 1..count, tools T0..T<count-1>. The tool map
        keeps the tools it has; new tools map to their own slot, and a tool
        aimed at a slot that is gone goes back to its own."""
        if count == len(self.channels):
            return
        logging.info("ifs: %d channels", count)
        self.channels = tuple(range(1, count + 1))
        self.tools = tuple(c - 1 for c in self.channels)
        self.tool_map = [
            self.tool_map[t] if t < len(self.tool_map)
            and self.tool_map[t] <= count else t + 1 for t in self.tools]
        if self.channel > count:
            # Loaded from a unit that is not on the link now: keep the
            # record (ifs_loaded) for when it comes back
            logging.warning("ifs: loaded channel %d is beyond the %d "
                            "channels", self.channel, count)
        self._sync_tools()
    def _update_channel_count(self, st):
        """From an F13 reply: the board's channel_count (splitter), unless
        the count is set in [ifs]."""
        reported = st.get('channel_count')
        if reported is not None and not 1 <= reported <= MAX_CHANNELS:
            reported = None
        if reported != self.board_channels:
            self.board_channels = reported
            if reported is not None:
                logging.info("ifs: the board reports %d channels", reported)
        if self.channels_fixed:
            if reported is not None and reported != self.channels_fixed:
                logging.warning("ifs: [ifs] channels is %d but the board "
                                "reports %d", self.channels_fixed, reported)
        else:
            self._apply_count(reported or UNIT_CHANNELS)
        self._check_loaded_count()
    def _apply_count(self, count):
        """A count from F13. More channels: used now. Fewer: never while a
        print runs or is paused (its tools stay; a reply without
        channel_count must not drop slots 5+ from the tool map), else only
        once SHRINK_REPLIES replies in a row say so."""
        if count >= len(self.channels):
            self.shrink_to, self.shrink_seen = None, 0
            self._set_channel_count(count)
            return
        ps = self.printer.lookup_object('print_stats', None)
        if ps is not None and ps.get_status(self.reactor.monotonic()).get(
                'state') in ("printing", "paused"):
            if self.shrink_to != count:
                logging.info("ifs: the board reports %d channels; kept at "
                             "%d during the print", count, len(self.channels))
            self.shrink_to, self.shrink_seen = count, 0
            return
        if self.shrink_to == count:
            self.shrink_seen += 1
        else:
            self.shrink_to, self.shrink_seen = count, 1
        if self.shrink_seen >= SHRINK_REPLIES:
            self.shrink_to, self.shrink_seen = None, 0
            self._set_channel_count(count)
    def _check_loaded_count(self):
        """Once, at the first count (the first F13; MCU mode: connect): a
        loaded slot beyond it (ifs_loaded from a splitter's unit that is not
        on the link now, or a bad value) counts as unknown. Only here:
        ifs_loaded stays saved, for when the unit comes back."""
        if self.count_checked:
            return
        self.count_checked = True
        if self.channel > len(self.channels):
            logging.warning("ifs: saved loaded slot %d is beyond the %d "
                            "channels: unknown", self.channel,
                            len(self.channels))
            self.channel = 0
            self.channel_source = ""
    # Serial link
    def _handle_connect(self):
        self._load_variables()
        # [ifs] channels above 4: its tools from the start
        self._sync_tools()
        has_mcu_ifs = self.printer.lookup_object('mcu ifs', None) is not None
        has_feeder = self.printer.lookup_object('manual_stepper ' + self.feeder_name, None) is not None
        if self.mode == 'mcu' or (self.mode == 'auto' and (has_mcu_ifs or has_feeder)):
            self.is_mcu_mode = True
            self.version = self._mcu_ifs_version()
            self.error = None
            logging.info("ifs: running in native Klipper MCU mode (feeder: %s, selector: %s)",
                         self.feeder_name, self.selector_name)
            if self.head_sensor is None:
                logging.warning("ifs: MCU mode without head_sensor: loads "
                                "are refused (only the toolhead sensor can "
                                "stop the feeder)")
            # One IFS unit driven by Klipper: four channels, no splitter
            if self.channels_fixed and self.channels_fixed != UNIT_CHANNELS:
                logging.warning("ifs: [ifs] channels is %d, MCU mode has %d",
                                self.channels_fixed, UNIT_CHANNELS)
            self._set_channel_count(UNIT_CHANNELS)
            self._check_loaded_count()
            self._start_status()
            return
        try:
            reply = self._connect_now()
            logging.info("ifs: connected on %s, %s", self.serial_port, reply)
        except (OSError, IfsError) as e:
            logging.warning("ifs: not available on %s: %s",
                            self.serial_port, e)
            self.error = "IFS not available on %s: %s" % (self.serial_port, e)
            self._close()
            self._schedule_reconnect()
            return
        self._start_status()
    def _mcu_ifs_version(self):
        """The IFS firmware shown as printer.ifs.version on Klipper firmware:
        "Klipper v0.13.0-806" from [mcu ifs] (the screen shows it where
        Flashforge's firmware shows "3.0.7"), "Klipper" when the version is
        unknown (feeder and selector on another MCU, PR #41)."""
        mcu = self.printer.lookup_object('mcu ifs', None)
        version = ""
        if mcu is not None:
            try:
                version = mcu.get_status(0.).get('mcu_version') or ""
            except Exception:
                logging.exception("ifs: no [mcu ifs] version")
        # v0.13.0-806-g131fffdc4 -> v0.13.0-806: the commit is in the log
        version = version.split("-g")[0]
        return ("Klipper " + version).strip()
    def _connect_now(self):
        """Open the link and read the IFS version (F19). Raises OSError or
        IfsError; on success the link is up and self.version is set."""
        self._open()
        with self.mutex:
            reply = self._request("F19")
            self.version = reply.split("version:")[-1].strip(" .")
            # The channel count (a splitter's channel_count) before anything
            # else uses it. Only the count: the status itself is first read
            # by the poll, as with one IFS, and a bad reply here is no
            # failed connect
            try:
                self._update_channel_count(parse_fields(self._request("F13")))
            except IfsError as e:
                logging.info("ifs: channel count at connect: %s", e)
        return reply
    def _start_status(self):
        if self.status_interval and self.status_timer is None:
            self.status_timer = self.reactor.register_timer(
                self._status_event, self.reactor.NOW)
        if (self.is_mcu_mode and self.status_interval
                and self.presence_timer is None):
            self.presence_timer = self.reactor.register_timer(
                self._presence_event, self.reactor.NOW)
    def _schedule_reconnect(self):
        if self.retry_timer is None:
            self.retry_timer = self.reactor.register_timer(
                self._reconnect_event,
                self.reactor.monotonic() + RECONNECT_INTERVAL)
    def _reconnect_event(self, eventtime):
        try:
            reply = self._connect_now()
        except (OSError, IfsError) as e:
            self.error = "IFS not available on %s: %s" % (self.serial_port, e)
            self._close()
            return eventtime + RECONNECT_INTERVAL
        self.error = None
        self.retry_timer = None
        logging.info("ifs: reconnected on %s, %s", self.serial_port, reply)
        self._start_status()
        return self.reactor.NEVER
    def _drop_link(self, e):
        logging.warning("ifs: link lost on %s: %s", self.serial_port, e)
        self.error = "IFS link lost on %s: %s" % (self.serial_port, e)
        self._close()
        self._schedule_reconnect()
    def _load_variables(self):
        """Loaded channel and slot materials from save_variables.
        ifs_loaded (FX's name) replaced ifs_channel; ifs_materials replaced
        ifs_colors. The old variables are read when the new ones are absent."""
        sv = self.printer.lookup_object('save_variables', None)
        if sv is None:
            return
        v = sv.allVariables
        try:
            self.channel = int(v.get('ifs_loaded', v.get('ifs_channel', 0)))
        except (TypeError, ValueError):
            self.channel = 0
        if not 0 <= self.channel <= MAX_CHANNELS:
            self.channel = 0
        src = v.get('ifs_loaded_source')
        self.saved_source = src if src in SAVED_SOURCES else None
        self.channel_source = (self.saved_source or "kiln") \
            if self.channel else ""
        mats = v.get('ifs_materials')
        colors = v.get('ifs_colors')
        # One entry per slot: 4, or as many as a splitter had
        if isinstance(mats, (list, tuple)) and 1 <= len(mats) <= MAX_CHANNELS:
            for slot, m in zip(self.materials, mats):
                if isinstance(m, dict):
                    slot.update(load_material(m))
        elif isinstance(colors, (list, tuple)) \
                and 1 <= len(colors) <= MAX_CHANNELS:
            for slot, c in zip(self.materials, colors):
                slot['color'] = format_color(c)
        # Tuned swap values (IFS_TUNE); missing or unusable = not tuned
        def num(name):
            val = v.get(name)
            if isinstance(val, (int, float)) and not isinstance(val, bool) \
                    and val > 0:
                return float(val)
            return None
        ar = v.get('ifs_auto_refill')
        if isinstance(ar, (bool, int)):
            self.auto_refill = bool(ar)
        led = v.get('ifs_led')
        if isinstance(led, (bool, int)):
            self.led_enabled = bool(led)
        rm = v.get('ifs_refill_match')
        if rm in REFILL_MATCHES:
            self.refill_match = rm
        mm = v.get('ifs_map_mode')
        if mm in MAP_MODES:
            self.map_mode = mm
        zp = v.get('ifs_zmod_prev')
        self.zmod_prev = zp if zp in MAP_MODES else None
        self.find_open = v.get('ifs_find_open') is True
        self.tube_blocked = v.get('ifs_tube_blocked') is True
        end = v.get('ifs_loaded_end')
        if end:
            self.saved_end = end    # another slot's: the poll clears it
            if self.channel and end in (self.channel, -self.channel):
                self.loaded_end, self.end_loose = self.channel, end < 0
        self._load_strand_move(v.get('ifs_strand_move'))
        self.tuned = {
            'speed': num('ifs_speed'),
            'unload_dist': num('ifs_unload_dist'),
            'tube_unload': num('ifs_tube_unload'),
            'flush': num('ifs_flush'),
            'load_dist': [num(load_dist_var(c))
                          for c in range(1, MAX_CHANNELS + 1)]}
    def _load_strand_move(self, move):
        """The last session's strand_move: a swap or unload writes it, then
        ifs_loaded 0 once the old slot is out, then the new slot once that
        is loaded. The old slot still recorded: its unload was under way;
        nothing recorded: the new slot's load was."""
        if not (isinstance(move, (list, tuple)) and len(move) == 2
                and all(type(c) is int and 0 <= c <= MAX_CHANNELS
                        for c in move)):
            return
        old, new = self.strand_move = tuple(move)
        if self.find_open or self.tube_blocked:
            return
        if old and self.channel == old != new:
            self.strand_open = old
        elif new and not self.channel:
            self.strand_open = new
    def _note_strand_move(self, old, new):
        """Before the strand of slot old (0: none) moves out, or that of new
        in."""
        self.strand_open = self.tube_left = 0
        if self.head_sensor is not None and self.strand_move != (old, new):
            self.strand_move = (old, new)
            self._save_variable('ifs_strand_move', [old, new])
    def _drop_strand_move(self):
        """Nothing is under way any more (an operation that failed says
        itself what it left behind, a slot named by hand). Kept while
        Klipper is shut down: then the next start needs it."""
        self.strand_open = 0
        if self.strand_move is None or self.printer.is_shutdown():
            return
        self.strand_move = None
        try:
            self._save_variable('ifs_strand_move', None)
        except self.gcode.error as e:
            logging.info("ifs: ifs_strand_move not cleared: %s", e)
    def _note_maybe_cut(self, chan):
        """The unload of slot chan failed from its cut on, and the toolhead
        still has filament: a cut strand doesn't reach the nozzle, so it
        doesn't count as in it (the next print printed in the air). Recorded
        as after a power cut there (_settle_strand_open): "adopted", loaded
        again by a print's start or a load, and the unload stays saved as
        under way, for the next start."""
        if not self.cut_source:
            self.cut_source = self.channel_source
        self.channel_source = "adopted"
        logging.info("ifs: the unload of slot %d failed with filament at the "
                     "toolhead: maybe cut", chan)
        if self.printer.is_shutdown():
            return
        try:
            if self.saved_source != "adopted":
                self._save_variable('ifs_loaded_source', "adopted")
                self.saved_source = "adopted"
            self._note_strand_move(chan, 0)
        except self.gcode.error as e:
            logging.info("ifs: slot %d maybe cut, not saved: %s", chan, e)
    def _settle_strand_open(self):
        """The strand the last session left moving, once the toolhead sensor
        has reported (the caller holds the G-code mutex). Filament there: an
        unload hadn't taken it out, a load had brought it in. It may be cut
        or not in the extruder's gears yet: recorded as "adopted", so a load
        of the slot or a print's start loads it again. None: it may sit in
        the tube above, in the way of every other slot."""
        if self.pushed_end:
            self._record_pushed_end()
        slot = self.strand_open
        head = self.head_state() if slot else None
        if head is None:
            return
        self.strand_open = 0
        if head:
            # (saved before the move is dropped: a power cut between the two
            # finds it again)
            if self.channel:
                logging.info("ifs: stopped while slot %d's strand was moving, "
                             "filament at the toolhead: maybe cut", slot)
                self._set_channel(slot, "adopted", moved=True)
                self._drop_strand_move()
                return
            logging.info("ifs: the load of slot %d reached the toolhead "
                         "before the stop: recorded", slot)
            self._set_channel(slot, "adopted", moved=True)
            self._drop_strand_move()
            self.gcode.respond_info(
                "IFS: slot %d recorded as loaded: its load was under way when "
                "the printer stopped, and the toolhead has filament"
                % (slot,))
            return
        self.tube_left, self.start_slot = slot, 0
        logging.info("ifs: stopped while slot %d's strand was moving, the "
                     "toolhead is empty: it may be in the tube", slot)
        self.gcode.respond_info(
            "IFS: the printer stopped while slot %d's filament was moving: "
            "it may sit in the tube above the toolhead. The next load or "
            "unload pulls it back first" % (slot,))
    def _record_pushed_end(self):
        """After a pre-feed that left the toolhead full (_note_pushed_end;
        the caller holds the G-code mutex): the piece there is recorded as
        its slot, so the next load or unload pushes it out (_purge_out).
        As "adopted": it isn't in the extruder yet, so a print that starts
        with this slot changes to it."""
        slot, self.pushed_end = self.pushed_end, 0
        if self.channel or self.head_state() is not True:
            return
        self._set_channel(slot, "adopted")
        self.loaded_end, self.end_loose = slot, True
        self._save_loaded_end()
        self.gcode.respond_info(
            "IFS: the new filament of slot %d pushed the end of the old one "
            "into the toolhead. The next load or unload pushes it out at the "
            "purge box first" % (slot,))
    def _save_variable(self, name, value):
        if self.printer.lookup_object('save_variables', None) is not None:
            self.gcode.run_script_from_command(
                "SAVE_VARIABLE VARIABLE=%s VALUE=\"%r\"" % (name, value))
    def _handle_disconnect(self):
        if self.retry_timer is not None:
            self.reactor.unregister_timer(self.retry_timer)
            self.retry_timer = None
        self._led_stop()
        self._close()
    def _open(self):
        fd = os.open(self.serial_port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(fd)
            # Raw 8N1, no flow control
            attrs[0] = 0                                    # iflag
            attrs[1] = 0                                    # oflag
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag
            attrs[3] = 0                                    # lflag
            attrs[4] = attrs[5] = BAUDS[self.baud]
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIOFLUSH)
        except termios.error:
            # A pty (fake IFS) accepts this; a real tty should too.
            pass
        self.fd = fd
        self.fd_handle = self.reactor.register_fd(fd, self._handle_read)
    def _close(self):
        if self.status_timer is not None:
            self.reactor.unregister_timer(self.status_timer)
            self.status_timer = None
        if self.presence_timer is not None:
            self.reactor.unregister_timer(self.presence_timer)
            self.presence_timer = None
        if self.fd_handle is not None:
            self.reactor.unregister_fd(self.fd_handle)
            self.fd_handle = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
    def _handle_read(self, eventtime):
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            return
        except OSError as e:
            self._drop_link(e)
            return
        if not data:
            # Hang-up: a closed link reads as end-of-file, forever
            self._drop_link("end of file")
            return
        self.rx_buf += data
        *lines, self.rx_buf = self.rx_buf.split(b"\n")
        for line in lines:
            line = line.decode("ascii", "replace").strip()
            if line:
                self.rx_lines.append(line)
        if data and self.rx_event is not None:
            ev, self.rx_event = self.rx_event, None
            ev.complete(True)
    def _write(self, cmd):
        if self.fd is None:
            raise IfsError("IFS not connected", fault=False)
        logging.debug("ifs: -> %s", cmd)
        try:
            os.write(self.fd, (cmd + "\r\n").encode("ascii"))
        except OSError as e:
            self._drop_link(e)
            raise IfsError("write failed: %s" % (e,), fault=False)
    def _request(self, cmd):
        """Send one command and return its reply (caller holds the mutex).

        Replies start with 'F<n> ok'; multi-line ones (F21) arrive in one
        burst, so lines that follow within a short window are included.
        """
        prefix = cmd.split()[0] + " ok"
        self.rx_lines = []
        self.rx_buf = b""
        self._write(cmd)
        end = self.reactor.monotonic() + self.reply_timeout
        while True:
            # The IFS ends a reply without a line ending (F21 has \r\n only
            # between its lines): a reply is complete when the line goes
            # quiet, as the IFS firmware frames its own input.
            pending = self.rx_buf.decode("ascii", "replace").strip()
            lines = self.rx_lines + ([pending] if pending else [])
            for i, line in enumerate(lines):
                if line.startswith(prefix):
                    while True:
                        n = len(self.rx_buf) + len(self.rx_lines)
                        self.reactor.pause(self.reactor.monotonic() + .05)
                        if len(self.rx_buf) + len(self.rx_lines) == n:
                            break
                    pending = self.rx_buf.decode("ascii", "replace").strip()
                    lines = self.rx_lines + ([pending] if pending else [])
                    reply = " ".join(lines[i:])
                    self.rx_lines = []
                    self.rx_buf = b""
                    logging.debug("ifs: <- %s", reply)
                    if self.missed_polls >= MISSED_POLLS:
                        logging.info("ifs: %s answers again",
                                     self.serial_port)
                    self.missed_polls = 0
                    return reply
            if self.reactor.monotonic() >= end:
                raise IfsError("no reply to %s" % (cmd,), fault=False)
            self.rx_event = self.reactor.completion()
            self.rx_event.wait(end)
            self.rx_event = None
    def _command(self, cmd):
        reply = self._request(cmd)
        if any(r in reply.lower() for r in REFUSALS):
            raise IfsError("%s refused: %s" % (cmd, reply))
        return reply
    # Status
    def _query_status_mcu(self):
        silk_mask = 0
        silk_counts = [0, 0, 0, 0]
        stall_counts = [0, 0, 0, 0]
        for idx in range(UNIT_CHANNELS):
            chan = idx + 1
            sensor_name = "temperature_sensor ifs_spool%d_inlet" % (chan,)
            sensor = self.printer.lookup_object(sensor_name, None)
            if sensor is not None:
                st = sensor.get_status(self.reactor.monotonic())
                temp = st.get('temperature', 2048.0)
                if temp < 900.0 or temp > 3100.0:
                    silk_mask |= (1 << idx)
                silk_counts[idx] = int(temp)
            stall_name = "temperature_sensor ifs_spool%d_stall" % (chan,)
            stall_sensor = self.printer.lookup_object(stall_name, None)
            if stall_sensor is not None:
                st = stall_sensor.get_status(self.reactor.monotonic())
                temp = st.get('temperature', 2048.0)
                stall_counts[idx] = int(temp)
        self.silk[:UNIT_CHANNELS] = silk_counts
        self.stall[:UNIT_CHANNELS] = stall_counts
        # Like the stock firmware: a spool counts as inserted when it goes
        # in, not while it sits there (none at start), until acknowledged
        if self.mcu_present is not None:
            new = silk_mask & ~self.mcu_present
            if new:
                logging.info("ifs: inserted %s (inlets %s, before mask %d)",
                             mask_channels(new),
                             silk_counts, self.mcu_present)
            self.mcu_inserted |= new
        self.mcu_inserted &= silk_mask
        self.mcu_present = silk_mask
        st = {
            'FFS_state': STATE_READY,
            'silk_state': silk_mask,
            # Where the selector points; not homed yet: the loaded slot
            'chan': self.mcu_selected or self.channel,
            'ffs_channels_insert': self.mcu_inserted,
            'stall_state': 0,
        }
        self.last_status = st
        return st
    def _query_status(self):
        if self.is_mcu_mode:
            return self._query_status_mcu()
        reply = self._request("F13")
        st = parse_fields(reply)
        if 'FFS_state' not in st:
            raise IfsError("bad F13 reply", fault=False)
        self.last_status = st
        # For plugins: a splitter adds its own fields (docs/plugin-api.md)
        self.last_reply = reply
        self._update_channel_count(st)
        return st
    def _presence_event(self, eventtime):
        # MCU mode: the inlet sensors are local objects, so slot presence
        # (loaded_channels, silk, pending_insert_channels) follows them
        # within about half a second, also while an operation runs. No link
        # and no G-code: safe from a timer at any time.
        self._query_status_mcu()
        return eventtime + self.presence_interval
    def _active_unit(self):
        """0-based unit of the selected channel (F13 chan; a splitter sends
        commands without C, as F21, to that unit)."""
        chan = self.last_status.get('chan') or 0
        return (chan - 1) // UNIT_CHANNELS if 1 <= chan <= MAX_CHANNELS else 0
    def _read_counts(self):
        """F21's silk and stall counters: four numbers, of the active unit
        on a splitter, stored at that unit's slots."""
        reply = self._request("F21")
        first = self._active_unit() * UNIT_CHANNELS
        for key, store in (("silk", self.silk), ("stall", self.stall)):
            counts = parse_counts(reply, key)
            if counts:
                store[first:first + UNIT_CHANNELS] = counts
    def _status_event(self, eventtime):
        if not self.busy and not self.mutex.test():
            with self.mutex:
                try:
                    self._query_status()
                    if not self.is_mcu_mode:
                        self._read_counts()
                    adopt = self.adopt_pending
                    self._watch_loaded_end(eventtime)
                except IfsError as e:
                    logging.info("ifs: status poll failed: %s", e)
                    adopt = False
                    self.gone_since = None
                    self._poll_missed()
            if adopt:
                self._poll_save(self._adopt_after_poll)
            if self._end_value() != self.saved_end:
                self._poll_save(self._save_loaded_end)
            self._check_loaded_gone(eventtime)
            self._prefeed_inserted(eventtime)
            self._check_refill(eventtime)
        else:
            self.gone_since = None
        if self.auto_refill and self._in_print():
            return eventtime + min(self.status_interval, self.refill_poll)
        if self.end_since is not None:
            return eventtime + min(self.status_interval, LOADED_END_POLL)
        return eventtime + self.status_interval
    def _poll_save(self, func):
        """func (it saves variables) from a poll's timer, under the G-code
        mutex (_background_save), taken before self.mutex as a command takes
        them; a command running now: the next poll does it. Klipper going
        down refuses the save: that must not end the poll's timer."""
        if self.gcode.get_mutex().test():
            return
        try:
            self._background_save(func)
        except self.gcode.error as e:
            logging.warning("ifs: not saved: %s", e)
    def _watch_loaded_end(self, eventtime):
        """From the status poll: the loaded slot reads empty at the IFS with
        its strand in the toolhead, for LOADED_END_TIME: the strand's end is
        past the feeder. Known until the toolhead is empty or another slot
        is recorded (_set_channel), whatever goes into the slot."""
        chan = self.channel
        if self.loaded_end:
            if self._head_empty():
                self.loaded_end, self.end_loose = 0, False
            return
        inlet = "temperature_sensor ifs_spool%d_inlet" % (chan,)
        if (chan not in self.channels
                or chan in self._mask(self.last_status.get('silk_state', -1))
                or self.head_state() is not True
                # MCU mode: a slot without its sensor reads empty too
                or (self.is_mcu_mode
                    and self.printer.lookup_object(inlet, None) is None)):
            self.end_since = None
        elif self.end_since is None or self.end_since[0] != chan:
            self.end_since = (chan, eventtime)
        elif eventtime - self.end_since[1] >= LOADED_END_TIME:
            self.end_since = None
            self.loaded_end = chan
            logging.info("ifs: slot %d ran out: the end of its strand has "
                         "left the feeder", chan)
    def _end_value(self):
        return -self.loaded_end if self.end_loose else self.loaded_end
    def _save_loaded_end(self):
        self.saved_end = self._end_value()
        self._save_variable('ifs_loaded_end', self.saved_end or None)
    def _handle_request_restart(self, print_time):
        """A long command (a mesh, the bed soak) holds the G-code mutex and
        its SAVE_CONFIG restarts: what the polls found meanwhile isn't
        saved yet. This runs inside that command."""
        if self._end_value() != self.saved_end:
            try:
                self._save_loaded_end()
            except self.gcode.error as e:
                logging.warning("ifs: not saved: %s", e)
    def _poll_missed(self):
        """A status poll failed: counted only while the printer is idle. In
        a print, a pause or a command a late answer is normal."""
        if self._print_holds_printer() or self.gcode.get_mutex().test():
            return
        self.missed_polls += 1
        if self.missed_polls == MISSED_POLLS:
            logging.warning("ifs: no answer on %s: not connected",
                            self.serial_port)
    def _handle_ready(self):
        # Sensors settle before ready: what they saw until now doesn't count
        self.mcu_present = None
        self.mcu_inserted = 0
        self.adopt_pending = True
        self.gone_since = None
        self.head_due = self.reactor.monotonic() + HEAD_REPORT_TIME
        self.start_slot = self.channel if self.is_mcu_mode else 0
        # A zMod-compat print that did not end in a state we saw (power loss,
        # shutdown, restart): no print runs now, so its map mode goes back.
        # From a callback: SAVE_VARIABLE waits for its file write, and
        # klippy:ready handlers must not pause the reactor
        if self.zmod_prev is not None and not self._in_print():
            self.reactor.register_callback(self._ready_zmod_restore)
        self.is_ready = True
        self._led_setup()
        if self.prefeed and (self.is_mcu_mode or self.fd is not None):
            self.reactor.register_callback(self._ready_prefeed)
        self.reactor.register_timer(self._watch_print, self.reactor.NOW)
    def _ready_zmod_restore(self, eventtime):
        if self.zmod_prev is not None and not self._in_print():
            self._zmod_restore()
    def _background_save(self, func, *args):
        """Run func (it saves variables) from a timer or callback, not a
        command: under the G-code mutex, as a command would. SAVE_VARIABLE
        copies the variables, waits for its file write and reads the file
        back; a command's SAVE_VARIABLE running in that wait wrote a file
        without this save, or this one a file without the command's, and
        one of the two was lost (the Rust port of klippy, stage 7 I0)."""
        with self.gcode.get_mutex():
            return func(*args)
    def _watch_print(self, eventtime):
        ps = self.printer.lookup_object('print_stats', None)
        if ps is not None:
            self._note_print_state(ps.get_status(eventtime).get('state'))
        if self.shared_due and eventtime >= self.shared_due:
            self.shared_due = 0.
            self._warn_shared_slots()
        if self.print_empty and self.head_state():
            self.print_empty = False
        if (self.pushed_end and not self.busy) or (
                self.strand_open and self.head_state() is not None):
            self._poll_save(self._settle_strand_open)
        if self.tube_left and self.head_state():
            self.tube_left = 0
        return eventtime + 1.
    def _catch_print_start(self, eventtime):
        # The file's first line runs after print_stats is "printing" and
        # before the 1 s poll: a macro reading printer.ifs there (PRINT_START's
        # first tool) gets this print's map, not the one from between prints
        # (issue #33). The start only: a print's end, and a zMod-compat
        # restore (it saves variables), stay with the poll.
        if (not self.is_ready or self.zmod_prev is not None
                or self.print_state in ("printing", "paused")):
            return
        ps = self.printer.lookup_object('print_stats', None)
        if (ps is not None
                and ps.get_status(eventtime).get('state') == "printing"):
            self._note_print_state("printing")
    def _zmod_restore(self):
        """Put back the map mode from before a zMod-compat print (its
        START_PRINT set loaded). Not saved while shut down: the saved flag
        stays, and the next start restores it (_handle_ready)."""
        prev, self.zmod_prev = self.zmod_prev, None
        self.map_mode = prev
        if prev == "fixed":
            self.tool_map = list(self.channels)
        if self.printer.is_shutdown():
            return
        # Only from the print watch timer and the startup callback
        self._background_save(self._save_zmod_restore, prev)
    def _save_zmod_restore(self, prev):
        self._save_variable('ifs_zmod_prev', None)
        self._save_variable('ifs_map_mode', prev)
    def _note_print_state(self, state):
        # A zMod-compat print's map mode ends with the print, in any state:
        # its end (a print end state after a non-end one), or a new print
        # while the flag of an earlier one is still set
        if self.zmod_prev is not None and (
                (state == "printing" and self.print_state not in ("printing",
                                                                  "paused"))
                or (state in PRINT_END_STATES and state != self.print_state)):
            self._zmod_restore()
        # The tool map belongs to one print (as FX): reset when it ends.
        ended = (self.print_state in ("printing", "paused") and
                 state in PRINT_END_STATES)
        if state == "printing" and self.print_state not in ("printing",
                                                            "paused"):
            # A new print (not a resume): its first tool load purges
            self._resume_clear("a new print")
            self.first_swap_pending = True
            # Not reported yet: its first answer counts
            self.print_empty = not self.head_state()
            self.refill_pending = None
            self.refill_noticed = set()
            self.refill_notice = ""
            self.file_filaments_cache = self.file_filaments_warned = None
            if self.map_mode == "loaded":
                self._map_loaded()
            self.shared_said = set()
            self._look_shared()
            try:
                self._warn_no_flush()
            except Exception:
                # Only a warning: never the end of a print
                logging.exception("ifs: filament change check")
        self.print_state = state
        if ended:
            self.file_filaments_cache = self.file_filaments_warned = None
            # Not at the start: START_PRINT may ask before the state is seen
            self.file_first_tool = -1
            self.shared_due = 0.
            self._refill_disarm("the print ended")
            # Ended, cancelled or stopped by an error: nothing to resume
            self._resume_clear("the print ended")
        if ended and self.tool_map != list(self.channels):
            self.tool_map = list(self.channels)
            self.gcode.respond_info("IFS: print ended, tool map reset")
    def _ready_prefeed(self, eventtime):
        with self.mutex:
            try:
                self._query_status()
            except IfsError as e:
                logging.info("ifs: status at start failed: %s", e)
                return
        self._prefeed_inserted(eventtime)
    def _printing(self, eventtime):
        idle = self.printer.lookup_object('idle_timeout', None)
        return (idle is not None
                and idle.get_status(eventtime)['state'] == "Printing")
    def _loaded_gone(self, eventtime):
        """The toolhead is empty for certain although a slot is recorded as
        loaded, and nothing needs that record: no print, pause or operation,
        no blocked tube or open find, no RESUME, refill or interrupted print
        waiting for a slot. A slot beyond the channel count keeps its record
        (_set_channel_count)."""
        if (not self.is_ready or self.channel not in self.channels
                or self.busy or self.printer.is_shutdown()
                or self.tube_blocked or self.find_open or self.resume_needs
                or self.refill_pending or self._printing(eventtime)
                or self._print_holds_printer()
                or self.head_state() is not False):
            return False
        for name, key in (('pause_resume', 'is_paused'),
                          ('ad5x_resume', 'available')):
            obj = self.printer.lookup_object(name, None)
            if obj is not None and obj.get_status(eventtime)[key]:
                return False
        return True
    def _await_head(self, eventtime):
        """The toolhead sensor has yet to say whether the loaded slot is in
        the toolhead: before klippy:ready (_loaded_gone can't tell then),
        and after it until its first report. A sensor silent for
        HEAD_REPORT_TIME is not waited for, nor a missing one, nor without
        status polls, which decide later."""
        adc = self._head_adc()
        if adc is None or not self.status_interval:
            return False
        return not self.is_ready or (not adc.get_last_value()[0]
                                     and eventtime < self.head_due)
    def _check_loaded_gone(self, eventtime):
        """From the status poll: the loaded slot's filament was pulled out
        by hand, of the toolhead and of the IFS. Left as loaded, the slot's
        next spool was only acknowledged, never pre-fed.
        MCU mode, the toolhead empty since klippy:ready: also with filament
        in the slot. A spool changed while the printer was off gives no
        insert flag there (the board's own does), and a print start took the
        slot as already in the nozzle. Only the record goes: where that
        filament's end is, nobody knows, and only the toolhead sensor could
        stop the feeder; the next load feeds it in."""
        if self.start_slot and self.head_state():
            self.start_slot = 0
        chan, st = self.channel, self.last_status
        inlet = "temperature_sensor ifs_spool%d_inlet" % (chan,)
        filled = chan in self._mask(st.get('silk_state', -1))
        if (not self._loaded_gone(eventtime)
                or st.get('FFS_state') != STATE_READY
                or (filled and chan != self.start_slot)
                # MCU mode: a slot without its sensor reads empty too
                or (self.is_mcu_mode
                    and self.printer.lookup_object(inlet, None) is None)):
            self.gone_since = None
        elif self.gone_since is None or self.gone_since[0] != chan:
            self.gone_since = (chan, eventtime)
        elif (eventtime - self.gone_since[1] >= LOADED_GONE_TIME
                and not self.gcode.get_mutex().test()):
            if filled:
                self._background_save(
                    self._clear_loaded, chan,
                    "the toolhead has been empty since the start",
                    ". The next load feeds its filament in (IFS_LOAD "
                    "SLOT=%d, the screen or a print)" % (chan,))
                return
            self._background_save(
                self._clear_loaded, chan,
                "slot %d's filament is out of the toolhead and the IFS"
                % (chan,))
    def _clear_loaded(self, chan, why, note=""):
        """Nothing loaded, as IFS_SET_CHANNEL CHANNEL=0 records it (the
        caller holds the G-code mutex)."""
        with self.mutex:
            if self.busy or self.channel != chan:
                return
            self.gone_since = None
            self.adopt_pending = False      # the toolhead is empty
            msg = "%s: slot %d is no longer marked as loaded" % (why, chan)
            logging.info("ifs: %s", msg)
            try:
                self._set_channel(0)
            except self.gcode.error as e:
                # A failed save, from a timer: it must not stop Klipper
                logging.warning("ifs: nothing loaded, not saved: %s", e)
        self.gcode.respond_info("IFS: " + msg + note)
    def _prefeed_inserted(self, eventtime):
        """Pre-feed every channel flagged as newly inserted (stock does
        this at power-on). In MCU mode the moves are G-code
        (manual_stepper), run from this timer: only after klippy:ready,
        with no print running or paused, and only while no G-code command
        runs (its mutex, taken before self.mutex as a command does)."""
        if (not self.prefeed or self.busy or self.printer.is_shutdown()
                or self._printing(eventtime) or self.tube_blocked):
            return
        if not self.is_mcu_mode and self.fd is None:
            return
        chans = self._mask(self.last_status.get('ffs_channels_insert', 0))
        if not chans:
            return
        loaded = self.channel
        if not loaded and self._await_head(eventtime):
            # Just started, nothing loaded: a feed now wouldn't see its strand
            # arrive, and the board pushed it on until it stalled at the
            # gears. An old end in front of it was then guessed as loaded
            return
        # New filament in the loaded slot with the toolhead empty: the old
        # was pulled out by hand, so this one is fed like any other
        if loaded in chans and self._await_head(eventtime):
            # Not acknowledged yet: a later poll decides. The other slots
            # don't wait
            chans.remove(loaded)
            if not chans:
                return
        gone = loaded in chans and self._loaded_gone(eventtime)
        if self.tube_left:
            # A strand may be in every other slot's way: only its own slot
            # is fed (new filament there: it was pulled out)
            if self.tube_left not in chans or (self.tube_left == loaded
                                               and not gone):
                return
            chans = [self.tube_left]
        why = "new filament in slot %d, the toolhead is empty" % (loaded,)
        if not self.is_mcu_mode:
            if gone:
                if self.gcode.get_mutex().test():
                    return      # a command runs: the next poll tries
                self._background_save(self._clear_loaded, loaded, why)
            self._prefeed_channels(chans)
            return
        ps = self.printer.lookup_object('print_stats', None)
        state = ps.get_status(eventtime).get('state') if ps else None
        if not self.is_ready or state in ("printing", "paused"):
            return
        gcode_mutex = self.gcode.get_mutex()
        if gcode_mutex.test():
            return      # a command runs: the flags stay, the next poll tries
        with gcode_mutex:
            if gone:
                self._clear_loaded(loaded, why)
            self._prefeed_channels(chans)
    def _runout_off(self, always=False):
        """MCU mode: the feeder moves are toolhead moves, so idle_timeout
        says "Printing" and a strand leaving the toolhead sensor outside a
        swap (a pre-feed's back off, a tuning park) paused the idle printer
        as a runout (2026-11-05). always: in both modes, for commands that
        hold the G-code mutex across a homing, cut or find before their
        lane moves (IFS_TUNE, IFS_FIND_HEAD_SLOT): idle_timeout says
        "Printing" there too, and the first park off the sensor left the
        idle printer paused, under the setup wizard's IFS step as well
        (2026-11-23). Only outside a print: both refuse during one.
        Raw feeder moves in MCU mode (IFS_FEED, IFS_RETRACT, IFS_PREFEED)
        too. Switches the toolhead runout off; returns the function that
        puts it back on, or None if nothing changed (it was off already).
        One that starts while an earlier one's switch-on is still waiting
        (RUNOUT_SETTLE_TIME) takes it over: two tuning or find commands
        back to back (the setup wizard's IFS step: the find, then
        IFS_TUNE) had the runout back on in the middle of the second, and
        its park off the sensor paused the idle printer (the Rust port of
        klippy, stage 7 I3b)."""
        if not self.is_mcu_mode and not always:
            return None
        sensor = self.printer.lookup_object(
            'filament_switch_sensor toolhead', None)
        runout = getattr(sensor, 'runout_helper', None)
        if runout is None:
            return None
        if self.runout_timer is not None:
            # Off since an earlier one: its switch-on is this one's now
            self.reactor.unregister_timer(self.runout_timer)
            self.runout_timer = None
        elif not self.runout_holds and not runout.sensor_enabled:
            return None
        self.runout_holds += 1
        runout.sensor_enabled = False
        def restore():
            self.runout_holds -= 1
            if self.runout_holds:
                return
            # Back on once the sensor has polled the empty toolhead and
            # idle_timeout has seen the moves end
            def runout_on(eventtime):
                self.reactor.unregister_timer(self.runout_timer)
                self.runout_timer = None
                runout.sensor_enabled = True
                return self.reactor.NEVER
            self.runout_timer = self.reactor.register_timer(
                runout_on, self.reactor.monotonic() + RUNOUT_SETTLE_TIME)
        return restore
    def _prefeed_channels(self, chans):
        self.busy = True
        self.tube_left = 0
        self.stop_requested = False
        self.operation = "prefeed"
        restore = self._runout_off()
        try:
            with self.mutex:
                for chan in chans:
                    self.target_channel = chan
                    try:
                        if chan == self.channel:
                            # Loaded in the toolhead: feeding or backing it
                            # off would disturb the strand. Acknowledge only.
                            self._clear_inserted(chan)
                        else:
                            self._prefeed_channel(chan)
                            if self.error and self.error_channel in (0,
                                                                     chan):
                                # The slot an operation failed on (a strand
                                # that came out during tuning) feeds again:
                                # no stale error or driver_error on screen
                                logging.info("ifs: pre-feed channel %d "
                                             "worked: error cleared (%s)",
                                             chan, self.error)
                                self._clear_error()
                    except (IfsError, self.gcode.error) as e:
                        logging.info("ifs: pre-feed channel %d failed: %s",
                                     chan, e)
                        self.gcode.respond_info(
                            "IFS: pre-feed channel %d failed: %s" % (chan, e))
                        if self.is_mcu_mode:
                            # Motors off; the flag cleared, so the next poll
                            # doesn't try again (take the spool out and in)
                            self._clear_inserted(chan)
                            self._reset_after_error()
                        else:
                            try:
                                self._request("F15")
                            except IfsError:
                                pass
                            # As in MCU mode: the inserted flag cleared
                            # (F15 leaves it; only F23 clears it), so the
                            # next poll doesn't pre-feed it again (IFS_STOP
                            # ended it for good)
                            try:
                                self._clear_inserted(chan)
                            except IfsError as e2:
                                logging.info("ifs: pre-feed channel %d: "
                                             "flag not cleared: %s", chan, e2)
                        break
                try:
                    self._query_status()
                except IfsError as e:
                    # The link gone (a hang-up during the feed): from the
                    # status timer this must not stop Klipper
                    logging.info("ifs: status after the pre-feed failed: %s",
                                 e)
        finally:
            if restore is not None:
                restore()
            self._end_operation()
            self.busy = False
    def _check_stop(self, what):
        if self.stop_requested:
            raise IfsError("%s stopped by IFS_STOP" % (what,), fault=False)
    def _track(self, phase=None, activity=None, chan=None):
        """Host-tracked progress for printer.ifs: the step starting now
        (PHASES, activity, the slot it moves). None keeps that value."""
        if phase is not None:
            self.phase = phase
        if activity is not None:
            self.step_activity = activity
        if chan is not None:
            self.step_channel = chan
    def _end_operation(self):
        self.operation, self.target_channel = "", 0
        self.phase, self.step_activity, self.step_channel = "", None, 0
    def _wait_ready(self, timeout, what, after_reset=False):
        """Wait for the IFS to read ready. A fault (state 127, latched
        until F15) fails at once, as the load and unload loops do: the 30
        s wait for it ended in "timed out (state 127)" (issue #133).
        after_reset: the wait right after an F15, where a fault still read
        is the one F15 is clearing; then only the timeout ends it."""
        if self.is_mcu_mode:
            self.last_status['FFS_state'] = STATE_READY
            return self.last_status
        end = self.reactor.monotonic() + timeout
        while True:
            self._check_stop(what)
            st = self._query_status()
            if st['FFS_state'] == STATE_READY:
                return st
            if st['FFS_state'] == STATE_FAULT and not after_reset:
                raise self._fault_error(what, st)
            now = self.reactor.monotonic()
            if now >= end:
                raise self._timeout_error(what, st)
            self.reactor.pause(now + self.poll_interval)
    def _fault_error(self, what, st):
        slot = self.step_channel or st.get('chan') or 0
        where = " on slot %d" % (slot,) if slot else ""
        return IfsFault("%s: IFS fault%s (stall %d)" % (
            what, where, st.get('stall_state', 0)))
    def _timeout_error(self, what, st):
        if st['FFS_state'] == STATE_HOMING:
            return IfsError("%s: IFS homing error (E0114)" % (what,))
        return IfsError("%s timed out (state %d, stall %d)" % (
            what, st['FFS_state'], st.get('stall_state', 0)))
    def _mask(self, mask):
        return mask_channels(mask, len(self.channels))
    def _activity(self, st):
        return decode_activity(st.get('FFS_state'), len(self.channels),
                               st.get('chan') or 0)
    def get_status(self, eventtime):
        # Cached values only: never touches the serial link or the toolhead.
        self._catch_print_start(eventtime)
        st = self.last_status
        inserted = st.get('ffs_channels_insert', 0)
        if self.is_mcu_mode:
            # No board state of its own: the selector position as we moved
            # it (the loaded slot until it is homed), the activity from the
            # steps below
            selected = self.mcu_selected or self.channel
            activity, activity_channel = "ready", 0
        else:
            selected = st.get('chan')
            activity, activity_channel = self._activity(st)
        if self.busy and self.step_activity and activity in ("ready", None):
            # The step running now (F13 reads ready between the board's own
            # moves: a cut, a template, the extruder)
            activity, activity_channel = self.step_activity, self.step_channel
        elif self.driver_fault and not self.busy and activity == "ready":
            activity, activity_channel = "driver_error", self.error_channel
        count = len(self.channels)
        return {
            'connected': self.is_mcu_mode or (
                self.fd is not None and self.missed_polls < MISSED_POLLS),
            'mode': "mcu" if self.is_mcu_mode else "serial",
            'version': self.version,
            'busy': self.busy,
            'channel': self.channel,
            # How the slot in the nozzle is known (LOADED_SOURCES, "")
            'loaded_source': self.channel_source,
            'state': st.get('FFS_state'),
            'selected': selected,
            'inserted': [bool(inserted >> (c - 1) & 1) for c in self.channels],
            'silk': self.silk[:count],
            'stall': self.stall[:count],
            'colors': self.colors,
            # FX "module" contract, read by HelixScreen
            'channel_count': count,
            # Reported by a splitter in F13, None for a plain IFS
            'board_channels': self.board_channels,
            'active_channel': selected,
            'loaded_channels': self._mask(st.get('silk_state')),
            'pending_insert_channels': self._mask(inserted),
            'activity': activity,
            'activity_channel': activity_channel,
            # Not part of FX's contract: what runs, how far it is, for which
            # slot ("", "", 0 when idle); the slot of the last error
            'operation': self.operation,
            'phase': self.phase if self.operation else "",
            'target_channel': self.target_channel,
            'error': self.error,
            'error_channel': self.error_channel,
            'auto_refill': self.auto_refill,
            'map_mode': self.map_mode,
            'refill': self.refill_note,
            'refill_match': self.refill_match,
            'refill_backups': self._refill_backups(),
            'refill_notice': self.refill_notice,
            # An armed auto-refill: the slot that ran out at the IFS and
            # the one that takes over at the toolhead runout; null none
            'refill_pending': ({'slot': self.refill_pending[0],
                                'backup': self.refill_pending[1]}
                               if self.refill_pending else None),
            'tool_map': {str(t): self.tool_map[t] for t in self.tools},
            # IFS_FILE_FIRST_TOOL: the printing file's first tool, -1 none
            'file_first_tool': self.file_first_tool,
            # IFS_FIND_HEAD_SLOT (not part of FX's contract): the last
            # outcome (FIND_RESULTS, "" none), its slot, a blocked tube
            'find_result': self.find_result,
            'head_found': self.head_found,
            'tube_blocked': self.tube_blocked,
            # Swap tuning (not part of FX's contract): tuned values, None
            # where the [ifs] defaults apply; progress while IFS_TUNE runs
            'tune': {
                'speed': self.tuned['speed'],
                'load_dist': {str(c): self.tuned['load_dist'][c - 1]
                              for c in self.channels},
                'unload_dist': self.tuned['unload_dist'],
                'tube_unload': self.tuned['tube_unload'],
                'flush': self.tuned['flush'],
                'running': self.tune_progress is not None,
                'progress': self.tune_progress or 0.,
                'message': self.tune_message,
            },
        }
    @property
    def colors(self):
        return [self.materials[c - 1]['color'] for c in self.channels]
    def _slot_temp(self, chan):
        return material_temp(self.materials[chan - 1], self.material_temps)
    def _slot_status(self, chan):
        return material_status(self.materials[chan - 1], self.material_temps)
    def _slot_spool_text(self, st):
        """The spool details of a _slot_status for a reply, "" none."""
        return spool_text(st)
    def materials_status(self):
        return {
            'available': True,
            'channel_count': len(self.channels),
            'slots': {str(c): self._slot_status(c) for c in self.channels},
            'loaded': self._slot_status(self.channel) if self.channel
                      else None,
            'temperatures': dict(self.material_temps),
        }
    def _save_materials(self):
        # The slots in use, and any set slot beyond them (a unit that is
        # off the link now keeps its spools)
        used = [i for i, m in enumerate(self.materials) if any(m.values())]
        count = max([len(self.channels)] + [i + 1 for i in used])
        self._save_variable('ifs_materials',
                            [dict(m) for m in self.materials[:count]])
    # Operations (caller holds the mutex)
    def _fmt(self, v):
        return "%g" % (v,)
    def _home_selector(self):
        if not self.selector_homed:
            self._track("homing", "homing", 0)
            try:
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s ENABLE=1 SET_POSITION=0" % (self.selector_name,))
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s MOVE=-10.24 SPEED=5 ACCEL=100 STOP_ON_ENDSTOP=try_inverted_home"
                    % (self.selector_name,))
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s SET_POSITION=0" % (self.selector_name,))
                # STOP_ON_ENDSTOP=home (not try_) raises when the endstop
                # does not fire within the move: the selector is then not
                # where we think, so nothing is moved on it
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s MOVE=45 SPEED=5 ACCEL=100 STOP_ON_ENDSTOP=home"
                    % (self.selector_name,))
            except self.gcode.error as e:
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.selector_name,))
                raise IfsError("selector homing: the endstop did not fire (%s)"
                               % (e,))
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s SET_POSITION=0" % (self.selector_name,))
            self.selector_homed = True
    def _fmt_move(self, v):
        """L and S of an IFS move. A splitter (IFS Jacker 3.2) reads them as
        whole numbers and drops both when either has a decimal point, so
        with one (it reports channel_count, or [ifs] channels is over 4)
        they go as integers of at least 1."""
        if self.board_channels is None \
                and len(self.channels) <= UNIT_CHANNELS:
            return self._fmt(v)
        return "%d" % (max(1, int(round(v))),)
    def _select(self, chan):
        if self.is_mcu_mode:
            self._home_selector()
            self._track("selecting", "selecting", chan)
            target_pos = (chan - 1) * self.selector_channel_dist
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=1 MOVE=%.2f SPEED=10 ACCEL=100"
                % (self.selector_name, target_pos))
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.selector_name,))
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=1" % (self.feeder_name,))
            # Selected, not loaded: self.channel is the slot in the nozzle,
            # set only once a load has succeeded (_set_channel)
            self.mcu_selected = chan
            self.last_status['FFS_state'] = STATE_READY
            self.last_status['chan'] = chan
            return
        self._track("selecting", "selecting", chan)
        what = "select channel %d" % (chan,)
        self._command("F24 C%d" % (chan,))
        try:
            self._wait_ready(self.select_timeout, what)
        except IfsFault as e:
            # The selector only moves to the lane, nothing is fed: after
            # F15 one more try, as stock retries a stuck load (issue #133).
            # A second fault is the error.
            logging.info("ifs: %s, F15 and one more try", e)
            self.gcode.respond_info(
                "IFS: selecting slot %d failed (IFS fault, state %d); "
                "resetting the IFS and trying again (1 of 1)" % (
                    chan, STATE_FAULT))
            self._request("F15")
            self._wait_ready(self.select_timeout, what, after_reset=True)
            self._track("selecting", "selecting", chan)
            self._command("F24 C%d" % (chan,))
            self._wait_ready(self.select_timeout, what)
    def _head_has_filament(self):
        if self.head_sensor is None:
            return None
        qa = self.printer.lookup_object('query_adc', None)
        adc = qa.adc.get(self.head_sensor) if qa is not None else None
        if adc is None:
            raise IfsError("head_sensor '%s' is not a query_adc object" % (
                self.head_sensor,), fault=False)
        value = adc.get_last_value()[1]
        return value <= self.head_below or value >= self.head_above
    def head_state(self):
        """The toolhead sensor for callers that must not guess (the setup
        wizard, IFS_FIND_HEAD_SLOT): True / False, None when there is no
        head_sensor or it has not reported yet."""
        adc = self._head_adc()
        if adc is None:
            return None
        t, value = adc.get_last_value()
        if not t:
            return None
        return value <= self.head_below or value >= self.head_above
    def _head_empty(self):
        """The toolhead is empty for certain: its sensor and that sensor's
        runout poll both say so, and the user didn't switch it off
        (_runout_off does for a moment)."""
        if self.head_state() is not False:
            return False
        sensor = self.printer.lookup_object(
            'filament_switch_sensor toolhead', None)
        runout = getattr(sensor, 'runout_helper', None)
        return runout is None or (not runout.filament_present and bool(
            runout.sensor_enabled or self.runout_holds
            or self.runout_timer is not None))
    def _head_adc(self):
        """The toolhead sensor's ADC, None without one."""
        if self.head_sensor is None:
            return None
        qa = self.printer.lookup_object('query_adc', None)
        return qa.adc.get(self.head_sensor) if qa is not None else None
    def _adopt_after_poll(self):
        with self.mutex:
            if self.adopt_pending and not self.busy:
                self._adopt_loaded()
    def _adopt_loaded(self):
        """First status after startup, with no ifs_loaded saved (a lane
        loaded under zMod leaves it unset, issue #13): when the IFS has a
        lane selected with a spool in it and the head sensor sees filament,
        that lane is probably in the nozzle. Recorded as loaded, but as a
        guess (loaded_source "adopted", saved): the selected lane is only
        the last one the IFS moved (stock, zMod, or an unload of Kiln's own
        that failed), not proof. The first unload of it checks it (_unload:
        pulling it must clear the toolhead sensor, else nothing is recorded
        and the error says so), a print starting with that slot loads it
        again (_tool_change), IFS_FIND_HEAD_SLOT and the setup wizard find
        the slot instead of trusting it."""
        if not self.channel and self._await_head(self.reactor.monotonic()):
            return      # without a report the sensor reads as filament
        self.adopt_pending = False
        chan = self.last_status.get('chan', 0)
        if self.channel or not chan:
            return
        if self.strand_open:
            return      # _settle_strand_open knows better
        if self.find_open or self.tube_blocked:
            # The selection is the last lane IFS_FIND_HEAD_SLOT tried
            logging.info("ifs: no lane adopted at startup: a find of the "
                         "toolhead's slot did not finish")
            return
        if chan not in self._mask(self.last_status.get('silk_state')):
            return
        try:
            head = self._head_has_filament()
        except IfsError as e:
            logging.info("ifs: no lane adopted at startup: %s", e)
            return
        if head:
            logging.info("ifs: adopted channel %d (filament at the toolhead "
                         "at startup)", chan)
            self._set_channel(chan, "adopted")
            self.gcode.respond_info(
                "IFS: slot %d recorded as loaded, a guess: filament at the "
                "toolhead at startup and the IFS points at slot %d. Its "
                "first unload checks it; IFS_FIND_HEAD_SLOT finds the slot "
                "for sure" % (chan, chan))

    def _wait_loaded(self, chan):
        """Wait for a load to reach the toolhead, then send F112 to stop
        the feed and return the IFS to ready."""
        what = "load channel %d" % (chan,)
        end = self.reactor.monotonic() + self.load_timeout
        while True:
            self._check_stop(what)
            st = self._query_status()
            head = self._head_has_filament()
            if head:
                break
            if st['FFS_state'] == STATE_FAULT:
                raise IfsError("%s faulted (stall %d)" % (
                    what, st.get('stall_state', 0)))
            if st['FFS_state'] == STATE_READY:
                if head is None:
                    break
                raise IfsError("%s: filament did not reach the toolhead"
                               % (what,))
            now = self.reactor.monotonic()
            if now >= end:
                raise self._timeout_error(what, st)
            self.reactor.pause(now + self.poll_interval)
        # Stop the feed. The IFS refuses only while a fault is latched
        # ("F112 ok. error."). 3.0.7 answers "F112 ok. yes.", 3.0.6 only
        # "F112 ok." (issue #72), so only a refusal counts as one.
        self._command("F112")
        return self._wait_ready(self.select_timeout, what)
    NO_HEAD_MCU = ("on Klipper firmware the IFS can't load without the "
                   "toolhead sensor (head_sensor in [ifs], set in ifs.cfg): "
                   "nothing else stops the feeder at the toolhead")
    def _refuse_no_head_mcu(self, gcmd):
        """MCU mode without head_sensor: refuse a load before anything
        moves. Only the toolhead sensor stops the feeder (no stall
        detection), so every attempt ran to the length limit and failed.
        ifs.cfg always sets head_sensor on the AD5X; a config without it
        gets this error instead (the Rust port of klippy, stage 7 I3a)."""
        if self.is_mcu_mode and self.head_sensor is None:
            raise gcmd.error("IFS: " + self.NO_HEAD_MCU)
    def _load(self, chan, length, speed):
        if self.is_mcu_mode and self.head_sensor is None:
            raise IfsError("load channel %d: %s" % (chan, self.NO_HEAD_MCU),
                           fault=False)
        if self._head_has_filament():
            # Not stock: loading into a toolhead that still holds filament
            # would end at once (the sensor already reads present) or jam.
            raise IfsError("load channel %d: the toolhead still has "
                           "filament in it (IFS_UNLOAD SLOT=n, or "
                           "IFS_SET_CHANNEL CHANNEL=n if slot n is in the "
                           "nozzle)" % (chan,), fault=False)
        self.load_fed = False
        self.prefeed_short &= ~(1 << (chan - 1))
        try:
            return self._load_tries(chan, length, speed)
        except IfsError as e:
            # Not stock: stock (and Kiln before) raised here with the lane
            # still fed, its tip in the 4-in-1 merge, where the next slot's
            # load jammed on it (Discord report #17). Pulled back first;
            # the error stays the load's (type and fault), with a note.
            if not self.load_fed or self.stop_requested:
                raise
            note = self._pull_back_failed_load(chan)
            if note:
                e.args = ("%s; %s" % (e.args[0] if e.args else e, note),)
            for slot in self._in_the_way(chan):
                e.args = ("%s; slot %d's filament may be in the way where the "
                          "tubes meet: take it out of the IFS by hand, then "
                          "load slot %d again" % (e.args[0], slot, chan),)
            raise
        finally:
            self.load_fed = False
    def _load_tries(self, chan, length, speed):
        """_load's tries: the load and the retries after a back-off."""
        if self.is_mcu_mode:
            for attempt in range(self.load_retries + 1):
                self._track("feeding", "loading", chan)
                try:
                    if self._fast_load(chan):
                        return self.last_status
                    if not self._feed_until_head(chan, length, speed,
                                                 "load channel %d" % (chan,)):
                        # Nothing else stops the feeder: no stall detection
                        # on it (its TMC2209 has no StallGuard set up), so a
                        # strand the sensor never sees runs the full length
                        raise IfsError(
                            "load channel %d: no filament at the toolhead after"
                            " %g mm (length limit)" % (chan, length))
                    return self.last_status
                except IfsError as e:
                    if attempt >= self.load_retries:
                        raise
                    self._note_load_retry(chan, e, attempt)
                    self._unload_start(chan, self.backoff_length, self.unload_speed)
                    if not attempt:
                        self._clear_way(chan)
            return self.last_status
        for attempt in range(self.load_retries + 1):
            self._track("feeding", "loading", chan)
            try:
                if self._fast_load(chan):
                    return self.last_status
                self._command("F10 C%d L%s S%s" % (
                    chan, self._fmt_move(length), self._fmt_move(speed)))
                self.load_fed = True
                return self._wait_loaded(chan)
            except IfsError as e:
                if attempt >= self.load_retries:
                    raise
                # Stock recovery: reset, back the strand off, try again.
                self._note_load_retry(chan, e, attempt)
                self._track("unloading", "unloading", chan)
                self._request("F15")
                self._command("F11 C%d L%s S%s" % (
                    chan, self._fmt_move(self.backoff_length),
                    self._fmt_move(self.unload_speed)))
                self._wait_ready(self.unload_timeout,
                                 "back off channel %d" % (chan,))
                if not attempt:
                    self._clear_way(chan)
    def _in_the_way(self, chan):
        """The slots other than chan (and the loaded one) that a short
        pre-feed left where the tubes meet, maybe. One that reads empty, or
        newly filled and not fed yet, has had that strand pulled out."""
        st = self.last_status
        return [slot for slot in self._mask(
            self.prefeed_short & st.get('silk_state', 0)
            & ~st.get('ffs_channels_insert', 0))
            if slot not in (chan, self.channel)]
    def _clear_way(self, chan):
        """Slot chan's first load try failed and it is backed off: pull the
        strands that may be in its way (_in_the_way) back as far as a
        pre-feed that reaches the toolhead does, then select chan again. One
        that doesn't move stays marked: the load's error names it."""
        slots = self._in_the_way(chan)
        for slot in slots:
            self.gcode.respond_info(
                "IFS: slot %d's filament may be in the way where the tubes "
                "meet (its pre-feed ended about there): pulling it back"
                % (slot,))
            what = "pull slot %d back" % (slot,)
            try:
                self._select(slot)
                self._track("unloading", "unloading", slot)
                self._lane_move(slot,
                                -(self.prefeed_backoff or self.backoff_length),
                                self.unload_speed, what)
                self.prefeed_short &= ~(1 << (slot - 1))
            except IfsError as e:
                if self.stop_requested:
                    raise
                logging.info("ifs: %s: %s", what, e)
                if not self.is_mcu_mode:
                    self._request("F15")
                    self._wait_ready(self.select_timeout, what,
                                     after_reset=True)
        if slots:
            self._select(chan)
            self._track("feeding", "loading", chan)
    def _note_load_retry(self, chan, e, attempt):
        """A load attempt failed and another follows: said on the console
        too. Each try can take up to load_timeout plus the back-off, and
        only klippy.log showed them, so a load that kept failing looked
        stuck with no error (Discord #17, issue #133)."""
        logging.info("ifs: load retry after: %s", e)
        self.gcode.respond_info(
            "IFS: loading slot %d failed (%s); backing off and trying again "
            "(%d of %d)" % (chan, e, attempt + 1, self.load_retries))
    def _pull_back_failed_load(self, chan):
        """After the last load try failed with the lane fed (_load): pull
        it back as an unload does, so its tip leaves the merge. Serial: F15
        first (a fault is latched until then, and the IFS refuses F11);
        a slot that reads empty is left. The toolhead sensor sees filament:
        pull until it clears, then the tube length; else (or no sensor) the
        unload and tube lengths in one lane move: pulling too little leaves
        the tip in the merge, too much only parks it further back. Only
        the lane moves, not the extruder or the toolhead: a load stops at
        the sensor, and a strand the extruder gears grip makes the lane
        stall, which the note then says. Never raises (the load's error is
        the one reported). Returns a note for the error, "" none."""
        what = "pull slot %d back" % (chan,)
        try:
            if not self.is_mcu_mode:
                self._request("F15")
                st = self._wait_ready(self.select_timeout, what,
                                      after_reset=True)
                if chan not in self._mask(st.get('silk_state', 0)):
                    logging.info("ifs: failed load: slot %d reads empty at "
                                 "the IFS, not pulled back", chan)
                    return ("slot %d reads empty at the IFS, not pulled back"
                            % (chan,))
            self._track("unloading", "unloading", chan)
            tube = self._tube_len()
            if self._head_has_filament():
                self._retract_until_clear(chan, self._unload_len(),
                                          self.unload_speed, what)
            else:
                tube += self._unload_len()
            if tube:
                self._lane_move(chan, -tube, self.unload_speed, what)
        except Exception as e:
            logging.info("ifs: %s after the failed load: %s", what, e)
            try:
                if self.find_settle:
                    # A fresh reading, after the moves that ended
                    self.reactor.pause(self.reactor.monotonic()
                                       + self.find_settle)
                head = self.head_state()
            except Exception:
                head = None
            if head is not False or self.tube_blocked:
                return "pulling slot %d back failed (%s)" % (chan, e)
            # The strand left the sensor (or never reached it) and may
            # still be in the merge: the next load would feed into it
            self.tube_blocked, self.tube_slot = True, chan
            try:
                self._save_variable('ifs_tube_blocked', True)
            except Exception as e2:
                logging.info("ifs: %s after the failed load: %s", what, e2)
            logging.info("ifs: pull-back of slot %d failed with the toolhead "
                         "empty: tube blocked", chan)
            return ("pulling slot %d back failed (%s): its strand may still "
                    "sit in the tube above the toolhead sensor. %s"
                    % (chan, e, self._tube_way_out(chan)))
        logging.info("ifs: slot %d pulled back after the failed load", chan)
        return "slot %d pulled back" % (chan,)
    def _fast_load(self, chan):
        """Tuned load, first part: feed at the tuned speed to a little short
        of the lane's measured distance to the toolhead sensor (stopping at
        once if the sensor sees filament earlier). True if the filament
        already reached the sensor; else the stock load does the rest."""
        dist = self.tuned['load_dist'][chan - 1]
        speed = self.tuned['speed'] or self.load_speed
        if not dist or self.head_sensor is None:
            return False
        length = dist - max(self.tune_load_margin, .15 * dist)
        if length <= 0. or speed <= self.load_speed:
            return False
        return self._feed_until_head(chan, length, speed,
                                     "fast load channel %d" % (chan,))
    def _feed_until_head(self, chan, length, speed, what):
        """F10 a lane and watch the head sensor closely: F112 as soon as it
        sees filament. True if it did, False if the IFS ended the move
        first. self.last_feed = mm fed (time x speed); errors raise. MCU
        mode: True when the sensor saw it; last_feed = mm fed when it did
        (the moves still queued then run on: up to two more), else the mm
        fed."""
        self._track("feeding", "loading", chan)
        start = self.reactor.monotonic()
        self.last_feed = 0.
        if self.is_mcu_mode:
            self.load_fed = True
            moved, reached = self._mcu_feed(
                length, speed, lambda: bool(self._head_has_filament()),
                what, self.load_timeout)
            self.last_feed = self.mcu_stop_at if reached else moved
            return reached
        self._command("F10 C%d L%s S%s" % (
            chan, self._fmt_move(length), self._fmt_move(speed)))
        self.load_fed = True
        end = start + self.load_timeout
        next_query = start
        while True:
            self._check_stop(what)
            now = self.reactor.monotonic()
            self.last_feed = min(length, (now - start) * speed / 60.)
            if self._head_has_filament():
                self._command("F112")
                self._wait_ready(self.select_timeout, what)
                return True
            if now >= next_query:
                st = self._query_status()
                if st['FFS_state'] == STATE_FAULT:
                    raise IfsError("%s faulted (stall %d)" % (
                        what, st.get('stall_state', 0)))
                if st['FFS_state'] == STATE_READY and now > start:
                    self.last_feed = length
                    return False
                if now >= end:
                    raise self._timeout_error(what, st)
                next_query = now + self.poll_interval
            self.reactor.pause(now + self.sensor_poll)
    def _mcu_feed(self, length, speed, stop, what, timeout, extrude=False):
        """MCU mode: move the feeder LENGTH mm (negative: back) at SPEED
        mm/min until STOP() is true. Returns (mm moved, stopped).
        A manual_stepper move can't be cut short (disabling the motor
        leaves the rest queued, and the next enable would run it), and
        Klipper doesn't blend moves without X/Y/Z: so short moves, the
        next queued while one runs. After STOP() at most the running and
        the queued move still go. EXTRUDE: the extruder moves with it.
        self.mcu_stop_at: the mm moved when STOP() was seen (from the
        moves' timing; for measuring), None if it never was.
        self.wheel_seen: the slot's wheel meanwhile (not the first two
        reports: they may be from the move before)."""
        toolhead = self.printer.lookup_object('toolhead')
        mcu = self.printer.lookup_object('mcu')
        speed_mms = max(1.0, float(speed) / 60.)
        step = max(1., speed_mms * MCU_FEED_STEP_TIME)
        sign = -1. if length < 0. else 1.
        total = abs(length)
        end = self.reactor.monotonic() + timeout
        self.mcu_stop_at = None
        self.wheel_seen, wheel_from = [], end - timeout + 2. * WHEEL_REPORT
        self.gcode.run_script_from_command(
            "MANUAL_STEPPER STEPPER=%s ENABLE=1 SET_POSITION=0"
            % (self.feeder_name,))
        queued = 0.
        ends = []       # (print time it ends, mm at its start, mm at its end)
        def queue_move():
            pos = min(total, queued + step)
            if extrude:
                # SYNC=0, so the extruder step starts with the feeder step:
                # with SYNC=1 the toolhead waited for the feeder move before
                # the G1 E, and the two took turns. G1 E is relative (M83);
                # the bare SYNC=1 then waits for both.
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s MOVE=%s SPEED=%s ACCEL=500 "
                    "SYNC=0\nM83\nG1 E%s F%s\nMANUAL_STEPPER STEPPER=%s SYNC=1"
                    % (self.feeder_name, self._fmt(sign * pos),
                       self._fmt(speed_mms), self._fmt(sign * (pos - queued)),
                       self._fmt(speed), self.feeder_name))
            else:
                self.gcode.run_script_from_command(
                    "MANUAL_STEPPER STEPPER=%s MOVE=%s SPEED=%s ACCEL=500"
                    % (self.feeder_name, self._fmt(sign * pos),
                       self._fmt(speed_mms)))
            ends.append((toolhead.get_last_move_time(), queued, pos))
            return pos
        def moved_at(now):
            # Back from the end of the move running then, at the feed speed
            # (its acceleration is off by well under a millimetre)
            t = mcu.estimated_print_time(now)
            for t1, p0, p1 in ends:
                if t < t1:
                    return max(p0, p1 - (t1 - t) * speed_mms)
            return ends[-1][2] if ends else queued
        try:
            while True:
                while queued < total and len(ends) < 2:
                    queued = queue_move()
                if not ends:
                    if stop():
                        self.mcu_stop_at = queued
                        return queued, True
                    return queued, False
                # Wait for the oldest move to end, watching the sensor
                while True:
                    self._check_stop(what)
                    now = self.reactor.monotonic()
                    if now >= wheel_from:
                        self._see_wheel()
                    if stop():
                        self.mcu_stop_at = moved_at(now)
                        return queued, True
                    if now >= end:
                        raise IfsError("%s timed out" % (what,))
                    if mcu.estimated_print_time(now) >= ends[0][0]:
                        break
                    self.reactor.pause(now + self.sensor_poll)
                ends.pop(0)
        finally:
            toolhead.wait_moves()   # what's queued runs anyway
    def _mcu_move(self, length, speed, what, timeout, extrude=False):
        """MCU mode: _mcu_feed with a hard stop. IFS_STOP (or a timeout)
        switches the feeder off at once; the short moves already queued
        (under MCU_FEED_STEP_TIME each) run on the disabled driver. Returns
        the mm moved."""
        try:
            moved, _ = self._mcu_feed(length, speed, lambda: False, what,
                                      timeout, extrude)
        except IfsError:
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            raise
        return moved
    def _retract_until_clear(self, chan, length, speed, what, extrude=False,
                             must_clear=True):
        """F11 a lane until the head sensor clears (then F112). Returns the
        mm retracted (time x speed); raises if the sensor never clears
        (must_clear=False: returns None instead, for IFS_FIND_HEAD_SLOT).
        MCU mode: the mm retracted when it cleared (the queued moves pull
        a little further). EXTRUDE: the extruder retracts with it."""
        self._track("unloading", "unloading", chan)
        start = self.reactor.monotonic()
        if self.is_mcu_mode:
            moved, clear = self._mcu_feed(
                -length, speed, lambda: self._head_has_filament() is False,
                what, self.unload_timeout, extrude)
            if not clear and self._head_has_filament():
                if not must_clear:
                    return None
                raise HeadNotClear("%s: filament still in the toolhead"
                                   % (what,))
            return self.mcu_stop_at if clear else moved
        self._unload_start(chan, length, speed)
        end = start + self.unload_timeout
        next_query = start
        while True:
            self._check_stop(what)
            now = self.reactor.monotonic()
            if self._head_has_filament() is False:
                self._request("F112")
                self._wait_ready(self.unload_timeout, what)
                return min(length, (now - start) * speed / 60.)
            if now >= next_query:
                st = self._query_status()
                if st['FFS_state'] == STATE_FAULT:
                    raise IfsError("%s faulted (stall %d)" % (
                        what, st.get('stall_state', 0)))
                if st['FFS_state'] == STATE_READY and now > start:
                    if self._head_has_filament():
                        if not must_clear:
                            return None
                        raise HeadNotClear(
                            "%s: filament still in the toolhead" % (what,))
                    return length
                if now >= end:
                    raise self._timeout_error(what, st)
                next_query = now + self.poll_interval
            self.reactor.pause(now + self.sensor_poll)
    # Tuned values, or the [ifs] options
    def _unload_len(self):
        return self.tuned['unload_dist'] or self.unload_length
    def _tube_len(self):
        return self.tuned['tube_unload'] or self.retract_length
    def _tube_speed(self):
        return self.tuned['speed'] or self.retract_speed
    def _unload_start(self, chan, length, speed, timeout=None, extrude=False):
        # timeout: MCU mode's limit for the move (eject_timeout for an
        # eject), unload_timeout if None. extrude: MCU mode, the extruder
        # retracts with the feeder (the unload only)
        self._track("unloading", "unloading", chan)
        if self.is_mcu_mode:
            # Done when it returns (as F11 is on the serial link), and cut
            # by IFS_STOP
            self._mcu_move(-length, speed, "unload channel %d" % (chan,),
                           timeout or self.unload_timeout, extrude)
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            return
        self._command("F11 C%d L%s S%s" % (
            chan, self._fmt_move(length), self._fmt_move(speed)))
    def _release(self, chan):
        # The selector moves; the phase stays (a purge round's release is
        # part of the purge)
        phase = self.phase or "selecting"
        self._track(phase, "selecting", chan)
        if self.is_mcu_mode:
            self._home_selector()
            self._track(phase, "selecting", chan)
            target_pos = (chan - 1) * self.selector_channel_dist + self.selector_release_offset
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=1 MOVE=%.2f SPEED=10 ACCEL=100"
                % (self.selector_name, target_pos))
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.selector_name,))
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            self.mcu_selected = chan    # at the slot's release position
            self.last_status['FFS_state'] = STATE_READY
            return
        self._command("F39 C%d" % (chan,))
        self._wait_ready(self.release_timeout, "release channel %d" % (chan,))
    def _release_after_error(self, chan):
        """Release a lane after a failed operation (the caller logs a
        failure). Stock firmware: a fault stays latched until F15, and
        until then the IFS refuses F39 ("FFS not ready"), so the lane stayed
        clamped (the Rust port of klippy, stage 7 I3b): F15 first, as the
        reset after the error would send anyway."""
        if not self.is_mcu_mode:
            self._request("F15")
            self._wait_ready(self.select_timeout,
                             "release channel %d" % (chan,), after_reset=True)
        self._release(chan)
    def _clear_inserted(self, chan):
        if self.is_mcu_mode:
            self.mcu_inserted &= ~(1 << (chan - 1))
            return
        # Stock sends this after every purge: clears the channel's inserted
        # flag in the IFS. TODO(phase4): confirm why on the wire.
        self._command("F23 C%d" % (chan,))
    def _push(self, chan, length=None, speed=None):
        # Extruder and IFS feed together; the extruder move is queued first
        # so both start within a lookahead flush of each other. length:
        # push_length, or prime_length for a swap without purge. speed:
        # push_speed unless given (purge_flow_<type>).
        toolhead = self.printer.lookup_object('toolhead')
        length = self.push_length if length is None else length
        speed = self.push_speed if speed is None else speed
        self._track(activity="loading", chan=chan)
        if self.is_mcu_mode:
            # Feeder and extruder together, in short moves, so IFS_STOP cuts
            # the push (see _mcu_move)
            self._mcu_move(length, speed, "push", self.unload_timeout,
                           extrude=True)
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            return
        self.gcode.run_script_from_command("M83\nG1 E%s F%s" % (
            self._fmt(length), self._fmt(speed)))
        self._command("F10 C%d L%s S%s" % (
            chan, self._fmt_move(length), self._fmt_move(speed)))
        toolhead.wait_moves()
        self._wait_ready(self.load_timeout, "purge push channel %d" % (chan,))
        self._request("F112")       # stock stops the feed after the push
    def _nozzle_scale(self):
        """Nozzle diameter / 0.4, for purge lengths (1 if unknown)."""
        cf = self.printer.lookup_object('configfile', None)
        try:
            settings = cf.get_status(self.reactor.monotonic())['settings']
            return float(settings['extruder']['nozzle_diameter']) / .4
        except (AttributeError, KeyError, TypeError, ValueError):
            return 1.
    def _sensor_purge(self, chan, speed):
        """Sensor-checked purge (sensor_purge): with the IFS released, the
        extruder feeds purge_confirm mm in purge_step steps; before each
        step and at the end the head sensor must still see filament (a
        strand the extruder lost or that broke stops the swap here, not
        mid-print). Returns the finish length for purge_gcode."""
        toolhead = self.printer.lookup_object('toolhead')
        what = "purge channel %d" % (chan,)
        scale = self._nozzle_scale()
        total = self.purge_confirm * scale
        done = 0.
        while True:
            self._check_stop(what)
            if self._head_has_filament() is False:
                raise IfsError("%s: no filament at the toolhead sensor"
                               % (what,))
            if done >= total - 1e-6:
                break
            step = min(self.purge_step, total - done)
            self.gcode.run_script_from_command("M83\nG1 E%s F%s" % (
                self._fmt(round(step, 3)), self._fmt(speed)))
            toolhead.wait_moves()
            done += step
        return round(self.purge_finish * scale, 3)
    def _unload(self, chan, length=None):
        """Stock unload: select the old channel, pull it back while the
        extruder retracts, stop as soon as the toolhead is clear, then pull
        the strand further back (into the tube). Serial: unload_gcode
        retracts the extruder (params.LENGTH/SPEED, RETRACT=1) while F11
        runs. MCU mode: a G1 E queued first would run before the feeder (a
        manual_stepper move starts at the toolhead's last move time), so
        the extruder retracts here, step by step with the feeder as in the
        push, and stops with it; unload_gcode gets RETRACT=0. LENGTH: the
        tuned one (strand travel to the sensor clearing + 10 mm) when
        IFS_TUNE saved it. Returns the mm pulled until the head sensor
        cleared, or None without a head sensor."""
        toolhead = self.printer.lookup_object('toolhead')
        what = "unload channel %d" % (chan,)
        length = length or self._unload_len()
        mcu = self.is_mcu_mode
        self._select(chan)
        self._track("unloading", "unloading", chan)
        self._run_template(self.unload_template, OLD=chan, NEW=0,
                           LENGTH=length, SPEED=self.unload_speed,
                           RETRACT=0 if mcu else 1)
        cleared = None
        if self.head_sensor is not None:
            try:
                cleared = self._retract_until_clear(chan, length,
                                                    self.unload_speed, what,
                                                    extrude=mcu)
            except HeadNotClear as e:
                if not self._adopted_disproved(chan, e):
                    self._name_way_out(chan, e)
                raise
            except IfsError as e:
                if e.fault and not self.stop_requested \
                        and self.head_state():
                    self._name_way_out(chan, e)
                raise
        else:
            self._unload_start(chan, length, self.unload_speed, extrude=mcu)
        toolhead.wait_moves()
        self._wait_ready(self.unload_timeout, what)
        tube = self._tube_len()
        if tube:
            turned = mcu and self._wheel_span() >= WHEEL_TURNS
            self._unload_start(chan, tube, self._tube_speed())
            self._wait_ready(self.unload_timeout, what)
            if turned and self._wheel_span() < WHEEL_STILL:
                self._check_pulled(chan, tube, what)
        return cleared
    def _see_wheel(self):
        """MCU mode: the selected slot's wheel reading into wheel_seen"""
        sensor = self.printer.lookup_object(
            "temperature_sensor ifs_spool%d_stall" % (self.mcu_selected,), None)
        if sensor is not None:
            now = sensor.get_status(self.reactor.monotonic())['temperature']
            seen = self.wheel_seen + [now]
            self.wheel_seen = [min(seen), max(seen)]
    def _wheel_span(self):
        return self.wheel_seen[1] - self.wheel_seen[0] if self.wheel_seen \
            else 0.
    def _check_pulled(self, chan, tube, what):
        """MCU mode: slot chan's wheel read the same all through the tube
        pull, as if the strand were jammed. Or it made a whole turn from one
        report to the next: so three readings at rest, a third of a turn
        apart; a strand that moves can't show the same in all. The same all
        along: an error, as the stock IFS's stall. The first one differs: it
        did move. A later one: it may have come free only now, so the tube
        pull once more."""
        pull = self.wheel_seen
        seen = list(pull)
        for i in range(3):
            if i:
                self._unload_start(chan, WHEEL_STEP, self.unload_speed)
            # The second report from now was measured at rest
            self.reactor.pause(self.reactor.monotonic() + 2.5 * WHEEL_REPORT)
            self._check_stop(what)
            self.wheel_seen = seen
            self._see_wheel()
            seen = self.wheel_seen
            if self._wheel_span() >= WHEEL_STILL:
                break
        logging.info("ifs: %s: the wheel read %.0f-%.0f in the tube pull, "
                     "%.0f-%.0f with reading %d at rest", what, pull[0],
                     pull[1], seen[0], seen[1], i + 1)
        if self._wheel_span() < WHEEL_STILL:
            raise IfsError("%s: slot %d's strand does not move back (its "
                           "wheel in the IFS stands still)" % (what, chan))
        if i:
            self._unload_start(chan, tube, self._tube_speed())
            self._wait_ready(self.unload_timeout, what)
    def _name_way_out(self, chan, err):
        """An unload pulled a recorded lane and the toolhead stayed full."""
        err.args = (
            "%s; the strand there is stuck, not cut, or not held by slot %d "
            "(its spool ran out, or the filament is another slot's). %s"
            % (err.args[0], chan,
               "Pull it out at the toolhead by hand, then IFS_SET_CHANNEL "
               "CHANNEL=0" if self._print_holds_printer() else
               "IFS_SET_CHANNEL CHANNEL=0, then IFS_FIND_HEAD_SLOT looks for "
               "its slot and unloads it; or pull it out at the toolhead by "
               "hand, then IFS_SET_CHANNEL CHANNEL=0"),)
    def _tube_way_out(self, slot):
        """What to do about a strand in the tube above the toolhead (slot
        0: not known whose). IFS_FIND_HEAD_SLOT is refused in a print and a
        pause."""
        if self._print_holds_printer():
            return "Pull it out by hand, then IFS_SET_CHANNEL CHANNEL=0"
        return ("IFS_FIND_HEAD_SLOT SLOT=%s pulls it back; pulled out by "
                "hand: IFS_SET_CHANNEL CHANNEL=0"
                % (slot or "n (the slot it is from)",))
    def _prefeed_channel(self, chan):
        """Stock pre-feed of a new spool: F24, F10 L600 S1200, F112 when
        the IFS is done or the toolhead sensor sees filament (then F11
        L100 back off), F23, F39."""
        what = "pre-feed channel %d" % (chan,)
        logging.info("ifs: %s", what)
        # With another strand in the toolhead the sensor can't tell; then
        # only the IFS ends the feed.
        use_head = self._head_has_filament() is False
        if self.is_mcu_mode:
            self._prefeed_channel_mcu(chan, use_head, what)
            return
        self._select(chan)
        self._track("feeding", "loading", chan)
        self.prefeed_short |= 1 << (chan - 1)
        self._command("F10 C%d L%s S%s" % (
            chan, self._fmt_move(self.prefeed_length),
            self._fmt_move(self.prefeed_speed)))
        reached = False
        start = self.reactor.monotonic()
        end = start + self.load_timeout
        while True:
            self._check_stop(what)
            st = self._query_status()
            if use_head and self._head_has_filament():
                reached = True
                fed = ((self.reactor.monotonic() - start)
                       * self.prefeed_speed / 60.)
                break
            if st['FFS_state'] == STATE_FAULT:
                raise IfsError("%s faulted (stall %d)" % (
                    what, st.get('stall_state', 0)))
            if st['FFS_state'] == STATE_READY:
                break
            now = self.reactor.monotonic()
            if now >= end:
                raise self._timeout_error(what, st)
            self.reactor.pause(now + self.poll_interval)
        self._request("F112")
        self._wait_ready(self.select_timeout, what)
        if reached and self.prefeed_backoff:
            self._track("unloading", "unloading", chan)
            def back(length):
                self._command("F11 C%d L%s S%s" % (
                    chan, self._fmt_move(length),
                    self._fmt_move(self.prefeed_speed)))
                self._wait_ready(self.unload_timeout, what)
            self._prefeed_back(chan, fed, back)
            self.prefeed_short &= ~(1 << (chan - 1))
        self._clear_inserted(chan)
        self._release(chan)
    def _prefeed_back(self, chan, fed, back):
        """The pre-feed's back-off (back: moves the strand that far). A
        strand fed less than that has an old end in front of it, or was
        parked: first only as far as it stays in the feeder, the rest once
        the toolhead is clear."""
        full = self.prefeed_backoff
        # (at least so far that the sensor lets go of a strand of its own)
        first = min(full, max(fed - PREFEED_KEEP, PREFEED_KEEP))
        back(first)
        if not self._note_pushed_end(chan, first) and first < full:
            back(full - first)
    def _note_pushed_end(self, chan, gap):
        """The pre-feed reached the toolhead and backed off GAP mm, and the
        sensor still sees filament: the end of the slot's old spool, too
        short for the feeder, was in the lane, and the new strand pushed it
        there. Returns whether it is so."""
        if self.channel or not self.head_state():
            return False
        if self.find_settle:
            self.reactor.pause(self.reactor.monotonic() + self.find_settle)
        if not self.head_state():
            return False
        logging.info("ifs: pre-feed channel %d: the toolhead sensor still "
                     "sees filament after the back-off: an old end", chan)
        self.pushed_end, self.end_gap = chan, gap
        return True
    def _prefeed_channel_mcu(self, chan, use_head, what):
        if not use_head:
            # The stock IFS ends this feed by itself; on Klipper firmware
            # only the toolhead sensor can, and it can't see this strand
            self.prefeed_short &= ~(1 << (chan - 1))
            self._clear_inserted(chan)
            self.gcode.respond_info(
                "IFS: channel %d not pre-fed: the toolhead sensor can't see"
                " it (filament in the toolhead, or no head_sensor)" % (chan,))
            return
        self._select(chan)
        self._track("feeding", "loading", chan)
        # Up to prefeed_length, as stock's F10, until the toolhead sensor
        # sees it. Short moves (_mcu_feed): a disabled manual_stepper is
        # enabled again by its next queued step, so one long move can't be
        # cut short (it fed the whole 600 mm past the sensor on 2026-11-05)
        self.prefeed_short |= 1 << (chan - 1)
        fed, reached = self._mcu_feed(
            self.prefeed_length, self.prefeed_speed,
            lambda: bool(self._head_has_filament()), what,
            self.load_timeout)
        logging.info("ifs: %s: fed %.0f mm, %s", what, fed,
                     "at the toolhead sensor" if reached
                     else "the toolhead sensor didn't see it")
        if reached and self.prefeed_backoff:
            self._prefeed_back(chan, fed, lambda length: self._unload_start(
                chan, length, self.prefeed_speed))
            self.prefeed_short &= ~(1 << (chan - 1))
        self._clear_inserted(chan)
        self._release(chan)
    def _adopted_disproved(self, chan, err):
        """An unload of a slot only adopted at startup pulled its lane the
        whole unload length and the toolhead sensor still sees filament:
        the filament there is another slot's. Nothing is recorded as loaded
        then (a load refuses while the toolhead is full, a find or the user
        names the slot), and the error says why. A slot Kiln loaded keeps
        its record after the same failure (a strand that didn't cut or
        sticks), and after the next one (cut_source)."""
        if (self.channel != chan or self.channel_source != "adopted"
                or self.cut_source not in ("", "adopted")):
            return False
        logging.info("ifs: adopted channel %d is not in the toolhead (its "
                     "unload left the sensor full): dropped", chan)
        self._set_channel(0)
        err.args = ("%s; slot %d was only a guess from startup, and pulling "
                    "it back did not clear the toolhead: the filament there "
                    "is from another slot, or stuck. Nothing is recorded as "
                    "loaded now: %s, or IFS_SET_CHANNEL CHANNEL=n names it"
                    % (err.args[0], chan,
                       "pull it out at the toolhead by hand"
                       if self._print_holds_printer()
                       else "IFS_FIND_HEAD_SLOT finds the slot"),)
        return True
    def _set_channel(self, chan, source="kiln", moved=False):
        # ifs_loaded: the lane in the nozzle, 0 = none (FX's variable, read
        # by HelixScreen). Written once a load or unload has succeeded.
        # source: LOADED_SOURCES (printer.ifs.loaded_source); a guess or a
        # user's word is saved before the channel, a load of Kiln's own
        # after it: a power cut between the two leaves the slot marked a
        # guess, never a guess marked as Kiln's. With nothing loaded the
        # saved source is left as it is (read only with a channel).
        # moved: a step of the swap or unload _note_strand_move saved
        self.start_slot = self.tube_left = 0
        self.cut_source = ""
        if self.nozzle is not None and chan != self.nozzle[0]:
            self.nozzle = None
        if not moved:
            self._drop_strand_move()
        # (named by hand: the user's word, also over an old record of its end)
        if chan != self.loaded_end or source == "user":
            self.loaded_end, self.end_loose = 0, False
            if self.saved_end:
                self._save_loaded_end()
        source = source if chan else ""
        keep = source if source in SAVED_SOURCES else None
        if keep is not None and keep != self.saved_source:
            self.saved_source = keep
            self._save_variable('ifs_loaded_source', keep)
        self.channel = chan
        self.channel_source = source
        if self.resume_needs and chan and (chan == self.resume_needs
                                           or source == "kiln"):
            # A later load (any slot: the user chose it), or the slot the
            # failed swap wanted named as loaded (IFS_SET_CHANNEL)
            self._resume_clear("slot %d loaded" % (chan,))
        if self.refill_pending and chan != self.refill_pending[0]:
            # The slot that ran out left the nozzle (a swap, unload, load,
            # IFS_SET_CHANNEL): nothing left to take over from
            self._refill_disarm("slot %d is no longer loaded"
                                % (self.refill_pending[0],))
        self._save_variable('ifs_loaded', chan)
        if chan and keep != self.saved_source:
            self.saved_source = keep
            self._save_variable('ifs_loaded_source', keep)
        self._close_find(tube=not chan)
        # For plugins (docs/plugin-api.md): the slot now in the nozzle
        self.printer.send_event("ifs:loaded", chan)
        self._refill_check_backup(chan)
    def _close_find(self, tube=True):
        """The toolhead's slot is known again (a load, an unload,
        IFS_SET_CHANNEL): no open find. TUBE: nothing blocks the tube
        either (only with nothing loaded: the strand pulled back out of the
        tube, or out by hand)."""
        if self.find_open:
            self.find_open = False
            self._save_variable('ifs_find_open', None)
        if tube and self.tube_blocked:
            self.tube_blocked = False
            self.tube_slot = 0
            self._save_variable('ifs_tube_blocked', None)
    def _flush_volume(self, old, new):
        """Flush volume for a change from channel old to new, or None if
        either colour is unknown."""
        a = parse_color(self.colors[old - 1]) if old else None
        b = parse_color(self.colors[new - 1])
        if a is None or b is None:
            return None
        if self.stock_color_quirk:
            a, b = stock_color_quirk(a), stock_color_quirk(b)
        return flush_volume(a, b)
    def _purge_rounds(self, old, new):
        vol = self._flush_volume(old, new)
        if self.purge_rounds:
            return self.purge_rounds, vol
        if not old:
            # Nothing in the toolhead to flush out: stock compares the new
            # colour with itself here, the minimum, so 1 round.
            return 1, vol
        if vol is None:
            return 2, vol
        return (2 if vol > self.purge_threshold else 1), vol
    def _slot_is(self, chan):
        m = self.materials[chan - 1]
        return chan, m['type'], m['color']
    def _color_plan(self, old, new, flush, rounds):
        """purge_by_color: the change's purge as [(push mm, flush mm)] per
        round, or (None, why) for the usual ROUNDS of push_length + FLUSH:
        a colour or material not known, another material, a load into an
        empty toolhead, the print's first load (the start's nozzle may hold
        more than the slot's colour), or nothing saved. The feed starts at
        the toolhead sensor, so the first purge_head_length mm only push
        the old colour out. stock_color_quirk doesn't count here."""
        usual = rounds * (self.push_length + flush)
        if self.first_purge:
            return None, "the print's first colour"
        if not old:
            return None, "what is in the nozzle isn't known"
        if old == new:
            return None, "the same slot again"
        a, b = self.materials[old - 1], self.materials[new - 1]
        for chan, slot in ((old, a), (new, b)):
            if parse_color(slot['color']) is None or not slot['type']:
                return None, "slot %d has no %s set" % (
                    chan, "material" if slot['color'] else "colour")
        if a['type'] != b['type']:
            return None, "%s after %s" % (b['type'], a['type'])
        vol = flush_volume(parse_color(a['color']), parse_color(b['color']))
        left = math.ceil(self.purge_head_length + max(
            vol * self.purge_multiplier / FILAMENT_AREA, PURGE_COLOR_MIN))
        plan = []
        while left > 0. and sum(p + f for p, f in plan) < usual:
            pieces = []
            for limit in (self.push_length, flush):
                piece = min(max(left, PURGE_MIN_PIECE), limit) \
                    if left > 0. else 0.
                pieces.append(piece)
                left -= piece
            plan.append(tuple(pieces))
        if sum(p + f for p, f in plan) >= usual:
            return None, "these colours need it"
        return plan, None
    def _purge_speed(self, old, new, speed):
        """SPEED (push_speed or flush_speed, mm/min), or what purge_flow_
        <type> of the two slots' materials gives: the slower of the two, a
        material without a value (or an unknown old slot) counting with
        SPEED. Never faster than SPEED with a nozzle smaller than
        purge_nozzle."""
        if not self.purge_flows:
            return speed
        flows = [self.purge_flows.get(self.materials[c - 1]['type'])
                 if c else None for c in (old, new)]
        best = min(speed if f is None
                   else float(math.floor(f * 60. / FILAMENT_AREA))
                   for f in flows)
        if self._nozzle_scale() * .4 < self.purge_nozzle - 1e-6:
            best = min(best, speed)
        return best
    def _run_template(self, template, **params):
        context = self.gcode_macro.create_template_context()
        context['params'] = params
        template.run_gcode_from_command(context)
    def _abort_swap(self):
        """A swap failed after before_gcode ran: put back what it changed
        (abort_gcode). The Z lift stays: a blind move mid-print could hit the
        part. A swap sent by hand in a running print ends with after_gcode
        instead, the way back a good swap takes: the print is paused then
        and goes on from there (_tool_change). Errors here are logged, so
        the IFS error is what the user sees."""
        if self.swap_open is None:
            return
        old, new = self.swap_open
        self.swap_open = None
        try:
            if new and self._hand_in_print():
                try:
                    self._run_template(self.after_template, OLD=old, NEW=new)
                    return
                except self.gcode.error as e:
                    logging.warning("ifs: after_gcode failed: %s", e)
            self._run_template(self.abort_template, OLD=old, NEW=new)
        except Exception as e:
            logging.warning("ifs: abort_gcode failed: %s", e)
    def _run(self, func, *args, **kw):
        """Run an operation under the mutex, turning IFS errors into
        G-code errors after a best-effort controller reset. wait=False skips
        waiting for queued moves (for commands that don't move the toolhead
        and must work at any time: stop, reset). op= (OPERATIONS) and
        target= (its slot) are printer.ifs operation/target_channel while it
        runs; without op it is no operation (a query, a raw command).
        keep_stop=True: a stop already requested counts (the second _run
        of one command: a stop during its first one ends it too).
        home=True: G28 first, inside the operation (_require_homed)."""
        # A stop pressed while the queued moves of an earlier command run
        # counts for this one: the flag is cleared before the wait, not after
        if not kw.get('keep_stop'):
            self.stop_requested = False
        if kw.get('wait', True):
            toolhead = self.printer.lookup_object('toolhead')
            toolhead.wait_moves()
        op = kw.get('op', "")
        if op in ("load", "swap", "prefeed") and self.refill_busy:
            op = "refill"       # IFS_PREFEED/IFS_SWAP from _do_refill
        self.busy = True
        if op:
            self._end_operation()
            self.operation, self.target_channel = op, kw.get('target', 0)
        try:
            if kw.get('home'):
                self._home_printer()
            with self.mutex:
                try:
                    result = func(*args)
                except IfsError as e:
                    self.error = str(e)
                    self.error_channel = 0
                    if op:
                        # The slot the failed step moved, else the target
                        self.error_channel = (self.step_channel
                                              or self.target_channel)
                        self.driver_fault = (e.fault
                                             and not self.stop_requested)
                    reset = self._reset_after_error()
                    self._abort_swap()
                    self._note_failed_swap(kw.get('op', ""),
                                           kw.get('target', 0))
                    msg = "IFS: %s" % (e,)
                    if reset:
                        msg += " (reset failed: %s)" % (reset,)
                    raise self.gcode.error(msg)
                except Exception:
                    # A G-code error inside (a cold extrude after an abort
                    # held the heater off, a template's command): the same
                    # clean-up, so the runout sensor and the G-code state
                    # come back (abort_gcode) and the IFS stops
                    self._reset_after_error()
                    self._abort_swap()
                    self._note_failed_swap(kw.get('op', ""),
                                           kw.get('target', 0))
                    raise
                self._clear_error()
                return result
        finally:
            if op:
                self._end_operation()
            self.busy = False
    def _run_runout_off(self, func, *args, **kw):
        """_run with the toolhead runout off in MCU mode (_runout_off): the
        feeder's moves are toolhead moves, so idle_timeout says "Printing",
        and a strand leaving the toolhead sensor (a feed's slip back, a
        retract, a pre-feed's back off) paused the idle printer (the Rust
        port of klippy, stage 7 I1/I3a)."""
        restore = self._runout_off()
        try:
            return self._run(func, *args, **kw)
        finally:
            if restore is not None:
                restore()
    def _clear_error(self):
        # A success, IFS_RESET or IFS_RESET_DRIVER: no error, no driver_error
        self.error = None
        self.error_channel = 0
        self.driver_fault = False
    def _reset_after_error(self):
        """After a failed operation: the IFS back to idle (F15), or in MCU
        mode both motors off. Returns "" or why that failed; never raises,
        so the error that stopped the operation is the one reported."""
        try:
            if self.is_mcu_mode:
                for name in (self.feeder_name, self.selector_name):
                    self.gcode.run_script_from_command(
                        "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (name,))
                self.selector_homed = False
                self.mcu_selected = 0
            else:
                self._request("F15")
            return ""
        except (IfsError, self.gcode.error) as e:
            logging.info("ifs: reset after an error failed: %s", e)
            return str(e)
    def _homed(self):
        toolhead = self.printer.lookup_object('toolhead')
        status = toolhead.get_status(self.reactor.monotonic())
        return all(a in status.get('homed_axes', '') for a in "xyz")
    def _print_holds_printer(self):
        ps = self.printer.lookup_object('print_stats', None)
        return ps is not None and ps.get_status(
            self.reactor.monotonic()).get('state') in ("printing", "paused")
    def _require_homed(self, gcmd):
        """Before an operation that cuts or moves the extruder: whether it
        homes first (pass it to _run as home=). Homed: no. Not homed:
        HOME=1 (the touch screen, UNLOAD_FILAMENT) on an idle printer: yes,
        G28 at the start of the operation (_home_printer). Without HOME=1
        (a command typed in the console: no motion it didn't ask for), and
        always during a print or a pause: the error, nothing moves."""
        if self._homed():
            return False
        if not gcmd.get_int('HOME', 0, minval=0, maxval=1):
            raise gcmd.error("IFS: home the printer first (G28)")
        if self._print_holds_printer():
            raise gcmd.error("IFS: home the printer first (G28); it is not "
                             "homed by itself during a print or a pause")
        resume = self.printer.lookup_object('ad5x_resume', None)
        if resume is not None and resume.get_status(
                self.reactor.monotonic()).get('available'):
            # Homing sends the bed down: the interrupted print's place is
            # lost (ad5x_resume.py)
            raise gcmd.error(
                "IFS: this would home the printer, and the interrupted print "
                "could not be continued any more. Continue it first "
                "(RESUME_INTERRUPTED CONFIRM=1) or give it up "
                "(CLEAR_INTERRUPTED)")
        return True
    def _home_printer(self):
        """G28 at the start of an operation (home=True): printer.ifs phase
        homing_printer while it runs, so the screen can say so."""
        self.gcode.respond_info("IFS: homing first (G28)")
        self._track("homing_printer")
        self.gcode.run_script_from_command("G28")
        self._track("")
        if not self._homed():
            raise self.gcode.error("IFS: homing did not home x, y and z")
    def _heat(self, gcmd, chans, fallback=None):
        """Make the nozzle hot enough to move filament. With TEMP= heat to
        that; otherwise only when the target is below min_extrude_temp
        (idle): to the hottest slot material of chans, else default_temp.
        fallback: when a slot of chans has no material, at least this
        (IFS_FIND_HEAD_SLOT: any of them may be the one in the nozzle).
        Only sets the target (M104): the operation waits for it
        (_ensure_hot) just before its first extruder move, so the nozzle
        heats while the IFS selects and feeds (not stock: stock waits
        first). Returns the target to restore afterwards, or None."""
        extruder = self.printer.lookup_object('extruder', None)
        if extruder is None:
            return None
        heater = extruder.get_heater()
        target = heater.get_status(self.reactor.monotonic())['target']
        temp = gcmd.get_float('TEMP', None, minval=0., maxval=350.)
        if temp is None:
            if target >= heater.min_extrude_temp:
                # Set (a print, an M104 just before), so no new target. Still
                # below min_extrude_temp (the setup wizard's Z offset step
                # started while heating): the first extruder move waits for
                # it, or it was refused "Extrude below minimum temp" (the
                # Rust port of klippy, stage 7 S)
                now = self.reactor.monotonic()
                if heater.get_status(now)['temperature'] \
                        < heater.min_extrude_temp:
                    gcmd.respond_info("IFS: waiting for the nozzle to reach "
                                      "%.0f" % (target,))
                    self.heat_wait = target
                return None
            temps = [self._slot_temp(c) for c in chans if c]
            known = [t for t in temps if t]
            if fallback is not None and len(known) < len(temps):
                known.append(fallback)
            temp = max(known) if known else self.default_temp
        gcmd.respond_info("IFS: heating the nozzle to %.0f" % (temp,))
        self.gcode.run_script_from_command("M104 S%g" % (temp,))
        self.heat_wait = temp
        return target if target != temp else None
    def _ensure_hot(self):
        # Wait for the target _heat set, once, before an extruder move
        if self.heat_wait is not None:
            temp, self.heat_wait = self.heat_wait, None
            phase, self.phase = self.phase, "heating"
            self.gcode.run_script_from_command("M109 S%g" % (temp,))
            self.phase = phase
    def _restore_heat(self, target):
        self.heat_wait = None
        if target is not None:
            self.gcode.run_script_from_command("M104 S%g" % (target,))
    def _with_heat(self, gcmd, chans, func, *args, **kw):
        restore = self._heat(gcmd, chans)
        self.unload_strand = 0
        try:
            self._run(func, *args, **kw)
        except self.gcode.error as e:
            note = self._unload_left_in_tube()
            if not self.cut_source:
                self._drop_strand_move()
            if note:
                raise gcmd.error("%s; %s" % (e, note))
            raise
        finally:
            self.unload_strand = 0
            self._restore_heat(restore)
    def _unload_left_in_tube(self):
        """After a failed or stopped unload (IFS_UNLOAD, IFS_EJECT, a
        swap's first half; the IFS reset by then): when the cut and unload
        had started and the toolhead sensor now reads empty, the slot's
        strand has left the toolhead but may not have been pulled all the
        way back: the next swap would see an empty toolhead, skip its
        unload and feed into it. Nothing is loaded now, and the tube is
        blocked as after IFS_FIND_HEAD_SLOT's "tube". The toolhead still
        full (or no sensor): the slot stays recorded, as maybe cut
        (_note_maybe_cut). Returns the note for the error ("" none)."""
        chan, self.unload_strand = self.unload_strand, 0
        if not chan or self.tube_blocked or self.channel != chan:
            return ""
        if self.find_settle:
            # A fresh reading, after the moves the reset ended
            self.reactor.pause(self.reactor.monotonic() + self.find_settle)
        if self.head_state() is not False:
            self._note_maybe_cut(chan)
            return ""
        self._set_channel(0)
        self.tube_blocked, self.tube_slot = True, chan
        self._save_variable('ifs_tube_blocked', True)
        logging.info("ifs: unload of slot %d failed with the toolhead "
                     "empty: tube blocked", chan)
        return ("the toolhead sensor is clear now: slot %d's strand may "
                "still sit in the tube above it. %s"
                % (chan, self._tube_way_out(chan)))
    def _pull_tube_left(self, new, head):
        """Before slot new (0: none) is loaded, the toolhead empty: the
        strand the last session left in the tube back into its lane, as
        IFS_FIND_HEAD_SLOT SLOT=n does. Slot new's own just feeds on; a slot
        that reads empty has had its filament pulled out. Failing, the tube
        is blocked and the error names the slot."""
        slot, self.tube_left = self.tube_left, 0
        if (not slot or slot == new or head is not False
                or slot not in self._mask(self.last_status.get('silk_state'))):
            return
        self.gcode.respond_info("IFS: pulling slot %d's filament back out of "
                                "the tube first" % (slot,))
        what = "pull slot %d back from the tube" % (slot,)
        try:
            self._select(slot)
            self._track("unloading", "unloading", slot)
            self._lane_move(slot, -(self._unload_len() + self._tube_len()),
                            self.unload_speed, what)
        except (IfsError, self.gcode.error) as e:
            if self.printer.is_shutdown():
                raise
            self._set_channel(0)
            self.tube_blocked, self.tube_slot = True, slot
            self._save_variable('ifs_tube_blocked', True)
            raise IfsError(
                "%s; slot %d's strand may still sit in the tube above the "
                "toolhead sensor. %s" % (e, slot, self._tube_way_out(slot)),
                getattr(e, 'fault', True))
    def _get_channel(self, gcmd, name='CHANNEL'):
        return gcmd.get_int(name, minval=self.channels[0],
                            maxval=self.channels[-1])
    # G-code commands
    cmd_IFS_SEND_help = "Send a raw command to the IFS and show the reply"
    def cmd_IFS_SEND(self, gcmd):
        if self.is_mcu_mode:
            raise gcmd.error("IFS_SEND: not supported in native Klipper MCU mode")
        cmd = gcmd.get('CMD').strip()
        if not re.match(r"^F\d+\b", cmd):
            raise gcmd.error("IFS_SEND: CMD must start with F<n>")
        gcmd.respond_info(self._run(self._request, cmd))
    cmd_IFS_STATUS_help = "Query and report IFS status"
    def cmd_IFS_STATUS(self, gcmd):
        # A query: no waiting for queued moves (screens poll this during a
        # print) and no controller reset on failure. While an operation
        # holds the link, report the last status instead (the background
        # poll holds it only for one exchange: wait for that).
        if self.busy or (self.mutex.test() and 'FFS_state' in self.last_status):
            st = self.last_status
            if 'FFS_state' not in st:
                raise gcmd.error("IFS: busy, no status yet")
        else:
            with self.mutex:
                try:
                    st = self._query_status()
                except IfsError as e:
                    raise gcmd.error("IFS: %s" % (e,))
        gcmd.respond_info("IFS %s: state %d (%s), selected %d, loaded %d, "
                          "filament in %s, inserted mask %d, stall %d" % (
                              self.version, st['FFS_state'],
                              self._activity(st)[0],
                              st.get('chan', 0), self.channel,
                              self._mask(st.get('silk_state')),
                              st.get('ffs_channels_insert', 0),
                              st.get('stall_state', 0)))
    cmd_IFS_SELECT_help = "Point the IFS switch at a channel"
    def cmd_IFS_SELECT(self, gcmd):
        chan = self._get_channel(gcmd)
        self._run(self._select, chan, op="select", target=chan)
    # Low-level moves (FX names: IFS_FEED / IFS_RETRACT)
    cmd_IFS_FEED_help = "Feed a channel toward the toolhead (raw IFS move)"
    def cmd_IFS_FEED(self, gcmd):
        chan = self._get_channel(gcmd)
        self._refuse_tube_left(gcmd, chan)
        self._refuse_no_head_mcu(gcmd)
        length = gcmd.get_float('LENGTH', self.load_length, above=0.)
        speed = gcmd.get_float('SPEED', self.load_speed, above=0.)
        def feed():
            if self.is_mcu_mode:
                # The feeder drives the slot the selector clamps (on the
                # serial link F10 names the slot)
                self._select(chan)
            return self._load(chan, length, speed)
        self._run_runout_off(feed, op="feed", target=chan)
    cmd_IFS_RETRACT_help = "Retract a channel and wait for the IFS (raw move)"
    def cmd_IFS_RETRACT(self, gcmd):
        chan = self._get_channel(gcmd)
        if chan == self.channel:
            self._refuse_printing(gcmd, "IFS_RETRACT")
        length = gcmd.get_float('LENGTH', self.unload_length, above=0.)
        speed = gcmd.get_float('SPEED', self.unload_speed, above=0.)
        def retract():
            if self.is_mcu_mode:
                self._select(chan)      # as IFS_FEED
            self._unload_start(chan, length, speed)
            self._wait_ready(self.unload_timeout, "retract channel %d" % chan)
            self.prefeed_short &= ~(1 << (chan - 1))
        self._run_runout_off(retract, op="retract", target=chan)
    cmd_IFS_RELEASE_help = "Release a channel's filament path"
    def cmd_IFS_RELEASE(self, gcmd):
        chan = self._get_channel(gcmd)
        self._run(self._release, chan, op="select", target=chan)
    def _reset(self):
        """IFS_RESET / IFS_RESET_DRIVER: MCU mode both motors off (the
        selector homes again before its next move), else F15 and a fresh
        F13. Clears the error and driver_error."""
        if self.is_mcu_mode:
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.selector_name,))
            self.selector_homed = False
            self.mcu_selected = 0
            self._clear_error()
            return
        def reset():
            self._request("F15")
            # printer.ifs shows the board as it is now, not the fault the
            # last poll saw
            self._query_status()
        self._run(reset, wait=False)        # clears them when it succeeds
    cmd_IFS_RESET_help = "Stop the IFS and return it to idle (F15)"
    def cmd_IFS_RESET(self, gcmd):
        self._reset()
        if self.is_mcu_mode:
            gcmd.respond_info("IFS: reset (motors disabled)")
    cmd_IFS_RESET_DRIVER_help = ("Recover the IFS after a fault (F15; same as "
                                 "IFS_RESET)")
    def cmd_IFS_RESET_DRIVER(self, gcmd):
        self._reset()
        gcmd.respond_info("IFS: driver reset")
    cmd_IFS_STOP_help = "Stop the IFS feeding (F112)"
    def cmd_IFS_STOP(self, gcmd):
        # Also ends a background pre-feed: its wait loop sees the flag.
        self.stop_requested = True
        if self.busy:
            gcmd.respond_info("IFS: stop requested")
            return
        if self.is_mcu_mode:
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            gcmd.respond_info("IFS: stopped")
            return
        reply = self._run(self._request, "F112", wait=False)
        gcmd.respond_info("IFS: stopped (%s)" % (reply,))
    cmd_IFS_SET_CURRENT_help = "Set IFS motor run current (0-31)"
    def cmd_IFS_SET_CURRENT(self, gcmd):
        if self.is_mcu_mode:
            gcmd.respond_info("IFS: motor currents are controlled via tmc2209 in generic-flashforge-ifs.cfg")
            return
        motor = gcmd.get('MOTOR').lower()
        motors = {'feed': 1, 'switch': 2}
        if motor not in motors:
            raise gcmd.error("IFS_SET_CURRENT: MOTOR must be feed or switch")
        cur = gcmd.get_int('CURRENT', minval=0, maxval=31)
        gcmd.respond_info(self._run(self._command, "F42 T%d I%d" % (
            motors[motor], cur)))
    cmd_IFS_SET_CHANNEL_help = "Tell the module which channel is loaded"
    def cmd_IFS_SET_CHANNEL(self, gcmd):
        # CHANNEL=0 also ends a blocked tube (IFS_FIND_HEAD_SLOT): the user
        # pulled the strand out by hand. A slot can't be loaded then: the
        # strand would still sit in the tube for the next swap to feed into
        chan = gcmd.get_int('CHANNEL', minval=0, maxval=self.channels[-1])
        if chan:
            self._refuse_blocked(gcmd)
        self._set_channel(chan, "user")
    def _refuse_blocked(self, gcmd):
        if not self.tube_blocked:
            return
        if self.tube_slot:
            raise gcmd.error(
                "IFS: slot %d's filament sits in the tube above the toolhead "
                "sensor (an unload or find that did not finish): %s"
                % (self.tube_slot, self._tube_way_out(self.tube_slot)))
        raise gcmd.error(
            "IFS: filament from an unknown slot sits in the tube above "
            "the toolhead sensor: %s" % (self._tube_way_out(0),))
    def _refuse_tube_left(self, gcmd, chan):
        """A feed that isn't a load, with the last session's strand maybe in
        the tube (tube_left)."""
        self._settle_strand_open()
        if self.tube_left and self.tube_left != chan:
            raise gcmd.error(
                "IFS: slot %d's filament may sit in the tube above the "
                "toolhead (the printer stopped while it was moving): %s"
                % (self.tube_left, self._tube_way_out(self.tube_left)))
    def _hand_in_print(self):
        """A print runs and this command isn't from its file: the console,
        the screen, a macro started there. Only the file's reader knows: a
        command that waited for RESUME runs before print_stats says
        "printing" (still "paused"); one that waited for PAUSE runs after
        the reader stopped."""
        vsd = self.printer.lookup_object('virtual_sdcard', None)
        return (vsd is not None and vsd.is_active()
                and not vsd.is_cmd_from_sd())
    def _refuse_printing(self, gcmd, cmd, what="without filament"):
        """Taking the filament out of the toolhead by hand while a print
        runs: the print would go on without (a load: with another slot's).
        The print file's own (its end G-code, END_PRINT, a plugin's end) is
        let through."""
        if self._hand_in_print():
            raise gcmd.error(
                "%s: refused while a print runs, it would go on %s. Pause "
                "the print first (PAUSE), then send it again" % (cmd, what))
    # Slot materials
    cmd_IFS_SET_COLOR_help = "Set a channel's spool colour (#RRGGBB)"
    def cmd_IFS_SET_COLOR(self, gcmd):
        chan = self._get_channel(gcmd)
        color = gcmd.get('COLOR', '')
        if color and parse_color(color) is None:
            raise gcmd.error("IFS_SET_COLOR: COLOR must be #RRGGBB")
        self.materials[chan - 1]['color'] = format_color(color)
        self._save_materials()
    cmd_IFS_SET_MATERIAL_help = ("Set a slot's material: SLOT= TYPE= COLOR= "
                                 "(bare hex) TEMP= SPOOL_ID= VENDOR= NAME= "
                                 "FILAMENT_ID= BED_TEMP=; absent = keep, "
                                 "empty = clear, a new TYPE clears the "
                                 "spool's; text with spaces or # in "
                                 "double quotes")
    def cmd_IFS_SET_MATERIAL(self, gcmd):
        slot = self._get_channel(gcmd, 'SLOT')
        try:
            m = update_material(self.materials[slot - 1], material_args(gcmd),
                                "IFS_SET_MATERIAL")
        except MaterialError as e:
            raise gcmd.error(str(e))
        self.materials[slot - 1] = m
        self._save_materials()
        st = self._slot_status(slot)
        gcmd.respond_info("IFS: slot %d: %s %s%s%s" % (
            slot, st['type'] or "(no type)", st['color'] or "(no colour)",
            " %.0fC" % st['temp'] if st['temp'] else "",
            self._slot_spool_text(st)))
    cmd_IFS_MATERIALS_help = "Report each slot's material"
    def cmd_IFS_MATERIALS(self, gcmd):
        lines = []
        for c in self.channels:
            st = self._slot_status(c)
            lines.append("slot %d: %s %s%s%s%s" % (
                c, st['type'] or "-", st['color'] or "-",
                " %.0fC" % st['temp'] if st['temp'] else "",
                self._slot_spool_text(st),
                " (loaded)" if c == self.channel else ""))
        gcmd.respond_info("\n".join(lines))
    # Auto-refill
    def _refill_candidates(self, chan, present):
        """The other slots with filament of chan's material and a matching
        colour (refill_match), the nearest colour first."""
        m = self.materials[chan - 1]
        if not m['type']:
            return []
        rgb = parse_color(m['color'])
        found = []
        for c in self.channels:
            if c == chan or c not in present:
                continue
            o = self.materials[c - 1]
            if o['type'] != m['type']:
                continue
            orgb = parse_color(o['color'])
            if self.refill_match == "any":
                d = 0.
            elif (rgb is None) != (orgb is None):
                continue
            else:
                d = 0. if rgb is None else math.sqrt(
                    sum((a - b) ** 2 for a, b in zip(rgb, orgb)))
                limit = (0. if self.refill_match == "exact"
                         else self.refill_color_tolerance)
                if d > limit:
                    continue
            found.append((d, c))
        return [c for d, c in sorted(found)]
    def _refill_target(self, chan, present):
        """Another slot with filament of the loaded slot's material and
        colour, the nearest colour first; None if there is none."""
        found = self._refill_candidates(chan, present)
        return found[0] if found else None
    def _refill_backups(self):
        """Per slot with filament: the slots that would take over if it
        ran out (printer.ifs.refill_backups, for the screen)."""
        present = self._mask(self.last_status.get('silk_state'))
        return {str(c): self._refill_candidates(c, present) if c in present
                else [] for c in self.channels}
    def _refill_check_backup(self, chan):
        """A print loaded chan with auto-refill on and no backup for it:
        say so once per slot and print (printer.ifs.refill_notice). The
        print carries on; it pauses only if the slot really runs out."""
        if (not self.auto_refill or chan not in self.channels
                or chan in self.refill_noticed or not self._in_print()):
            return
        present = self._mask(self.last_status.get('silk_state'))
        if self._refill_candidates(chan, present):
            return
        self.refill_noticed.add(chan)
        m = self.materials[chan - 1]
        what = " ".join(x for x in (m['type'], m['color']) if x)
        self.refill_notice = (
            "Auto-refill: slot %d%s has no backup spool. If it runs out, "
            "the print pauses for a reload." % (
                chan, " (%s)" % (what,) if what else ""))
        self.gcode.respond_info("IFS: " + self.refill_notice)
    def _check_refill(self, eventtime):
        """From the status poll: the loaded slot ran empty at the IFS in a
        print. Only arms the refill (_refill_arm): the strand still in the
        tube is printed, and IFS_RUNOUT swaps once its end has passed the
        toolhead sensor."""
        chan = self.channel
        if (not self.auto_refill or not chan or self.refill_busy
                or self.busy or self.changing
                or 'silk_state' not in self.last_status):
            return
        present = self._mask(self.last_status['silk_state'])
        if chan in present:
            self.refill_warned = 0
            # A spool put back into the slot: it feeds on, nothing to do
            self._refill_disarm("slot %d has filament again" % (chan,))
            return
        if self.refill_pending is not None:
            return
        ps = self.printer.lookup_object('print_stats', None)
        if ps is None or ps.get_status(eventtime).get('state') != "printing":
            return
        new = self._refill_target(chan, present)
        if new is None:
            if self.refill_warned != chan:
                self.refill_warned = chan
                self.refill_note = ("slot %d ran out, no other slot has the "
                                    "same filament" % (chan,))
                self.gcode.respond_info(
                    "IFS: slot %d ran out and no other slot has the same "
                    "material and colour: the print pauses when the "
                    "filament end reaches the toolhead" % (chan,))
            return
        self._refill_arm(chan, new)
    def _refill_arm(self, old, new):
        """Slot old ran out at the IFS: new takes over at the toolhead
        runout (printer.ifs.refill_pending). The print goes on."""
        self.refill_pending = (old, new)
        logging.info("ifs: auto-refill armed: slot %d ran out, slot %d "
                     "takes over at the toolhead runout", old, new)
        self.gcode.respond_info(
            "IFS: slot %d ran out: slot %d takes over when the filament end "
            "reaches the toolhead" % (old, new))
    def _refill_disarm(self, why):
        if self.refill_pending is None:
            return
        logging.info("ifs: auto-refill %d -> %d no longer armed: %s",
                     self.refill_pending[0], self.refill_pending[1], why)
        self.refill_pending = None
    def _refill_map_tools(self, old, new):
        """The tools on slot old (the print's tool map) to slot new."""
        moved = [t for t in self.tools if self.tool_map[t] == old]
        for t in moved:
            self.tool_map[t] = new
        return moved
    def _refill_swap(self, old, new):
        """Swap old -> new in a paused print, point the tools at new and
        resume. The toolhead is empty (the runout found it so): the swap
        only loads new, no cut, no unload. A failure leaves the print
        paused with the reason in printer.ifs.refill."""
        self.refill_busy = True
        try:
            self.refill_note = "slot %d ran out: refilling from slot %d" % (
                old, new)
            self.gcode.respond_info("IFS: " + self.refill_note)
            script = []
            # A spool put in during the print wasn't pre-fed (never while
            # printing): pre-feed it now, paused, before loading it
            if self.last_status.get('ffs_channels_insert', 0) \
                    >> (new - 1) & 1:
                script.append("IFS_PREFEED CHANNEL=%d" % (new,))
            script.append("IFS_SWAP CHANNEL=%d" % (new,))
            for t in self.tools:
                if self.tool_map[t] == old:
                    script.append("IFS_MAP_TOOL TOOL=%d SLOT=%d" % (t, new))
            script.append("RESUME")
            try:
                self.gcode.run_script_from_command("\n".join(script))
                self.refill_note = "slot %d ran out: continued with slot %d" % (
                    old, new)
            except Exception as e:
                logging.exception("ifs: auto-refill %d -> %d", old, new)
                self.refill_note = ("slot %d ran out: refill from slot %d "
                                    "failed: %s" % (old, new, e))
                self.gcode.respond_info("IFS: %s (print paused)"
                                        % (self.refill_note,))
        finally:
            self.refill_busy = False
    cmd_IFS_RUNOUT_help = ("Toolhead filament runout (runout_gcode of "
                           "[adc_filament_sensor toolhead], after its pause):"
                           " an armed auto-refill swaps to its backup slot "
                           "and resumes; else the print stays paused")
    def cmd_IFS_RUNOUT(self, gcmd):
        pending, self.refill_pending = self.refill_pending, None
        if pending is None:
            self._say_runout(gcmd)
            return
        old, new = pending
        present = self._mask(self.last_status.get('silk_state'))
        why = None
        if not self.auto_refill:
            why = "auto-refill is off"
        elif self.channel != old:
            why = "slot %d is no longer loaded" % (old,)
        elif old in present:
            why = "slot %d has filament again" % (old,)
        elif self.busy or self.refill_busy:
            why = "the IFS is busy"
        if why is None:
            # The backup chosen at the IFS runout, or the nearest one now
            # if it was taken out or changed since
            found = self._refill_candidates(old, present)
            if new not in found:
                new = found[0] if found else None
            if new is None:
                why = "no other slot has the same filament now"
        if why is None and self._head_has_filament():
            # The runout came from this sensor; filament there again is
            # not what it ran out on: no swap that would have to cut
            why = "the toolhead sensor sees filament"
        if why is not None:
            self.refill_note = ("slot %d ran out: no refill (%s)"
                                % (old, why))
            gcmd.respond_info("IFS: %s, the print stays paused"
                              % (self.refill_note,))
            return
        pause_resume = self.printer.lookup_object('pause_resume', None)
        if pause_resume is not None and not pause_resume.get_status(
                self.reactor.monotonic()).get('is_paused'):
            # Typed by hand while printing: pause the file first
            pause_resume.send_pause_command()
            self.gcode.run_script_from_command("PAUSE")
        self._refill_swap(old, new)
    def _say_runout(self, gcmd):
        """A runout that no refill follows: why the print paused."""
        if self.head_state() is not False or not self._print_holds_printer():
            return
        if self.channel:
            gcmd.respond_info(
                "IFS: slot %d ran out, no filament in the toolhead: the print "
                "is paused. New filament into the slot, load it (IFS_LOAD "
                "SLOT=%d), then RESUME"
                % (self.channel, self.channel))
        else:
            gcmd.respond_info(
                "IFS: no filament in the toolhead: the print is paused. Load "
                "a slot (IFS_LOAD SLOT=n), then RESUME")
    cmd_IFS_AUTO_REFILL_help = ("Auto-refill: a slot that runs out in a print "
                                "continues from a slot with the same filament:"
                                " [ENABLE=0|1] [MATCH=exact|similar|any]")
    def cmd_IFS_AUTO_REFILL(self, gcmd):
        enable = gcmd.get_int('ENABLE', None, minval=0, maxval=1)
        match = gcmd.get('MATCH', None)
        if match is not None:
            match = match.strip().lower()
            if match not in REFILL_MATCHES:
                raise gcmd.error("IFS_AUTO_REFILL: MATCH is one of %s"
                                 % (", ".join(REFILL_MATCHES),))
            self.refill_match = match
            self._save_variable('ifs_refill_match', match)
        if enable is not None:
            self.auto_refill = bool(enable)
            self._save_variable('ifs_auto_refill', self.auto_refill)
            if not self.auto_refill:
                self._refill_disarm("auto-refill switched off")
        backups = self._refill_backups()
        pairs = ["%s->%s" % (c, ",".join(str(b) for b in backups[c]))
                 for c in sorted(backups) if backups[c]]
        gcmd.respond_info("IFS: auto-refill %s, colour match %s%s; backups: "
                          "%s" % (
                              "on" if self.auto_refill else "off",
                              self.refill_match,
                              " (tolerance %.0f)" % self.refill_color_tolerance
                              if self.refill_match == "similar" else "",
                              " ".join(pairs) or "none"))
    # Status light (MCU mode)
    def _led_setup(self):
        """At klippy:ready: find the status light's pins (MCU mode only;
        the stock firmware drives its own) and start updating them."""
        self.led_pins = None
        if not self.is_mcu_mode:
            return
        pins = [self.printer.lookup_object(n, None)
                for n in (LED_RED, LED_GREEN)]
        if any(p is None or not hasattr(p, 'gcrq') for p in pins):
            logging.info("ifs: no status light pins (%s, %s)",
                         LED_RED, LED_GREEN)
            return
        # Both start off (value: 0); the timer's first update shows the
        # state. From a klippy:ready handler: nothing sent here.
        self.led_pins = pins
        self.led_sent = [0., 0.]
        if self.led_enabled:
            self._led_start()
    def _led_start(self):
        if self.led_pins is not None and self.led_timer is None:
            self.led_timer = self.reactor.register_timer(
                self._led_event, self.reactor.monotonic() + LED_INTERVAL)
    def _led_stop(self):
        if self.led_timer is not None:
            self.reactor.unregister_timer(self.led_timer)
            self.led_timer = None
    def _led_state(self):
        """(red, green) for the status light now, from the module's own
        state: off before ready or when switched off (IFS_LED ENABLE=0),
        green blinking while busy, red while printer.ifs.error is set (or
        a strand blocks the tube) until a success or IFS_RESET clears it,
        off while the screen sleeps (IFS_LED SLEEP=1) and no print runs,
        else green."""
        if not self.led_enabled or not self.is_ready:
            return 0., 0.
        if self.busy or self.refill_busy:
            return 0., 1. if self.led_blink else 0.
        if self.error or self.tube_blocked:
            return 1., 0.
        if self.led_sleep and not self._print_holds_printer():
            return 0., 0.
        return 0., 1.
    def _led_show(self):
        """Send the state to the pins that differ from the last send.
        output_pin's request queue (as SET_PIN TEMPLATE= uses from its
        timer): safe from a reactor timer, no G-code."""
        if self.led_pins is None or self.printer.is_shutdown():
            return
        for i, value in enumerate(self._led_state()):
            if self.led_sent[i] == value:
                continue
            try:
                self.led_pins[i].gcrq.send_async_request(value)
            except Exception:
                logging.exception("ifs: status light update failed")
                return
            self.led_sent[i] = value
    def _led_event(self, eventtime):
        if self.printer.is_shutdown():
            self.led_timer = None
            return self.reactor.NEVER
        self.led_blink = not self.led_blink
        self._led_show()
        return eventtime + LED_INTERVAL
    cmd_IFS_LED_help = ("IFS status light (IFS on Klipper firmware): green "
                        "ready, blinking busy, red on a problem: [ENABLE=0|1] "
                        "[SLEEP=0|1]")
    def cmd_IFS_LED(self, gcmd):
        enable = gcmd.get_int('ENABLE', None, minval=0, maxval=1)
        sleep = gcmd.get_int('SLEEP', None, minval=0, maxval=1)
        if sleep is not None:
            # The screen went to sleep or woke up: the next update follows
            self.led_sleep = bool(sleep)
            self._led_show()
        if enable is not None:
            self.led_enabled = bool(enable)
            self._save_variable('ifs_led', self.led_enabled)
            if self.led_enabled:
                self._led_start()
            else:
                self._led_stop()
            self._led_show()
        if not self.is_mcu_mode:
            note = " (it works with the IFS on Klipper firmware only)"
        elif self.led_pins is None:
            note = " (no status light pins in the config)"
        else:
            note = ""
        gcmd.respond_info("IFS: status light %s, screen %s%s" % (
            "on" if self.led_enabled else "off",
            "asleep" if self.led_sleep else "awake", note))
    # Tool map (per print, as FX)
    cmd_IFS_MAP_TOOL_help = ("Aim a slicer tool at a slot for this print: "
                             "TOOL= SLOT=, or RESET=1")
    def cmd_IFS_MAP_TOOL(self, gcmd):
        # The file's first line: this print's own map first, not over this
        # one at the next status read (kiln-host PR #2)
        self._catch_print_start(self.reactor.monotonic())
        if self.print_state in ("printing", "paused"):
            self._look_shared()
        if gcmd.get_int('RESET', 0):
            self.tool_map = list(self.channels)
            gcmd.respond_info("IFS: tool map reset (T0-T%d -> slots 1-%d)" % (
                self.tools[-1], self.channels[-1]))
            return
        tool = gcmd.get_int('TOOL', minval=self.tools[0],
                            maxval=self.tools[-1])
        slot = self._get_channel(gcmd, 'SLOT')
        if slot == tool + 1:
            # A tool's own slot is the reset map, as a print's end leaves
            # it: no filament check. HelixScreen maps each tool back to
            # its own slot when a print ends, empty slots included
            # (issue #104).
            self.tool_map[tool] = slot
            gcmd.respond_info("IFS: T%d -> slot %d" % (tool, slot))
            return
        if 'silk_state' not in self.last_status:
            raise gcmd.error("IFS_MAP_TOOL: no IFS reading yet, can't check "
                             "slot %d for filament" % (slot,))
        if slot not in self._mask(self.last_status['silk_state']):
            raise gcmd.error("IFS_MAP_TOOL: slot %d has no filament" % (slot,))
        self.tool_map[tool] = slot
        gcmd.respond_info("IFS: T%d -> slot %d" % (tool, slot))
    @staticmethod
    def _parse_file_filaments(path, size):
        """(types, colours, used, slicer) from the first and last
        FILAMENT_SCAN_BYTES of the file, the last winning. The first three
        are per tool; used is the '; filament used [mm]' line as text (Orca
        and PrusaSlicer write it in the footer, comma separated). slicer:
        the SLICER_KEYS lines as text, and 'saves', the G-code lines near
        the top that may set a save variable."""
        chunk = FILAMENT_SCAN_BYTES
        found, slicer = {}, {}
        with open(path, 'rb') as f:
            if size <= 2 * chunk:
                blocks = [f.read()]     # one block: no line is cut
            else:
                # One byte more on each side tells whether the edge line is
                # whole (the head ends in a newline, the tail starts after
                # one); only a cut line is dropped.
                head = f.read(chunk + 1)
                f.seek(size - chunk - 1)
                tail = f.read()
                nl = tail.find(b'\n')
                blocks = [head[:head.rfind(b'\n') + 1],
                          tail[nl + 1:] if nl >= 0 else b'']
        texts = [block.decode('utf-8', 'replace') for block in blocks]
        slicer['saves'] = [line for line in texts[0].splitlines()
                           if 'SAVE_' in line and not line.startswith(';')]
        for text in texts:
            for line in text.splitlines():
                if not line.startswith(';'):
                    continue
                key, sep, value = line[1:].partition('=')
                key = key.strip()
                if sep and key in ('filament_type', 'filament_colour'):
                    found[key] = [v.strip().strip('"')
                                  for v in value.split(';')]
                elif sep and key == 'filament used [mm]':
                    found[key] = [v.strip() for v in value.split(',')]
                elif sep and key in SLICER_KEYS:
                    slicer[key] = value.strip()
        return (found.get('filament_type', []),
                found.get('filament_colour', []),
                found.get('filament used [mm]', []), slicer)
    @staticmethod
    def _parse_first_tool(path):
        """The tool of the file's first tool change line (T<n>, as zMod's
        find_t_code: the line is the command alone, a comment after it
        allowed) within FIRST_TOOL_SCAN_LINES G-code lines and
        FIRST_TOOL_SCAN_BYTES from the top; None without one. Comment lines
        are skipped, so a tool named in a comment doesn't count."""
        lines = 0
        with open(path, 'rb') as f:
            data = f.read(FIRST_TOOL_SCAN_BYTES)
        if len(data) == FIRST_TOOL_SCAN_BYTES:
            data = data[:data.rfind(b'\n') + 1]    # no cut line at the end
        for raw in data.split(b'\n'):
            line = raw.split(b';', 1)[0].strip()
            if not line:
                continue
            lines += 1
            if lines > FIRST_TOOL_SCAN_LINES:
                break
            m = FIRST_TOOL_RE.match(line.decode('ascii', 'replace'))
            if m:
                return int(m.group(1))
        return None
    cmd_IFS_FILE_FIRST_TOOL_help = (
        "Find the first tool change (T<n>) of the file printing now: "
        "printer.ifs.file_first_tool, -1 for none (a start G-code without "
        "TOOL=, such as zMod's START_PRINT)")
    def cmd_IFS_FILE_FIRST_TOOL(self, gcmd):
        self.file_first_tool = -1
        vsd = self.printer.lookup_object('virtual_sdcard', None)
        path = vsd.file_path() if vsd is not None else None
        if not path:
            gcmd.respond_info("IFS: no file printing, no first tool")
            return
        try:
            tool = self._parse_first_tool(path)
        except OSError as e:
            logging.warning("ifs: cannot read %s for its first tool: %s",
                            path, e)
            gcmd.respond_info("IFS: warning: cannot read %s for its first "
                              "tool: %s" % (os.path.basename(path), e))
            return
        if tool is None:
            # One colour: the file never changes tool, what is loaded prints
            gcmd.respond_info("IFS: no tool change near the top of the file")
            return
        if tool not in self.tools:
            gcmd.respond_info("IFS: the file's first tool change T%d is not "
                              "a tool here (T0-T%d), none loaded for it"
                              % (tool, self.tools[-1]))
            return
        self.file_first_tool = tool
        gcmd.respond_info("IFS: the file's first tool is T%d" % (tool,))
    def _used_tools(self, used):
        """The tools a file prints with: above 0 mm in its '; filament used
        [mm]' line (issue #67: Orca names every filament of the project,
        used or not). Every tool when the file has no such line, and a tool
        the line leaves out or gives no number for."""
        def prints(t):
            try:
                return float(used[t]) > 0
            except (IndexError, ValueError):
                return True
        return [t for t in self.tools if not used or prints(t)]
    def _file_filaments(self):
        """(types, colours, used, slicer) from the header or footer of the
        file printing now ('; filament_type', '; filament_colour' and
        '; filament used [mm]' per tool, as Orca and PrusaSlicer write them;
        slicer as in _parse_file_filaments), so files made before this
        change work too. ([], [], [], {}) when there is no file; empty where
        it has no such lines. Runs on the reactor: a whole-file read
        stalled the MCU at print start (issue #22), so this reads at most
        2 * FILAMENT_SCAN_BYTES, once per print (print start asks
        three times: _map_loaded, _warn_shared_slots, _warn_no_flush). An
        unreadable file gives one console warning per print."""
        vsd = self.printer.lookup_object('virtual_sdcard', None)
        path = vsd.file_path() if vsd is not None else None
        if not path:
            return [], [], [], {}
        try:
            st = os.stat(path)
            key = (path, st.st_size, st.st_mtime_ns)
            cache = self.file_filaments_cache
            if cache is not None and cache[0] == key:
                return cache[1]
            res = self._parse_file_filaments(path, st.st_size)
        except OSError as e:
            if self.file_filaments_warned != path:
                self.file_filaments_warned = path
                logging.warning("ifs: cannot read %s for filament colours: %s",
                                path, e)
                self.gcode.respond_info(
                    "IFS: warning: cannot read %s for filament colours: %s"
                    % (os.path.basename(path), e))
            return [], [], [], {}
        self.file_filaments_cache = (key, res)
        return res
    def _look_shared(self):
        """_warn_shared_slots by a poll, SHARED_WARN_TIME after the print's
        start and after each IFS_MAP_TOOL in it: the file's own map lines
        count, and a clash that the next of them ends isn't named."""
        self.shared_due = self.reactor.monotonic() + SHARED_WARN_TIME
    def _warn_shared_slots(self):
        """Message only: two tools that map to one slot, but the file names
        different filament for them (type or colour), print with that slot's
        filament. Only tools the file prints with (_used_tools). Shown once
        a print (_look_shared)."""
        types, colours, used, _ = self._file_filaments()
        if not types and not colours:
            return
        printing = self._used_tools(used)
        def filament(t):
            mtype = types[t].strip().upper() if t < len(types) else ''
            col = colours[t].strip() if t < len(colours) else ''
            return mtype, parse_color(col) or col.upper()
        def label(t):
            parts = [x for x in (types[t] if t < len(types) else '',
                                 colours[t] if t < len(colours) else '') if x]
            return " ".join(parts) or "no filament named"
        for slot in self.channels:
            tools = [t for t in printing if self.tool_map[t] == slot]
            for i, a in enumerate(tools):
                for b in tools[i + 1:]:
                    if (filament(a) != filament(b)
                            and (a, b, slot) not in self.shared_said):
                        self.shared_said.add((a, b, slot))
                        self.gcode.respond_info(
                            "IFS: warning: T%d (%s) and T%d (%s) both use "
                            "slot %d; the print uses that slot's filament "
                            "for both" % (a, label(a), b, label(b), slot))
    def _tools_purge_here(self):
        """T0 is Kiln's own (ifs.cfg: an IFS_SWAP with no PURGE=), so a
        change purges as purge_mode_variable says. A plugin's (AFC,
        bambufy-compat) may purge by itself. No T0 macro: unknown, no."""
        macro = self.printer.lookup_object('gcode_macro T0', None)
        pconfig = self.printer.lookup_object('configfile', None)
        if macro is None or pconfig is None:
            return False
        handler = getattr(self.gcode, 'ready_gcode_handlers', {}).get('T0')
        if handler is not None and getattr(
                handler, '__self__', None) is not macro:
            return False        # another module took the command over
        gcode = str(pconfig.get_status(self.reactor.monotonic())[
            'settings'].get('gcode_macro t0', {}).get('gcode', ''))
        return 'IFS_SWAP' in gcode and 'PURGE=' not in gcode
    def _warn_no_flush(self):
        """Message only, at a print's start: purge mode 2 leaves the purge
        of a colour change to the slicer, and the G-code the file's slicer
        runs at a change (its setting in the header or footer) flushes
        nothing, nor is there a prime tower that does. Nobody purges then.
        Silent when any of it isn't known: no such setting in the file, a
        macro in it that may flush, T<n> handled by a plugin, a mode or a
        number of changes that isn't clear."""
        if not self.purge_mode_variable:
            return
        _, _, used, slicer = self._file_filaments()
        codes = [slicer[k] for k in CHANGE_CODE_KEYS if k in slicer]
        if not codes:
            return
        mode = file_purge_mode(slicer, self.purge_mode_variable)
        in_file = bool(mode)
        if mode == '':
            mode = self._purge_mode()
        if str(mode) != '2':
            return
        # The prime tower takes the flush, unless the printer's profile
        # keeps it out of there (purge_in_prime_tower 0)
        if (any(slicer.get(k) == '1' for k in TOWER_KEYS)
                and slicer.get('purge_in_prime_tower') != '0'):
            return
        codes += [slicer[k] for k in FILAMENT_CODE_KEYS if k in slicer]
        if code_flushes([line for code in codes
                         for line in slicer_lines(code)]) is not False:
            return
        changes = next((slicer[k] for k in CHANGE_COUNT_KEYS
                        if slicer.get(k, '').isdigit()), None)
        if changes is None:
            # Only the tools the line names (_used_tools counts the others
            # as used): one filament, no change
            if len([t for t in self._used_tools(used)
                    if t < len(used)]) < 2:
                return
            many = "the colour changes"
        elif int(changes) == 0:
            return
        else:
            many = "the %s colour change%s" % (
                changes, "" if int(changes) == 1 else "s")
        if not self._tools_purge_here():
            return
        name = self.purge_mode_variable
        self.gcode.respond_info(
            "IFS: warning: nobody purges at %s of this print: %s is 2 (the "
            "slicer flushes at the purge box), but the file's filament "
            "change G-code has no flush. Set %s to 1 %s, so the printer "
            "purges at the box." % (
                many, name, name,
                "in the slicer's start G-code" if in_file
                else "(SAVE_VARIABLE VARIABLE=%s VALUE=1)" % (name,)))
    def _map_loaded(self):
        """Loaded-slot mode: each tool uses the loaded slot that matches its
        filament in the file: the same material (if no loaded slot has it,
        any), then the nearest colour. Different filaments the file prints
        with get slots of their own if every one of them stays close to its
        nearest colour (bounded_assignment), else each its nearest, shared
        or not (_warn_shared_slots says so). Without file colours, tool t
        uses the (t mod n)th loaded slot in slot order. Returns the loaded
        slots; none loaded leaves the map as it is. Tools the file doesn't
        print with are matched too, but keep no slot from the others: a Tn
        outside the file (a macro, the console) still gets the nearest
        filament."""
        loaded = self._mask(self.last_status.get('silk_state', 0))
        if not loaded:
            return loaded
        types, colours, used, _ = self._file_filaments()
        def oklab(text):
            rgb = parse_color(text)
            return None if rgb is None else color_oklab(rgb)
        slots = [(self.materials[c - 1]['type'],
                  oklab(self.materials[c - 1]['color'])) for c in loaded]
        new = []
        wanted = {}             # tool -> (type, colour), costs per slot
        for t in self.tools:
            if t >= len(colours) and t >= len(types):
                new.append(loaded[t % len(loaded)])
                continue
            try:
                mtype = parse_material(types[t]) if t < len(types) else None
            except ValueError:
                mtype = None
            color = colours[t] if t < len(colours) else None
            costs = slot_costs(mtype, oklab(color), slots)
            wanted[t] = (mtype, parse_color(color)), costs
            new.append(loaded[nearest_slot(costs)])
        # Tools with the same filament share a slot; one that isn't known
        # is a filament of its own
        groups = {}
        for t in self._used_tools(used):
            if t in wanted:
                filament = wanted[t][0]
                groups.setdefault(t if None in filament else filament,
                                  []).append(t)
        chosen = bounded_assignment([wanted[tools[0]][1]
                                     for tools in groups.values()])
        for tools, column in zip(groups.values(), chosen or ()):
            for t in tools:
                new[t] = loaded[column]
        self.tool_map = new
        return loaded
    cmd_IFS_MAP_MODE_help = ("Tool map mode: fixed (tool n -> slot n + 1) or "
                             "loaded (tools use the slots with filament). "
                             "ZMOD=1 (zMod-compat START_PRINT): put back at "
                             "the print's end")
    def cmd_IFS_MAP_MODE(self, gcmd):
        mode = gcmd.get('MODE', None)
        if mode is not None:
            mode = mode.strip().lower()
            if mode not in MAP_MODES:
                raise gcmd.error("IFS_MAP_MODE: MODE is one of %s"
                                 % (", ".join(MAP_MODES),))
            if gcmd.get_int('ZMOD', 0, minval=0, maxval=1):
                # The first zMod start of a print keeps the mode before it.
                # The file's first line runs after print_stats is "printing"
                # and before the 1 s poll: take that print start here, or the
                # poll reads it as a new print and restores the mode at once.
                if self.zmod_prev is None:
                    if self._in_print():
                        self._note_print_state("printing")
                    self.zmod_prev = self.map_mode
                    self._save_variable('ifs_zmod_prev', self.zmod_prev)
            elif self.zmod_prev is not None:
                # A manual choice stands: the print's end does not undo it
                self.zmod_prev = None
                self._save_variable('ifs_zmod_prev', None)
            self.map_mode = mode
            self._save_variable('ifs_map_mode', mode)
            if mode == "fixed":
                self.tool_map = list(self.channels)
            elif not self._map_loaded():
                gcmd.respond_info("IFS: no slot has filament; the map is "
                                  "applied at the next print")
        gcmd.respond_info("IFS: map mode %s; T0-T%d -> slots %s" % (
            self.map_mode, self.tools[-1],
            ",".join(str(c) for c in self.tool_map)))
    cmd_IFS_PREFEED_help = ("Feed a channel's new spool up to the IFS "
                            "(as stock does for a new spool)")
    def cmd_IFS_PREFEED(self, gcmd):
        chan = self._get_channel(gcmd)
        self._refuse_blocked(gcmd)
        self._refuse_tube_left(gcmd, chan)
        if chan == self.channel:
            raise gcmd.error("IFS_PREFEED: channel %d is loaded in the "
                             "toolhead" % (chan,))
        self._run_runout_off(self._prefeed_channel, chan, op="prefeed",
                             target=chan)
    # Full operations
    def _pre_cut_retract(self, old, new):
        """pre_cut_retract_length: before the cut of OLD (every swap to NEW
        in a print, any purge mode, purging or not, as zMod's
        filament_unload_before_cutting), release the lane and retract the
        extruder alone. Returns the mm retracted (commanded, not measured),
        which a prime adds (a purge covers it); 0 when it doesn't apply (the
        reason goes to the log). The toolhead sensor clear after it stops
        the swap: the strand may have left the extruder."""
        length = self.pre_cut_retract_length
        if not length:
            return 0.
        now = self.reactor.monotonic()
        extruder = self.printer.lookup_object('extruder', None)
        heater = extruder.get_heater() if extruder is not None else None
        gmove = self.printer.lookup_object('gcode_move', None)
        factors = gmove.get_status(now) if gmove is not None else {}
        reason = None
        # Any record of OLD in the nozzle (Kiln's load, the user's word, a
        # startup guess), as zMod: the toolhead sensor below says filament
        # is there. A wrong guess costs at most this short retract of the
        # other slot's strand; the unload after the cut finds it out
        # (_adopted_disproved), as without the retract
        if self.channel != old:
            reason = "slot %d not loaded" % (old,)
        elif self.refill_busy:
            reason = "auto-refill"
        elif not self._in_print():
            reason = "not printing"
        elif any(self.materials[c - 1].get('type') != 'PLA'
                 for c in (old, new)):
            reason = "not PLA to PLA"
        elif heater is None or heater.get_status(now)['temperature'] \
                < heater.min_extrude_temp:
            reason = "nozzle below min_extrude_temp"
        elif any(abs(factors.get(k, 1.) - 1.) > 1e-6
                 for k in ('extrude_factor', 'speed_factor')):
            # The retract (G1, scaled) and the prime would differ
            reason = "flow or speed override not 100 %"
        elif self._head_has_filament() is not True:
            reason = "toolhead sensor doesn't see filament"
        elif not all(c in self._mask(self._query_status().get(
                'silk_state')) for c in (old, new)):
            reason = "no filament at the IFS for slot %d or %d" % (old, new)
        if reason:
            logging.info("ifs: pre-cut retract skipped: %s", reason)
            return 0.
        self._check_stop("pre-cut retract")
        self._release(old)
        self._check_stop("pre-cut retract")
        # The strand moves from here on (_unload_left_in_tube)
        self.unload_strand = old
        self._track("cutting", "unloading", old)
        self.gcode.run_script_from_command("M83\nG1 E-%s F%s" % (
            self._fmt(length), self._fmt(self.pre_cut_retract_speed)))
        if self._head_settled() is not True:
            raise IfsError("pre-cut retract: the toolhead sensor cleared, "
                           "the strand may have left the extruder; check "
                           "the filament path (or lower "
                           "pre_cut_retract_length)", fault=False)
        self._check_stop("pre-cut retract")
        logging.info("ifs: pre-cut retract of slot %d: %s mm", old,
                     self._fmt(length))
        return length
    def _swap(self, old, new, flush=None, rounds=None, purge=True,
              at_print=False, allow_pre_cut=False):
        toolhead = self.printer.lookup_object('toolhead')
        # The slot whose filament is in the nozzle, for the purge length and
        # speed: only after a purge that went to its end, and not when the
        # slot was given another colour or material since (a new spool
        # behind the strand in the toolhead), nor one adopted (a guess)
        known = old if (old and self.nozzle == self._slot_is(old)
                        and self.channel_source != "adopted") else 0
        self.nozzle = None
        if old:
            self._track("cutting", "unloading", old)
        else:
            self._track("selecting", "selecting", new)
        self._run_template(self.before_template, OLD=old, NEW=new)
        self.swap_open = (old, new)
        # Stock cuts only when the toolhead sensor shows filament. With
        # no sensor configured, trust the recorded channel.
        head = self._head_has_filament()
        # The old slot ran empty at the IFS and its strand is still in the
        # toolhead: the IFS no longer grips its end, so a cut and unload
        # can't pull it back (Discord report #13, issue #117)
        purge_out = bool(old) and head is True and self._strand_left_free(old)
        # Priming at the print needs the cut: cut_gcode takes the head back
        # there. Without a cut the head is still lifted: the box then.
        at_print = (at_print and not purge and bool(old) and head is not False
                    and not purge_out)
        compensation = 0.
        self._pull_tube_left(new, head)
        if old and head is False:
            logging.info("ifs: toolhead empty, skipping cut of channel %d",
                         old)
            self._note_strand_move(0, new)
            self._set_channel(0, moved=True)
        elif purge_out:
            # Push the rest out at the purge box instead: then the toolhead
            # is empty and the new slot loads as after a runout (no cut)
            self._purge_out(old, new)
            self._note_strand_move(0, new)
            self._set_channel(0, moved=True)
        elif old:
            # Cut at the toolhead (cut_gcode also moves to the purge
            # box, or with AT_PRINT=1 back to the print), then unload the
            # old strand there.
            self._track("cutting", "unloading", old)
            self._ensure_hot()
            # An abort during the heat wait (heater held off) ends it here,
            # before the cut's extruder move
            self._check_stop("swap")
            self._note_strand_move(old, new)
            # pre_cut_retract_length (off by default): the prime puts back
            # what it took, a purge covers it. Not when priming at the print
            # (prime_at_print): the bead on the prime tower stays
            # prime_length
            if allow_pre_cut and not at_print and old != new:
                compensation = self._pre_cut_retract(old, new)
            extra = {'AT_PRINT': 1} if at_print else {}
            # The strand moves from the cut on (_unload_left_in_tube)
            self.unload_strand = old
            self._run_template(self.cut_template, OLD=old, NEW=new, **extra)
            toolhead.wait_moves()
            self._unload(old)
            self.unload_strand = 0
            self._set_channel(0, moved=True)
        elif head is False:
            self._note_strand_move(0, new)
        self._select(new)
        self._load(new, self.load_length, self.load_speed)
        if not purge:
            self._prime(old, new, at_print, compensation)
            self.swap_open = None
            return
        # Stock purge, in rounds: at the purge box, push the new strand
        # through the hotend (IFS and extruder together), release the
        # IFS, wipe and purge (purge_gcode), then F23.
        auto_rounds, vol = self._purge_rounds(old, new)
        # FLUSH=/ROUNDS= (IFS_PURGE_TEST), else the measured flush in one
        # round (it was measured for a hard change), else stock; less for
        # an easy change with purge_by_color
        by_color = (self.purge_by_color and flush is None and rounds is None
                    and not self.sensor_purge)
        if flush is None and self.tuned['flush'] is not None:
            flush = self.tuned['flush']
            if rounds is None and not self.purge_rounds:
                rounds = 1
        if flush is None:
            flush = self.flush_length
        if rounds is None:
            rounds = auto_rounds
        if self.sensor_purge:
            rounds = 1
        logging.info("ifs: swap %d -> %d, flush volume %s, %d rounds of "
                     "%.0f mm", old, new, vol, rounds, flush)
        plan = None
        if by_color:
            usual = rounds * (self.push_length + flush)
            plan, why = self._color_plan(known, new, flush, rounds)
            if plan is None:
                self.gcode.respond_info("IFS: purge %.0f mm, the full length: "
                                        "%s" % (usual, why))
            else:
                self.gcode.respond_info(
                    "IFS: purge %.0f mm for slot %d to %d by colour (%.0f mm "
                    "without purge_by_color)" % (
                        sum(p + f for p, f in plan), old, new, usual))
        self.first_purge = False
        if plan is None:
            plan = [(self.push_length, flush)] * rounds
        rounds = len(plan)
        push_speed = self._purge_speed(known, new, self.push_speed)
        flush_speed = self._purge_speed(known, new, self.flush_speed)
        for rnd, (push, flush) in enumerate(plan, 1):
            self._track("purging", "loading", new)
            self._run_template(self.purge_start_template, OLD=old,
                               NEW=new, ROUND=rnd, ROUNDS=rounds)
            toolhead.wait_moves()
            self._ensure_hot()
            if push:
                self._push(new, push, push_speed)
            self._release(new)
            self._set_channel(new, moved=True)
            # The extruder purges (the IFS has let go)
            self._track("purging", "loading", new)
            extra = {'FLUSH': flush, 'FLUSH_SPEED': flush_speed}
            if self.sensor_purge:
                extra['FLUSH'] = self._sensor_purge(new, push_speed)
            self._run_template(self.purge_template, OLD=old, NEW=new,
                               ROUND=rnd, ROUNDS=rounds, **extra)
            toolhead.wait_moves()
            self._clear_inserted(new)
        self.nozzle = self._slot_is(new)
        self._run_template(self.after_template, OLD=old, NEW=new)
        self.swap_open = None
    def _strand_left_free(self, old):
        """OLD's strand can't be pulled back (the toolhead sensor sees
        filament: the caller checks): its end has left the IFS feeder. Seen
        by the status poll (loaded_end: also after new filament went into
        the slot, and outside a print), or, in a print, the slot reads empty
        now: there the print uses the strand up to the toolhead runout
        anyway."""
        if old == self.loaded_end:
            return True
        st = self.last_status
        return (self._in_print() and 'silk_state' in st
                and old not in self._mask(st['silk_state']))
    def _purge_out(self, old, new):
        """The rest of OLD's strand out through the nozzle at the purge
        box, in purge_gcode rounds of flush_length (the box wipe after each),
        until the toolhead sensor clears. At most the slot's tube (tuned
        load distance, else load_length) plus PURGE_OUT_MARGIN: past that
        the strand is not coming out (stuck, or the slot sensor is wrong)
        and the swap stops. The toolhead runout is off (before_gcode). The
        new slot then loads into the empty toolhead and pushes what is left
        below the sensor out with its purge. NEW 0: an unload."""
        toolhead = self.printer.lookup_object('toolhead')
        what = "purge out channel %d" % (old,)
        limit = (self.tuned['load_dist'][old - 1] or self.load_length) \
            + PURGE_OUT_MARGIN
        chunk = self.flush_length or 90.
        logging.info("ifs: slot %d ran empty at the IFS with its strand in "
                     "the toolhead: purging it out at the box (at most %s "
                     "mm)", old, self._fmt(limit))
        self.gcode.respond_info(
            "IFS: slot %d ran out at the IFS: purging the rest of its "
            "filament at the purge box%s" % (
                old, " before loading slot %d" % (new,) if new else ""))
        self._track("purging", "unloading", old)
        self._run_template(self.purge_start_template, OLD=old, NEW=new,
                           ROUND=1, ROUNDS=2)
        toolhead.wait_moves()
        self._ensure_hot()
        done, rnd = 0., 0
        if self.end_loose:
            # Up into the extruder first, with the new strand behind it: the
            # gap between them (the pre-feed's back-off; at most that after
            # a restart), then as a load does. The extruder turns with it,
            # so a gap that was shorter doesn't press on the gears
            self._select(old)
            if self.end_gap > 0.:
                self._push(old, self.end_gap)
            self._push(old)
            self._release(old)
            self.end_loose, done = False, self.push_length
        while True:
            self._check_stop(what)
            if done >= limit - 1e-6:
                # The old slot stays loaded: no refill left armed on it
                self._refill_disarm("purge-out of slot %d failed" % (old,))
                way = "pull the filament out at the toolhead"
                if old in self._mask(self.last_status.get('silk_state')):
                    # The slot has filament: its own strand is in the
                    # toolhead, and the record of an end is an old one
                    self.loaded_end, self.end_loose = 0, False
                    self._save_loaded_end()
                    way = ("try again (slot %d is then cut and pulled back "
                           "as usual), or %s" % (old, way))
                raise IfsError(
                    "%s: %s mm pushed out at the purge box and the toolhead "
                    "sensor still sees filament (the tube holds less): the "
                    "strand is stuck or slot %d is not empty. The %s is not "
                    "done; %s"
                    % (what, self._fmt(done), old,
                       "swap to slot %d" % (new,) if new else "unload", way),
                    fault=False)
            step = min(chunk, limit - done)
            rnd += 1
            self._track("purging", "unloading", old)
            # NEW=old: the wipe follows the old filament; ROUNDS past this
            # round: no brush (the swap's own purge ends with it)
            self._run_template(self.purge_template, OLD=old, NEW=old,
                               ROUND=rnd, ROUNDS=rnd + 1,
                               FLUSH=round(step, 3),
                               FLUSH_SPEED=self.flush_speed)
            done += step
            if self._head_settled() is False:
                logging.info("ifs: %s: toolhead clear after %s mm", what,
                             self._fmt(done))
                return done
    def _prime(self, old, new, at_print=False, compensation=0.):
        """Second half of a swap without purge (the slicer purges: prime
        tower or its own flush): at the purge box, feed the new strand
        prime_length (plus compensation, the pre-cut retract) into the
        nozzle (IFS and extruder together, as zMod's nopoop insert),
        release the IFS, prime_gcode, F23, after_gcode.
        Done at the box, not over the print, so the bead and any ooze stay
        off the part. at_print (prime_at_print, _at_print_ok): cut_gcode
        went back to the print position (the prime tower), so the prime is
        done there, as zMod does from layer 2 on, then prime_at_print_gcode
        instead of prime_gcode."""
        toolhead = self.printer.lookup_object('toolhead')
        # compensation: what the pre-cut retract took back (none without)
        insert_length = self.prime_length + compensation
        logging.info("ifs: swap %d -> %d without purge, prime %s mm%s",
                     old, new, self._fmt(insert_length),
                     " at the print position" if at_print else "")
        self._track("priming", "loading", new)
        if not at_print:
            self._run_template(self.purge_start_template, OLD=old, NEW=new,
                               ROUND=1, ROUNDS=1)
        toolhead.wait_moves()
        self._ensure_hot()
        if insert_length:
            self._push(new, insert_length)
        self._release(new)
        self._set_channel(new, moved=True)
        self._track("priming", "loading", new)
        self._run_template(self.prime_at_print_template if at_print
                           else self.prime_template, OLD=old, NEW=new)
        toolhead.wait_moves()
        self._clear_inserted(new)
        self._run_template(self.after_template, OLD=old, NEW=new)
    def _in_print(self):
        ps = self.printer.lookup_object('print_stats', None)
        return ps is not None and ps.get_status(
            self.reactor.monotonic()).get('state') == "printing"
    def _current_layer(self):
        """The layer the slicer last reported (SET_PRINT_STATS_INFO), 0
        without one."""
        ps = self.printer.lookup_object('print_stats', None)
        info = ps.get_status(self.reactor.monotonic()).get('info') \
            if ps is not None else None
        try:
            return int((info or {}).get('current_layer'))
        except (TypeError, ValueError):
            return 0
    def _at_print_ok(self):
        """Whether a swap without purge may prime at the print position
        (prime_at_print, as zMod's mode 0): in a print, mode 0, layer 2 or
        later (print_stats info; none = layer 1, as zMod), outside an object
        (current_object), and every labelled object's outline at least
        PRIME_AT_PRINT_MARGIN away, so the bead lands on the prime tower.
        Anything unknown: no (the box)."""
        if not self.prime_at_print or not self._in_print():
            return False
        if self._purge_mode() != 0:
            return False
        if self._current_layer() < 2:
            return False
        now = self.reactor.monotonic()
        gmove = self.printer.lookup_object('gcode_move', None)
        excl = self.printer.lookup_object('exclude_object', None)
        why = None
        if gmove is None or excl is None:
            why = "no object labels"
        else:
            pos = gmove.get_status(now)['gcode_position']
            st = excl.get_status(now)
            objs = st.get('objects') or []
            m = PRIME_AT_PRINT_MARGIN
            if st.get('current_object'):
                why = "inside object %s" % (st['current_object'],)
            elif not objs:
                why = "no object labels"
            for o in objs if why is None else []:
                poly = o.get('polygon') or []
                if not poly:
                    why = "object %s has no outline" % (o.get('name'),)
                    break
                xs = [p[0] for p in poly]
                ys = [p[1] for p in poly]
                if (min(xs) - m <= pos[0] <= max(xs) + m
                        and min(ys) - m <= pos[1] <= max(ys) + m):
                    why = "%.1f,%.1f is at object %s" % (
                        pos[0], pos[1], o.get('name'))
                    break
        if why is not None:
            logging.info("ifs: prime at the box, not at the print: %s", why)
            return False
        return True
    def _swap_purges(self, gcmd):
        """Whether a swap purges at the box: the first tool load of a print
        purges unless purge_mode_variable is 0 (prime tower); else PURGE=
        if given; else, while a print runs and purge_mode_variable is set,
        its save variable (zMod use_trash_on_print: 0 and 2 = the slicer
        purges, anything else = purge); else purge. A swap from layer 1 on
        is never the first load: that one was already in the nozzle, or
        loaded by something Kiln didn't see (AFC's own T<n>). Without layer
        info (or before it, as after RESUME_INTERRUPTED) it still counts as
        the first: one purge too many rather than the old colour in the
        print."""
        purge = gcmd.get_int('PURGE', None, minval=0, maxval=1)
        # Any swap ends the wait for the first load, one in a pause too
        first, self.first_swap_pending = self.first_swap_pending, False
        self.first_purge = False
        if first and self._in_print() and self._current_layer() < 1:
            if purge is None and self._purge_mode() == 0:
                # The slicer's prime tower on the bed does the purge, so the
                # first load only primes (no purge at the box). The colour
                # left in the nozzle goes into PRINT_START's prime line and
                # the prime tower instead.
                return False
            # Otherwise the first tool load purges in full at the box: the
            # prime tower doesn't exist yet, so the colour left in the nozzle
            # would go into the first layer (zMod purges it too). Mode 2
            # (the slicer flushes at the box) too: its files have no prime
            # tower, and the slicer doesn't flush before the first tool.
            logging.info("ifs: first tool load of the print: purging")
            self.first_purge = True
            return True
        if purge is not None:
            return bool(purge)
        if not self.purge_mode_variable or not self._in_print():
            return True
        return not self._purge_mode_says_slicer()
    cmd_FIRST_LOADED_help = ("Internal (PRINT_START): the print's first "
                             "colour, slot CHANNEL=, is in the nozzle "
                             "already: the next swap is not its first load")
    def cmd_FIRST_LOADED(self, gcmd):
        # Moves, heats and says nothing. IFS_SWAP to that slot would clear
        # it too, but it refuses a blocked tube, and swaps for real when the
        # slot changed after PRINT_START was rendered.
        chan = gcmd.get_int('CHANNEL', 0)
        if chan and chan == self.channel and self.channel_source != "adopted":
            self.first_swap_pending = False
    def _purge_mode(self):
        """purge_mode_variable's save variable as a number, else None."""
        if not self.purge_mode_variable:
            return None
        sv = self.printer.lookup_object('save_variables', None)
        mode = sv.allVariables.get(self.purge_mode_variable) \
            if sv is not None else None
        try:
            return int(mode)
        except (TypeError, ValueError):
            return None
    def _purge_mode_says_slicer(self):
        """purge_mode_variable's save variable is 0 or 2 (the slicer
        purges)."""
        return self._purge_mode() in (0, 2)
    def _unload_toolhead(self, chan):
        """Nozzle contents back into the lane: the first half of a swap
        (cut, unload, pull back), then release the lane (as FX). A failed
        unload releases the lane too, so the spool can be pulled by hand
        (not after IFS_STOP: that already halted the lane)."""
        toolhead = self.printer.lookup_object('toolhead')
        self._track("cutting", "unloading", chan)
        self._run_template(self.before_template, OLD=chan, NEW=0)
        # A failure puts the fan, sensor and G-code state back (abort_gcode)
        self.swap_open = (chan, 0)
        cut = False
        try:
            head = self._head_has_filament()
            self._pull_tube_left(0, head)
            if head is False:
                logging.info("ifs: toolhead empty, skipping cut of channel %d",
                             chan)
            elif head and self._strand_left_free(chan):
                # Its end has left the feeder: out through the nozzle
                self._purge_out(chan, 0)
            else:
                self._track("cutting", "unloading", chan)
                self._ensure_hot()
                self._check_stop("unload channel %d" % (chan,))
                self._note_strand_move(chan, 0)
                cut = True
                # The strand moves from the cut on (_unload_left_in_tube)
                self.unload_strand = chan
                self._run_template(self.cut_template, OLD=chan, NEW=0)
                toolhead.wait_moves()
                self._unload(chan)
                self.unload_strand = 0
        except Exception as err:
            if not self.stop_requested:
                try:
                    self._release_after_error(chan)
                except Exception as e:
                    # The unload error is the one the user needs to see
                    logging.warning("ifs: release channel %d after a failed "
                                    "unload: %s", chan, e)
                    if isinstance(err, IfsError):
                        raise IfsError("%s; the lane may still be clamped, "
                                       "IFS_RELEASE CHANNEL=%d frees it"
                                       % (err, chan), err.fault)
            raise
        self._set_channel(0, moved=cut)
        self._release(chan)
        self._run_template(self.after_template, OLD=chan, NEW=0)
        self.swap_open = None
    def _eject(self, chan):
        """Pull an idle lane out of the IFS (spool change), then release."""
        self._select(chan)
        self._unload_start(chan, self.eject_length, self.eject_speed,
                           self.eject_timeout)
        self._wait_ready(self.eject_timeout, "eject channel %d" % (chan,))
        if chan == self.tube_left:
            self.tube_left = 0
        self.prefeed_short &= ~(1 << (chan - 1))
        self._release(chan)
    def _tool_change(self, gcmd, new):
        # busy is set only once _run has waited for the queued moves: a
        # status poll in that wait armed the refill a tool change away from
        # the slot had just disarmed (the Rust port of klippy)
        self.changing = True
        try:
            swapped = self._tool_change_run(gcmd, new)
        except self.gcode.error:
            if self.resume_needs == new and self._hand_in_print():
                # Sent by hand and failed: the error stops no print, which
                # would go on with nothing (or a cut strand) in the toolhead
                self.printer.lookup_object('pause_resume').send_pause_command()
                self.gcode.run_script_from_command("PAUSE")
            raise
        finally:
            self.changing = False
        if swapped:
            self._check_ran_dry(gcmd, new)
    def _check_ran_dry(self, gcmd, chan):
        """After a swap: the end of slot chan's filament passed the toolhead
        sensor during it, while its runout was off (before_gcode). Klipper's
        runout only acts on a change it sees, so none would follow and the
        print would go on in the air: the same runout is started here,
        before the file's next line. Only when the sensor's own poll and a
        fresh reading after the moves both say empty. A runout under way, or
        the sensor switched off by the user: nothing."""
        sensor = self.printer.lookup_object(
            'filament_switch_sensor toolhead', None)
        runout = getattr(sensor, 'runout_helper', None)
        if (runout is None or not runout.sensor_enabled
                or runout.filament_present or runout.runout_gcode is None
                or runout.min_event_systime == self.reactor.NEVER
                or not (self.refill_busy or self._in_print())
                or self._head_settled() is not False
                or not self._head_empty()):
            return
        if self.refill_busy:
            # Paused; the refill's own RESUME must not follow
            raise gcmd.error("slot %d ran out too while it was loaded"
                             % (chan,))
        pr = self.printer.lookup_object('pause_resume', None)
        if pr is not None and pr.get_status(
                self.reactor.monotonic()).get('is_paused'):
            return
        logging.info("ifs: slot %d ran out during the swap: runout", chan)
        gcmd.respond_info("IFS: slot %d's filament ended during the colour "
                          "change" % (chan,))
        # Auto-refill: another slot takes over, as when a poll had seen it
        try:
            with self.mutex:
                self._query_status()
            self._check_refill(self.reactor.monotonic())
        except IfsError as e:
            logging.info("ifs: status after the swap failed: %s", e)
        if pr is not None and runout.runout_pause:
            pr.send_pause_command()
        runout.min_event_systime = self.reactor.NEVER
        self.reactor.register_callback(runout._runout_event_handler)
    def _tool_change_run(self, gcmd, new):
        """Returns whether a swap ran."""
        self._settle_strand_open()
        old = self.channel
        self._refuse_blocked(gcmd)
        self._refuse_no_head_mcu(gcmd)
        # A slot only adopted at startup is loaded again (cut, unload: its
        # check, load, purge): what is in the nozzle may be another slot's.
        # The same for one that is maybe cut (_note_maybe_cut).
        # So is one that ran out or was pulled out (the toolhead empty for
        # certain): only loaded, nothing to cut. Not in the middle of a
        # print: there the runout's pause is about to come, and its refill
        # or the user's load would meet this one
        if (new == old and not gcmd.get_int('FORCE', 0)
                and self.channel_source != "adopted" and not self.end_loose
                and not (self._head_empty() and (
                    self.print_empty or not self._in_print()))):
            if self._in_print():
                # The print's first tool is already in the nozzle (the
                # start purge cleared it): nothing left to purge
                self.first_swap_pending = False
            gcmd.respond_info("IFS: channel %d already loaded" % (new,))
            return False
        # Refuse an empty slot before anything moves: the cut would leave the
        # nozzle with nothing to load. Same check as IFS_MAP_TOOL.
        if ('silk_state' in self.last_status and new not in
                self._mask(self.last_status['silk_state'])):
            raise gcmd.error("IFS: slot %d has no filament, the swap is not "
                             "done (nothing was cut)" % (new,))
        if self.refill_pending and self.refill_pending[0] == old != new:
            # A tool change away from a slot that ran out at the IFS
            # before its end reached the toolhead: the tools on it go to
            # the backup now (a later change back to them loads the
            # backup, not the empty slot), and the refill is off. The
            # swap purges the rest of the strand out first (_purge_out)
            backup = self.refill_pending[1]
            self._refill_disarm("tool change to slot %d" % (new,))
            moved = self._refill_map_tools(old, backup)
            if moved:
                gcmd.respond_info(
                    "IFS: slot %d ran out: %s now on slot %d" % (
                        old, ", ".join("T%d" % (t,) for t in moved),
                        backup))
        flush = gcmd.get_float('FLUSH', None, minval=0.)
        rounds = gcmd.get_int('ROUNDS', None, minval=1, maxval=5)
        # The pre-cut retract only for the print's own tool changes (not
        # an auto-refill's swap, nor one while paused or idle)
        allow_pre_cut = not self.refill_busy and self._in_print()
        purge = self._swap_purges(gcmd)
        # Read here, before anything moves: the position is the print's
        at_print = not purge and self._at_print_ok()
        home = self._require_homed(gcmd)
        # "swap" takes a slot out of the nozzle first, "load" fills it
        self._with_heat(gcmd, (old, new), self._swap, old, new, flush, rounds,
                        purge, at_print, allow_pre_cut,
                        op="swap" if old else "load",
                        target=new, home=home)
        return True
    cmd_IFS_SWAP_help = ("Change to another IFS channel (cut, unload, load, "
                         "purge): CHANNEL= [TEMP=] [FLUSH=mm] [ROUNDS=] "
                         "[PURGE=0|1] [HOME=1]")
    def cmd_IFS_SWAP(self, gcmd):
        self._tool_change(gcmd, self._get_channel(gcmd))
    cmd_IFS_LOAD_help = ("Load a slot into the nozzle, unloading the current "
                         "one first: SLOT= [TEMP=] [HOME=1]")
    def cmd_IFS_LOAD(self, gcmd):
        self._refuse_printing(gcmd, "IFS_LOAD", "with this slot's filament")
        self._tool_change(gcmd, self._get_channel(gcmd, 'SLOT'))
    cmd_IFS_UNLOAD_help = ("Take the filament out of the nozzle (cut, unload); "
                           "the lane stays threaded: [SLOT=] [TEMP=] "
                           "[HOME=1]")
    def cmd_IFS_UNLOAD(self, gcmd):
        # A strand in the tube: the toolhead sensor reads empty, so the
        # unload would only record "nothing loaded" and lift the block. The
        # slot here may be a guess (UNLOAD_FILAMENT, the screen send the
        # IFS's selected lane), so no lane is pulled on its word
        self._refuse_printing(gcmd, "IFS_UNLOAD")
        self._settle_strand_open()
        self._refuse_blocked(gcmd)
        slot = gcmd.get_int('SLOT', self.channel, minval=0,
                            maxval=self.channels[-1])
        if not slot:
            raise gcmd.error("IFS_UNLOAD: nothing loaded; give SLOT=")
        if self.channel and slot != self.channel:
            raise gcmd.error("IFS_UNLOAD: slot %d is not loaded (slot %d is)"
                             % (slot, self.channel))
        home = self._require_homed(gcmd)
        self._with_heat(gcmd, (slot,), self._unload_toolhead, slot,
                        op="unload", target=slot, home=home)
    cmd_IFS_EJECT_help = ("Pull a slot's filament out of the IFS (unloads "
                          "the nozzle first if it is the loaded one): SLOT= "
                          "[HOME=1]")
    def cmd_IFS_EJECT(self, gcmd):
        slot = self._get_channel(gcmd, 'SLOT')
        self._settle_strand_open()
        if slot == self.channel:
            self._refuse_printing(gcmd, "IFS_EJECT")
            home = self._require_homed(gcmd)
            def unload_and_eject():
                self._unload_toolhead(slot)
                self._eject(slot)
            self._with_heat(gcmd, (slot,), unload_and_eject, op="eject",
                            target=slot, home=home)
            return
        if not self.channel and self._head_has_filament():
            raise gcmd.error("IFS_EJECT: the toolhead holds filament from an "
                             "unknown slot; IFS_UNLOAD SLOT=n first")
        self._run(self._eject, slot, op="eject", target=slot)
    # The slot in the toolhead, when Kiln doesn't know it (IFS_FIND_HEAD_SLOT)
    def _find_candidates(self):
        """Slots to try, from a fresh status: those with filament at the
        IFS, the one the IFS has selected first (most likely the loaded
        one)."""
        st = self._run(self._query_status, wait=False)
        present = self._mask(st.get('silk_state'))
        first = st.get('chan', 0)
        if first in present:
            present = [first] + [c for c in present if c != first]
        return present
    def _lane_move(self, chan, length, speed, what):
        """Move the selected lane LENGTH mm (negative: back), lane only, no
        sensor stop; done when it returns. Serial: a stall (the IFS's fault
        state) raises: the strand is not where it should be."""
        if self.is_mcu_mode:
            self._mcu_move(length, speed, what, self.load_timeout)
            self.gcode.run_script_from_command(
                "MANUAL_STEPPER STEPPER=%s ENABLE=0" % (self.feeder_name,))
            return
        self._command("F%d C%d L%s S%s" % (
            10 if length > 0 else 11, chan, self._fmt_move(abs(length)),
            self._fmt_move(speed)))
        end = self.reactor.monotonic() + self.load_timeout
        while True:
            self._check_stop(what)
            st = self._query_status()
            if st['FFS_state'] == STATE_FAULT:
                raise IfsError("%s faulted (stall %d): the strand did not move"
                               % (what, st.get('stall_state', 0)))
            if st['FFS_state'] == STATE_READY:
                return
            now = self.reactor.monotonic()
            if now >= end:
                raise self._timeout_error(what, st)
            self.reactor.pause(now + self.poll_interval)
    def _head_settled(self):
        """The toolhead sensor after the moves so far have ended and it
        has reported again."""
        self.printer.lookup_object('toolhead').wait_moves()
        if self.find_settle:
            self.reactor.pause(self.reactor.monotonic() + self.find_settle)
        return self._head_has_filament()
    def _extruder_clears(self, length):
        """Find, phase 1: retract the extruder alone (no lane is held) in
        FIND_STEP steps, up to LENGTH mm, reading the toolhead sensor after
        each. Returns the mm retracted when the sensor cleared, else None
        (the cut end is out of the extruder gears then)."""
        done = 0.
        while done < length - 1e-6:
            self._check_stop("find the slot in the toolhead")
            step = min(FIND_STEP, length - done)
            self.gcode.run_script_from_command("M83\nG1 E-%s F%s" % (
                self._fmt(round(step, 3)), self._fmt(self.unload_speed)))
            done += step
            if self._head_settled() is False:
                return done
        return None
    def _find_head_slot(self, chans):
        """IFS_FIND_HEAD_SLOT, with the nozzle hot and the strand cut:
        1. The extruder alone retracts the unload length (tuned, else
           unload_length), no lane held. If that clears the toolhead
           sensor, the sensor sits between the cutter and the extruder
           gears and no lane pull can tell the slot (the extruder moves the
           strand by itself): the strand is fed back where it was and the
           user names the slot ("pick"; "tube" if it didn't come back).
        2. Otherwise the cut end has left the gears, and only its own lane
           can move it: each slot of chans in turn is pulled back that far,
           lane only. A slot that doesn't clear the sensor is fed back the
           same length (a stall there stops the find). The one that clears
           it is fed back up to the sensor (it must bring filament back)
           and then gets the normal unload (pull until clear, tube
           pull-back, release).
        Returns the slot; raises otherwise (find_result says why)."""
        toolhead = self.printer.lookup_object('toolhead')
        length = self._unload_len()
        what = "find the slot in the toolhead"
        self._track("cutting", "unloading", 0)
        self._run_template(self.before_template, OLD=0, NEW=0)
        # A failure puts the fan, sensor and G-code state back (abort_gcode)
        self.swap_open = (0, 0)
        tried = 0
        self.find_strand = None
        try:
            self._ensure_hot()
            # An abort during the heat wait (heater held off) ends it here
            self._check_stop(what)
            # From the cut on the strand moves: a failure may leave it above
            # the toolhead sensor (_strand_left_in_tube)
            self.find_strand = 0
            self._run_template(self.cut_template, OLD=0, NEW=0)
            toolhead.wait_moves()
            # No lane may hold the strand while the extruder pulls it
            held = self.mcu_selected if self.is_mcu_mode \
                else self.last_status.get('chan', 0)
            if held or self.is_mcu_mode:
                self._release(held or self.channels[0])
            self._track("unloading", "unloading", 0)
            back = self._extruder_clears(length)
            if back is not None:
                self.gcode.run_script_from_command("M83\nG1 E%s F%s" % (
                    self._fmt(round(back, 3)), self._fmt(self.unload_speed)))
                if self._head_settled():
                    self.find_result = "pick"
                    raise IfsError(
                        "the extruder alone clears the toolhead sensor on "
                        "this printer, so pulling the slots can't tell "
                        "which one is in the toolhead: name the slot "
                        "(IFS_SET_CHANNEL CHANNEL=n), or pull the filament "
                        "out by hand", fault=False)
                self.find_result = "tube"
                self.tube_blocked = True
                self._save_variable('ifs_tube_blocked', True)
                raise IfsError(
                    "the extruder alone moved the filament past the toolhead "
                    "sensor and it did not come back: it sits in the tube "
                    "above the sensor, slot unknown. IFS_FIND_HEAD_SLOT "
                    "SLOT=n (the slot it is from) pulls it back; pulled out "
                    "by hand: IFS_SET_CHANNEL CHANNEL=0", fault=False)
            found = 0
            for chan in chans:
                what = "find the slot in the toolhead: slot %d" % (chan,)
                self._check_stop(what)
                tried = chan
                self.target_channel = chan
                self._select(chan)
                cleared = self._retract_until_clear(
                    chan, length, self.unload_speed, what, must_clear=False)
                toolhead.wait_moves()
                self._wait_ready(self.unload_timeout, what)
                if cleared is None and self._head_settled():
                    logging.info("ifs: find: slot %d pulled back %g mm, the "
                                 "toolhead sensor still sees filament",
                                 chan, length)
                    # Back where it was (a stall here: it isn't)
                    self._track("feeding", "loading", chan)
                    self._lane_move(chan, length, self.unload_speed,
                                    "feed slot %d back" % (chan,))
                    continue
                # This slot's strand left the sensor: a failure from here on
                # leaves it in the tube above it
                self.find_strand = chan
                self._track("feeding", "loading", chan)
                if not self._feed_until_head(chan, length + 10.,
                                             self.unload_speed, what):
                    self.find_result = "error"
                    raise IfsError(
                        "the toolhead sensor cleared while slot %d was pulled "
                        "back, but slot %d does not bring filament back to "
                        "it; nothing is recorded: check the toolhead and the "
                        "tube" % (chan, chan), fault=False)
                found = chan
                break
            if not found:
                self.find_result = "none"
                raise IfsError(
                    "no slot cleared the toolhead sensor (tried %s, %g mm "
                    "each): pull the filament out of the toolhead by hand "
                    "(cut the tip first if it is not cut), then try again"
                    % (", ".join(str(c) for c in chans), length), fault=False)
            logging.info("ifs: find: slot %d is the one in the toolhead",
                         found)
            self._unload(found)
        except Exception:
            if not self.find_result or self.find_result == "found":
                self.find_result = "error"
            if tried and not self.stop_requested:
                try:
                    self._release_after_error(tried)
                except Exception as e:
                    logging.warning("ifs: release channel %d after a failed "
                                    "find: %s", tried, e)
            raise
        self.find_result = "found"
        self.find_strand = None
        self._set_channel(0)
        self._release(found)
        self._run_template(self.after_template, OLD=found, NEW=0)
        self.swap_open = None
        return found
    def _strand_left_in_tube(self):
        """After a failed or stopped find (the IFS reset by then): when the
        strand had moved (the cut on) and the toolhead sensor now reads
        empty, the cut strand sits in the tube above it, where the next
        load or pre-feed would push into it. Block the tube as the "tube"
        result does. Returns the note for the error ("" none)."""
        slot, self.find_strand = self.find_strand, None
        if slot is None or self.tube_blocked:
            return ""
        if self.find_settle:
            # A fresh reading, after the moves the reset ended
            self.reactor.pause(self.reactor.monotonic() + self.find_settle)
        if self.head_state() is not False:
            return ""
        self.find_result = "tube"
        self.tube_blocked, self.tube_slot = True, slot
        self._save_variable('ifs_tube_blocked', True)
        logging.info("ifs: find failed with the strand (slot %s) above the "
                     "toolhead sensor: tube blocked", slot or "unknown")
        if slot:
            return ("the toolhead sensor is clear now: slot %d's strand "
                    "sits in the tube above it. IFS_FIND_HEAD_SLOT SLOT=%d "
                    "pulls it back; pulled out by hand: IFS_SET_CHANNEL "
                    "CHANNEL=0" % (slot, slot))
        return ("the toolhead sensor is clear now: the strand sits in the "
                "tube above it, slot unknown. IFS_FIND_HEAD_SLOT SLOT=n (the "
                "slot it is from) pulls it back; pulled out by hand: "
                "IFS_SET_CHANNEL CHANNEL=0")
    def _tube_unload(self, chan):
        """IFS_FIND_HEAD_SLOT SLOT=n with the tube blocked: the user says
        the strand above the toolhead sensor is slot n's. Pull lane n back
        the unload length plus the tube pull-back (no sensor can see it),
        release it."""
        what = "pull slot %d back from the tube" % (chan,)
        self._select(chan)
        self._lane_move(chan, -(self._unload_len() + self._tube_len()),
                        self.unload_speed, what)
        self._set_channel(0)
        self._release(chan)
        self.find_result = "found"
    cmd_IFS_FIND_HEAD_SLOT_help = (
        "Filament in the toolhead from a slot Kiln doesn't know: find the "
        "slot and unload it: [TEMP=] [HOME=1]; SLOT=n names it instead (a "
        "strand left in the tube is pulled back)")
    def cmd_IFS_FIND_HEAD_SLOT(self, gcmd):
        # Nothing of an earlier find is read as this one's result
        self.head_found = 0
        self.find_result = ""
        slot = gcmd.get_int('SLOT', 0, minval=0, maxval=self.channels[-1])
        if not self.is_mcu_mode and self.fd is None:
            raise gcmd.error("IFS: not connected")
        ps = self.printer.lookup_object('print_stats', None)
        if ps is not None and ps.get_status(self.reactor.monotonic()).get(
                'state') in ("printing", "paused"):
            raise gcmd.error("IFS_FIND_HEAD_SLOT: not during a print")
        self._settle_strand_open()
        if slot and (self.tube_blocked or slot == self.tube_left):
            try:
                self._run(self._tube_unload, slot, op="unload", target=slot)
            except self.gcode.error:
                self.find_result = "error"
                raise
            self.head_found = slot
            gcmd.respond_info("IFS: slot %d pulled back from the tube" % (slot,))
            return
        if slot:
            # Filament in the toolhead (or not): the user names its slot
            self._set_channel(slot, "user")
            self.head_found = slot
            self.find_result = "found"
            gcmd.respond_info("IFS: slot %d recorded as in the toolhead"
                              % (slot,))
            return
        if self.head_sensor is None:
            raise gcmd.error("IFS_FIND_HEAD_SLOT needs the toolhead sensor "
                             "(head_sensor in [ifs])")
        if self.tube_blocked:
            self.find_result = "tube"
            if self.tube_slot:
                raise gcmd.error(
                    "IFS_FIND_HEAD_SLOT: the tube above the toolhead sensor "
                    "holds slot %d's filament: give SLOT=%d"
                    % (self.tube_slot, self.tube_slot))
            raise gcmd.error("IFS_FIND_HEAD_SLOT: the tube above the toolhead "
                             "sensor holds filament from an unknown slot: "
                             "give SLOT=n (the slot it is from)")
        head = self.head_state()
        if head is None:
            raise gcmd.error("IFS_FIND_HEAD_SLOT: the toolhead sensor has "
                             "no reading yet; try again")
        if not head:
            # Pulled out by hand after a find that didn't end: nothing
            # whose slot is unknown is left (the tube isn't blocked here).
            # A slot only adopted at startup isn't in it either
            self._close_find(tube=False)
            if self.channel and self.channel_source == "adopted":
                self._set_channel(0)
            gcmd.respond_info("IFS: the toolhead is empty")
            return
        # A slot only adopted at startup is a guess: found like an unknown
        # one (tried first)
        guess = self.channel if self.channel_source == "adopted" else 0
        if self.channel and not guess:
            self.head_found = self.channel
            gcmd.respond_info("IFS: slot %d is in the toolhead (known)"
                              % (self.channel,))
            return
        home = self._require_homed(gcmd)
        chans = self._find_candidates()
        if guess in chans:
            chans = [guess] + [c for c in chans if c != guess]
        if not chans:
            raise gcmd.error("IFS_FIND_HEAD_SLOT: no slot has filament at "
                             "the IFS: pull the filament out of the toolhead "
                             "by hand (cut the tip first), then try again")
        if guess:
            # The find records what it finds; failing, nothing is loaded
            # (the guess is not put back: the slot stays unknown)
            logging.info("ifs: find: adopted channel %d dropped, tried "
                         "first", guess)
            self._set_channel(0)
        if not self.find_open:
            self.find_open = True
            self._save_variable('ifs_find_open', True)
        restore = self._heat(gcmd, chans, fallback=self.find_temp)
        runout_on = self._runout_off(always=True)
        try:
            # keep_stop: an abort during the slot query above counts
            found = self._run(self._find_head_slot, chans, op="unload",
                              target=0, keep_stop=True, home=home)
        except self.gcode.error as e:
            if not self.find_result:
                self.find_result = "error"
            note = self._strand_left_in_tube()
            if note:
                raise gcmd.error("%s; %s" % (e, note))
            raise
        finally:
            if runout_on is not None:
                runout_on()
            self.find_strand = None
            self._restore_heat(restore)
        self.head_found = found
        gcmd.respond_info("IFS: slot %d was in the toolhead; unloaded"
                          % (found,))
    # Swap tuning (QuickSwap-like). Measures feed speed, each lane's
    # distance to the toolhead sensor and the unload length, from the head
    # sensor's timing (time x speed, so about +-5 mm at 1200 mm/min).
    # Results go to variables.cfg (TUNE_VARS) and replace the [ifs]
    # defaults in swaps. Caller holds the mutex (via _run).
    # MCU mode measures the load distances and the unload length from the
    # feeder moves (_mcu_feed: mm moved when the sensor saw the change, to
    # about a millimetre plus the sensor's report lag). It does not sweep
    # the speed or run the tube test: the feeder has no stall detection,
    # so a slipping drive or a lane blocked at the merge would show only at
    # the length limit, after grinding the strand. Swaps keep load_speed
    # (or an ifs_speed tuned on stock firmware).
    def _tune_note(self, progress, msg):
        self.tune_progress = max(0., min(1., progress))
        self.tune_message = msg
        logging.info("ifs: tune: %s", msg)
    def _save_tuned(self, key, var, value):
        if key == 'load_dist':
            self.tuned['load_dist'][int(var.rsplit('_', 1)[1]) - 1] = value
        else:
            self.tuned[key] = value
        self._save_variable(var, value)
    def _tune_park(self, chan, speed):
        """Pull a lane back from the toolhead sensor to where a swap's
        unload leaves it: until the sensor clears, then the tube
        pull-back."""
        what = "park channel %d" % (chan,)
        tube_speed = speed
        if self.is_mcu_mode:
            # The stop at the sensor runs on up to two feeder moves, longer
            # the faster: park at a swap's own speeds, so the lane rests
            # where a swap's unload leaves it
            speed, tube_speed = self.unload_speed, self._tube_speed()
        self._retract_until_clear(chan, self.load_length, speed, what)
        tube = self._tube_len()
        if tube:
            self._unload_start(chan, tube, tube_speed)
            self._wait_ready(self.unload_timeout, what)
    def _tune_run(self, chan, speed):
        """Feed a lane from where it rests up to the head sensor, then park
        it again. Returns the distance fed (mm)."""
        what = "channel %d at %g mm/min" % (chan, speed)
        try:
            reached = self._feed_until_head(chan, self.load_length, speed,
                                            what)
        except IfsError:
            if not self.stop_requested:
                self._tune_check_present(chan)
            raise
        if not reached:
            self._tune_check_present(chan)
            raise IfsError("%s: filament did not reach the toolhead"
                           % (what,))
        dist = self.last_feed
        self._tune_park(chan, speed)
        return dist
    def _tune_check_present(self, chan):
        """After a failed tuning feed: raises SlotEmpty if the slot has no
        filament at the IFS any more (fresh status), so the failure isn't
        read as a speed or tube limit. Keeps the feed's own error when the
        status can't be read."""
        try:
            st = self._query_status()
        except IfsError as e:
            logging.info("ifs: tune: status after a failed feed: %s", e)
            return
        if chan not in self._mask(st.get('silk_state')):
            logging.info("ifs: tune: slot %d has no filament at the IFS",
                         chan)
            raise SlotEmpty(chan)
    def _tune_recover(self, chan):
        """After a failed tuning feed: clear the fault and pull back what
        was fed (best effort)."""
        fed = self.last_feed
        try:
            if not self.is_mcu_mode:
                # MCU mode has no board fault to clear (and no serial link)
                self._request("F15")
                self._wait_ready(self.select_timeout, "recover channel %d"
                                 % (chan,), after_reset=True)
            if self._head_has_filament():
                self._tune_park(chan, self.load_speed)
            elif fed > 0.:
                self._unload_start(chan, fed, self.unload_speed)
                self._wait_ready(self.unload_timeout, "recover channel %d"
                                 % (chan,))
        except IfsError as e:
            logging.info("ifs: tune: recovery of channel %d: %s", chan, e)
    def _tune_speed(self, chan, prog):
        """Feed one lane at rising speeds from load_speed up, 2 runs each;
        stop at the first failure (fault, no sensor) or slip (the feed
        takes 20 % longer than at load_speed). Returns one step below the
        fastest speed that worked (margin)."""
        speeds = [v for v in TUNE_SPEEDS
                  if self.load_speed < v <= self.tune_max_speed]
        speeds.insert(0, self.load_speed)
        ref = best = None
        for i, speed in enumerate(speeds):
            self._tune_note(prog[0] + (prog[1] - prog[0]) * i / len(speeds),
                            "slot %d: feeding at %g mm/min" % (chan, speed))
            try:
                dists = [self._tune_run(chan, speed) for run in range(2)]
            except IfsError as e:
                if self.stop_requested:
                    raise
                logging.info("ifs: tune: %g mm/min failed: %s", speed, e)
                self._tune_recover(chan)
                if isinstance(e, SlotEmpty):
                    # Not a speed limit: nothing is saved
                    raise
                break
            if ref is None:
                ref = min(dists)
            elif max(dists) > ref * 1.2 + 10.:
                logging.info("ifs: tune: %g mm/min slips (%s mm, %.1f at "
                             "%g)", speed, dists, ref, speeds[0])
                break
            best = i
        if best is None:
            raise IfsError("slot %d does not feed reliably at %g mm/min"
                           % (chan, speeds[0]))
        return speeds[max(0, best - 1)]
    def _tune_load(self, chan, speed, settle):
        """Distance from a lane's parked position (after a swap's unload)
        to the head sensor: the shorter of 2 runs. settle: one run first,
        to get the lane from wherever it rests to the parked position."""
        self._select(chan)
        if settle:
            self._tune_run(chan, speed)
        return min(self._tune_run(chan, speed) for run in range(2))
    def _tune_unload(self, chan):
        """A real unload of the loaded lane (cut, pull until the head
        sensor clears, tube pull-back), measured. Returns the mm it took
        to clear the sensor. A failure runs abort_gcode (fan, sensor and
        G-code state back) and, with the toolhead clear, blocks the tube,
        as IFS_UNLOAD's (the Rust port of klippy, stage 7 I3b)."""
        toolhead = self.printer.lookup_object('toolhead')
        self._run_template(self.before_template, OLD=chan, NEW=0)
        self.swap_open = (chan, 0)
        self._ensure_hot()
        # The strand moves from the cut on (_unload_left_in_tube)
        self._note_strand_move(chan, 0)
        self.unload_strand = chan
        self._run_template(self.cut_template, OLD=chan, NEW=0)
        toolhead.wait_moves()
        # Longer than needed: the sensor ends it
        cleared = self._unload(chan, length=1.5 * max(self.unload_length,
                                                      self._unload_len()))
        self.unload_strand = 0
        self._set_channel(0, moved=True)
        self._release(chan)
        self._run_template(self.after_template, OLD=chan, NEW=0)
        self.swap_open = None
        return cleared
    def _tune_tube(self, chan, other, speed):
        """Shortest pull-back after the head sensor clears that still lets
        another lane feed past the point where the lanes merge: tried from
        the current pull-back down (TUNE_TUBE_STEPS); a blocked merge shows
        as a fault or a slow feed. Returns the shortest that worked plus
        10 mm, at most the current one."""
        base = self._tube_len()
        steps = [base] + [t for t in TUNE_TUBE_STEPS if t < base]
        expect = best = None
        last = base
        for t in steps:
            what = "tube test, slot %d pulled back %g mm" % (chan, t)
            self._tune_note(self.tune_progress or 0., what)
            self._select(chan)
            if not self._feed_until_head(chan, self.load_length, speed, what):
                self._tune_check_present(chan)
                raise IfsError("%s: filament did not reach the toolhead"
                               % (what,))
            self._retract_until_clear(chan, self.load_length, speed, what)
            self._unload_start(chan, t, speed)
            self._wait_ready(self.unload_timeout, what)
            last = t
            self._select(other)
            try:
                try:
                    reached = self._feed_until_head(other, self.load_length,
                                                    speed, what)
                except IfsError:
                    if not self.stop_requested:
                        self._tune_check_present(other)
                    raise
                if not reached:
                    self._tune_check_present(other)
                    raise IfsError("slot %d did not reach the toolhead"
                                   % (other,))
                if expect is None:
                    expect = self.last_feed
                elif self.last_feed > expect * 1.2 + 10.:
                    raise IfsError("slot %d fed slowly (blocked?)" % (other,))
            except IfsError as e:
                if self.stop_requested:
                    raise
                logging.info("ifs: tune: %s: %s", what, e)
                self._tune_recover(other)
                if isinstance(e, SlotEmpty):
                    # Not a blocked merge: nothing is saved
                    raise
                break
            self._tune_park(other, speed)
            best = t
        # Back to a pull-back that works for the lane tested
        if best is not None and last < best:
            self._select(chan)
            self._unload_start(chan, best - last, speed)
            self._wait_ready(self.unload_timeout, "park channel %d" % (chan,))
        if best is None:
            raise IfsError("slot %d blocks slot %d even pulled back %g mm"
                           % (chan, other, base))
        return min(best + 10., base)
    def _tune_all(self, chans, do_speed, do_load, do_unload, do_tube):
        """IFS_TUNE: measured unload of the loaded lane (do_unload), then
        with the toolhead empty: speed on the first lane, load distance of
        each, tube test with the first two (do_tube). Lanes are released
        at the end, as after a pre-feed."""
        try:
            self._tune_note(0., "starting")
            if do_unload and self.channel \
                    and self._head_has_filament() is not False:
                self._tune_note(.02, "measuring the unload of slot %d"
                                % (self.channel,))
                self.target_channel = self.channel
                cleared = self._tune_unload(self.channel)
                if cleared is not None:
                    self._save_tuned('unload_dist', 'ifs_unload_dist',
                                     float(math.ceil(cleared + 10.)))
            if self._head_has_filament():
                raise IfsError("the toolhead holds filament; unload it first "
                               "(IFS_UNLOAD)", fault=False)
            speed = self.tuned['speed'] or self.load_speed
            first = chans[0]
            if do_speed:
                self.target_channel = first
                self._tune_note(.1, "slot %d: settling" % (first,))
                self._select(first)
                self._tune_run(first, self.load_speed)
                speed = self._tune_speed(first, (.1, .5))
                self._save_tuned('speed', 'ifs_speed', speed)
            if do_load:
                for i, chan in enumerate(chans):
                    self.target_channel = chan
                    self._tune_note(.5 + .35 * i / len(chans),
                                    "slot %d: measuring the load distance"
                                    % (chan,))
                    dist = self._tune_load(chan, speed, settle=not (
                        do_speed and chan == first))
                    self._save_tuned('load_dist', load_dist_var(chan),
                                     round(dist, 1))
            if do_tube and len(chans) >= 2:
                self.target_channel = chans[0]
                self._tune_note(.85, "tube test with slots %d and %d"
                                % (chans[0], chans[1]))
                self._save_tuned('tube_unload', 'ifs_tube_unload',
                                 self._tune_tube(chans[0], chans[1], speed))
            for chan in chans:
                self._release(chan)
            self._tune_note(1., "done: " + self._tune_summary())
        finally:
            self.tune_progress = None
    def _tune_summary(self):
        t = self.tuned
        dists = ["%d: %.0f mm" % (c, t['load_dist'][c - 1])
                 for c in self.channels
                 if t['load_dist'][c - 1]]
        return ("speed %s; load %s; unload %s; tube pull-back %s; "
                "flush %s" % (
            "%.0f mm/min" % t['speed'] if t['speed'] else "default",
            ", ".join(dists) or "default",
            "%.0f mm" % t['unload_dist'] if t['unload_dist'] else "default",
            "%.0f mm" % t['tube_unload'] if t['tube_unload'] else "default",
            "%.0f mm" % t['flush'] if t['flush'] else "default"))
    def _tune_channels(self, gcmd):
        """CHANNEL=, else every slot with filament in the IFS (fresh F13)."""
        if not self.is_mcu_mode and self.fd is None:
            raise gcmd.error("IFS: not connected")
        self._refuse_blocked(gcmd)
        self._refuse_tube_left(gcmd, 0)
        if self.head_sensor is None:
            raise gcmd.error("IFS tuning needs the toolhead sensor "
                             "(head_sensor in [ifs])")
        ps = self.printer.lookup_object('print_stats', None)
        if ps is not None and ps.get_status(self.reactor.monotonic()).get(
                'state') in ("printing", "paused"):
            raise gcmd.error("IFS tuning: not during a print")
        st = self._run(self._query_status, wait=False)
        loaded = self._mask(st.get('silk_state'))
        chan = gcmd.get_int('CHANNEL', 0, minval=0, maxval=self.channels[-1])
        if chan:
            if chan not in loaded:
                raise gcmd.error("IFS tuning: slot %d has no filament"
                                 % (chan,))
            return [chan]
        if not loaded:
            raise gcmd.error("IFS tuning: no filament in any slot")
        return loaded
    def _tune_cmd(self, gcmd, do_speed, do_load, do_unload, do_tube):
        chans = self._tune_channels(gcmd)
        if self.is_mcu_mode and (do_speed or do_tube):
            # See the note above _tune_note: no speed sweep, no tube test
            gcmd.respond_info(
                "IFS: on Klipper firmware the feed speed stays %.0f mm/min "
                "and the tube pull-back %.0f mm (no stall detection on the "
                "feeder to find their limits)" % (
                    self.tuned['speed'] or self.load_speed, self._tube_len()))
            do_speed = do_tube = False
            if not (do_load or do_unload):
                return
        if do_tube and len(chans) < 2:
            if gcmd.get_int('TUBE', 0):
                raise gcmd.error("IFS tuning: the tube test needs two slots "
                                 "with filament")
            do_tube = False
        unload = do_unload and self.channel \
            and self._head_has_filament() is not False
        restore = self._runout_off(always=True)
        try:
            if unload:
                # A real unload: cut and extruder move, so homed and hot.
                # Only for that part: feeding to the head sensor needs no
                # heat.
                home = self._require_homed(gcmd)
                self.tune_unloaded = self.channel
                self._with_heat(gcmd, (self.channel,), self._tune_all, chans,
                                False, False, True, False, op="tune",
                                target=self.channel, home=home)
            self._run(self._tune_all, chans, do_speed, do_load, False, do_tube,
                      op="tune", target=chans[0])
        finally:
            if restore is not None:
                restore()
        gcmd.respond_info("IFS tuning saved: " + self._tune_summary())
    cmd_IFS_TUNE_help = ("Tune swaps (QuickSwap-like): unload length, feed "
                         "speed, each slot's load distance; saved in "
                         "variables.cfg. [CHANNEL=] [SPEED=1] [LOAD=1] "
                         "[UNLOAD=1] [TUBE=0] [TEMP=] [HOME=1]")
    def cmd_IFS_TUNE(self, gcmd):
        self._tune_cmd(gcmd, gcmd.get_int('SPEED', 1), gcmd.get_int('LOAD', 1),
                       gcmd.get_int('UNLOAD', 1), gcmd.get_int('TUBE', 0))
    cmd_IFS_TUNE_SPEED_help = ("Find the fastest reliable IFS feed speed on "
                               "a slot: [CHANNEL=]")
    def cmd_IFS_TUNE_SPEED(self, gcmd):
        self._tune_cmd(gcmd, True, False, False, False)
    cmd_IFS_TUNE_LOAD_help = ("Measure each slot's distance to the toolhead "
                              "sensor: [CHANNEL=]")
    def cmd_IFS_TUNE_LOAD(self, gcmd):
        self._tune_cmd(gcmd, False, True, False, False)
    cmd_IFS_TUNE_UNLOAD_help = ("Measure the unload length (cuts and unloads "
                                "the loaded slot; with CHANNEL= and nothing "
                                "loaded, loads it first); TUBE=1 also tests "
                                "the tube pull-back with two slots")
    def cmd_IFS_TUNE_UNLOAD(self, gcmd):
        chan = gcmd.get_int('CHANNEL', 0, minval=0, maxval=self.channels[-1])
        tube = gcmd.get_int('TUBE', 0)
        if not self.channel or self._head_has_filament() is False:
            if not chan:
                raise gcmd.error("IFS_TUNE_UNLOAD: nothing loaded; give "
                                 "CHANNEL= to load a slot first")
            # Load it the normal way (purges), then measure its unload
            self._tool_change(gcmd, chan)
        if tube:
            self._tune_cmd(gcmd, False, False, True, True)
        else:
            self._tune_cmd(gcmd, False, False, True, False)
    cmd_IFS_SET_FLUSH_help = ("Save the flush length a colour change needs "
                              "(from IFS_PURGE_TEST): LENGTH=mm, or RESET=1")
    def cmd_IFS_SET_FLUSH(self, gcmd):
        if gcmd.get_int('RESET', 0):
            self._save_tuned('flush', 'ifs_flush', None)
            gcmd.respond_info("IFS: flush back to %.0f mm (flush_length), "
                              "rounds from the colours" % (self.flush_length,))
            return
        length = gcmd.get_float('LENGTH', minval=1., maxval=400.)
        self._save_tuned('flush', 'ifs_flush', round(length, 1))
        gcmd.respond_info("IFS: swaps purge one round: push %.0f mm, then "
                          "flush %.1f mm at %.0f mm/min" % (
                              self.push_length, length, self.flush_speed))
    cmd_IFS_TUNE_RESET_help = ("Forget the IFS_TUNE values (back to the "
                               "[ifs] defaults)")
    def cmd_IFS_TUNE_RESET(self, gcmd):
        for key in ('speed', 'unload_dist', 'tube_unload', 'flush'):
            self.tuned[key] = None
        # Load distances of the channels in use and of any other saved one
        sv = self.printer.lookup_object('save_variables', None)
        saved = sv.allVariables if sv is not None else {}
        dists = [load_dist_var(c) for c in range(1, MAX_CHANNELS + 1)
                 if c in self.channels or load_dist_var(c) in saved]
        self.tuned['load_dist'] = [None for c in range(MAX_CHANNELS)]
        for var in TUNE_VARS + tuple(dists):
            self._save_variable(var, None)
        gcmd.respond_info("IFS: tuning reset, swaps use the [ifs] values")
    cmd_HEAT_GUARD_help = ("Internal (IFS_PURGE_TEST): run MACRO= with the "
                           "other parameters; if it fails, nozzle and bed "
                           "heaters off, then the error")
    def cmd_HEAT_GUARD(self, gcmd):
        """A try/finally for a macro that heats (issue #131): Klipper's
        macros have none, an error ends them on the spot. The
        gcode:command_error event is no help: it fires for every failed
        command, also one inside that the caller caught and handled."""
        params = dict(gcmd.get_command_parameters())
        macro = params.pop('MACRO', '').strip().upper()
        if not macro:
            raise gcmd.error("_IFS_HEAT_GUARD: give MACRO=")
        script = " ".join([macro] + ["%s=%s" % (k, v)
                                     for k, v in sorted(params.items())])
        try:
            self.gcode.run_script_from_command(script)
        except Exception:
            try:
                self.gcode.run_script_from_command("M104 S0\nM140 S0")
                self.gcode.respond_info(
                    "IFS: %s stopped: nozzle and bed heaters off" % (macro,))
            except Exception as e:
                logging.warning("ifs: heaters off after %s failed: %s",
                                macro, e)
            raise
    # The RESUME check after a swap that failed in a print (issue #133)
    def _note_failed_swap(self, op, target):
        """A swap or load in a print failed (_run): RESUME waits for the
        slot it was loading."""
        if op not in ("swap", "load") or not target \
                or not self._print_holds_printer():
            return
        self.resume_needs = target
        logging.info("ifs: %s to slot %d failed in a print: RESUME waits "
                     "for slot %d in the toolhead", op, target, target)
    def _resume_clear(self, why):
        if self.resume_needs:
            logging.info("ifs: RESUME no longer waits for slot %d: %s",
                         self.resume_needs, why)
            self.resume_needs = 0
    cmd_RESUME_CHECK_help = ("Internal (_KILN_RESUME): refuse RESUME after a "
                             "failed colour change until its slot is "
                             "loaded, and with no filament in the toolhead; "
                             "FORCE=1 resumes anyway")
    def cmd_RESUME_CHECK(self, gcmd):
        need = self.resume_needs
        if need and self.channel == need and not self.cut_source:
            self._resume_clear("slot %d is loaded" % (need,))
            need = 0
        if not need:
            self._resume_check_head(gcmd)
            return
        if gcmd.get_int('FORCE', 0, minval=0, maxval=1):
            self._resume_clear("RESUME FORCE=1")
            self._trust_strand()
            gcmd.respond_info(
                "IFS: resuming with FORCE=1, although slot %d is not loaded"
                % (need,))
            return
        if self.channel:
            now = ("slot %d is still recorded in the toolhead, maybe already "
                   "cut" % (self.channel,))
        else:
            now = "no slot is recorded in the toolhead"
        raise gcmd.error(
            "RESUME refused: the colour change to slot %d failed, and %s. "
            "Load slot %d first (IFS_LOAD SLOT=%d), "
            "then RESUME. To resume anyway: RESUME FORCE=1"
            % (need, now, need, need))
    def _trust_strand(self):
        """RESUME FORCE=1: the user says the strand that is maybe cut
        reaches the nozzle. The next print still loads it again."""
        if self.cut_source:
            self.cut_source = ""
            self._drop_strand_move()
    def _resume_check_head(self, gcmd):
        """A paused print whose toolhead is empty for certain (a runout), or
        whose strand is maybe cut (an unload in the pause failed), would go
        on without filament. Not homed: nothing is printed yet, and IFS_LOAD
        would refuse too."""
        pr = self.printer.lookup_object('pause_resume', None)
        if (self.refill_busy or pr is None
                or not pr.get_status(self.reactor.monotonic())['is_paused']
                or not self._print_holds_printer() or not self._homed()
                or not (self.end_loose or self._head_empty()
                        or self.cut_source)):
            return
        cut = not (self.end_loose or self._head_empty())
        if gcmd.get_int('FORCE', 0, minval=0, maxval=1):
            self._trust_strand()
            gcmd.respond_info(
                "IFS: resuming with FORCE=1, although slot %d's filament may "
                "be cut" % (self.channel,) if cut else
                "IFS: resuming with FORCE=1, although the toolhead has no "
                "filament")
            return
        if cut:
            raise gcmd.error(
                "RESUME refused: the unload of slot %d failed, its filament "
                "may be cut and not reach the nozzle. Load it again first "
                "(IFS_LOAD SLOT=%d), then RESUME. To resume anyway: RESUME "
                "FORCE=1" % (self.channel, self.channel))
        slot = "slot %d" % (self.channel,) if self.channel else "a slot"
        raise gcmd.error(
            "RESUME refused: the toolhead has no filament. Load %s first "
            "(IFS_LOAD SLOT=%s; new filament into the "
            "slot before that if it ran out), then RESUME. To resume "
            "anyway: RESUME FORCE=1" % (slot, self.channel or "n"))

    def clock_to_print_time(self, clock):
        """For Klipper's motion_report: at a shutdown of [mcu ifs] it looks
        the board up by its short name, "ifs", and finds this object."""
        return self.printer.lookup_object('mcu ifs').clock_to_print_time(clock)

class IfsMaterials:
    """printer.ifs_materials: per-slot type, colour, temperature and the
    spool's details."""
    def __init__(self, ifs):
        self.ifs = ifs
    def get_status(self, eventtime):
        return self.ifs.materials_status()

def load_config(config):
    # enable: False when a plugin drives the IFS (plugin.json owns_ifs, its
    # plugin.cfg sets it; docs/plugin-api.md): no ifs object, no IFS_*
    # commands. The section's other options (templates in local.cfg, ...)
    # are accepted and unused.
    if not config.getboolean('enable', True):
        for option in config.get_prefix_options(''):
            config.get(option, None)
        return None
    return IFS(config)
