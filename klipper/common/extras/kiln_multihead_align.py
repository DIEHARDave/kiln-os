# Measuring where every head's nozzle is, on a printer with several (tool
# changers, "multi-head"): the part that is the same whatever the sensor.
# docs/multihead.md explains it and how to add a printer.
#
# Each nozzle touches one round feature that doesn't move: down for its
# height, then sideways from several directions. A least-squares circle
# through the contacts gives the center as the toolhead sees it with that
# head on, and the centers' differences are the heads' offsets from T0.
# A printer with a probe that isn't a nozzle (the Creator 5's pin) measures
# it the same way (HAS_PROBE), which gives T0's height below it.
#
# A printer's own module subclasses MultiheadAlign and says where the
# feature is, what senses a touch, what must be true before one, and from
# where the sideways touches come. The sequence, the fit, the checks on it,
# the offsets, saving them and the commands are here:
#
#   TOOL_ALIGN_MEASURE TARGET=T0..T<n>[|PROBE]   one center
#   TOOL_ALIGN_RESULTS, TOOL_ALIGN_CLEAR
#   TOOL_ALIGN_SAVE [AXES=XY]   as each head's offset (store())
#
# Options here (a printer's module gives the defaults, DEFAULTS, and adds
# its own):
#   #enable: False       # no measurement moves anything until True
#   #safe_z              # Z to lower to above the feature (mm)
#   #z_search            # how far below safe_z a Z touch may go (mm)
#   #wall_z              # above the Z touch, where the sides are touched
#   #search_radius       # how far out a first-pass touch may go (mm); later
#                        # passes go to rim_radius + 0.6
#   #rim_radius          # where the feature's side meets a nozzle (mm)
#   #rim_tolerance: 0.3  # a fitted radius off by more is refused (mm)
#   #nozzle_tolerance: 0.1  # a nozzle's radius off the probe's by more is
#                        # refused: clean the tip (mm)
#   #points: 8           # sideways touches per circle, evenly around it
#   #passes: 2           # circles; each pass starts at the last center
#   #max_residual: 0.1   # worst contact's distance off the circle (mm)
#   #speed: 5            # touching speed (mm/s)
#   #travel_speed: 50    # moves between touches (mm/s)
#   #retract: 1.0        # back off after a touch (mm)
#
# Our own code (moved from the Creator 5's module); no Snapmaker,
# Flashforge, klipper-toolchanger or OpenCreator code.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import contextlib
import logging
import math

LATER_REACH = 0.6   # mm past rim_radius a later pass's touch may go
MIN_TRAVEL = 0.01   # mm a touch must travel before the contact closes
PROBE = "PROBE"


class FitError(Exception):
    pass


def fit_circle(points):
    """Least-squares circle through (x, y) points (Kasa's algebraic fit:
    x^2 + y^2 + D x + E y + F = 0). Returns (cx, cy, r, worst), worst the
    largest distance of a point off the circle."""
    n = len(points)
    if n < 3:
        raise FitError("a circle needs at least 3 contacts, got %d" % n)
    sx = sy = sxx = syy = sxy = sz = sxz = syz = 0.
    for x, y in points:
        z = x * x + y * y
        sx += x
        sy += y
        sxx += x * x
        syy += y * y
        sxy += x * y
        sz += z
        sxz += x * z
        syz += y * z
    # Normal equations for D, E, F
    a = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, float(n)]]
    b = [-sxz, -syz, -sz]
    d, e, f = _solve3(a, b)
    cx, cy = -d / 2., -e / 2.
    r2 = cx * cx + cy * cy - f
    if r2 <= 0.:
        raise FitError("the contacts don't lie on a circle")
    r = math.sqrt(r2)
    worst = max(abs(math.hypot(x - cx, y - cy) - r) for x, y in points)
    return cx, cy, r, worst


def _solve3(a, b):
    m = [row[:] + [v] for row, v in zip(a, b)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda i: abs(m[i][col]))
        if abs(m[piv][col]) < 1e-12:
            raise FitError("the contacts are on a line, not a circle")
        m[col], m[piv] = m[piv], m[col]
        for i in range(3):
            if i != col:
                k = m[i][col] / m[col][col]
                for j in range(col, 4):
                    m[i][j] -= k * m[col][j]
    return [m[i][3] / m[i][i] for i in range(3)]


def fit_circle_robust(points, max_residual, max_drop=1, min_points=5):
    """fit_circle, dropping the worst contact while the circle is off by
    more than max_residual, at most max_drop of them and never below
    min_points. Returns (cx, cy, r, worst, dropped)."""
    pts = list(points)
    dropped = []
    while True:
        cx, cy, r, worst = fit_circle(pts)
        if worst <= max_residual:
            return cx, cy, r, worst, dropped
        if len(dropped) >= max_drop or len(pts) <= min_points:
            raise FitError("the contacts are off the circle by %.3f mm"
                           " (at most %.3f)" % (worst, max_residual))
        i = max(range(len(pts)), key=lambda k: abs(
            math.hypot(pts[k][0] - cx, pts[k][1] - cy) - r))
        dropped.append(pts.pop(i))


def rim_targets(cx, cy, radius, points):
    """Where each rim touch heads: `points` directions evenly around."""
    return [(cx + radius * math.cos(2. * math.pi * i / points),
             cy + radius * math.sin(2. * math.pi * i / points))
            for i in range(points)]


def offsets(centers):
    """Offsets from measured centers ({target: (x, y, z)}): each nozzle's
    relative to T0, the probe's as a probe offset (T0 - probe)."""
    if "T0" not in centers:
        return {}
    x0, y0, z0 = centers["T0"]
    out = {}
    for t in sorted(centers):
        x, y, z = centers[t]
        if t == PROBE:
            out[t] = (x0 - x, y0 - y, z0 - z)
        elif t != "T0":
            out[t] = (x - x0, y - y0, z - z0)
    return out


class MultiheadAlign:
    """A printer's module: subclass, set NAME and DEFAULTS, and give at
    least nominal() and contact()."""
    NAME = "kiln_multihead_align"       # the config section
    TOOLS = 4
    HAS_PROBE = False       # a probe besides the nozzles is measured too
    STORE = "kiln_multihead_offsets"    # the section that keeps the offsets
    DEFAULTS = {}           # option: default, where this printer's differ
    # Words in the messages
    FEATURE = "target"      # what is touched
    PROBE_NAME = "probe"
    PROBE_WORDS = "the probe's"
    NO_HEIGHTS = " (no heights: T0's is not known)"

    # --- What a printer's module gives -------------------------------------
    def setup(self, config):
        """Read the printer's own options; with self.enable, make the
        sensor (called once, from __init__)"""

    def nominal(self, target):
        """(x, y) of the feature's center for this target, roughly"""
        raise NotImplementedError

    def contact(self):
        """The endstop (Klipper's mcu_endstop interface) that closes when
        self.target touches: one for all, or one per head"""
        raise NotImplementedError

    def contacts(self):
        """Every endstop contact() may return: each gets the X, Y and Z
        steppers, so that a touch stops them"""
        return [self.contact()]

    def arm(self, toolhead, what):
        """Before every touch: the sensor ready, and an error when it
        already reads closed"""
        if self.contact().query_endstop(toolhead.get_last_move_time()):
            raise self.gcode.error("TOOL_ALIGN_MEASURE: %s: the contact is"
                                   " closed before the touch" % (what,))

    def start_session(self):
        """Before a target's first touch (a sensor to start)"""

    def end_session(self):
        """After its last, also after an error"""

    def check_carriage(self, target):
        """An error unless the carriage holds what is measured"""
        if self.TOOLS == 1:
            return      # its only head, always on
        changer = self.printer.lookup_object('toolchanger', None)
        want = -1 if target == PROBE else int(target[1:])
        if changer is None or changer.mounted() != want:
            raise self.gcode.error(
                "TOOL_ALIGN_MEASURE %s: %s first (%s)" % (
                    target, "UNSELECT_TOOL" if want < 0
                    else "SELECT_TOOL T=%d" % (want,),
                    "no tool changer" if changer is None
                    else changer.explain()))

    def check_ready(self, toolhead, target):
        """An error when something else is missing (the build plate still
        on); nothing has moved yet"""

    def zone(self, cx, cy, radius):
        """A context in which the head may go lower than usual within
        radius of cx, cy"""
        return contextlib.nullcontext()

    def before_touches(self, gcmd, toolhead, target, cx, cy):
        """Over the feature at safe_z, before the first touch"""

    def lowest_z(self, target):
        """Where a Z touch gives up"""
        return self.safe_z - self.z_search

    def side_touches(self, cx, cy, reach, n):
        """[((x, y) to start from, (x, y) to head for)] of pass n (0, 1,
        ...): from the center outward, all around. Inside a cup or a ring
        this is all it takes; a feature touched from outside starts there"""
        return [((cx, cy), to)
                for to in rim_targets(cx, cy, reach, self.points)]

    def store(self):
        """What keeps the offsets: tool_offset(n), set_tool_offset(n, x=,
        y=, z=, what=), drop_ok(z), xy_offset_ok(x, y) and their limits
        (kiln_multihead_offsets)"""
        return self.printer.lookup_object(self.STORE, None)

    def t0_height(self, off, store):
        """T0's own height: below the probe where one was measured, else
        the saved one"""
        if PROBE in off:
            return off[PROBE][2]
        t0 = store.tool_offset(0)
        return t0[2] if t0 is not None else None

    def after_words(self):
        """Lines TOOL_ALIGN_RESULTS ends with"""
        return []

    # --- The shared part ---------------------------------------------------
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object('gcode')
        self.targets = tuple("T%d" % (n,) for n in range(self.TOOLS)) + (
            (PROBE,) if self.HAS_PROBE else ())
        d = dict(safe_z=6., z_search=9., wall_z=.6, search_radius=9.,
                 rim_radius=7., rim_tolerance=.3, nozzle_tolerance=.1,
                 max_residual=.1, speed=5., travel_speed=50., retract=1.)
        d.update(self.DEFAULTS)
        self.enable = config.getboolean('enable', False)
        for name in ('safe_z', 'z_search', 'wall_z', 'search_radius',
                     'rim_radius', 'rim_tolerance', 'nozzle_tolerance',
                     'max_residual', 'speed', 'travel_speed', 'retract'):
            setattr(self, name, config.getfloat(name, d[name], above=0.))
        self.points = config.getint('points', d.get('points', 8), minval=5)
        self.passes = config.getint('passes', d.get('passes', 2), minval=1)
        self.target = None      # what is being measured
        self.centers = {}
        self.radii = {}
        self.last = {}
        self.touched = {}       # the last pass's contacts, by target
        self.setup(config)
        if self.enable:
            self.printer.register_event_handler('klippy:mcu_identify',
                                                self._handle_mcu_identify)
        self.register_commands("TOOL_ALIGN_MEASURE", "TOOL_ALIGN_RESULTS",
                               "TOOL_ALIGN_SAVE", "TOOL_ALIGN_CLEAR")

    def register_commands(self, *names):
        """cmd_<name> and help_<name> as G-code commands"""
        for cmd in names:
            self.gcode.register_command(cmd, getattr(self, "cmd_" + cmd),
                                        desc=getattr(self, "help_" + cmd))

    def _handle_mcu_identify(self):
        # A side touch moves X and Y, a Z touch Z: every kinematic stepper
        # stops on the contact
        kin = self.printer.lookup_object('toolhead').get_kinematics()
        for endstop in self.contacts():
            for stepper in kin.get_steppers():
                endstop.add_stepper(stepper)

    def _check(self, toolhead, target):
        if not self.enable:
            raise self.gcode.error(
                "%s: enable is False; nothing moves" % (self.NAME,))
        homed = toolhead.get_status(
            self.printer.get_reactor().monotonic())['homed_axes']
        if any(a not in homed for a in "xyz"):
            raise self.gcode.error("TOOL_ALIGN_MEASURE: home X, Y and Z first")
        self.check_carriage(target)
        self.check_ready(toolhead, target)

    def _touch(self, toolhead, target, what):
        # Klipper's own "triggered prior to movement" check needs every
        # attached stepper to move, and a touch moves Z or X/Y, never all:
        # the contact must read open before the touch, and the touch must
        # travel before it closes
        self.arm(toolhead, what)
        start = toolhead.get_position()[:3]
        phoming = self.printer.lookup_object('homing')
        try:
            epos = phoming.probing_move(self.contact(), target, self.speed,
                                        check_movement=False)
        except self.printer.command_error as e:
            raise self.gcode.error("TOOL_ALIGN_MEASURE: %s: %s" % (what, e))
        travel = math.sqrt(sum((epos[i] - start[i]) ** 2 for i in range(3)))
        if travel < MIN_TRAVEL:
            raise self.gcode.error("TOOL_ALIGN_MEASURE: %s: the contact closed"
                                   " as the touch started" % (what,))
        return epos

    def _move(self, toolhead, xyz, speed):
        toolhead.manual_move(list(xyz), speed)

    def measure(self, gcmd, target):
        toolhead = self.printer.lookup_object('toolhead')
        self._check(toolhead, target)
        self.target = target
        cx, cy = self.nominal(target)
        # Travel at the bed's height (at least safe_z), then lower over the
        # feature
        if toolhead.get_position()[2] < self.safe_z:
            self._move(toolhead, [None, None, self.safe_z], self.travel_speed)
        self._move(toolhead, [cx, cy, None], self.travel_speed)
        self._move(toolhead, [None, None, self.safe_z], self.travel_speed)
        with self.zone(cx, cy, self.search_radius + 1.):
            self.before_touches(gcmd, toolhead, target, cx, cy)
            self.start_session()
            try:
                cx, cy, cz, circle = self._measure_center(
                    gcmd, toolhead, target, cx, cy)
            except self.printer.command_error:
                # Out of the feature before the zone closes; straight up is
                # always clear
                if not self.printer.is_shutdown():
                    try:
                        self._move(toolhead, [None, None, self.safe_z],
                                   self.travel_speed)
                    except self.printer.command_error as e:
                        logging.info("%s: no lift after the error: %s",
                                     self.NAME, e)
                raise
            finally:
                self.end_session()
        self.centers[target] = (cx, cy, cz)
        self.radii[target] = circle[0]
        self.last = {"target": target, "radius": circle[0],
                     "worst": circle[1], "dropped": circle[2]}
        gcmd.respond_info("%s: %s center %.3f, %.3f, Z %.3f"
                          % (target, self.FEATURE, cx, cy, cz))
        logging.info("%s: %s center %.4f %.4f %.4f", self.NAME, target,
                     cx, cy, cz)

    def _check_radius(self, target, r):
        """The rim's radius as this target met it: near rim_radius, and a
        nozzle's near the probe's from this session. Filament on a nozzle's
        tip touches the floor first and puts the rim touches higher up the
        wall: wider (seen on a Creator 5 Pro, 2026-12-11: T0 with ooze 7.42,
        clean nozzles and the pin 7.07-7.09)."""
        nozzle = target != PROBE
        if nozzle and PROBE in self.radii:
            ref, tol, what = (self.radii[PROBE], self.nozzle_tolerance,
                              self.PROBE_WORDS)
        else:
            ref, tol, what = self.rim_radius, self.rim_tolerance, "expected"
        if abs(r - ref) <= tol:
            return
        hint = ("clean the nozzle tip (heat it, wipe the filament off, let it"
                " cool) and measure again" if nozzle
                else "not the %s?" % (self.FEATURE,))
        raise self.gcode.error(
            "TOOL_ALIGN_MEASURE %s: the rim was met %.3f mm from the center,"
            " %s %.3f +/- %.2f: %s" % (target, r, what, ref, tol, hint))

    def _measure_center(self, gcmd, toolhead, target, cx, cy):
        z_low = self.lowest_z(target)
        circle = None
        self.touched.pop(target, None)
        for n in range(self.passes):
            ztouch = self._touch(toolhead, [cx, cy, z_low],
                                 "Z touch at %.2f, %.2f" % (cx, cy))[2]
            logging.info("%s: %s pass %d Z touch at %.4f, %.4f: %.4f",
                         self.NAME, target, n + 1, cx, cy, ztouch)
            wz = ztouch + self.wall_z
            self._move(toolhead, [None, None, wz], self.travel_speed)
            contacts = []
            # After the first pass the start is the fitted center: search
            # only a little past the rim, so a contact that never closes
            # pushes the feature little
            reach = (self.search_radius if n == 0 else
                     min(self.search_radius, self.rim_radius + LATER_REACH))
            for i, ((sx, sy), (tx, ty)) in enumerate(self.side_touches(
                    cx, cy, reach, n)):
                self._move(toolhead, [sx, sy, wz], self.travel_speed)
                epos = self._touch(toolhead, [tx, ty, wz],
                                   "rim touch %d" % (i + 1,))
                contacts.append((epos[0], epos[1]))
                logging.info("%s: %s pass %d rim %d toward %.3f, %.3f: %.4f,"
                             " %.4f", self.NAME, target, n + 1, i + 1, tx,
                             ty, epos[0], epos[1])
                # back off toward where it started before the next one
                dx, dy = sx - epos[0], sy - epos[1]
                d = math.hypot(dx, dy) or 1.
                self._move(toolhead, [epos[0] + dx / d * self.retract,
                                      epos[1] + dy / d * self.retract, wz],
                           self.speed)
            # Kept also when they don't make a circle: where they were off
            self.touched[target] = list(contacts)
            try:
                cx, cy, r, worst, dropped = fit_circle_robust(
                    contacts, self.max_residual)
            except FitError as e:
                raise self.gcode.error(
                    "TOOL_ALIGN_MEASURE %s: %s" % (target, e))
            self._check_radius(target, r)
            circle = (r, worst, len(dropped))
            gcmd.respond_info(
                "%s pass %d: center %.3f, %.3f, radius %.3f, worst contact"
                " %.3f mm off%s" % (target, n + 1, cx, cy, r, worst,
                                    (", %d dropped" % len(dropped))
                                    if dropped else ""))
            self._move(toolhead, [cx, cy, wz], self.travel_speed)
        cz = self._touch(toolhead, [cx, cy, z_low],
                         "final Z touch at %.2f, %.2f" % (cx, cy))[2]
        self._move(toolhead, [None, None, self.safe_z], self.travel_speed)
        return cx, cy, cz, circle

    help_TOOL_ALIGN_MEASURE = ("Measure the round target's center for the"
                               " head on the carriage (TARGET=T<n>) or the"
                               " probe (TARGET=PROBE)")

    def cmd_TOOL_ALIGN_MEASURE(self, gcmd):
        target = gcmd.get('TARGET').upper()
        if target not in self.targets:
            raise gcmd.error("TOOL_ALIGN_MEASURE: TARGET is one of %s"
                             % ", ".join(self.targets))
        self.measure(gcmd, target)

    def _save_xy(self, gcmd):
        """AXES=XY: each measured tool's X/Y from T0; the heights stay"""
        name = "TOOL_ALIGN_SAVE"
        store = self.store()
        new = {int(t[1]): v[:2] for t, v in offsets(self.centers).items()
               if t != PROBE}
        if store is None or not new:
            raise gcmd.error("%s AXES=XY: measure T0 and at least one other"
                             " tool first" % (name,))
        for n, (x, y) in sorted(new.items()):
            if not store.xy_offset_ok(x, y):
                raise gcmd.error("%s: T%d X %+.3f Y %+.3f outside +-%.1f mm,"
                                 " nothing saved" % (name, n, x, y,
                                                     store.xy_offset_max))
        new[0] = (0., 0.)       # the reference
        for n, (x, y) in sorted(new.items()):
            store.set_tool_offset(n, x=x, y=y, what=name)
        gcmd.respond_info("%s: X/Y saved: %s" % (name, "; ".join(
            "T%d X %+.3f Y %+.3f" % ((n,) + tuple(v))
            for n, v in sorted(new.items()))))

    help_TOOL_ALIGN_RESULTS = "The measured centers and the offsets"

    def cmd_TOOL_ALIGN_RESULTS(self, gcmd):
        if not self.centers:
            gcmd.respond_info("TOOL_ALIGN_RESULTS: nothing measured yet")
            return
        lines = ["%s: center %.3f, %.3f, Z %.3f" % ((t,) + self.centers[t])
                 for t in self.targets if t in self.centers]
        off = offsets(self.centers)
        for t in self.targets[1:self.TOOLS]:
            if t in off:
                lines.append("%s offset from T0: X %+.3f Y %+.3f Z %+.3f"
                             % ((t,) + off[t]))
        if PROBE in off:
            lines.append(self.PROBE_NAME + (
                ": x_offset %.3f y_offset %.3f; T0's"
                         " nozzle %.3f below it")
                         % off[PROBE])
        if "T0" not in self.centers:
            lines.append("(offsets need T0 measured)")
        lines += self.after_words()
        gcmd.respond_info("\n".join(lines))

    help_TOOL_ALIGN_SAVE = "Save the offsets"

    def cmd_TOOL_ALIGN_SAVE(self, gcmd):
        name = "TOOL_ALIGN_SAVE"
        if gcmd.get('AXES', 'XYZ').upper() == 'XY':
            self._save_xy(gcmd)
            return
        off = offsets(self.centers)
        if not off and self.TOOLS == 1 and "T0" in self.centers:
            gcmd.respond_info("%s: one head, no offsets to save" % (name,))
            return
        if not off:
            raise gcmd.error("%s: measure T0 and at least one other target"
                             " first" % (name,))
        if self.printer.lookup_object('save_variables', None) is None:
            raise gcmd.error("%s: needs [save_variables]" % (name,))
        store = self.store()
        if store is None or not hasattr(store, 'set_tool_offset'):
            raise gcmd.error("%s: needs [%s]" % (name, self.STORE))
        # One offset per tool: this sets X, Y and Z of each tool measured,
        # whole. T0 is the reference (X/Y 0, its height t0_height); the
        # other tools' heights are T0's plus their Z from T0
        t0_z = self.t0_height(off, store)
        new = {0: (0., 0., t0_z)}
        for n in range(1, self.TOOLS):
            t = "T%d" % (n,)
            if t in off:
                x, y, z = off[t]
                new[n] = (x, y, None if t0_z is None else t0_z + z)
        # Every value in range before anything is saved
        for n, (x, y, z) in sorted(new.items()):
            if z is not None and not store.drop_ok(z):
                raise gcmd.error("%s: T%d height Z %.3f outside %.1f..%.1f"
                                 " mm (not the %s?), nothing saved"
                                 % (name, n, z, store.min_drop,
                                    store.max_drop, self.FEATURE))
            if not store.xy_offset_ok(x, y):
                raise gcmd.error("%s: T%d X %+.3f Y %+.3f outside +-%.1f mm,"
                                 " nothing saved" % (name, n, x, y,
                                                     store.xy_offset_max))
        if PROBE in off:
            # The probe's own offset from T0 and T0's drop below it: a record
            # of the measurement (the probe's x_offset/y_offset)
            self.gcode.run_script_from_command(
                "SAVE_VARIABLE VARIABLE=tool_align_probe VALUE=[%s]"
                % ",".join("%.4f" % v for v in off[PROBE]))
        lines = []
        for n, (x, y, z) in sorted(new.items()):
            store.set_tool_offset(n, x=x, y=y, z=z, what=name)
            lines.append("T%d X %+.3f Y %+.3f%s" % (
                n, x, y, "" if z is None else " Z %.3f" % (z,)))
        gcmd.respond_info(
            "%s: saved as each tool's offset, replacing what any earlier"
            " calibration set: %s%s" % (
                name, "; ".join(lines), "" if t0_z is not None else
                self.NO_HEIGHTS))

    help_TOOL_ALIGN_CLEAR = "Forget this session's measurements"

    def clear(self):
        self.centers = {}
        self.radii = {}
        self.last = {}
        self.touched = {}

    def shift_heads(self, dx, dy):
        """The axes were homed again and the probe measured again, dx, dy from
        where it was: the heads measured before, by the same"""
        for t, (x, y, z) in self.centers.items():
            if t != PROBE:
                self.centers[t] = (x + dx, y + dy, z)

    def cmd_TOOL_ALIGN_CLEAR(self, gcmd):
        self.clear()
        gcmd.respond_info("TOOL_ALIGN_CLEAR: done")

    def get_status(self, eventtime):
        off = offsets(self.centers)
        return {"enabled": self.enable,
                "centers": {t: list(v) for t, v in self.centers.items()},
                "offsets": {t: list(v) for t, v in off.items()},
                "last": dict(self.last)}
