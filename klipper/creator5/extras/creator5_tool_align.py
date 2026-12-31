# Creator 5 tool alignment with the bowl (docs/creator5/klipper.md,
# "Tool alignment"; our unit's runs in docs/creator5/tool-alignment.md).
#
# Under the build plate of the Creator 5 (and the Pro) sits a bowl on an LC
# sensor that the level board reads: a touch on its rim raises the
# sensor's frequency (docs/creator5/tool-alignment.md). On Kiln's level
# board firmware the touch is creator5_rise_trigger's (the frequency
# counter and trigger_analog, armed before every touch at the rest value
# plus trigger_delta); on stock's firmware it is PD0, a virtual pin whose
# detector stock's firmware runs. Stock aligns its four nozzles
# and the probe pin on it: each one goes into the bowl and touches the rim
# from several directions, a circle through the contacts gives the bowl's
# center as the toolhead sees it, and the centers' differences are the
# offsets. This
# module does the same with Klipper's probing moves:
#
#   [creator5_tool_align]
#   #enable: False          # no measurement moves anything until True
#   #freqcount_mcu: levelboard  # Kiln's level board firmware: the rise
#   #freqcount_mode: frequency  # trigger (creator5_rise_trigger's options:
#   #trigger_delta: 2000        # trigger_delta, rest_time, ...)
#   #trigger_direction: either  # a sideways push lowers the frequency
#   #pin: ^!levelboard:PD0  # without freqcount_mcu: the contact pin
#                           # (stock's e_stop pin, stock's firmware only)
#   #bowl_x: 15.1           # nominal bowl center, a nozzle (mm)
#   #bowl_y: 213.6
#   #probe_bowl_x: 28.1     # nominal bowl center, the probe pin (mm)
#   #probe_bowl_y: 214.0
#   #safe_z: 6              # Z to lower to above the bowl (mm)
#   #z_search: 9            # how far below safe_z a Z touch may go (mm);
#                           # stock's log: nozzles touch at Z ~1.1, the pin
#                           # at ~-1.8, so the default reaches -3
#   #bowl_min_z: -3.5       # lowest Z over the bowl (below position_min)
#   #nozzle_z_min: 0.0      # a nozzle's Z touch searches no lower (mm):
#                           # stock's nozzles met the floor at Z 1.03-1.24,
#                           # and a nozzle hangs ~2.9 mm below the pin
#   #wall_z: 0.6            # above the Z touch, where the rim is touched (mm)
#   #search_radius: 9       # how far out a first-pass rim touch may go (mm);
#                           # later passes, from the fitted center, go to
#                           # rim_radius + 0.6
#   #rim_radius: 7.05       # where the rim meets a nozzle or the pin (mm)
#   #rim_tolerance: 0.3     # a fitted radius off by more is refused (mm)
#   #nozzle_tolerance: 0.1  # a nozzle's radius off the pin's (measured this
#                           # session) by more is refused: clean the tip (mm)
#   #points: 8              # rim touches per circle, evenly around it
#   #passes: 2              # circles; each pass starts at the last center
#   #max_residual: 0.1      # worst contact's distance off the circle (mm)
#   #speed: 5               # touching speed (mm/s)
#   #travel_speed: 50       # moves between touches (mm/s)
#   #retract: 1.0           # back off after a touch (mm)
#   #height_correction: 0   # added to every nozzle height TOOL_ALIGN_HEIGHT
#                           # gives (mm): the pin and a nozzle's tip meet the
#                           # cup's floor differently than a flat plate, so
#                           # the bowl reads a little low against the paper
#                           # test (0.075-0.11 on our unit)
#   #plate_check_z: -0.6    # the build plate check: how far below Z 0 the
#                           # probe pin probes over the bowl (mm)
#
# TOOL_ALIGN_MEASURE TARGET=T0|T1|T2|T3|PROBE measures the bowl's center for
# the nozzle on the carriage (or the probe pin), with the carriage already
# holding that tool: Z touch at the nominal center, the rim at `points`
# angles at wall_z above it, a least-squares circle (one contact at most
# dropped, the worst, when the circle is off by more than max_residual:
# one bad touch, not a bad circle), a final Z touch at the center.
# TOOL_ALIGN_RESULTS reports the centers and the offsets: each
# nozzle's X/Y/Z relative to T0's (a positive X means that nozzle sees the
# bowl further in X, so its G-code X offset is that much more), and the
# pin's X/Y relative to T0 as a probe offset (x_offset = T0 - pin) with
# T0's drop below the pin (T0's floor Z minus the pin's): where T0's
# nozzle meets the bed with Z homed on the pin (a paper test with T3 on
# our unit dragged at Z 3.05 against its bowl drop of 2.995).
# TOOL_ALIGN_SAVE saves them as each measured tool's one offset
# (creator5_nozzle_floor's tool_offset_t<n>: [x, y, z], z the nozzle's
# height, T0's from the pin's measurement): X, Y and Z, whole, replacing
# what any earlier calibration set. A paper test afterward
# (KILN_Z_OFFSET_CALIBRATE) replaces that tool's height, printed cylinders
# afterward its X/Y. The pin's own offset from T0 and T0's drop are kept as
# tool_align_probe.
# TOOL_ALIGN_CLEAR forgets this session's measurements. TOOL_ALIGN_QUERY
# reports the contact (open or closed).
#
# The build plate check: the plate covers the bowl, and Z homes on whatever
# is on the bed. Before the pin's bowl measurement, the pin itself (the
# printer's probe) probes straight down over the bowl's center, from safe_z
# to plate_check_z. The plate off, the bed's cutout is open there and the
# pin meets nothing that high; the plate on, its surface sits at about
# Z 0 and the pin triggers on it, which stops the measurement ("is the
# build plate still on?") with the pin pressed only by its trigger travel.
# A nozzle is measured only after the pin has passed the check since the
# last restart or TOOL_ALIGN_CLEAR: with the plate on, a nozzle would meet
# it about 3 mm above where its search stops.
#
# The bowl sits in a cutout of the bed, below its surface. The toolhead
# travels at its height (raised to safe_z first if lower), lowers to safe_z
# over the bowl, and only then opens creator5_nozzle_floor's bowl zone:
# inside search_radius + 1 mm of the nominal center, moves skip the nozzle
# floor and may go down to bowl_min_z; everywhere else the floor and
# position_min stay. The zone closes when the measurement ends or fails.
#
# Refused before anything moves unless: enable is True; X, Y and Z are
# homed; the carriage holds what is measured (PROBE: every tool in its
# dock; Tn: Tn on the carriage, the others in their docks, by the dock and
# grip switches); creator5_nozzle_floor is loaded; the contact reads open.
# A touch that finds nothing within its distance, a contact already
# closed before a touch moves, or a circle that stays off by more than
# max_residual is an error, and the measurement
# stops. Choosing a tool is the tool change's job (SELECT_TOOL); this module
# doesn't change tools, and applying the offsets after a change is the
# tool change's too (next).
#
# On our unit (2026-12-11, the pin, 3 runs) the rim contacts are off a
# circle in a fixed pattern, up to +/-0.055 mm: the two diagonals where only
# one CoreXY motor moves read 0.09 mm apart in diameter (one motor stopping
# later, or a slightly oval cup; stock's log has Y wider than X). Evenly
# spaced contacts still give the true center when all are kept, so
# max_residual (0.1) is above that pattern and drops only a bad touch.
# The centers repeated within 0.009 mm.
#
# The pin's nominal center is stock's measured one (stock's [probe] y_offset
# of -4 puts it 3.6 mm off, too far for search_radius). The defaults are
# stock's, from its Klipper log of the factory calibration
# on our unit (docs/creator5/tool-alignment.md): the rim touched 0.6 mm
# above the floor touch, the contacts 7.0-7.1 mm from the center for every
# nozzle and the pin, the centers at X 14.9-15.3, Y 213.3-213.9 (the pin at
# X 28.1), floor touches at Z 1.03-1.24 (the pin at -1.82). Stock touches
# +X, +Y, -X, -Y three times each and averages the opposite sides; the
# second pass corrects the chords a first, off-center pass measures short.
# Here the rim is touched at `points` angles and fitted as a circle, whose
# radius is checked against rim_radius. Stock's steps are from its app's
# strings and that log, not from its code. Our own
# code; no Flashforge, klipper-toolchanger or OpenCreator code.
#
# The sequence, the circle, the checks and the saving are shared with other
# printers: kiln_multihead_align (docs/multihead.md). Here is what only the
# Creator 5 has: the bowl, its sensor, the probe pin, the plate check and
# the nozzle's height from floor touches alone.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import math

from . import kiln_multihead_align
from .kiln_multihead_align import (  # noqa: F401 (the tests use them)
    FitError, fit_circle, fit_circle_robust, offsets, rim_targets)

# mm the floor touches of one TOOL_ALIGN_HEIGHT may differ by
MAX_FLOOR_SPREAD = 0.04
# Plastic on a nozzle (plastic()): a side that met the rim this much (mm)
# earlier than the pin did there, or the whole rim met this much farther out.
# On our unit (2026-12-31, 17 circles) clean nozzles stayed within 0.044 and
# 0.045, dirty ones read 0.079 to 0.106 on a side, and 0.092 and 0.102 all
# around with a film on the tip
EARLY_SIDE = 0.06
EARLY_ALL = 0.07


def off_circle(points):
    """How far each contact lies outside the circle through them all, and
    the circle's radius"""
    cx, cy, r, _ = fit_circle(points)
    return [math.hypot(x - cx, y - cy) - r for x, y in points], r


def _make_rise(config):
    # Imported here: only Kiln's level board firmware needs it
    from .creator5_rise_trigger import RiseTrigger
    return RiseTrigger(config, "bowl", direction='either')


class Creator5ToolAlign(kiln_multihead_align.MultiheadAlign):
    NAME = "creator5_tool_align"
    HAS_PROBE = True
    STORE = "creator5_nozzle_floor"
    DEFAULTS = {'safe_z': 6., 'z_search': 9., 'wall_z': .6,
                'search_radius': 9., 'rim_radius': 7.05}
    FEATURE = "bowl"
    PROBE_NAME = "probe pin"
    PROBE_WORDS = "the pin's"
    NO_HEIGHTS = " (no heights: measure the pin, TARGET=PROBE, for them)"

    def setup(self, config):
        self.bowl = (config.getfloat('bowl_x', 15.1),
                     config.getfloat('bowl_y', 213.6))
        self.probe_bowl = (config.getfloat('probe_bowl_x', 28.1),
                           config.getfloat('probe_bowl_y', 214.0))
        # The factory's own measurement of the bowl by the pin, when that
        # macro has it (station_x, station_y): where the pin's search starts
        self.probe_bowl_macro = config.get('probe_bowl_macro', None)
        self.bowl_min_z = config.getfloat('bowl_min_z', -3.5)
        self.nozzle_z_min = config.getfloat('nozzle_z_min', 0.)
        self.plate_check_z = config.getfloat('plate_check_z', -0.6,
                                             maxval=-0.1)
        self.height_correction = config.getfloat('height_correction', 0.,
                                                 minval=-.3, maxval=.3)
        self.plate_off = False
        self.heights = {}
        self.endstop = None
        self.rise = None
        if self.enable:
            if config.get('freqcount_mcu', None) is not None:
                self.rise = self.endstop = _make_rise(config)
            else:
                ppins = self.printer.lookup_object('pins')
                self.endstop = ppins.setup_pin(
                    'endstop', config.get('pin', '^!levelboard:PD0'))
        self.register_commands("TOOL_ALIGN_QUERY", "TOOL_ALIGN_HEIGHT")

    # What kiln_multihead_align asks of a printer
    def nominal(self, target):
        if target != "PROBE":
            return self.bowl
        macro = None if self.probe_bowl_macro is None else \
            self.printer.lookup_object('gcode_macro '
                                       + self.probe_bowl_macro, None)
        if macro is not None:
            var = macro.get_status(0.)
            try:
                at = float(var['station_x']), float(var['station_y'])
            except (KeyError, TypeError, ValueError):
                return self.probe_bowl
            # Zero: not imported. Far off: not a bowl's place
            if all(abs(u - v) <= 3. for u, v in zip(at, self.probe_bowl)):
                return at
        return self.probe_bowl

    def contact(self):
        return self.endstop

    def arm(self, toolhead, what):
        if self.rise is None:
            kiln_multihead_align.MultiheadAlign.arm(self, toolhead, what)
        else:
            # Rest measured with the toolhead still; refused while the
            # rim still reads pressed
            self.rise.arm("TOOL_ALIGN_MEASURE: %s" % (what,))

    def start_session(self):
        if self.rise is not None:
            self.rise.start_session()

    def end_session(self):
        if self.rise is not None:
            self.rise.end_session()

    def zone(self, cx, cy, radius):
        floor = self.printer.lookup_object('creator5_nozzle_floor')
        return floor.bowl_zone(cx, cy, radius, self.bowl_min_z)

    def before_touches(self, gcmd, toolhead, target, cx, cy):
        if target == "PROBE":
            self._plate_check(gcmd, toolhead, cx, cy)

    def lowest_z(self, target):
        z_low = max(self.safe_z - self.z_search, self.bowl_min_z)
        return z_low if target == "PROBE" else max(z_low, self.nozzle_z_min)

    def after_words(self):
        return ["The bowl is measured with the build plate off: home Z"
                " again once the plate is back on"]

    def _switch(self, kind, n):
        obj = self.printer.lookup_object('gcode_button %s_t%d' % (kind, n),
                                         None)
        if obj is None:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE: no [gcode_button %s_t%d]" % (kind, n))
        return obj.get_status().get('state') == 'PRESSED'

    def check_carriage(self, target):
        """PROBE: every tool docked; Tn: Tn on the carriage, the rest
        docked"""
        want = None if target == "PROBE" else int(target[1])
        for n in range(self.TOOLS):
            dock, grip = self._switch('dock', n), self._switch('grip', n)
            if n == want:
                if not grip or dock:
                    raise self.gcode.error(
                        "TOOL_ALIGN_MEASURE %s: T%d isn't on the carriage"
                        " (SELECT_TOOL T=%d first)" % (target, n, n))
            elif grip or not dock:
                raise self.gcode.error(
                    "TOOL_ALIGN_MEASURE %s: T%d must be in its dock%s"
                    % (target, n, " (the pin is measured with the carriage"
                       " empty)" if want is None else ""))

    def check_ready(self, toolhead, target):
        if target == "PROBE" and getattr(self.printer.lookup_object(
                'probe', None), 'mcu_probe', None) is None:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE PROBE: no probe pin to check that the"
                " build plate is off")
        if target != "PROBE" and not self.plate_off:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE %s: measure TARGET=PROBE first: it"
                " checks that the build plate is off" % (target,))
        if self.printer.lookup_object('creator5_nozzle_floor', None) is None:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE: needs [creator5_nozzle_floor]")
        # The rise trigger checks before every touch (arm)
        if self.rise is None and self._contact_closed(toolhead):
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE: the bowl's contact is closed before"
                " anything moved (something touching the rim?)")

    def _contact_closed(self, toolhead):
        return bool(self.endstop.query_endstop(toolhead.get_last_move_time()))

    def _plate_check(self, gcmd, toolhead, cx, cy):
        """The pin probes down over the bowl to plate_check_z: a trigger
        means something covers the bowl (the build plate)"""
        self.plate_off = False
        probe = self.printer.lookup_object('probe', None)
        mcu_probe = getattr(probe, 'mcu_probe', None)
        if mcu_probe is None:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE PROBE: no probe pin to check that the"
                " build plate is off")
        speed = probe.get_probe_params()['probe_speed']
        rise = getattr(mcu_probe, 'rise', None)
        if rise is not None:
            rise.start_session()
        triggered = None
        try:
            if rise is not None:
                rise.arm("TOOL_ALIGN_MEASURE PROBE: build plate check")
            phoming = self.printer.lookup_object('homing')
            try:
                triggered = phoming.probing_move(
                    mcu_probe, [cx, cy, self.plate_check_z], speed,
                    check_movement=False)[2]
            except self.printer.command_error as e:
                if "No trigger" not in str(e):
                    raise
        finally:
            if rise is not None:
                rise.end_session()
        self._move(toolhead, [None, None, self.safe_z], self.travel_speed)
        if triggered is not None:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE PROBE: the probe pin met something at"
                " Z %.2f over the bowl, where the bed should be open: is the"
                " build plate still on? Take it off (and anything else on"
                " the bed), then start again" % (triggered,))
        self.plate_off = True
        gcmd.respond_info("Build plate check: the bowl is open (the pin met"
                          " nothing down to Z %.1f)" % (self.plate_check_z,))

    help_TOOL_ALIGN_HEIGHT = ("Only the height of the nozzle on the carriage"
                              " (TARGET=T0..T3): SAMPLES= touches of the"
                              " bowl's floor, after TARGET=PROBE's"
                              " measurement")

    def cmd_TOOL_ALIGN_HEIGHT(self, gcmd):
        """The nozzle's drop below the pin from floor touches alone: no
        sideways push on the bowl, whose rim reads nozzles unevenly"""
        name = "TOOL_ALIGN_HEIGHT"
        target = gcmd.get('TARGET').upper()
        samples = gcmd.get_int('SAMPLES', 3, minval=1, maxval=9)
        if target not in self.targets or target == "PROBE":
            raise gcmd.error("%s: TARGET is one of T0..T3" % (name,))
        toolhead = self.printer.lookup_object('toolhead')
        self._check(toolhead, target)
        self.target = target
        if "PROBE" not in self.centers:
            raise gcmd.error("%s: TOOL_ALIGN_MEASURE TARGET=PROBE first"
                             % (name,))
        # Over the center: the pin's, as far over as the nominal centers are
        # apart (the same wherever the carriage homes), and the tool's own
        # place from an earlier bowl run
        px, py, pz = self.centers["PROBE"]
        cx = px + self.bowl[0] - self.probe_bowl[0]
        cy = py + self.bowl[1] - self.probe_bowl[1]
        sv = self.printer.lookup_object('save_variables', None)
        if sv is not None:
            rel = (sv.get_status(None).get('variables') or {}).get(
                'tool_align_t%d' % (int(target[1]),))
            if (isinstance(rel, (list, tuple)) and len(rel) == 3
                    and all(isinstance(v, (int, float)) and abs(v) < 1.
                            for v in rel[:2])):
                cx, cy = cx + rel[0], cy + rel[1]
        z_low = max(self.safe_z - self.z_search, self.bowl_min_z,
                    self.nozzle_z_min)
        if toolhead.get_position()[2] < self.safe_z:
            self._move(toolhead, [None, None, self.safe_z], self.travel_speed)
        self._move(toolhead, [cx, cy, None], self.travel_speed)
        self._move(toolhead, [None, None, self.safe_z], self.travel_speed)
        floor = self.printer.lookup_object('creator5_nozzle_floor')
        found = []
        with floor.bowl_zone(cx, cy, 2., self.bowl_min_z):
            if self.rise is not None:
                self.rise.start_session()
            try:
                for i in range(samples):
                    z = self._touch(toolhead, [cx, cy, z_low],
                                    "%s floor touch %d" % (target, i + 1))[2]
                    found.append(z)
                    self._move(toolhead, [None, None, z + self.retract],
                               self.speed)
            finally:
                try:
                    if not self.printer.is_shutdown():
                        self._move(toolhead, [None, None, self.safe_z],
                                   self.travel_speed)
                finally:
                    if self.rise is not None:
                        self.rise.end_session()
        spread = max(found) - min(found)
        logging.info("creator5_tool_align: %s floor at %.3f, %.3f: %s", target,
                     cx, cy, ", ".join("%.4f" % z for z in found))
        if spread > MAX_FLOOR_SPREAD:
            raise gcmd.error("%s %s: the touches differ by %.3f mm (at most"
                             " %.2f): filament on the tip?"
                             % (name, target, spread, MAX_FLOOR_SPREAD))
        drop = (sorted(found)[len(found) // 2] - pz
                + self.height_correction)
        self.heights[target] = drop
        gcmd.respond_info("%s: nozzle %.3f below the pin (%d touches within"
                          " %.3f mm)" % (target, drop, samples, spread))

    def _save_heights(self, gcmd):
        """AXES=Z: the heights TOOL_ALIGN_HEIGHT found; X/Y stay"""
        name = "TOOL_ALIGN_SAVE"
        floor = self.printer.lookup_object('creator5_nozzle_floor', None)
        if floor is None or not self.heights:
            raise gcmd.error("%s AXES=Z: no height measured (TOOL_ALIGN_"
                             "HEIGHT)" % (name,))
        new = {int(t[1]): z for t, z in self.heights.items()}
        for n, z in sorted(new.items()):
            if not floor.drop_ok(z):
                raise gcmd.error("%s: T%d height Z %.3f outside %.1f..%.1f mm,"
                                 " nothing saved" % (name, n, z,
                                                     floor.min_drop,
                                                     floor.max_drop))
        for n, z in sorted(new.items()):
            floor.set_tool_offset(n, z=z, what=name)
        gcmd.respond_info("%s: heights saved: %s" % (name, ", ".join(
            "T%d %.3f" % v for v in sorted(new.items()))))

    def cmd_TOOL_ALIGN_SAVE(self, gcmd):
        if gcmd.get('AXES', 'XYZ').upper() == 'Z':
            self._save_heights(gcmd)
            return
        kiln_multihead_align.MultiheadAlign.cmd_TOOL_ALIGN_SAVE(self, gcmd)

    help_TOOL_ALIGN_QUERY = "Report the bowl's contact (open or closed)"

    def cmd_TOOL_ALIGN_QUERY(self, gcmd):
        if self.endstop is None:
            raise gcmd.error("creator5_tool_align: enable is False")
        if self.rise is not None:
            self.rise.start_session()
            try:
                now = self.rise.rest_value()
            finally:
                self.rise.end_session()
            trig = self.rise.describe_trigger()
            gcmd.respond_info("bowl: %.0f Hz now%s" % (
                now, "" if trig is None else ", %s (trigger %s)"
                % ("closed" if self.rise.is_pressed(now) else "open", trig)))
            return
        toolhead = self.printer.lookup_object('toolhead')
        gcmd.respond_info("bowl contact: %s" % (
            "closed" if self._contact_closed(toolhead) else "open"))

    def clear(self):
        kiln_multihead_align.MultiheadAlign.clear(self)
        self.plate_off = False
        self.heights = {}

    def plastic(self, target):
        """Where something sticks out on a nozzle, from its last touches on
        the rim against the pin's on the same rim (which isn't quite round):
        {'sides': mm per touch, the first toward +X, on around by +Y, 0 for a
        side that is fine; 'around': the rim met too far out everywhere}, or
        None where nothing stands out. A lump on one side also moves the
        circle's center, so the side across may read early too"""
        mine, pin = (self.touched.get(t) for t in (target, "PROBE"))
        if not mine or not pin or len(mine) != len(pin):
            return None
        try:
            (mine, r), (pin, r_pin) = off_circle(mine), off_circle(pin)
        except FitError:
            return None
        early = [p - m for m, p in zip(mine, pin)]
        sides = [round(e, 3) if e >= EARLY_SIDE else 0. for e in early]
        around = r - r_pin >= EARLY_ALL
        if not around and not any(sides):
            return None
        return {'sides': sides, 'around': around}

    def get_status(self, eventtime):
        status = kiln_multihead_align.MultiheadAlign.get_status(
            self, eventtime)
        status["heights"] = dict(self.heights)
        if self.rise is not None:
            status.update(self.rise.get_status())
        return status


def load_config(config):
    return Creator5ToolAlign(config)
