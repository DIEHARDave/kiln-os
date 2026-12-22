# Creator 5: the tool docks' area, for the tool change only
#
# The four tool docks sit side by side along Y at the far end of X (about
# X 297, Y 56-205). Klipper's axis limits are one box that includes them,
# so without this any move inside the box is accepted: a slicer's, the
# console's, a screen jog's or a macro's can drive the head into a docked
# tool. Here every toolhead move is checked before it is queued (as
# creator5_nozzle_floor checks Z): a move whose path enters the docks' area
# is refused with Klipper's "Move out of range" error, unless the tool
# change runs it (creator5_toolchange's plan, which TOOL_RECOVER's park
# also runs). The path counts, not only the end: X 250 Y 10 to X 262 Y 250
# cuts across the docked tools and is refused too.
#
#   [creator5_dock_zone]
#   #keep_out:
#   #  256, -10, 400, 255
#   #  276, 240, 400, 270
#       # the area: boxes, one per line, x_min, y_min, x_max, y_max
#       # (toolhead mm); a point inside any of them is in it. Edges are
#       # outside, so the purge spot (X 274, Y 255) and the docks' lane at
#       # X 250 stay reachable. Past X 256 a moving head clips a docked
#       # nozzle (OpenCreator's note); at X 274 Y 250 the held tool is 1
#       # mm or less from the docked T3's +Y latch handle (checked on the
#       # printer 2026-12-22), so the box ends 5 mm past that. The docks are
#       # identical, so the docked T0 reaches at most as far toward the
#       # front (to about Y 12), with the dock wall's front step beyond
#       # it: the first box runs past Y's position_min (-5); nothing of
#       # Kiln's goes there. The second is the corner behind the purge
#       # spot: the wall steps forward past T3, and a held tool reaches it
#       # past about X 276 (stock purged at X 273-275); it starts below Y
#       # 255 so the two overlap and no edge runs between them. The same
#       # boxes as [kiln_nozzle_wipe] keep_out (print.cfg).
#   #exit_speed: 20
#       # mm/s: the one move allowed from inside the area outside a tool
#       # change, straight out along -X (Y unchanged), as the tool change
#       # leaves a dock, held to this speed (a head left in a dock after a
#       # failed change)
#
# Also refused, the axes' positions unknown to this check: a Y move with X
# unhomed (the head may be in a dock), and an X move into X > x_min with Y
# unhomed. Homing: X homes along -X toward X 0, straight out of a dock, as
# the tool change leaves one; its first move starts from a made-up X past
# the axis's end (Klipper's), the one move the area lets through for it. Y
# homes along -Y, down the row of docks: G28 Y without X is refused before
# anything moves (no Z hop, motors stay on, the position kept) with X
# unhomed or the head past x_min; G28 X Y and plain G28 home X first. A G28
# that reaches homing some other way is refused when Y's homing starts,
# and Klipper turns the motors off then, as after any failed G28. The X
# homing move runs at the rail's homing_speed (40 mm/s), not exit_speed:
# the head's place is unknown then, and a head left in a dock is empty
# (the tool change puts a tool back before it gives up). Moves without X
# or Y travel are not checked (Z: creator5_nozzle_floor's).
#
# Not checked: FORCE_MOVE (it drives one stepper past the toolhead's
# checks) and SET_KINEMATIC_POSITION (it sets the position the area is
# checked against, without moving): both are for someone at the printer.
#
# A tool change refuses to start without this section, or when a dock
# lies outside the area (creator5_toolchange's gate, covers()).
#
# Status (printer.creator5_dock_zone): keep_out, tool_change (a tool
# change's moves are running), refused (count since start), last_refused.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging

EPS = 0.000001
DEFAULT_KEEP_OUT = "256, -10, 400, 255\n276, 240, 400, 270"


def _in_box(p, b):
    return (b[0] + EPS < p[0] < b[2] - EPS
            and b[1] + EPS < p[1] < b[3] - EPS)


def _clip(p0, p1, box):
    """True when the segment p0-p1 (x, y) has a point strictly inside box
    (x_min, y_min, x_max, y_max). Liang-Barsky on the box shrunk by EPS, so
    a path along an edge or ending on one stays outside."""
    x0, y0, x1, y1 = (box[0] + EPS, box[1] + EPS, box[2] - EPS,
                      box[3] - EPS)
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    t0, t1 = 0., 1.
    for p, q in ((-dx, p0[0] - x0), (dx, x1 - p0[0]),
                 (-dy, p0[1] - y0), (dy, y1 - p0[1])):
        if p == 0.:
            if q < 0.:
                return False
            continue
        t = q / p
        if p < 0.:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t0 <= t1


class DockZone:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.boxes = []
        for line in config.get('keep_out', DEFAULT_KEEP_OUT).splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                box = tuple(float(v) for v in line.split(','))
            except ValueError:
                box = ()
            if len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
                raise config.error(
                    "creator5_dock_zone: keep_out '%s' is not x_min, y_min,"
                    " x_max, y_max with min < max (one box per line)"
                    % (line,))
            self.boxes.append(box)
        if not self.boxes:
            raise config.error("creator5_dock_zone: keep_out has no box")
        self.boxes = tuple(self.boxes)
        # The area's front edge along X: the docks' lane, G28 Y and the
        # Y-unhomed rule keep to it
        self.x_min = min(b[0] for b in self.boxes)
        self.x_front = self.x_min + EPS
        self.exit_speed = config.getfloat('exit_speed', 20., above=0.,
                                          maxval=100.)
        self.depth = 0          # tool change moves running (nested)
        self.homing = False     # Klipper's home_rails running
        self.refused = 0
        self.last_refused = ''
        self.kin = None
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        self.printer.register_event_handler("homing:home_rails_begin",
                                            self._home_begin)
        self.printer.register_event_handler("homing:home_rails_end",
                                            self._home_end)
        # A failed G28 sends no home_rails_end; Klipper turns the motors
        # off then
        self.printer.register_event_handler("stepper_enable:motor_off",
                                            self._home_end)

    def _handle_connect(self):
        kin = self.printer.lookup_object('toolhead').get_kinematics()
        if not hasattr(kin, 'limits'):
            raise self.printer.config_error(
                "creator5_dock_zone: kinematics without axis limits")
        tc = self.printer.lookup_object('creator5_toolchange', None)
        lane = getattr(tc, 'approach_x', None)
        if lane is not None and lane > self.x_min + EPS:
            raise self.printer.config_error(
                "creator5_dock_zone: [creator5_toolchange] approach_x %.1f"
                " is inside the docks' area (keep_out x_min %.1f): the"
                " docks' lane must be in front of it" % (lane, self.x_min))
        self.kin = kin
        # X's travel end: a homing move's made-up start lies past it
        rails = getattr(kin, 'rails', None)
        self.x_end = (rails[0].get_range()[1] if rails
                      else kin.limits[0][1])
        self._orig_check_move = kin.check_move
        kin.check_move = self._check_move
        # Outermost G28 (after safe_z_home's, Kiln's macros): G28 Y is
        # checked before anything moves
        gcode = self.printer.lookup_object('gcode')
        self._prev_G28 = gcode.register_command('G28', None)
        if self._prev_G28 is not None:
            gcode.register_command('G28', self._cmd_G28)

    def _cmd_G28(self, gcmd):
        axes = [a for a in 'XYZ' if gcmd.get(a, None) is not None]
        if 'Y' in axes and 'X' not in axes:
            why = self._why_not_home_y()
            if why is not None:
                self._refuse_homing(why)
        self._prev_G28(gcmd)

    def _why_not_home_y(self):
        if not self._homed(0):
            return ("G28 Y waits for X to be homed (the head may be in a"
                    " tool dock): G28 X first")
        x = self.printer.lookup_object('toolhead').get_position()[0]
        if x > self.x_min + EPS:
            return ("G28 Y with the head at X %.3f, past X %g: Y homes"
                    " along the tool docks. Move to X %g or less first (from"
                    " a dock: straight along -X)" % (x, self.x_min,
                                                     self.x_min))
        return None

    def _home_begin(self, homing_state=None, rails=(), *args):
        names = [r.get_name() for r in rails]
        if 'stepper_y' in names and self.kin is not None:
            why = self._why_not_home_y()
            if why is not None:
                self._refuse_homing(why)
        self.homing = True

    def _home_end(self, *args):
        self.homing = False

    def _refuse_homing(self, why):
        self.refused += 1
        self.last_refused = why
        logging.info("creator5_dock_zone: refused homing: %s", why)
        raise self.printer.command_error("Homing refused: %s" % (why,))

    # The tool change's moves: creator5_toolchange runs its plan inside
    def tool_change(self):
        zone = self

        class Allow:
            def __enter__(self):
                zone.depth += 1

            def __exit__(self, *exc):
                zone.depth = max(0, zone.depth - 1)
                return False
        return Allow()

    def inside(self, x, y):
        return any(_in_box((x, y), b) for b in self.boxes)

    def describe(self):
        return "; ".join("X %g to %g, Y %g to %g" % (b[0], b[2], b[1], b[3])
                         for b in self.boxes)

    def covers(self, docks):
        """None when every dock (xs, ys) is inside the area, else why not"""
        xs, ys = docks
        for n, (x, y) in enumerate(zip(xs, ys)):
            if not self.inside(x, y):
                return ("T%d's dock (X %.1f, Y %.1f) is outside"
                        " [creator5_dock_zone] keep_out (%s)"
                        % (n, x, y, self.describe()))
        return None

    def _homed(self, axis):
        low, high = self.kin.limits[axis]
        return low <= high

    def _refuse(self, move, why):
        self.refused += 1
        self.last_refused = why
        logging.info("creator5_dock_zone: refused %s -> %s: %s",
                     tuple(round(v, 3) for v in move.start_pos[:2]),
                     tuple(round(v, 3) for v in move.end_pos[:2]), why)
        raise move.move_error("Move out of range: %s" % (why,))

    def _check(self, move):
        p0, p1 = move.start_pos, move.end_pos
        # Fast path, most print moves: both ends at or before the area's
        # front edge, X and Y homed. Every box starts at x_min or later and
        # edges are outside, so such a path cannot enter one
        if p0[0] <= self.x_front and p1[0] <= self.x_front:
            lim = self.kin.limits
            if lim[0][0] <= lim[0][1] and lim[1][0] <= lim[1][1]:
                return
        if self.depth:
            return
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        if abs(dx) < EPS and abs(dy) < EPS:
            return                      # Z/E only
        if (self.homing and abs(dy) < EPS and dx < 0.
                and p0[0] > self.x_end + EPS):
            return      # X homing's first move, from its made-up start
        x_homed, y_homed = self._homed(0), self._homed(1)
        if not x_homed:
            if abs(dy) >= EPS:
                self._refuse(move, "Y moves wait for X to be homed (the"
                             " head may be in a tool dock)")
            return                      # Klipper refuses the X move itself
        if not y_homed:
            if abs(dx) >= EPS and max(p0[0], p1[0]) > self.x_min + EPS:
                self._refuse(move, "X %.3f with Y unhomed: past X %g are"
                             " the tool docks" % (p1[0], self.x_min))
            return
        if not any(_clip(p0, p1, b) for b in self.boxes):
            return
        if (self.inside(p0[0], p0[1]) and abs(dy) < EPS and dx < 0.
                and not any(_clip(p0, p1, b) for b in self.boxes
                            if not _in_box(p0, b))):
            # Straight out of a dock along X, slowly; through no box the
            # head did not start in
            move.limit_speed(self.exit_speed, move.accel)
            return
        self._refuse(move, "X %.3f Y %.3f to X %.3f Y %.3f enters the tool"
                     " docks' area (%s); only a tool change goes there"
                     % (p0[0], p0[1], p1[0], p1[1], self.describe()))

    def _check_move(self, move):
        self._check(move)
        self._orig_check_move(move)

    def get_status(self, eventtime=None):
        return {'keep_out': [list(b) for b in self.boxes],
                'tool_change': self.depth > 0,
                'refused': self.refused,
                'last_refused': self.last_refused}


def load_config(config):
    return DockZone(config)
