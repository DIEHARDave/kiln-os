# [creator5_carriage]: the setup step after the carriage was off the printer
#
# X and Y home on switches the carriage moves with, so a carriage taken off
# and put back homes a little elsewhere: every position on the frame, the
# tool docks first of all, reads shifted by the same amount. This step finds
# that amount before anything goes near a docked tool, and walks through the
# rest on the screen (CALIBRATE_TOOLS, or the setup wizard's step), one
# question at a time:
#
#  1. every docked tool looked over: no filament on it;
#  2. the carriage looked over by hand, motors off;
#  3. the build plate off;
#  4. X and Y home, Z on the bare bed, then the probe pin measures the
#     alignment bowl (measure_gcode). The bowl sits on the frame as the
#     docks do: its center now, less `reference`, is the shift;
#  5. the shift shown, and used for the docks (TOOL_DOCK_SHIFT, a trial);
#  6. at each dock the empty carriage stops short of it, slowly, at each of
#     `looks`, and someone checks that they line up. The first stop comes
#     before the carriage's fork, which reaches about 30 mm ahead, gets to
#     the docked tool; the ones between only at the first dock;
#     The shift is saved;
#  7. each tool picked up and put back once, slowly;
#  8. the plate back on, Z homed on it;
#  9. on to the tools' own offsets ([kiln_tool_offsets]' paper test and
#     printed test), or stop there.
#
# Anything that fails, a "no" or Abort: from a look (6) the carriage comes
# straight out of the dock and the trial shift is dropped. A pick-up that
# failed (7) leaves everything where it is, as any tool change does: a tool
# may be half held. The shift stays saved then, so TOOL_RECOVER finds the
# dock after a restart too. Z counts as not homed while the plate is off (it
# was homed on the bare bed).
#
#   [creator5_carriage]
#   #reference: x, y      # the bowl's center by the pin when the docks were
#                         # last right (mm); default the unit's stock
#                         # calibration (_KILN_UNIT station_x, station_y),
#                         # measured together with its docks
#   #home_y: 214          # X homes again from this Y before the bowl: X's
#                         # switch reads a little differently along Y, so a
#                         # comparison needs the same place (the reference's)
#   #max_shift: 1.4       # more than this (mm) is a carriage put back
#                         # wrong: stop (the pin still meets the bowl's rim
#                         # from that far off)
#   #looks: 38, 20, 5     # mm short of a dock, furthest first
#   #look_speed: 5        # mm/s toward a dock
#   #dock_speed: 10       # mm/s into and out of the docks, first pick-ups
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import math

TOOLS = 4

INSPECT = (
    "Look at T%d in its dock, from the front and from below. There must be no"
    " filament on the nozzle's tip or sides, and no strand or blob where the"
    " carriage takes hold of it.",
    "Pull loose strands off by hand. The hotends are cold; don't push the"
    " tool's side lever in (it cuts the filament).")
HANDS = (
    "The motors are off. Move the carriage slowly by hand, left and right,"
    " then front and back, but keep away from the tools on the right.",
    "It should glide without catching. No cable or tube is pinched, nothing"
    " is loose, and nothing lies on the bed.")
PLATE_OFF = (
    "Take the build plate off. The printer measures the bowl underneath it"
    " with the carriage's probe pin.",
    "Nothing else may lie on the bed. Next the printer homes and moves:"
    " keep your hands out.")
PLATE_ON = (
    "Put the build plate back on, flat and in its place.",
    "Z homes on it next.")


class Creator5Carriage:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reference = config.getfloatlist('reference', None, count=2)
        self.unit_macro = config.get('unit_macro', '_KILN_UNIT')
        self.home_y = config.getfloat('home_y', 214., minval=0., maxval=250.)
        self.max_shift = config.getfloat('max_shift', 1.4, above=0.,
                                         maxval=2.)
        self.looks = config.getfloatlist('looks', (38., 20., 5.))
        if (list(self.looks) != sorted(set(self.looks), reverse=True)
                or not self.looks or self.looks[-1] < 3.
                or not 32. <= self.looks[0] <= 40.):
            raise config.error("creator5_carriage: looks: mm short of a dock,"
                               " furthest first, from 32-40 down to 3 or"
                               " more")
        self.look_speed = config.getfloat('look_speed', 5., above=0.,
                                          maxval=20.)
        self.dock_speed = config.getfloat('dock_speed', 10., above=0.,
                                          maxval=20.)
        self.measure_gcode = config.get('measure_gcode',
                                        'TOOL_ALIGN_MEASURE TARGET=PROBE')
        self.pick_gcode = config.get(
            'pick_gcode', 'SELECT_TOOL T={tool} RETURN=0 DOCK_SPEED={speed}')
        self.drop_gcode = config.get(
            'drop_gcode', '_KILN_UNSELECT_TOOL_BASE RETURN=0'
                          ' DOCK_SPEED={speed}')
        self.setup = None
        self.plate_off = self.looking = False
        self.last = None
        self.printer.register_event_handler('klippy:connect',
                                            self._handle_connect)

    def _handle_connect(self):
        setup = self.printer.lookup_object('kiln_setup', None)
        if setup is not None and setup.register_step(
                "carriage", "Carriage refitted", self._step,
                after=("tool_offsets", "filament", "shaper"),
                available=self._available, kiln=True):
            self.setup = setup

    def _enabled(self, name):
        obj = self.printer.lookup_object(name, None)
        if obj is None:
            return False
        now = self.printer.get_reactor().monotonic()
        return bool(obj.get_status(now).get('enabled'))

    def _available(self):
        return (self._enabled('creator5_tool_align')
                and self._enabled('creator5_toolchange')
                and self._reference() is not None)

    def _reference(self):
        if self.reference is not None:
            return tuple(self.reference)
        macro = self.printer.lookup_object('gcode_macro ' + self.unit_macro,
                                           None)
        if macro is None:
            return None
        var = macro.get_status(0.)
        try:
            ref = float(var['station_x']), float(var['station_y'])
        except (KeyError, TypeError, ValueError):
            return None
        return ref if all(math.isfinite(v) and v > 0. for v in ref) else None

    def _status(self, name):
        now = self.printer.get_reactor().monotonic()
        return self.printer.lookup_object(name).get_status(now)

    # The step
    def _step(self, params):
        s = self.setup
        self.plate_off = self.looking = False
        self._ready()
        try:
            self._inspect()
            s.run_gcode("M84")
            s.ask("Check the carriage", HANDS,
                  [("It moves freely", "ok", "primary"),
                   ("Something is wrong", "stop")]) == "ok" \
                or s.step_failed("Put the carriage right, then start again")
            s.ask("Build plate off", PLATE_OFF,
                  [("The plate is off", "ok", "primary")])
            shift = self._measure()
            self.looking = True
            self._look(shift)
            s.run_gcode("TOOL_DOCK_SHIFT SAVE=1")
            self.looking = False
            self._try_tools()
            # Room to lay the plate on
            s.run_gcode("_KILN_BED_CLEAR Z=60")
            s.ask("Build plate on", PLATE_ON,
                  [("The plate is back on", "ok", "primary")])
            self._home_on_plate()
        except Exception:
            self._make_safe()
            raise
        self.last = "docks corrected by X %+.2f Y %+.2f mm" % shift
        s.result(self.last)
        self._offsets()

    def _ready(self):
        """Before anything is asked: what the printer can tell by itself"""
        s = self.setup
        tc = self.printer.lookup_object('creator5_toolchange')
        if tc.mounted() != -1:
            s.step_failed("Every tool must be in its dock and the carriage"
                          " empty (%s)" % (tc.explain(),))
        if tc.base_docks() is None:
            s.step_failed("The dock positions aren't set (unit.cfg)")
        now = self.printer.get_reactor().monotonic()
        for name in self.printer.lookup_object(
                'heaters').get_status(now)['available_heaters']:
            st = self.printer.lookup_object('heaters').lookup_heater(
                name.split()[-1]).get_status(now)
            if st['target'] > 0.:
                s.step_failed("%s is on: turn every heater off first"
                              % (name,))
            if name.startswith('extruder') and st['temperature'] > 50.:
                s.step_failed("%s is still at %.0f C: let the nozzles cool"
                              " below 50 C first" % (name,
                                                     st['temperature']))

    def _inspect(self):
        s = self.setup
        for n in range(TOOLS):
            s.status("Looking over the tools", progress=.04 * n)
            while s.ask("T%d: any filament on it?" % (n,),
                        [INSPECT[0] % (n,), INSPECT[1]],
                        [("T%d is clean" % (n,), "clean", "primary"),
                         ("It won't come off", "stuck")]) != "clean":
                if s.ask("T%d needs cleaning" % (n,), [
                        "Stop here and clean T%d first. To soften the"
                        " plastic, heat T%d from its temperature page, wipe"
                        " it, turn it off and let it cool below 50 C." % (
                            n, n),
                        "Then start this calibration again."],
                        [("Stop here", "stop", "primary"),
                         ("Look at T%d again" % (n,), "again")]) == "stop":
                    s.step_failed("Clean T%d, then start again" % (n,))

    def _measure(self):
        """Homes, measures the bowl with the pin; returns the shift"""
        s = self.setup
        ref = self._reference()
        s.status("Homing", progress=.2, action="homing")
        s.run_gcode("G28 X Y")
        # From here on Z is the bare bed's
        self.plate_off = True
        s.run_gcode("G90\nG1 X10 Y%.3f F3000\nG28 X" % (self.home_y,))
        s.run_gcode("G28 Z")
        s.status("Measuring the bowl with the probe pin", progress=.3,
                 action="measuring")
        s.run_gcode("TOOL_ALIGN_CLEAR")
        s.run_gcode(self.measure_gcode)
        center = self._status('creator5_tool_align')['centers'].get('PROBE')
        if not center:
            s.step_failed("The bowl wasn't measured")
        shift = (center[0] - ref[0], center[1] - ref[1])
        logging.info("creator5_carriage: bowl %.4f, %.4f, reference %.4f,"
                     " %.4f: shift %+.4f, %+.4f", center[0], center[1],
                     ref[0], ref[1], shift[0], shift[1])
        size = max(abs(v) for v in shift)
        if not size <= self.max_shift:
            s.step_failed("The carriage homes X %+.2f Y %+.2f mm from where"
                          " it did: more than %.1f mm. Check that it sits"
                          " right on its mounts and that the belts didn't"
                          " skip a tooth" % (shift + (self.max_shift,)))
        s.ask("The carriage was measured", [
            "Everything on the frame now reads X %+.2f, Y %+.2f mm from where"
            " it did. All four docks are corrected by that." % shift,
            "Next the empty carriage goes slowly up to each dock and stops"
            " short of it, the last time at %g mm. Nothing is picked up yet."
            " Watch from the front; Abort stops it after the move it is on."
            % (self.looks[-1],)],
            [("Go to the docks", "ok", "primary")])
        return shift

    def _look(self, shift):
        s = self.setup
        s.run_gcode("TOOL_DOCK_SHIFT X=%.4f Y=%.4f" % shift)
        for n in range(TOOLS):
            for gap in self.looks if n == 0 else sorted(
                    {self.looks[0], self.looks[-1]}, reverse=True):
                s.status("To T%d's dock, %g mm short" % (n, gap),
                         progress=.45 + .06 * n, action="moving")
                s.run_gcode("TOOL_DOCK_LOOK T=%d GAP=%g SPEED=%g"
                            % (n, gap, self.look_speed))
                near = gap == self.looks[-1]
                if s.ask("T%d: do they line up?" % (n,), [
                        "The carriage stands %g mm in front of T%d. Look from"
                        " above and from the front: it must point straight at"
                        " the middle of the tool, not to one side%s." % (
                            gap, n, "" if near else ", and touch nothing")],
                        [("Yes, it lines up", "yes", "primary"),
                         ("No", "no")]) != "yes":
                    s.step_failed("T%d's dock doesn't line up (correction X"
                                  " %+.2f Y %+.2f). Nothing was picked up"
                                  % ((n,) + shift))
            s.run_gcode("TOOL_DOCK_LOOK OUT=1 SPEED=20")

    def _try_tools(self):
        s = self.setup
        s.ask("Try the tools", [
            "Each tool is now picked up and put back once, slowly. Watch the"
            " first one closely. Nothing heats."],
            [("Start with T0", "ok", "primary")])
        for n in range(TOOLS):
            s.status("T%d: picking it up and putting it back" % (n,),
                     progress=.7 + .05 * n, action="moving")
            s.run_gcode(self.pick_gcode.format(tool=n,
                                               speed=self.dock_speed))
            s.run_gcode(self.drop_gcode.format(tool=n,
                                               speed=self.dock_speed))

    def _home_on_plate(self):
        s = self.setup
        s.status("Homing Z on the plate", progress=.95, action="homing")
        s.run_gcode("G28 Z")
        self.plate_off = False
        s.run_gcode("_KILN_BED_CLEAR Z=30")

    def _offsets(self):
        s = self.setup
        offsets = self.printer.lookup_object('kiln_tool_offsets', None)
        if offsets is not None and s.ask("The docks are done", [
                "All four tools were picked up and put back, and the"
                " correction is saved.",
                "Now the tools themselves: a paper test sets each nozzle's"
                " height, then a small printed test sets X and Y (it heats,"
                " and needs filament in every tool)."],
                [("Go on with the paper test", "go", "primary"),
                 ("Stop here", "stop")]) == "go":
            offsets.run_manual()
            return
        s.step_done("Carriage: %s" % (self.last,))

    def _make_safe(self):
        """After a failure, a "no" or Abort (s.run_gcode would stop at once
        on Abort: straight to G-code here)"""
        gcode = self.printer.lookup_object('gcode')
        if self.printer.is_shutdown():
            return
        if self.looking:
            self.looking = False
            try:
                gcode.run_script("TOOL_DOCK_LOOK OUT=1 SPEED=20")
            except self.printer.command_error:
                logging.exception("creator5_carriage: no way out of the dock")
            self.printer.lookup_object(
                'creator5_toolchange').trial_shift = None
        if self.plate_off:
            kin = self.printer.lookup_object('toolhead').get_kinematics()
            kin.clear_homing_state("z")
            self.plate_off = False
            gcode.respond_info("Z was homed without the build plate and"
                               " counts as not homed now: put the plate back"
                               " on, then home again")

    def get_status(self, eventtime):
        return {'available': self._available(), 'last': self.last}


def load_config(config):
    return Creator5Carriage(config)
