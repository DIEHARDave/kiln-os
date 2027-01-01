# [creator5_carriage]: the setup step after the carriage was off the printer
#
# X and Y home on switches the carriage moves with, so a carriage taken off
# and put back homes a little elsewhere: every position on the frame, the
# tool docks first of all, reads shifted by the same amount. This step finds
# that amount before anything goes near a docked tool, and walks through the
# rest on the screen (CALIBRATE_TOOLS, or the setup wizard's step), one
# question at a time:
#
#  1. a look at the docked tools: nothing where the carriage takes hold of
#     them (the nozzles needn't be clean: nothing here touches a tip);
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
#  8. when wanted, every nozzle's height on the bowl (below);
#  9. the plate back on, Z homed on it;
# 10. on to the tools' own offsets ([kiln_tool_offsets]' paper test and
#     printed test), or stop there.
#
# Anything that fails, a "no" or Abort: from a look (6) the carriage comes
# straight out of the dock and the trial shift is dropped. A pick-up that
# failed (7) leaves everything where it is, as any tool change does: a tool
# may be half held. The shift stays saved then, so TOOL_RECOVER finds the
# dock after a restart too. Z counts as not homed while the plate is off (it
# was homed on the bare bed).
#
# A second step, the nozzle heights on the bowl (KILN_NOZZLE_BOWL; the
# screen's Z offset page): the nozzles
# cleaned when needed, the plate off, the pin on the bowl (which also shows
# a carriage that has moved: then 5 to 7 above come before any pick-up, so
# nobody is asked whether the docks are still right; they are part of the
# frame, and their switches say whether each tool sits in its own), three
# floor touches
# per nozzle (TOOL_ALIGN_HEIGHT), the new heights shown beside the saved ones
# and saved when wanted (heights only: X and Y stay), the plate back on. With
# CLEAN=1 (KILN_NOZZLE_CLEAN) only the cleaning: each tool taken off its dock
# by hand, heated in the hand, wiped and put back; nothing moves.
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
#   #moved: 0.25          # mm the bowl may read off where the docks'
#                         # correction has it before the heights step
#                         # corrects the docks first
#   #height_warn: 0.15    # mm a nozzle's height may change without a remark
#   #clean_temp: 240      # C to wipe a nozzle at, without a material set
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import math

TOOLS = 4
# A nozzle below this (C) doesn't ooze and touches the bowl safely
COLD = 50

INSPECT = (
    "The four tools are T0 to T3, T0 nearest the door.",
    "Look at the four tools in their docks from the front. Where the carriage"
    " takes hold of them there must be no strand or blob of filament. The"
    " nozzles don't have to be clean for this.",
    "Pull loose strands off by hand. The hotends are cold; don't push a"
    " tool's side lever in (it cuts the filament).")
# KILN_CHANGE_FILAMENT: the kinds offered (a screen's page has room for four),
# and mm for "Purge more"
FILAMENTS = ("PLA", "PETG", "ABS", "TPU")
PURGE_MORE = 30

HANDS = (
    "The motors are off. Move the carriage slowly by hand, left and right,"
    " then front and back, but keep away from the tools on the right.",
    "It should glide without catching. No cable or tube is pinched, nothing"
    " is loose, and nothing lies on the bed.")
TIPS = (
    "Look at every nozzle from below. They are cold now: pick off any bead or"
    " thread on them.",
    "The build plate stays off and nothing lies on the bed. Next the printer"
    " homes and measures again: keep your hands out.")
TIP = (
    "Look at it from below. It is cold now: pick off any bead or thread on"
    " the tip or its sides.",) + TIPS[1:]
PLATE_OFF = (
    "Take the build plate off: the thin sheet you print on. Magnets hold it,"
    " so lift it at one corner. Under it, near the back left, is the"
    " alignment bowl, a small metal cup. The carriage touches it with its"
    " probe pin, then with each nozzle.",
    "Nothing else may lie on the bed. Next the printer homes and moves:"
    " keep your hands out.")
PLATE_ON = (
    "Put the build plate back on, flat and in its place.",
    "Z homes on it next: the probe pin touches it once.")


# A nozzle's sides as its toolhead hangs in the dock, from +X around by +Y:
# the door is at -Y, the carriage takes hold of a toolhead from -X
SIDES = ("on the side toward its dock", "on the side away from the door",
         "on the side the carriage holds", "on the side toward the door")


def where(found):
    """plastic()'s finding in words; between two sides, both named. Of two
    across from each other it may be only one (plastic()): one "or" the
    other"""
    if found['around']:
        return "all around the tip"
    n, names = len(found['sides']), []
    for i, mm in enumerate(found['sides']):
        turn = 4. * i / n
        for side in ({int(turn), int(turn + .75) % 4} if mm else ()):
            if side not in names:
                names.append(side)
    across = any((i + 2) % 4 in names for i in names)
    return (" or " if across else " and ").join(
        SIDES[i] for i in sorted(names))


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
        self.moved = config.getfloat('moved', .25, above=0., maxval=1.)
        self.height_warn = config.getfloat('height_warn', .15, above=0.)
        self.clean_temp = config.getfloat('clean_temp', 240., minval=150.,
                                          maxval=300.)
        self.setup = None
        self.plate_off = self.looking = False
        self.last = self.last_heights = None
        self.last_xy = ''
        # What the screen shows of each tool: '', now, done or skip
        self.marks = []
        # ... and, while it asks about a tool it couldn't measure, where on
        # its nozzle something sticks out (creator5_tool_align's plastic())
        self.plastic = None
        self.printer.register_event_handler('klippy:connect',
                                            self._handle_connect)

    def _handle_connect(self):
        setup = self.printer.lookup_object('kiln_setup', None)
        if setup is not None and setup.register_step(
                "carriage", "Tool docks", self._step,
                after=("tool_offsets", "filament", "shaper"),
                available=self._available, kiln=True):
            self.setup = setup
            setup.register_step(
                "nozzle_heights", "Nozzle heights (bowl)", self._heights_step,
                after=("carriage",), available=self._available, kiln=True)
            setup.register_step(
                "nozzle_xy", "Nozzle X/Y", self._xy_step,
                available=self._tool_changes, kiln=True, on_request=True)
            setup.register_step(
                "filament_change", "Change filament", self._change_step,
                available=self._tool_changes, kiln=True, on_request=True)

    def _enabled(self, name):
        obj = self.printer.lookup_object(name, None)
        if obj is None:
            return False
        now = self.printer.get_reactor().monotonic()
        return bool(obj.get_status(now).get('enabled'))

    def _tools_cold(self):
        """What the printer can tell by itself: every tool docked, every
        heater off, every nozzle cold"""
        self._docked()
        self._cold()

    def _tool_changes(self):
        return self._enabled('creator5_toolchange')

    def _possible(self):
        """Tool changes run, or with enable: auto would once this run has
        checked the docks and the tools"""
        tc = self.printer.lookup_object('creator5_toolchange', None)
        return tc is not None and (
            tc.why_not_possible() is None if tc.auto
            else self._tool_changes())

    def _available(self):
        return (self._enabled('creator5_tool_align') and self._possible()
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
        self._tools_cold()
        self._stay_awake()
        try:
            self._inspect()
            self._docked()
            self._cool()
            s.run_gcode("M84")
            s.ask("Check the carriage", HANDS,
                  [("It moves freely", "ok", "primary"),
                   ("Something is wrong", "stop")]) == "ok" \
                or s.step_failed("Put the carriage right, then start again")
            s.ask("Build plate off", PLATE_OFF,
                  [("The plate is off", "ok", "primary")])
            shift = self._bowl_shift()
            self._correct_docks(shift)
            saved = False
            key = s.ask("Measure the nozzle heights now?", [
                "The docks are done. The plate is off already, so the bowl can"
                " measure every nozzle's height now (about 3 minutes, nothing"
                " heats).",
                "Only this needs perfectly clean nozzles: a little filament on"
                " a tip gives a wrong height. Skipped, the heights can be"
                " measured later from the Calibration page."],
                [("They are clean: measure", "measure", "primary"),
                 ("Clean them first", "clean"),
                 ("Skip", "skip")])
            if key != "skip":
                if key == "clean":
                    self._clean_between()
                    self._pin()
                saved = self._measure_heights()
                if saved:
                    self._offer_xy()
            self._plate_back()
        except Exception:
            self._make_safe()
            raise
        finally:
            self._idle_again()
        self.last = "docks corrected by X %+.2f Y %+.2f mm" % shift
        if saved:
            self.last += "; nozzle heights " + self.last_heights
        s.result(self.last)
        if saved:
            # No paper test: it would replace the heights just saved
            s.step_done("Tool docks: %s" % (self.last,))
        else:
            self._offsets()

    def _mark(self, n, what):
        """Tool n is `now` (earlier ones stay as they were), done or skip;
        None: a new round"""
        if n is None:
            self.marks = [''] * TOOLS
        else:
            self.marks[n] = what

    def _plate_back(self):
        s = self.setup
        # Room to lay the plate on
        s.run_gcode("_KILN_BED_CLEAR Z=60\nM400")
        s.ask("Build plate on", PLATE_ON,
              [("The plate is back on", "ok", "primary")])
        self._home_on_plate()

    # While questions wait the motors must stay on, or the position is lost
    # (not while cleaning: a hot nozzle left alone goes off with the usual
    # idle timeout)
    def _stay_awake(self):
        self.setup.run_gcode("SET_IDLE_TIMEOUT TIMEOUT=3600")

    def _idle_again(self):
        if self.printer.is_shutdown():
            return
        settings = self.printer.lookup_object('configfile').get_status(
            None)['settings']
        self.printer.lookup_object('gcode').run_script(
            "SET_IDLE_TIMEOUT TIMEOUT=%g" % (
                settings['idle_timeout']['timeout'],))

    def _docked(self):
        s = self.setup
        tc = self.printer.lookup_object('creator5_toolchange')
        n = tc.mounted()
        if n >= 0:
            if s.ask("T%d is on the carriage" % (n,), [
                    "It has to go back in its dock first. The printer moves"
                    " for that: keep your hands out, the build plate on and"
                    " nothing on it.",
                    "If the carriage was taken off since T%d was picked up,"
                    " stop here instead: its dock may read shifted." % (n,)],
                    [("Put T%d back" % (n,), "back", "primary"),
                     ("Stop here", "stop")]) != "back":
                s.step_failed("T%d is still on the carriage" % (n,))
            s.status("Putting T%d back" % (n,), action="moving")
            homed = self._status('toolhead')['homed_axes']
            if all(a in homed for a in "xyz"):
                s.run_gcode("_KILN_BED_CLEAR Z=10")
                s.run_gcode(self.drop_gcode.format(speed=self.dock_speed))
            else:
                # The position is lost (motors off, a restart)
                s.run_gcode("TOOL_RECOVER")
        if tc.mounted() != -1:
            s.step_failed("Every tool must be in its dock and the carriage"
                          " empty (%s)" % (tc.explain(),))
        if tc.base_docks() is None:
            s.step_failed("The dock positions aren't set (unit.cfg)")

    def _cold(self):
        """Every heater off, then the nozzles cooled down"""
        s = self.setup
        now = self.printer.get_reactor().monotonic()
        for name in self.printer.lookup_object(
                'heaters').get_status(now)['available_heaters']:
            st = self.printer.lookup_object('heaters').lookup_heater(
                name.split()[-1]).get_status(now)
            if st['target'] > 0.:
                s.step_failed("%s is on: turn every heater off first"
                              % (name,))
        self._cool()

    def _inspect(self):
        s = self.setup
        self._mark(None, '')
        if s.ask("Is anything in the way?", INSPECT,
                 [("Nothing in the way", "clear", "primary"),
                  ("Something is stuck", "stuck")]) != "clear":
            s.step_failed("Nothing was moved. Take off what is stuck (Clean"
                          " nozzles heats a tool in your hand), then start"
                          " again")

    def _bowl_shift(self, keep=False):
        """Homes, measures the bowl with the pin; how far it reads from the
        reference. keep: the tools measured so far stay measured, moved by
        what the pin moved"""
        s = self.setup
        ref = self._reference()
        s.status("Homing", progress=.2, action="homing")
        # The last print's mesh: it isn't the bare bed's, and with it every
        # move along X or Y moves Z too, refused until Z is homed
        s.run_gcode("BED_MESH_CLEAR")
        s.run_gcode("G28 X Y")
        # From here on Z is the bare bed's
        self.plate_off = True
        s.run_gcode("G90\nG1 X10 Y%.3f F3000\nG28 X" % (self.home_y,))
        s.run_gcode("G28 Z")
        s.status("Measuring the bowl with the probe pin", progress=.3,
                 action="measuring")
        was = None
        if keep:
            was = self._status('creator5_tool_align')['centers'].get('PROBE')
        else:
            s.run_gcode("TOOL_ALIGN_CLEAR")
        s.run_gcode(self.measure_gcode)
        center = self._status('creator5_tool_align')['centers'].get('PROBE')
        if was and center:
            self.printer.lookup_object('creator5_tool_align').shift_heads(
                center[0] - was[0], center[1] - was[1])
        if not center:
            s.step_failed("The bowl wasn't measured")
        shift = (center[0] - ref[0], center[1] - ref[1])
        logging.info("creator5_carriage: bowl %.4f, %.4f, reference %.4f,"
                     " %.4f: shift %+.4f, %+.4f", center[0], center[1],
                     ref[0], ref[1], shift[0], shift[1])
        return shift

    def _pin(self, correct=False, keep=False):
        """The bowl measured with the pin for the heights, and the docks
        still where the carriage expects them; if not, corrected first"""
        shift = self._bowl_shift(keep)
        tc = self.printer.lookup_object('creator5_toolchange')
        off = max(abs(a - b) for a, b in zip(shift,
                                             tc.dock_shift() or (0., 0.)))
        new = tc.auto and not tc.tools_checked()
        if off <= self.moved and not new:
            return
        if correct:
            self._inspect()
            self._correct_docks(shift)
        else:
            self.setup.step_failed(
                "The carriage homes %.2f mm from where the docks expect it:"
                " nothing was picked up. Run Tool docks (CALIBRATE_TOOLS)"
                " first, it corrects them" % (off,))

    def _correct_docks(self, shift):
        """The docks corrected by the shift: checked at each of them, saved,
        then every tool tried"""
        self._show_shift(shift)
        tc = self.printer.lookup_object('creator5_toolchange')
        # With enable: auto this is what switches the tool changes on: until
        # it has passed only it may change tools
        tc.trying = True
        try:
            self.looking = True
            self._look(shift)
            self.setup.run_gcode("TOOL_DOCK_SHIFT SAVE=1")
            self.looking = False
            self._try_tools()
            tc.set_checked()
        finally:
            tc.trying = False

    def _show_shift(self, shift):
        """The shift, checked and shown"""
        s = self.setup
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
            " Watch from the front. If you stop it, it ends after the move it"
            " is on."
            % (self.looks[-1],)],
            [("Go to the docks", "ok", "primary")])

    def _look(self, shift):
        s = self.setup
        s.run_gcode("TOOL_DOCK_SHIFT X=%.4f Y=%.4f" % shift)
        self._mark(None, '')
        for n in range(TOOLS):
            self._mark(n, 'now')
            for gap in self.looks if n == 0 else sorted(
                    {self.looks[0], self.looks[-1]}, reverse=True):
                s.status("To T%d's dock, %g mm short" % (n, gap),
                         progress=.45 + .06 * n, action="moving")
                s.run_gcode("TOOL_DOCK_LOOK T=%d GAP=%g SPEED=%g"
                            % (n, gap, self.look_speed))
                near = gap == self.looks[-1]
                if s.ask("T%d, %g mm away: do they line up?" % (n, gap), [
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
            self._mark(n, 'done')

    def _try_tools(self):
        s = self.setup
        s.ask("Try the tools", [
            "Each tool is now picked up and put back once, slowly. Watch the"
            " first one closely. Nothing heats."],
            [("Start with T0", "ok", "primary")])
        self._mark(None, '')
        for n in range(TOOLS):
            self._mark(n, 'now')
            s.status("T%d: picking it up and putting it back" % (n,),
                     progress=.7 + .05 * n, action="moving")
            s.run_gcode(self.pick_gcode.format(tool=n,
                                               speed=self.dock_speed))
            s.run_gcode(self.drop_gcode.format(tool=n,
                                               speed=self.dock_speed))
            self._mark(n, 'done')

    # The nozzle heights
    def _heights_step(self, params):
        s = self.setup
        self.plate_off = self.looking = False
        self._docked()
        if params.get('CLEAN') == '1':
            cleaned = self._clean()
            said = (", ".join("T%d" % (n,) for n in cleaned) + " cleaned"
                    if cleaned else "no nozzle cleaned")
            s.result(said)
            s.step_done(said[0].upper() + said[1:])
            return
        self._on_bowl(self._heights_and_xy)
        s.result(self.last_heights)
        s.step_done("Nozzle heights: %s" % (self.last_heights,))

    def _heights_and_xy(self):
        if self._measure_heights():
            self._offer_xy()

    def _on_bowl(self, measure):
        """The way to the bowl and back: the docks' switches right, the
        nozzles clean and cold, the plate off, the pin on the bowl,
        measure(), the plate on"""
        s = self.setup
        try:
            if s.ask("Are the nozzles clean?", [
                    "The four toolheads, T0 to T3, hang in their docks on the"
                    " right, T0 nearest the door. Look at each nozzle, the"
                    " metal tip underneath: plastic stuck to one gives a wrong"
                    " height.",
                    "On a new printer they are clean. Cleaning means heating a"
                    " toolhead in your hand and wiping its nozzle: the next"
                    " pages show how."],
                    [("They are clean", "ok", "primary"),
                     ("Clean them first", "clean")]) == "clean":
                self._clean()
                self._docked()
            self._stay_awake()
            self._cool()
            self._cold()
            s.ask("Build plate off", PLATE_OFF,
                  [("The plate is off", "ok", "primary")])
            self._pin(correct=True)
            measure()
            self._plate_back()
        except Exception:
            self._make_safe()
            raise
        finally:
            self._idle_again()

    # X and Y alone (KILN_NOZZLE_XY), on the bowl or with a small print
    def _xy_step(self, params):
        s = self.setup
        self.plate_off = self.looking = False
        how = "print"
        if self._available():
            how = s.ask("Where does each nozzle sit in X and Y?", [
                "On the bowl: the build plate comes off and every nozzle"
                " touches the bowl under it, cold (about 6 minutes). The"
                " nozzles must be perfectly clean, their sides as well.",
                "With a small print: every tool prints a little cylinder and"
                " the probe pin measures them (about 20 minutes). The plate"
                " stays on; every tool needs filament loaded."],
                [("On the bowl", "bowl", "primary"),
                 ("With a small print", "print")])
        self.last_xy = "nothing saved"
        if how == "bowl":
            self._docked()

            def measure():
                if self._until_kept(self._xy_once):
                    self.last_xy = "measured on the bowl, saved"
            self._on_bowl(measure)
        else:
            self._xy_print()
        s.result(self.last_xy)
        s.step_done("Nozzle X/Y: %s" % (self.last_xy,))

    def _xy_print(self):
        s = self.setup
        s.ask("Print four small cylinders", [
            "The build plate is on and empty, and every tool has filament"
            " loaded. The bed and the nozzles heat, each tool prints a"
            " cylinder 2 mm tall, then the probe pin touches them.",
            "Keep your hands out until the results show."],
            [("Print them", "ok", "primary")])
        self._mark(None, '')
        s.status("Printing the cylinders", progress=.1, action="printing")
        tools = ",".join(str(n) for n in range(TOOLS))
        try:
            s.run_gcode("KILN_ALIGN_CYLINDERS TOOLS=%s" % (tools,))
        except self.printer.command_error as e:
            # A cylinder the pin didn't get: the bed is still hot and the
            # parts are still there, unless the print itself stopped
            while True:
                left = self._status('gcode_macro KILN_ALIGN_LAYER').get(
                    'unmeasured')
                if not left or self.printer.is_shutdown():
                    raise
                if s.ask("The measurement stopped", [
                        str(e), "The cylinders are still on the plate and the"
                        " bed is still hot, so they can be measured again."],
                        [("Measure again", "again", "primary"),
                         ("Give up", "stop")]) != "again":
                    s.run_gcode("_KILN_ALIGN_CYLINDERS_END")
                    raise
                try:
                    s.run_gcode("_KILN_ALIGN_CYLINDERS_MEASURE TOOLS=%s"
                                % (tools,))
                    break
                except self.printer.command_error as again:
                    e = again
        s.run_gcode("KILN_ALIGN_RESULT REF=0")  # refuses what doesn't fit
        got = self._status('creator5_nozzle_floor')['measured']
        lines = ["How far each tool prints from T0:"] + [
            "T%d: X %+.3f Y %+.3f mm" % ((n,) + tuple(
                got[n][i] - got[0][i] for i in (0, 1)))
            for n in range(1, TOOLS)]
        if s.ask("The cylinders are measured", ["\n".join(lines),
                 "Save corrects every tool by that. Below about 0.03 mm there"
                 " is nothing to gain."],
                 [("Save", "save", "primary"),
                  ("Keep as it was", "keep")]) == "save":
            s.run_gcode("KILN_ALIGN_RESULT REF=0 APPLY=1")
            self.last_xy = "measured with a print, saved"

    def _clean(self, tools=None):
        """Each nozzle wiped by hand, the tool held in the hand on its cable:
        nothing moves, so this needs no homing and no checked docks. A tool is
        heated only while its dock says it is out, and goes back with its
        heater off. Returns the tools cleaned"""
        s, cleaned = self.setup, []
        s.run_gcode("M84")
        if tools is None:
            self._mark(None, '')
        for n in range(TOOLS) if tools is None else tools:
            self._mark(n, 'now')
            key = s.ask("T%d: clean its nozzle?" % (n,), [
                "Take T%d off its dock by hand, straight toward you, its cable"
                " and tube still on. The motors are off: push the carriage"
                " aside first if it is in the way. Don't push the side lever"
                " in, it cuts the filament." % (n,),
                "You can hold it by its plastic body while it heats. Only the"
                " nozzle and the metal around it get hot, about %.0f C: they"
                " burn, so keep your fingers and the cables away from them."
                " The fan can't hurt you, but don't poke anything into it."
                % (self._clean_at(n),),
                "Have a folded paper towel or a clean cloth ready to wipe it"
                " with. A brass brush works too."],
                [("T%d is in my hand: heat it" % (n,), "heat", "primary"),
                 ("Skip T%d" % (n,), "skip")]
                + ([("Skip the rest", "end")] if tools is None else []))
            if key != "heat":
                self._mark(n, 'skip')
            if key == "end":
                break
            if key == "skip":
                continue
            while self._tool_state(n) != "away":
                if s.ask("T%d is still in its dock" % (n,), [
                        "The switch in the dock says so. Pull T%d straight"
                        " toward you. Nothing heats until it is out."
                        % (n,)],
                        [("It is out now", "again", "primary"),
                         ("Skip T%d" % (n,), "skip")]) == "skip":
                    self._mark(n, 'skip')
                    break
            else:
                if self._clean_in_hand(n):
                    self._mark(n, 'done')
                    cleaned.append(n)
                else:
                    self._mark(n, 'skip')
        return cleaned

    # A filament change (KILN_CHANGE_FILAMENT). The toolhead's side lever
    # pressed halfway takes the drive gear off the filament, all the way it
    # cuts it, below the gear (the printer's owner; Flashforge's wiki says the
    # same). So the old one is cut and pulled out by hand, cold; the piece
    # below the blade comes out ahead of the new one when that is loaded
    def _change_step(self, params):
        s = self.setup
        self.plate_off = self.looking = False
        self._mark(None, '')
        n = self._which_tool(params.get('T'))
        self._docked()
        self._mark(n, 'now')
        # Every tool's heater: the hand reaches in beside the others too
        for t in range(TOOLS):
            s.run_gcode("KILN_TOOL_TEMP T=%d S=0" % (t,))
        s.run_gcode("M84")
        mats = self.printer.lookup_object('kiln_materials', None)
        old = self._clean_at(n)
        self._take_off(n)
        self._old_out(n)
        self._material(n, mats)
        temp = max(old, self._clean_at(n))
        while True:
            self._new_in(n)
            self._put_back(n, "Push T%d straight back onto its dock until it"
                              " sits flush, lever out. This page goes on when"
                              " the dock feels it." % (n,))
            s.ask("Load T%d" % (n,), [
                "The printer homes, picks T%d up and heats it to %.0f C. Then"
                " it pushes the new filament through the nozzle until the old"
                " color is out." % (n, temp),
                "Leave the build plate on, with nothing on it, and keep your"
                " hands out."],
                [("Load it", "ok", "primary")])
            if self._load(n, temp):
                break
            s.run_gcode("KILN_TOOL_TEMP T=%d S=0" % (n,))
            self._docked()
            s.run_gcode("M84")
            self._take_off(n)
        self._mark(n, 'done')
        kind = mats.status(n)['type'] if mats is not None else None
        said = "T%d: %s loaded" % (n, kind or "new filament")
        s.result(said)
        s.step_done(said)

    def _which_tool(self, t):
        """The tool named (T=), else asked"""
        if t is not None:
            t = str(t).strip().upper().lstrip('T')
            if not t.isdigit() or int(t) >= TOOLS:
                self.setup.step_failed("T= is a toolhead, 0 to %d"
                                       % (TOOLS - 1,))
            return int(t)
        mats = self.printer.lookup_object('kiln_materials', None)
        names = []
        for n in range(TOOLS):
            kind = mats.status(n)['type'] if mats is not None else None
            names.append(("T%d%s" % (n, ": " + kind if kind else ""),
                          "t%d" % (n,)))
        return int(self.setup.ask("Which toolhead gets new filament?", [
            "The others keep theirs."], names)[1:])

    def _filament_in(self, n):
        """Tool n's filament switch, up at the spool side"""
        return bool(self._status('filament_switch_sensor filament_t%d'
                                 % (n,))['filament_detected'])

    def _take_off(self, n):
        """Tool n in the user's hand, its nozzle cooled first: it can be hot
        from a print, or from a load that nothing came out of"""
        s, title = self.setup, "Take T%d off its dock" % (n,)
        self._cool(n)
        text = ("Pull it straight toward you, its cable and tube still on. The"
                " motors are off: push the carriage aside first if it is in"
                " the way. In the dock the tube bends too sharply for new"
                " filament.")
        hot = self._hot_beside(n)
        while True:
            s.ask(title, hot + [text], [("T%d is in my hand" % (n,), "ok",
                                   "primary")])
            if self._tool_state(n) == "away":
                return
            title = "T%d is still in its dock" % (n,)
            text = ("The switch in the dock says so. Pull T%d straight toward"
                    " you." % (n,))

    def _hot_beside(self, n):
        """A warning when other tools' nozzles are still hot: they are off,
        but cooling them all first would take minutes"""
        now = self.printer.get_reactor().monotonic()
        hot = ["T%d" % (t,) for t, name in enumerate(self._hotends())
               if t != n and self.printer.lookup_object(name).get_status(
                   now)['temperature'] > COLD]
        if not hot:
            return []
        return ["Careful: the nozzle of %s is still hot. Don't touch it."
                % (hot[0],) if len(hot) == 1 else
                "Careful: the nozzles of %s are still hot. Don't touch them."
                % (", ".join(hot[:-1]) + " and " + hot[-1],)]

    def _old_out(self, n):
        """The old filament cut and pulled out; goes on by itself when its
        switch, up at the spools, no longer sees it"""
        s = self.setup
        had = self._filament_in(n)
        gone = []

        def out():
            if self._filament_in(n):
                del gone[:]
                return None
            gone.append(self.printer.get_reactor().monotonic())
            return "ok" if gone[-1] - gone[0] >= 1. else None
        title, note = "Take the old filament out", []
        if not had:
            note = ["The sensor sees no filament for T%d. A piece may still"
                    " be in the tube." % (n,)]
        while True:
            s.ask(title, note + [
                "Press the lever on the toolhead's side all the way in: it"
                " cuts the filament.",
                "Then hold the lever halfway in, so that the gear lets go, and"
                " pull the filament out of the tube at the spool side."],
                [("It is out", "ok", "primary")],
                until=out if had else None)
            if not self._filament_in(n):
                return
            title = "There is still filament in T%d's tube" % (n,)
            note = ["The sensor still sees it."]

    def _material(self, n, mats):
        if mats is None:
            return
        now = mats.status(n)['type']
        kinds = [k for k in FILAMENTS]
        if now and now not in kinds:
            kinds[-1] = now
        kind = self.setup.ask("What goes into T%d now?" % (n,), [
            "It sets the temperature for loading. Another kind, or the color,"
            " can be set on the Filament page later."],
            # A stored type can have a + (PLA+), which an answer can't
            [(k, "same" if k == now else k)
             + (("primary",) if k == now else ()) for k in kinds])
        if kind == "same":
            kind = now
        # A new spool: nothing known of the old one's color and maker
        self.setup.run_gcode(
            "KILN_SET_MATERIAL T=%d TYPE=%s COLOR= TEMP= SPOOL_ID= VENDOR="
            " NAME= FILAMENT_ID= BED_TEMP=" % (n, kind))

    def _new_in(self, n):
        s = self.setup
        title, note = "Push the new filament in", []
        while True:
            s.ask(title, note + [
                "Cut its end at an angle. Hang the spool up and feed the end"
                " into T%d's tube." % (n,),
                "Hold the lever halfway in and push the filament until it"
                " stops in the toolhead. Let go of the lever and tug: the gear"
                " must hold it."],
                [("The gear holds it", "ok", "primary")])
            s.pause(1.5)
            if self._filament_in(n):
                return
            title = "T%d's sensor sees no filament" % (n,)
            note = ["Is it in T%d's tube, and not in another one?" % (n,)]

    def _load(self, n, temp):
        """Loaded and purged; False when nothing came out"""
        s = self.setup
        s.status("Loading T%d" % (n,), progress=.5, action="heating")
        s.run_gcode("LOAD_FILAMENT T=%d TEMP=%.0f" % (n, temp))
        while True:
            key = s.ask("Does the new filament come out clean?", [
                "Look at the end of the strand under the nozzle. It should"
                " have only the new color.",
                "Pull the strand off when it has cooled. The nozzle is still"
                " hot: keep your fingers off it."],
                [("Yes, it is clean", "ok", "primary"),
                 ("Purge more", "more"),
                 ("Nothing came", "none")])
            if key == "more":
                s.status("Purging T%d" % (n,), progress=.8, action="heating")
                s.run_gcode("PURGE_FILAMENT T=%d TEMP=%.0f MM=%d"
                            % (n, temp, PURGE_MORE))
                continue
            return key == "ok"

    def _back_in_dock(self, n):
        """For ask's until: "docked" once tool n's dock has seen it for a
        second (a hand can brush the switch)"""
        tc = self.printer.lookup_object('creator5_toolchange')
        reactor = self.printer.get_reactor()
        since = []

        def seen():
            if tc.tool_state(n) != "docked":
                del since[:]
                return None
            now = reactor.monotonic()
            since.append(now)
            return "docked" if now - since[0] >= 1. else None
        return seen

    def _tool_state(self, n):
        # The switch may need a moment
        self.setup.pause(.5)
        return self.printer.lookup_object('creator5_toolchange').tool_state(n)

    def _clean_at(self, n):
        """C to wipe tool n's nozzle at: its filament's, else clean_temp"""
        mats = self.printer.lookup_object('kiln_materials', None)
        return (mats.temp(n) if mats is not None else None) or self.clean_temp

    def _clean_in_hand(self, n):
        """Tool n heated and wiped in the hand; False when it was given up.
        Back in its dock while hot, its heater goes off at once"""
        while True:
            got = self._heat_and_wipe(n)
            if got != "docked":
                break
            key = self.setup.ask("T%d is back in its dock" % (n,), [
                "Its heater is off. Did you get the nozzle clean?"],
                [("Yes, it is clean", "ok", "primary"),
                 ("No, heat it again", "again"),
                 ("Skip T%d" % (n,), "skip")])
            if key != "again":
                return key == "ok"
            while self._tool_state(n) != "away":
                if self.setup.ask("Take T%d off its dock" % (n,), [
                        "Straight toward you. The nozzle may still be hot:"
                        " keep your fingers off it. Nothing heats until it is"
                        " out."],
                        [("T%d is in my hand: heat it" % (n,), "again",
                          "primary"),
                         ("Skip T%d" % (n,), "skip")]) == "skip":
                    return False
        self._put_back(n)
        return True

    def _heat_and_wipe(self, n):
        """"ok", or "docked" when the tool went back while it was hot"""
        s = self.setup
        temp = self._clean_at(n)
        heater = self.printer.lookup_object(self._hotends()[n])
        reactor = self.printer.get_reactor()
        back = self._back_in_dock(n)
        try:
            s.run_gcode("KILN_TOOL_TEMP T=%d S=%.0f" % (n, temp))
            while True:
                if back():
                    return "docked"
                now = heater.get_status(reactor.monotonic())['temperature']
                if now >= temp - 5.:
                    break
                s.status("T%d in your hand: %.0f of %.0f C" % (n, now, temp),
                         progress=max(0., min(1., (now - 20.) / (temp - 20.))),
                         action="heating")
                s.pause(1.)
            return s.ask("Wipe T%d's nozzle now" % (n,), [
                "The nozzle is HOT (%.0f C). Wipe the tip and its sides with"
                " the folded paper towel or cloth, or a brass brush, until the"
                " metal shows clean all around. Keep your fingers off it."
                % (temp,)],
                [("T%d is clean, heater off" % (n,), "ok", "primary")],
                until=back)
        finally:
            self.printer.lookup_object('gcode').run_script(
                "KILN_TOOL_TEMP T=%d S=0" % (n,))

    def _put_back(self, n, how=None):
        s = self.setup
        while s.ask("Put T%d back" % (n,), [
                how or "Its heater is off, but the nozzle is still hot. Push"
                " T%d straight back onto its dock until it sits flush. This"
                " page goes on when the dock feels it." % (n,)],
                [("T%d is in its dock" % (n,), "ok", "primary")],
                until=self._back_in_dock(n)) \
                and self._tool_state(n) != "docked":
            s.status("T%d's dock doesn't see it yet" % (n,))

    def _cool(self, tool=None):
        """Waits for every nozzle to cool, or for that of tool alone; Abort
        ends it"""
        s = self.setup
        reactor = self.printer.get_reactor()
        while True:
            now = reactor.monotonic()
            hot = [(name, st['temperature']) for name, st in (
                (name, self.printer.lookup_object(name).get_status(now))
                for name in (self._hotends() if tool is None
                             else [self._hotends()[tool]]))
                if st['temperature'] > COLD]
            if not hot:
                return
            now = max(t for _, t in hot)
            if tool is None:
                text = ("Waiting for the nozzles to cool below %d C: %.0f C"
                        % (COLD, now))
            else:
                text = ("T%d's nozzle is hot. Leave it in its dock until it"
                        " is below %d C: %.0f C" % (tool, COLD, now))
            s.status(text, progress=.2, action="cooling")
            s.pause(2.)

    def _hotends(self):
        return ['extruder'] + ['extruder%d' % (n,) for n in range(1, TOOLS)]

    def _measure_heights(self):
        """Each nozzle on the bowl's floor (the pin measured, the plate off,
        the carriage empty), then the result shown: saved, measured again,
        the nozzles cleaned first and measured again, or the old ones kept.
        True when saved"""
        return self._until_kept(self._heights_once)

    def _until_kept(self, once):
        while True:
            key = once()
            if key not in ("again", "clean"):
                return key == "save"
            if key == "clean":
                self._clean_between()
            self._pin()

    def _clean_between(self):
        """The nozzles cleaned with the plate off, before the bowl is
        measured again (the motors were off: _pin homes)"""
        self._idle_again()
        self._clean()
        self._docked()
        self._stay_awake()
        self._cool()
        # A full nozzle oozes a little more as it cools
        self.setup.ask("Look at the tips once more", TIPS,
                       [("They are clean", "ok", "primary")])
        self._docked()

    def _each_tool(self, what, gcode):
        """Every tool in turn picked up, measured with gcode, put back. One
        that can't be measured (mostly plastic on its nozzle) is cleaned and
        measured again on the spot, the others stay measured. False: the
        owner gave up on it"""
        s = self.setup
        self._mark(None, '')
        for n in range(TOOLS):
            while True:
                self._mark(n, 'now')
                s.status("T%d: %s" % (n, what), progress=.4 + .1 * n,
                         action="measuring")
                s.run_gcode("_KILN_BED_CLEAR Z=10")
                s.run_gcode(self.pick_gcode.format(tool=n, speed=20))
                why = None
                try:
                    s.run_gcode(gcode % (n,))
                except self.printer.command_error as e:
                    if (self.printer.is_shutdown()
                            or getattr(s, 'abort_requested', False)):
                        raise
                    why = str(e)
                finally:
                    # Back in its dock also after a failed touch or Abort,
                    # while Z still counts as homed
                    if not self.printer.is_shutdown():
                        gc = self.printer.lookup_object('gcode')
                        gc.run_script("_KILN_BED_CLEAR Z=10")
                        gc.run_script(self.drop_gcode.format(speed=20))
                if why is None:
                    break
                if not self._not_measured(n, why):
                    self._mark(n, 'skip')
                    return False
            self._mark(n, 'done')
        return True

    def _not_measured(self, n, why):
        """Tool n couldn't be measured: cleaned first or not, True to measure
        it again; False: the old values stay"""
        found = self.printer.lookup_object(
            'creator5_tool_align').plastic("T%d" % (n,))
        logging.info("creator5_carriage: T%d not measured: %s; plastic: %s",
                     n, why, found)
        if found is None:
            text = ["Its nozzle didn't touch the bowl evenly. Mostly that is"
                    " a bit of plastic on the tip or its sides, sometimes too"
                    " small to see. Wipe it all around.",
                    "The tools measured before it stay measured.",
                    "(%s)" % (why,)]
        else:
            text = [("Something sticks out %s. Mostly it is a bit of plastic,"
                     " sometimes too small to see. Wipe the nozzle all"
                     " around%s." % (
                         where(found), "" if found['around']
                         else ", there most")),
                    "The tools measured before it stay measured."]
        self.plastic = found and dict(found, tool=n)
        try:
            key = self.setup.ask("T%d couldn't be measured" % (n,), text,
                [("Clean T%d" % (n,), "clean", "primary"),
                 ("Measure T%d again" % (n,), "again"),
                 ("Keep old values", "keep")])
        finally:
            self.plastic = None
        if key == "clean":
            self._clean_one(n)
        return key != "keep"

    def _clean_one(self, n):
        """Tool n cleaned with the plate off, in the middle of a measurement.
        The motors were off for it, so the axes home again, and the pin says
        how far the tools measured before moved with that"""
        self._idle_again()
        self._clean([n])
        self._mark(n, 'now')    # clean, not measured yet
        self._docked()
        self._stay_awake()
        self._cool()
        self.setup.ask("Look at T%d's nozzle once more" % (n,), TIP,
                       [("It is clean", "ok", "primary")])
        self._docked()
        self._pin(keep=True)

    def _measured(self, title, lines, far):
        """The result's page: what to do with it. Saving is the first choice
        only when nothing looks wrong"""
        if far:
            lines.append("%s changed a lot. That is usually filament on the"
                         " tip: clean it and measure again before you save."
                         % (" and ".join(far),))
        else:
            lines.append("Small differences like these are normal. Save them.")
        save, clean = ("Save", "save"), ("Clean first", "clean")
        again, keep = ("Repeat", "again"), ("Keep old", "keep")
        return self.setup.ask(title, lines,
                              [clean + ("primary",), again, keep, save] if far
                              else [save + ("primary",), again, clean, keep])

    def _offer_xy(self):
        """X and Y on the bowl too, while the plate is off"""
        if self.setup.ask("Go on with X and Y?", [
                "The heights are saved. The plate is still off, so the bowl"
                " can measure where each nozzle sits in X and Y too: every"
                " nozzle touches the bowl's rim, cold (about 6 minutes).",
                "Only with perfectly clean nozzles, their sides as well."],
                [("Measure X and Y", "measure", "primary"),
                 ("Not now", "skip")]) != "measure":
            return
        if self._until_kept(self._xy_once):
            self.last_heights += ", X/Y saved"

    def _xy_once(self):
        if not self._each_tool("its X and Y on the bowl",
                               "TOOL_ALIGN_MEASURE TARGET=T%d"):
            return "keep"
        centers = self._status('creator5_tool_align')['centers']
        old = self._status('creator5_nozzle_floor')['offsets']
        lines, far = ["Each tool's X and Y from T0:"], []
        for n in range(1, TOOLS):
            new = [centers["T%d" % (n,)][i] - centers["T0"][i]
                   for i in (0, 1)]
            was = old[n][:2]
            lines.append("T%d: X %+.3f Y %+.3f, was X %+.3f Y %+.3f"
                         % ((n,) + tuple(new) + tuple(was)))
            if max(abs(a - b) for a, b in zip(new, was)) > self.height_warn:
                far.append("T%d" % (n,))
        key = self._measured("X and Y of the nozzles", lines, far)
        if key == "save":
            self.setup.run_gcode("TOOL_ALIGN_SAVE AXES=XY")
        return key

    def _heights_once(self):
        s = self.setup
        if not self._each_tool("its height on the bowl",
                               "TOOL_ALIGN_HEIGHT TARGET=T%d"):
            self.last_heights = "not all measured, the old heights kept"
            return "keep"
        new = self._status('creator5_tool_align')['heights']
        old = [o[2] for o in self._status('creator5_nozzle_floor')['offsets']]
        lines, far = [], []
        for n in range(TOOLS):
            z, was = new["T%d" % (n,)], old[n]
            lines.append("T%d: %.3f mm%s" % (n, z, "" if was is None else (
                ", was %.3f (%+.3f)" % (was, z - was))))
            if was is not None and abs(z - was) > self.height_warn:
                far.append("T%d" % (n,))
        key = self._measured("The nozzle heights", lines, far)
        if key == "save":
            s.run_gcode("TOOL_ALIGN_SAVE AXES=Z")
            self.last_heights = ", ".join(
                "T%d %.3f" % (n, new["T%d" % (n,)]) for n in range(TOOLS))
        elif key == "keep":
            self.last_heights = "measured, the old heights kept"
        return key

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
                "The tools themselves can be checked too: a paper test for"
                " each nozzle's height, then a small printed test for X and Y"
                " (it heats, and needs filament in every tool)."],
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
        return {'available': self._available(), 'last': self.last,
                'last_heights': self.last_heights,
                'last_xy': self.last_xy, 'tools': list(self.marks),
                'plastic': self.plastic}


def load_config(config):
    return Creator5Carriage(config)
