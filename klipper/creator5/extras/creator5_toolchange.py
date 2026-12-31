# Creator 5 tool change (docs/creator5/klipper.md, "Tool change"). DRAFT:
# run on a bench (all four tools, cold, X/Y homed), not yet in a print.
#
# The Creator 5 has four tools in four docks and one carriage with a small
# grip motor (docs/creator5/stock-klipper.md "The tool changer"). This
# module:
#
# - publishes what the dock and grip switches say, as `toolchanger` and
#   `tool T0`..`tool T3` objects shaped like klipper-toolchanger's (the
#   fields HelixScreen, Mainsail and Fluidd read: an interface fact, logged
#   in docs/borrowed.md), plus its own `creator5_toolchange` object;
# - provides SELECT_TOOL T=<n> and UNSELECT_TOOL (the T0-T3 macros in
#   toolchanger.cfg call SELECT_TOOL), and TOOLCHANGE_INFO (read only);
# - provides TOOLS_PID_CALIBRATE [TARGET=220] [TOOLS=0,1,2,3]: per tool,
#   pick it up, check it is on the carriage, PID_CALIBRATE it, heater off,
#   put it back hot; heaters off on any failure. Refused with dry_run
#   (it tunes each hotend on the carriage, so it needs real changes), in a
#   print, or
#   with TARGET above max_temp - 10. SAVE_CONFIG keeps the values.
# - provides TOOL_RECOVER: a tool left on the carriage with Z unhomed (a
#   restart; Z can't home with a tool on): the bed down (from the Z saved
#   at the last clean stop, else recover_lift blind: down is the safe way,
#   the nozzle moves away from the plate; always recover_min_lift at least
#   with Z unhomed), X/Y homed without safe_z_home's
#   hop, the tool put back, Z homed on the pin at safe_z_home's spot. It
#   runs with tool changes off or a dry run (recover: True, the default:
#   creator5.cfg loads this module on every Creator 5 for it). The saved Z:
#   last_z_file (default creator5_last_z.json next to the printer's
#   config): the bed's Z while homed, noted once a second, written at a
#   stop, read and removed at the next start.
# - answers Kiln's tool changer interface on `toolchanger` (mounted(),
#   explain()): which tool kiln_tools' KILN_TOOL_TEMP and
#   KILN_REQUIRE_TOOL mean (klipper/common/extras/kiln_tools.py);
# - provides TOOL_RECOVER_PROMPT [CLOSE=1]: with a tool on the carriage and
#   Z unhomed, outside a print, a dialog on the screen (Klipper's
#   action:prompt) that offers TOOL_RECOVER; the carriage moves only when
#   someone presses its button. Shown once the switches have reported
#   after a start, and by the G28 guard (probe-common.cfg) when it refuses.
#
# - provides TOOL_DOCK_LOOK T=<n> [GAP=20] [SPEED=5]: the empty carriage
#   goes in front of dock n and stops GAP mm short of it, for someone to
#   check that they line up; TOOL_DOCK_LOOK OUT=1 brings it back out;
# - provides TOOL_DOCK_SHIFT [X= Y=] [SAVE=1]: one correction added to every
#   dock position (save_variables dock_shift). The docks stay put, but the
#   home switches read differently once the carriage was taken off and put
#   back: every position moves by the same amount (creator5_carriage
#   measures it).
#
#   [creator5_toolchange]
#   #enable: False        # no change runs at all until True. auto: on once
#   #                     # this printer's docks and tools were checked
#   #                     # (below)
#   #dry_run: True        # log the planned moves instead of making them
#   #                     # (default False with enable: auto)
#   #recover: True        # TOOL_RECOVER, also with changes off or dry run
#   #dock_x: x0, x1, x2, x3  # carriage X at each tool in its dock (mm)
#   #dock_y: y0, y1, y2, y3  # carriage Y at each dock (mm)
#   #unit_macro: _KILN_UNIT  # where unset: unit.cfg's imported docks
#   #approach_x: 250      # X in front of the docks, free travel
#   #z_hop: 0             # lift before travelling (mm), capped below Z max
#   #travel_speed: 100    # mm/s; [kiln_travel]'s speed where there is one
#   #dock_speed: 20       # mm/s, into and out of a dock
#   #homed_axes: xyz      # axes that must be homed
#   (sensor, heater and grip motor names and the grip values: below)
#
# Every SELECT_TOOL and UNSELECT_TOOL refuses, before anything moves,
# unless: enable is True; the axes in homed_axes are homed; the dock and
# grip switches agree; the tool to pick is in its dock; the dock positions
# are set; the grip motor and its current reference exist
# (toolchanger.cfg). Hotends may be hot, docked or on the carriage; a change
# that fails once it has started turns every heater off.
# enable: auto (what creator5.cfg ships) needs no file edited: changes run
# once the factory's dock positions are there, lie where docks can be (in
# order from the door, about 50 mm apart, in line, inside
# [creator5_dock_zone]), and the guided run (creator5_carriage.py: the
# carriage measured on the bowl, a look at every dock, every tool picked up
# and put back once) has passed with these docks. It saves that as
# tools_checked, with the docks and their shift: other docks, and the
# changes are off until it has run again. Only the guided run itself changes
# tools before that. printer.creator5_toolchange why_off says what is missing.
# dry_run (the default) then logs the planned steps (console and
# klippy.log, and creator5_toolchange.last_plan) instead of running them.
# The tests never run a real change: tools/test_creator5_toolchange.py.
#
# The docks are per printer: stock calibrates them and keeps them in its
# extruder.json (x_check_pos..x_check_pos3, y_check_pos..y_check_pos3);
# ad5x-unit-cfg imports them into unit.cfg as the dock_x_t<n> and
# dock_y_t<n> variables of [gcode_macro _KILN_UNIT] (unit_macro), which
# this module reads where dock_x and dock_y aren't set here. Neither set: a
# change refuses (dock positions not set). The docks sit side by side along
# Y at the far end of X (about X 297, Y 56/105/155/205 on the first unit
# measured); the carriage comes and goes along X from approach_x, as stock
# does (docs/creator5/stock-klipper.md "Tool docks"). The grip motor's
# values are stock's (printer.motor.cfg, docs/creator5/stock-klipper.md):
# grip at current reference 0.25 with a 0.07 mm move at 0.25 mm/s (accel
# 1.5); release at 0.35 with a -0.1 mm move at 0.5 mm/s (accel 1.5) that
# stops on the endstop at the open end, then 0.05 (stock: after 1 s; ours
# after rest_delay, 0.2 s: the endstop has already said open, and the
# switch check after going out catches a tool still held). The order of
# the moves and what the switches say along the way are stock's, observed:
# pick up = X to approach_x, Y to the dock, in along X to the dock, grip
# (dock and grip switch both closed; the grip switch closes on arrival, before
# the grip moves), out along X to approach_x (the dock
# switch opens). With squeeze_move set, a second and slow squeeze follows
# the grip, still in the dock (squeeze_speed, squeeze_vref): the geared
# motor has far more torque slowly than at grip_speed, over 100 turns a
# second. Stock has one like it (MOTOR_GRAB2: 0.03 mm at 0.02 mm/s) and
# uses it to calibrate the docks. release_move then needs at least
# grip_move + squeeze_move and some to spare; it stops on the endstop, and
# one that never gets there is an error with the tool still in its dock.
# Put back = the same way in (the dock switch closes),
# release, out (the grip switch opens). Opening the grip before going in
# to pick up is our own, unobserved (the switches don't show it).
#
# The G-code offset follows the tool: every change ends with
# SET_GCODE_OFFSET (MOVE=0) to the tool's X/Y from tool alignment and its
# nozzle's height as Z (creator5_nozzle_floor.tool_offset), or to 0 with
# no tool or no measured height (the floor then refuses a first layer).
#
# Filament motion sensors (motion_sensors, one per tool): each counts its
# tool's filament against the one extruder motor, which turns for whichever
# tool is on the carriage. So only that tool's sensor is enabled: a pick-up
# ends by enabling it, a put-back starts by disabling it, and at start the
# sensors follow the carriage once its switches have reported. A docked
# tool's sensor would otherwise see the motor turn with no filament moving
# and report a runout. The filament switches (filament_t<n>) watch each
# tool's own filament, docked or not, and stay as they are.
#
# Our own code; no klipper-toolchanger, Reforge, OpenCreator or Flashforge
# code.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import json
import logging
import os

from . import kiln_multihead_change
from .kiln_multihead_change import CARRIAGE, DOCKED, IN_DOCK

# The docks' common correction (TOOL_DOCK_SHIFT): its saved name, and the
# most it may be (mm): more is a carriage put back wrong, not a shift
SHIFT_VAR = "dock_shift"
# enable: auto: the docks (x0-x3, y0-y3, shift x, y) the guided run passed
# with, and how far (mm) they may differ from today's
CHECKED_VAR = "tools_checked"
SAME_DOCK = 0.02
# Where docks can be: mm from one to the next, and out of line
DOCK_PITCH = (47., 53.)
DOCK_LINE = 2.
MAX_SHIFT = 2.


def shift_ok(value):
    """value as (x, y) when it is a usable dock shift, else None"""
    try:
        x, y = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    # (NaN passes no comparison)
    return (x, y) if abs(x) <= MAX_SHIFT and abs(y) <= MAX_SHIFT else None


class Creator5Toolchange(kiln_multihead_change.MultiheadChange):
    """The Creator 5's docks and grip motor; the change itself is
    kiln_multihead_change's (docs/multihead.md)"""
    NAME = "creator5_toolchange"
    MOTION_SENSORS = "motion_t0, motion_t1, motion_t2, motion_t3"

    def __init__(self, config):
        kiln_multihead_change.MultiheadChange.__init__(self, config)
        self.recover = config.getboolean('recover', True)
        self.dock_x = self._floats(config, 'dock_x', self.tools)
        self.dock_y = self._floats(config, 'dock_y', self.tools)
        if (self.dock_x is None) != (self.dock_y is None):
            raise config.error("creator5_toolchange: dock_x and dock_y go"
                               " together")
        self.unit_macro = config.get('unit_macro', '_KILN_UNIT')
        self.approach_x = config.getfloat('approach_x', 250., minval=0.,
                                          maxval=300.)
        self.extruder_motor = config.get('extruder_motor', 'extruder')
        self.grip_stepper = config.get('grip_stepper', 'gear_stepper')
        self.grip_vref_pin = config.get('grip_vref_pin', 'grip_motor_vref')
        # Grip motor, stock's printer.motor.cfg values (header)
        self.grip_vref = config.getfloat('grip_vref', 0.25, minval=0.,
                                         maxval=0.5)
        self.release_vref = config.getfloat('release_vref', 0.35, minval=0.,
                                            maxval=0.5)
        self.rest_vref = config.getfloat('rest_vref', 0.05, minval=0.,
                                         maxval=0.5)
        self.grip_move = config.getfloat('grip_move', 0.07, above=0.,
                                         maxval=0.2)
        self.grip_speed = config.getfloat('grip_speed', 0.25, above=0.)
        self.grip_accel = config.getfloat('grip_accel', 1.5, above=0.)
        # A second, slow squeeze after it (header); 0: none
        self.squeeze_move = config.getfloat('squeeze_move', 0., minval=0.,
                                            maxval=0.1)
        self.squeeze_speed = config.getfloat('squeeze_speed', 0.02, above=0.,
                                             maxval=self.grip_speed)
        self.squeeze_vref = config.getfloat('squeeze_vref', self.grip_vref,
                                            minval=0., maxval=0.35)
        self.release_move = config.getfloat('release_move', 0.1, above=0.,
                                            maxval=0.2)
        if self.squeeze_move and (self.release_move < self.grip_move
                                  + self.squeeze_move + .02):
            raise config.error("creator5_toolchange: release_move must be at"
                               " least 0.02 more than grip_move +"
                               " squeeze_move (%.3f)" % (
                                   self.grip_move + self.squeeze_move,))
        self.release_speed = config.getfloat('release_speed', 0.5, above=0.)
        self.release_accel = config.getfloat('release_accel', 1.5, above=0.)
        self.rest_delay = config.getfloat('rest_delay', .2, minval=0.,
                                          maxval=10.)
        # TOOL_RECOVER: the bed's Z at the last clean stop, kept in a file
        # from one Klipper start to the next
        self.recover_lift = config.getfloat('recover_lift', 10., above=0.,
                                            maxval=30.)
        self.recover_min_lift = config.getfloat('recover_min_lift', 2.,
                                                above=0.)
        self.recover_margin = config.getfloat('recover_margin', 1.,
                                              minval=0., maxval=10.)
        self.last_z_file = config.get('last_z_file', None)
        self.saved_z = None
        # The bed's Z while homed, noted once a second (in memory): the
        # value written at a stop, since RESTART turns the motors off (Z
        # unhomed) before Klipper stops
        self.homed_z = None
        self.z_timer = None
        # False while Klipper's Z is not the bed's: Z homing (its start
        # position is made up) and the lift before homing (counted from 0)
        self.z_valid = True
        self.home_hop = None    # [safe_z_home]'s own z_hop, once read
        self.homes_z = False    # a G28 that homes Z runs, Z not begun yet
        self.lifted = False     # its lift before homing has begun
        # The screen's TOOL_RECOVER dialog: shown by this module
        self.prompt_shown = False
        for event, handler in (("klippy:disconnect", self._save_z),
                               ("klippy:shutdown", self._save_z),
                               ("homing:home_rails_begin",
                                self._homing_begin),
                               ("homing:homing_move_begin",
                                self._homing_move_begin),
                               ("homing:home_axes", self._homing_done),
                               ("toolhead:set_position", self._position_set),
                               ("gcode:command_error", self._homing_failed)):
            self.printer.register_event_handler(event, handler)
        self.pid_results = {}
        # A dock shift being tried, not saved yet
        self.trial_shift = None
        self.register_commands("TOOL_DOCK_LOOK", "TOOL_DOCK_SHIFT",
                               "TOOLS_PID_CALIBRATE", "TOOL_RECOVER",
                               "TOOL_RECOVER_PROMPT")
        self.gcode.register_command("_KILN_Z_LIFT", self.cmd_LIFT,
                                    desc=self.cmd_LIFT_help)

    # enable: auto
    def read_enable(self, config):
        self.auto = config.get('enable', 'False').strip().lower() == 'auto'
        self.trying = False     # the guided run changes tools before the rest
        self._on = not self.auto and config.getboolean('enable', False)
        self.dry_run = config.getboolean('dry_run', not self.auto)

    @property
    def enable(self):
        return self._on if not self.auto else self.why_off() is None

    @enable.setter
    def enable(self, on):
        self._on = on

    def why_off(self):
        if not self.auto:
            return kiln_multihead_change.MultiheadChange.why_off(self)
        why = self.why_not_possible()
        if why is None and not self.trying and not self.tools_checked():
            why = ("the toolheads were not checked with these docks yet:"
                   " Calibration, Tool docks on the screen (CALIBRATE_TOOLS)")
        return None if why is None else "tool change is off: " + why

    def why_not_possible(self):
        """What the guided run can't put right, from the numbers alone; None:
        it can run"""
        docks = self.base_docks()
        if docks is None or not any(docks[0]):
            return ("this printer's factory calibration (its docks) was not"
                    " found")
        gaps = [b - a for a, b in zip(docks[1], docks[1][1:])]
        for n, gap in enumerate(gaps):
            if not DOCK_PITCH[0] <= gap <= DOCK_PITCH[1]:
                return ("T%d's and T%d's docks read %.1f mm apart in the"
                        " factory calibration, about 50 is right"
                        % (n, n + 1, gap))
        if max(docks[0]) - min(docks[0]) > DOCK_LINE:
            return ("the docks read %.1f mm out of line in the factory"
                    " calibration" % (max(docks[0]) - min(docks[0]),))
        return self.check_setup() or self.check_docks()

    def _checked_with(self):
        docks, shift = self.base_docks(), self.dock_shift()
        if docks is None or shift is None:
            return None
        return [round(v, 3) for v in list(docks[0]) + list(docks[1])
                + list(shift)]

    def tools_checked(self):
        """The guided run has passed with the docks as they are"""
        now = self._checked_with()
        sv = self.printer.lookup_object('save_variables', None)
        saved = None if sv is None else (sv.get_status(
            self.reactor.monotonic()).get('variables') or {}).get(CHECKED_VAR)
        try:
            return now is not None and len(saved) == len(now) and all(
                abs(float(a) - b) <= SAME_DOCK for a, b in zip(saved, now))
        except (TypeError, ValueError):
            return False

    def set_checked(self):
        """The guided run passed: with these docks changes run from now on"""
        now = self._checked_with()
        if now is not None and not self.tools_checked():
            self.gcode.run_script_from_command(
                "SAVE_VARIABLE VARIABLE=%s VALUE=[%s]"
                % (CHECKED_VAR, ",".join("%.3f" % (v,) for v in now)))

    # What kiln_multihead_change asks of a printer
    def check_setup(self):
        if self.printer.lookup_object('creator5_nozzle_floor', None) is None:
            return ("no [creator5_nozzle_floor] (creator5.cfg has it): a"
                    " tool's Z floor can't be kept")
        if self.printer.lookup_object('creator5_dock_zone', None) is None:
            return ("no [creator5_dock_zone] (creator5.cfg has it): other"
                    " moves can't be kept out of the docks")
        return None

    def check_docks(self):
        docks = self.docks()
        if self.dock_shift() is None:
            return ("the saved dock shift (%s) isn't two numbers within"
                    " +-%g mm: TOOL_DOCK_SHIFT X=0 Y=0 SAVE=1 clears it"
                    % (SHIFT_VAR, MAX_SHIFT))
        if docks is None:
            return ("dock positions not set (dock_x and dock_y here, or"
                    " dock_x_t0..dock_y_t3 in [gcode_macro %s] from"
                    " ad5x-unit-cfg)" % (self.unit_macro,))
        if self.approach_x > min(docks[0]) - 10.:
            return ("approach_x %.1f is not at least 10 mm in front of the"
                    " docks (X %.1f)" % (self.approach_x, min(docks[0])))
        why = self.printer.lookup_object('creator5_dock_zone').covers(docks)
        if why is not None:
            return why
        for name in ('manual_stepper ' + self.grip_stepper,
                     'output_pin ' + self.grip_vref_pin):
            if self.printer.lookup_object(name, None) is None:
                return "no [%s] (creator5.cfg has it)" % (name,)
        return None

    def dock_moves(self):
        # Only these moves may enter the docks' area ([creator5_dock_zone]
        # refuses every other move into it)
        return self.printer.lookup_object('creator5_dock_zone').tool_change()

    def in_lane(self, pos):
        return pos[0] <= self.approach_x

    def lane_return(self, pos):
        # Never back past approach_x (in front of the docks: a jog, a
        # failed change): there, the return stops at approach_x
        return min(pos[0], self.approach_x), pos[1]

    def tool_floor(self, n):
        floor = self.printer.lookup_object('creator5_nozzle_floor', None)
        return None if floor is None else floor.floor_for(n)

    def tool_offset(self, n):
        floor = self.printer.lookup_object('creator5_nozzle_floor', None)
        return None if floor is None else floor.tool_offset(n)

    def after_failure(self):
        self._rest_lock()

    def activate_steps(self, n):
        # One motor for all four tools
        shared = kiln_multihead_change.MultiheadChange
        return shared.activate_steps(self, n) + [
            ('gcode', "SYNC_EXTRUDER_MOTION EXTRUDER=%s MOTION_QUEUE=%s"
             % (self.extruder_motor, self.extruders[n]))]

    def get_status(self, eventtime):
        status = kiln_multihead_change.MultiheadChange.get_status(
            self, eventtime)
        status.update(pid_results=dict(self.pid_results),
                      why_off=self.why_off() or '',
                      dock_shift=list(self.dock_shift() or ()))
        return status

    def dock_shift(self):
        """(x, y) added to every dock; None when the saved one is unusable"""
        if self.trial_shift is not None:
            return self.trial_shift
        sv = self.printer.lookup_object('save_variables', None)
        saved = None
        if sv is not None:
            saved = (sv.get_status(self.reactor.monotonic())
                     .get('variables') or {}).get(SHIFT_VAR)
        return (0., 0.) if saved is None else shift_ok(saved)

    def docks(self):
        """([x0..x3], [y0..y3]) with the dock shift; None when not set, or
        with a saved shift that can't be right."""
        docks, shift = self.base_docks(), self.dock_shift()
        if docks is None or shift is None:
            return None
        return ([x + shift[0] for x in docks[0]],
                [y + shift[1] for y in docks[1]])

    def base_docks(self):
        """([x0..x3], [y0..y3]): this section's, else the unit macro's
        imported ones; None when neither has all four."""
        if self.dock_x is not None:
            return self.dock_x, self.dock_y
        macro = self.printer.lookup_object('gcode_macro ' + self.unit_macro,
                                           None)
        if macro is None:
            return None
        var = macro.get_status(self.reactor.monotonic())
        try:
            xs = [float(var['dock_x_t%d' % (n,)]) for n in range(self.tools)]
            ys = [float(var['dock_y_t%d' % (n,)]) for n in range(self.tools)]
        except (KeyError, TypeError, ValueError):
            return None
        return xs, ys

    # The plan: a list of steps, the same for a dry run and a real one
    def _pin(self, value):
        return ('gcode', "SET_PIN PIN=%s VALUE=%.2f"
                % (self.grip_vref_pin, value))

    def _release_steps(self):
        return [self._pin(self.release_vref),
                ('gcode', "MANUAL_STEPPER STEPPER=%s ENABLE=1 SET_POSITION=0"
                 " MOVE=%.3f SPEED=%.3f ACCEL=%.3f STOP_ON_ENDSTOP=home"
                 % (self.grip_stepper, -self.release_move,
                    self.release_speed, self.release_accel)),
                ('gcode', "G4 P%d" % (round(self.rest_delay * 1000.),)),
                self._pin(self.rest_vref)]

    def _grip_steps(self):
        return [self._pin(self.grip_vref),
                ('gcode', "MANUAL_STEPPER STEPPER=%s ENABLE=1 SET_POSITION=0"
                 " MOVE=%.3f SPEED=%.3f ACCEL=%.3f"
                 % (self.grip_stepper, self.grip_move, self.grip_speed,
                    self.grip_accel))] + self._squeeze_steps()

    def _rest_lock(self):
        """After a release that failed: its high current off (the tool is in
        its dock, nothing needs holding)"""
        try:
            pin = self.printer.lookup_object('output_pin '
                                             + self.grip_vref_pin)
            now = self.printer.get_reactor().monotonic()
            if abs(pin.get_status(now)['value'] - self.release_vref) < .005:
                self.gcode.run_script_from_command(self._pin(
                    self.rest_vref)[1])
        except Exception:
            logging.exception("creator5_toolchange: lock motor's rest"
                              " current not set")

    def _squeeze_steps(self):
        if not self.squeeze_move:
            return []
        steps = [('gcode', "MANUAL_STEPPER STEPPER=%s SET_POSITION=0"
                  " MOVE=%.3f SPEED=%.3f ACCEL=%.3f"
                  % (self.grip_stepper, self.squeeze_move,
                     self.squeeze_speed, self.grip_accel))]
        if self.squeeze_vref == self.grip_vref:
            return steps
        # Back to the grip's current once it is tight: the motor holds it
        return ([self._pin(self.squeeze_vref)] + steps
                + [self._pin(self.grip_vref)])

    def _to_dock(self, docks, n, lane=False):
        """In front of dock n: X first (out of the docks' way), then Y,
        then in along X. lane: the head is at X <= approach_x already, so
        one move (a diagonal, never past approach_x) reaches the lane"""
        ax, x, y = self.approach_x, docks[0][n], docks[1][n]
        travel = self._travel()
        steps = [] if lane else [('move', ax, None, None, travel)]
        return steps + [('move', ax, y, None, travel),
                        ('move', x, y, None, self.dock_speed)]

    def _out(self, docks, n):
        return ('move', self.approach_x, docks[1][n], None, self.dock_speed)

    def drop_steps(self, docks, n, lane=False):
        return ([('phase', 'dropping', n)] + self.sensor_off(n)
                + self._to_dock(docks, n, lane)
                + [('check', n, IN_DOCK)]
                + self._release_steps()
                + [self._out(docks, n), ('check', n, DOCKED)])

    def pick_steps(self, docks, n, released=False, lane=False):
        """released: the same plan's drop just opened the grip (its
        release stops on the open endstop), so it isn't opened again"""
        to_dock = self._to_dock(docks, n, lane)
        return ([('phase', 'picking', n)] + to_dock[:-1]
                + ([] if released else self._release_steps())
                + to_dock[-1:]
                + self._grip_steps()
                + [('check', n, IN_DOCK), self._out(docks, n),
                   ('check', n, CARRIAGE)]
                + self.activate_steps(n) + self.sensor_on(n))

    def _change_at(self, gcmd, *args, **kw):
        """_change, into and out of the docks at DOCK_SPEED= (mm/s, never
        faster than dock_speed) when given; SQUEEZE=0 without squeeze_move,
        to compare"""
        speed = gcmd.get_float('DOCK_SPEED', None, above=0.)
        usual = self.dock_speed
        if speed is not None:
            self.dock_speed = min(speed, usual)
        squeeze = self.squeeze_move
        if not gcmd.get_int('SQUEEZE', 1):
            self.squeeze_move = 0.
        try:
            self._change(gcmd, *args, **kw)
        finally:
            self.dock_speed, self.squeeze_move = usual, squeeze

    cmd_TOOL_DOCK_LOOK_help = ("The empty carriage slowly to GAP= mm short of"
                               " dock T=<0-3>, to check that they line up;"
                               " OUT=1: back out")

    def cmd_TOOL_DOCK_LOOK(self, gcmd):
        name = "TOOL_DOCK_LOOK"
        toolhead = self.printer.lookup_object('toolhead')
        speed = gcmd.get_float('SPEED', 5., above=0., maxval=20.)
        if gcmd.get_int('OUT', 0):
            # Straight out along -X, allowed whatever the switches say (a
            # few mm short of a dock the grip switch already sees the tool)
            homed = toolhead.get_status(self.reactor.monotonic())[
                'homed_axes']
            if 'x' in homed and 'y' in homed \
                    and toolhead.get_position()[0] > self.approach_x:
                self._run([('move', self.approach_x, None, None, speed)])
                toolhead.wait_moves()
                # The grip switch lets go of the tool it saw
                self.reactor.pause(self.reactor.monotonic()
                                   + self.check_delay)
            return
        n = self._tool_param(gcmd)
        gap = gcmd.get_float('GAP', 20., minval=3., maxval=40.)
        docks = self.docks()
        pos = toolhead.get_position()
        # In front of this very dock already (the look before, further
        # out): straight on, though the grip switch may see the tool
        there = (docks is not None and self.approach_x < pos[0]
                 <= docks[0][n] - gap + .001
                 and abs(pos[1] - docks[1][n]) < .01)
        why = None
        if not there:
            why = self._gate('xyz')
            if why is None and self.mounted() != -1:
                why = "every tool must be in its dock (%s)" % (
                    self.explain(),)
        if why is not None:
            raise gcmd.error("%s refused: %s" % (name, why))
        x, y = docks[0][n] - gap, docks[1][n]
        steps = []
        if not there:
            travel = min(self._travel(), 100.)
            if pos[2] < self.travel_z:
                steps.append(('move', None, None, self.travel_z, 10.))
            if pos[0] > self.approach_x:
                steps.append(('move', self.approach_x, None, None, speed))
            # The grip open, as before every pick-up
            steps += [('move', self.approach_x, y, None, travel)]
            steps += self._release_steps()
        self._run(steps + [('move', x, None, None, speed)])
        toolhead.wait_moves()

    cmd_TOOL_DOCK_SHIFT_help = ("One correction for every dock position:"
                                " X= Y= (mm), SAVE=1 keeps it")

    def cmd_TOOL_DOCK_SHIFT(self, gcmd):
        now = self.dock_shift() or (0., 0.)
        x = gcmd.get_float('X', None)
        y = gcmd.get_float('Y', None)
        if x is not None or y is not None:
            new = shift_ok((now[0] if x is None else x,
                            now[1] if y is None else y))
            if new is None:
                raise gcmd.error("TOOL_DOCK_SHIFT: X and Y within +-%g mm"
                                 % (MAX_SHIFT,))
            self.trial_shift = now = new
        if gcmd.get_int('SAVE', 0):
            self.gcode.run_script_from_command(
                "SAVE_VARIABLE VARIABLE=%s VALUE=[%.4f,%.4f]"
                % ((SHIFT_VAR,) + now))
            self.trial_shift = None
        gcmd.respond_info("Dock shift: X %+.3f Y %+.3f%s" % (
            now + (" (not saved)" if self.trial_shift is not None else "",)))

    # PID calibration of every hotend, each on the carriage
    cmd_TOOLS_PID_CALIBRATE_help = ("PID-tune each hotend on the carriage:"
                                    " TARGET=<C> (220) TOOLS=0,1,2,3")

    def _pid_tools(self, gcmd):
        text = gcmd.get('TOOLS', "0,1,2,3")
        try:
            tools = [int(t) for t in str(text).replace(' ', '').split(',')
                     if t != '']
        except ValueError:
            raise gcmd.error("TOOLS_PID_CALIBRATE: TOOLS=%r: tool numbers"
                             % (text,))
        if (not tools or len(set(tools)) != len(tools)
                or any(not 0 <= t < self.tools for t in tools)):
            raise gcmd.error("TOOLS_PID_CALIBRATE: TOOLS=%r: each of 0-%d"
                             " at most once" % (text, self.tools - 1))
        return tools

    def _pid_result(self, name):
        configfile = self.printer.lookup_object('configfile', None)
        if configfile is None:
            return None
        # PID_CALIBRATE sets pid_Kp, pid_Ki and pid_Kd (capital K)
        pending = {k.lower(): v for k, v in (configfile.get_status(
            self.reactor.monotonic()).get('save_config_pending_items', {})
            .get(name) or {}).items()}
        if 'pid_kp' not in pending:
            return None
        return {k: float(pending[k]) for k in ('pid_kp', 'pid_ki', 'pid_kd')}

    def cmd_TOOLS_PID_CALIBRATE(self, gcmd):
        what = "TOOLS_PID_CALIBRATE"
        target = gcmd.get_float('TARGET', 220.)
        tools = self._pid_tools(gcmd)
        # Each hotend is tuned on the carriage: real tool changes only
        if not self.enable or self.dry_run:
            raise gcmd.error("%s refused: needs [creator5_toolchange]"
                             " enable: True and dry_run: False (each hotend"
                             " is heated only on the carriage)" % (what,))
        stats = self.printer.lookup_object('print_stats', None)
        if stats is not None and stats.get_status(
                self.reactor.monotonic()).get('state') in ('printing',
                                                           'paused'):
            raise gcmd.error("%s refused: a print is running" % (what,))
        for n in tools:
            heater = self.printer.lookup_object(
                self.extruders[n]).get_heater()
            max_temp = getattr(heater, 'max_temp', None)
            if target < 100. or (max_temp is not None
                                 and target > max_temp - 10.):
                raise gcmd.error(
                    "%s refused: TARGET %.0f: 100 to %s C for %s" % (
                        what, target, "%.0f" % (max_temp - 10.,)
                        if max_temp is not None else "max_temp - 10",
                        self.extruders[n]))
        why = self._gate()
        if why is not None:
            raise gcmd.error("%s refused: %s" % (what, why))
        self.pid_results = {}
        try:
            for n in tools:
                name = self.extruders[n]
                self._change(gcmd, "SELECT_TOOL T=%d" % (n,), n)
                if self.tool_number() != n:
                    raise gcmd.error("T%d is not on the carriage (%d is)"
                                     % (n, self.tool_number()))
                self.phase = 'pid T%d' % (n,)
                gcmd.respond_info("%s: T%d (%s) to %.0f C"
                                  % (what, n, name, target))
                self.gcode.run_script_from_command(
                    "PID_CALIBRATE HEATER=%s TARGET=%.0f" % (name, target))
                self.gcode.run_script_from_command(
                    "SET_HEATER_TEMPERATURE HEATER=%s TARGET=0" % (name,))
                self.pid_results['T%d' % (n,)] = self._pid_result(name)
                self.phase = ''
                self._change(gcmd, "UNSELECT_TOOL", -1)
        except Exception:
            self.phase = ''
            try:
                self.gcode.run_script_from_command("TURN_OFF_HEATERS")
            except Exception:
                logging.exception("creator5_toolchange: heaters off failed")
            raise
        lines = ["%s done (SAVE_CONFIG keeps the values):" % (what,)]
        for n in tools:
            r = self.pid_results.get('T%d' % (n,))
            lines.append("T%d %s: %s" % (n, self.extruders[n], (
                "pid_Kp=%.3f pid_Ki=%.3f pid_Kd=%.3f" % (
                    r['pid_kp'], r['pid_ki'], r['pid_kd'])) if r
                else "no result"))
        gcmd.respond_info("\n".join(lines))


    # TOOL_RECOVER: a tool on the carriage with Z unhomed (a restart):
    # the bed down, X/Y homed, the tool put back, Z homed on the pin
    def _z_file(self):
        if self.last_z_file is not None:
            return self.last_z_file
        start_args = getattr(self.printer, 'get_start_args', dict)()
        cfg = start_args.get('config_file')
        if not cfg:
            return None
        return os.path.join(os.path.dirname(cfg), 'creator5_last_z.json')

    def _note_z(self, eventtime):
        # Kept when Z goes unhomed (RESTART turns the motors off before
        # Klipper stops): unhomed, the bed only goes down (safe_z_home's
        # hop) until Z homes again, so the kept value can only shorten
        # TOOL_RECOVER's first move against a blind one
        toolhead = self.printer.lookup_object('toolhead')
        if (self.z_valid and 'z' in
                toolhead.get_status(eventtime).get('homed_axes', '')):
            # Where the bed is now, not where a queued move will take it (an
            # emergency stop in a long move)
            report = self.printer.lookup_object('motion_report', None)
            pos = (report.get_status(eventtime).get('live_position')
                   if report is not None else None)
            self.homed_z = (pos or toolhead.get_position())[2]
        return eventtime + 1.

    def known_z(self):
        """Where the bed is with Z unhomed, as far as known: from this
        session, else from the last clean stop, else None"""
        return self.homed_z if self.homed_z is not None else self.saved_z

    # The lift before homing (the bed down, [safe_z_home]'s z_hop) with Z
    # unhomed: shorter when the bed is known to be near its bottom, so the
    # motor isn't run against the stop
    def lift_before_homing(self, zmax, hop):
        z = self.known_z()
        if z is None:
            return hop
        # recover_min_lift at least: the bed may have been moved by hand
        return min(hop, max(zmax - self.recover_margin - z,
                            self.recover_min_lift))

    cmd_LIFT_help = ("Before G28: shorten its lift when the bed is near its"
                     " bottom")

    def cmd_LIFT(self, gcmd):
        safe_z = self.printer.lookup_object('safe_z_home', None)
        if safe_z is None:
            return
        if self.home_hop is None:
            self.home_hop = safe_z.z_hop
        safe_z.z_hop = self.home_hop
        self.homes_z = bool(gcmd.get_int('HOMES_Z', 0))
        self.lifted = False
        toolhead = self.printer.lookup_object('toolhead')
        st = toolhead.get_status(self.reactor.monotonic())
        if 'z' in st.get('homed_axes', '') or not self.home_hop:
            return
        hop = self.lift_before_homing(st['axis_maximum'][2], self.home_hop)
        if hop < self.home_hop:
            gcmd.respond_info("G28: the bed was at Z %.0f, near the bottom:"
                              " lowering it %.1f mm instead of %.0f"
                              % (self.known_z(), hop, self.home_hop))
        self.z_valid = False
        safe_z.z_hop = hop

    def _lift_over(self, moved=True):
        """The lift, if there was one, is over: its height counts, and
        [safe_z_home] gets its own z_hop back for the lift after homing"""
        safe_z = self.printer.lookup_object('safe_z_home', None)
        if safe_z is not None and self.home_hop is not None:
            if moved and not self.z_valid:
                for name in ('homed_z', 'saved_z'):
                    z = getattr(self, name)
                    if z is not None:
                        setattr(self, name, z + safe_z.z_hop)
            safe_z.z_hop = self.home_hop
        self.z_valid = True
        self.lifted = False

    # Klipper's events: X and Y send home_rails_begin and _end; Z, homed
    # through the probe, sends neither (homing.py, _do_home_z_via_probe).
    # Its begin is its first probing move, its end home_axes, which every
    # homing sends when it has succeeded.
    def _homing_begin(self, homing_state, rails):
        self._lift_over()

    def _homing_move_begin(self, hmove):
        if not self.homes_z or not any(
                s.is_active_axis('z') for es in hmove.get_mcu_endstops()
                for s in es.get_steppers()):
            return      # X or Y, or a probe with Z homed (a mesh)
        self.homes_z = False
        self._lift_over()
        # Unknown until Z is homed: a homing that is stopped halfway
        # leaves the bed anywhere
        self.homed_z = self.saved_z = None
        self.z_valid = False

    def _homing_done(self, homing_state):
        if 2 in homing_state.get_axes():
            self.homes_z = False
            self.z_valid = True

    def _position_set(self):
        # [safe_z_home]'s lift starts by calling the bed's height 0
        if not self.z_valid:
            self.lifted = True

    def _homing_failed(self):
        # A G28 that was refused or stopped. Z stays homed only when it
        # didn't begin (then its position holds); unhomed, it isn't noted
        if self.homes_z or not self.z_valid:
            self.homes_z = False
            self._lift_over(moved=self.lifted)

    def _handle_ready(self):
        kiln_multihead_change.MultiheadChange._handle_ready(self)
        if self.z_timer is None:
            self.z_timer = self.reactor.register_timer(self._note_z,
                                                       self.reactor.NOW)
        # A tool left on the carriage: offer TOOL_RECOVER on the screen once
        # the switches have reported (as follow_carriage, a second later)
        self.reactor.register_timer(
            self._startup_prompt,
            self.reactor.monotonic() + self.sensor_delay + 1.)
        # Read once and remove: the file only stands for the stop just
        # before this start (a power cut writes none)
        path = self._z_file()
        self.saved_z = None
        if path is None:
            return
        try:
            with open(path) as f:
                z = float(json.load(f)['z'])
            self.saved_z = z
        except (OSError, ValueError, TypeError, KeyError):
            pass
        try:
            os.remove(path)
        except OSError:
            pass

    def _save_z(self):
        path = self._z_file()
        if path is None or self.homed_z is None:
            return
        try:
            with open(path, 'w') as f:
                json.dump({'z': self.homed_z}, f)
        except Exception:
            logging.exception("creator5_toolchange: saving Z failed")

    def recover_plan(self, zmax):
        """(z_from, z_to) for the bed's first move down, Z unhomed: from the
        saved Z when there is one (stopping recover_margin short of Z max,
        but always recover_min_lift at least: the saved Z may be stale,
        and the bed resting at the bottom only makes the motor skip),
        else recover_lift blind from wherever it is"""
        z = self.known_z()
        if z is None:
            return 0., self.recover_lift
        z_to = min(z + self.recover_lift, zmax - self.recover_margin)
        return z, max(z_to, z + self.recover_min_lift)

    # The screen's dialog for TOOL_RECOVER (Klipper's action:prompt, which
    # HelixScreen, Mainsail and Fluidd show). Nothing moves until someone
    # presses "Put it back".
    def _prompt_line(self, text):
        self.gcode.respond_raw("// action:%s" % (text,))

    def _prompt_end(self):
        if self.prompt_shown:
            self.prompt_shown = False
            self._prompt_line("prompt_end")

    def recover_prompt_reason(self, eventtime):
        """None when the dialog applies (a tool on the carriage, Z
        unhomed, no print, recovery on), else why not"""
        if not self.recover:
            return "tool recovery is off (recover: False)"
        if self.tool_number() < 0:
            return "no tool on the carriage"
        toolhead = self.printer.lookup_object('toolhead')
        if 'z' in toolhead.get_status(eventtime).get('homed_axes', ''):
            return "Z is homed"
        stats = self.printer.lookup_object('print_stats', None)
        if stats is not None and stats.get_status(eventtime).get(
                'state') in ('printing', 'paused'):
            return "a print is running"
        return None

    def show_recover_prompt(self, eventtime=None):
        """The dialog, when it applies; True when shown"""
        if eventtime is None:
            eventtime = self.reactor.monotonic()
        if self.recover_prompt_reason(eventtime) is not None:
            return False
        n = self.tool_number()
        for line in (
                "prompt_begin T%d is on the carriage" % (n,),
                "prompt_text Z can't home with a tool on the carriage: its"
                " nozzle sits below the probe pin.",
                "prompt_text Put it back: the bed goes down, X and Y home,"
                " T%d goes into its dock, then Z homes. Stay at the printer"
                " while it moves." % (n,),
                "prompt_footer_button Not now|TOOL_RECOVER_PROMPT CLOSE=1"
                "|secondary",
                "prompt_footer_button Put T%d back|TOOL_RECOVER|primary"
                % (n,),
                "prompt_show"):
            self._prompt_line(line)
        self.prompt_shown = True
        return True

    def _startup_prompt(self, eventtime):
        self.show_recover_prompt(eventtime)
        return self.reactor.NEVER

    cmd_TOOL_RECOVER_PROMPT_help = ("Offer TOOL_RECOVER on the screen when a"
                                    " tool is on the carriage with Z"
                                    " unhomed [CLOSE=1] [QUIET=1]")

    def cmd_TOOL_RECOVER_PROMPT(self, gcmd):
        if gcmd.get_int('CLOSE', 0):
            self.prompt_shown = False
            self._prompt_line("prompt_end")
            return
        why = self.recover_prompt_reason(self.reactor.monotonic())
        if why is not None:
            if not gcmd.get_int('QUIET', 0):
                gcmd.respond_info("TOOL_RECOVER_PROMPT: nothing to offer"
                                  " (%s)" % (why,))
            return
        self.show_recover_prompt()

    cmd_TOOL_RECOVER_help = ("Put back a tool left on the carriage with Z"
                             " unhomed: bed down, home X/Y, park, home Z")

    def cmd_TOOL_RECOVER(self, gcmd):
        what = "TOOL_RECOVER"
        toolhead = self.printer.lookup_object('toolhead')
        status = toolhead.get_status(self.reactor.monotonic())
        tool = self.tool_number()
        if tool == -1:
            gcmd.respond_info("%s: the carriage is empty; G28 homes as"
                              " usual" % (what,))
            return
        if not self.recover:
            raise gcmd.error("%s refused: [creator5_toolchange] recover:"
                             " False" % (what,))
        # The screen's dialog, when it was shown, is answered
        self._prompt_end()
        stats = self.printer.lookup_object('print_stats', None)
        if stats is not None and stats.get_status(
                self.reactor.monotonic()).get('state') in ('printing',
                                                           'paused'):
            raise gcmd.error("%s refused: a print is running" % (what,))
        # The same gate as UNSELECT_TOOL, before anything moves (homed
        # axes aside: this homes them)
        why = self._gate('', recovering=True)
        if why is not None:
            raise gcmd.error("%s refused: %s" % (what, why))
        szh = self.printer.lookup_object('safe_z_home', None)
        home = getattr(szh, 'prev_G28', None)
        if szh is None or home is None:
            raise gcmd.error("%s refused: needs [safe_z_home]"
                             " (probe-stock.cfg)" % (what,))
        kin = toolhead.get_kinematics()
        # 1. The bed down, always (down moves the plate away from the
        #    nozzle): Z unhomed as safe_z_home's hop, from the saved Z when
        #    there is one; Z homed from where it is
        if 'z' not in status.get('homed_axes', ''):
            z_from, z_to = self.recover_plan(status['axis_maximum'][2])
            gcmd.respond_info("%s: bed down %.1f mm (%s)" % (
                what, z_to - z_from, "from the saved Z %.2f" % (z_from,)
                if self.known_z() is not None else "blind: no saved Z"))
            pos = toolhead.get_position()
            pos[2] = z_from
            # Past position_max when the saved Z is near the bottom
            # (recover_min_lift): the limits are lifted for this move
            known, self.z_valid = self.known_z(), False
            toolhead.set_position(pos, homing_axes="z")
            limits = kin.limits[2] if hasattr(kin, 'limits') else None
            try:
                if limits is not None:
                    kin.limits[2] = (min(limits[0], z_from),
                                     max(limits[1], z_to))
                toolhead.manual_move([None, None, z_to], szh.z_hop_speed)
                toolhead.wait_moves()
            finally:
                if limits is not None:
                    kin.limits[2] = limits
                kin.clear_homing_state("z")
                self.homed_z = None if known is None else z_to
                self.saved_z = None
                self.z_valid = True
        else:
            # Z homed (a print stopped with its tool on): the bed down
            # recover_lift too, so X/Y homing doesn't drag the nozzle over
            # the plate or the part; recover_margin short of Z max
            z_now = toolhead.get_position()[2]
            z_to = min(z_now + self.recover_lift,
                       status['axis_maximum'][2] - self.recover_margin)
            if z_to > z_now:
                gcmd.respond_info("%s: bed down %.1f mm" % (what,
                                                            z_to - z_now))
                toolhead.manual_move([None, None, z_to], szh.z_hop_speed)
                toolhead.wait_moves()
        # 2. X and Y, without safe_z_home's own blind hop
        home(self.gcode.create_gcode_command("G28", "G28 X Y",
                                             {'X': '0', 'Y': '0'}))
        # 3. The tool back in its dock (X and Y homed are enough), no way
        #    back to the X/Y home corner: step 4 goes from the docks' lane
        #    to safe_z_home's spot (the carriage empty, X <= approach_x)
        self._change(gcmd, "UNSELECT_TOOL", -1, recovering=True, back=False)
        if self.tool_number() != -1:
            raise gcmd.error("%s: the carriage is not empty after the"
                             " park" % (what,))
        # 4. Z on the pin, with the carriage check and safe_z_home's spot
        #    and lift
        self.gcode.run_script_from_command(
            "_KILN_CARRIAGE_EMPTY CMD=%s" % (what,))
        toolhead.manual_move([szh.home_x_pos, szh.home_y_pos], szh.speed)
        self.homes_z = True
        home(self.gcode.create_gcode_command("G28", "G28 Z", {'Z': '0'}))
        if szh.z_hop:
            toolhead.manual_move([None, None, szh.z_hop], szh.z_hop_speed)
        toolhead.wait_moves()
        gcmd.respond_info("%s: T%d parked, X/Y/Z homed" % (what, tool))


def load_config(config):
    return Creator5Toolchange(config)
