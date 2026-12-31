#!/usr/bin/env python3
"""creator5_carriage (klipper/creator5/extras/creator5_carriage.py), the
guided setup after the carriage was off, with stand-ins: the order of the
questions and commands, and what a "no", a failure or an abort leaves.

usage: python3 tools/test_creator5_carriage.py
"""
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'klipper', 'creator5', 'extras'))
import creator5_carriage as cc  # noqa: E402

logging.disable(logging.CRITICAL)
fails = 0


def check(name, ok):
    global fails
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    fails += not ok


# Each nozzle on the bowl's rim: T1-T3 0.05, 0.10, 0.15 mm in X from T0
XY = {'T%d' % n: [15.9 + .05 * n, 213.5, 1.2] for n in range(4)}


class CommandError(Exception):
    pass


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


IDLE = "SET_IDLE_TIMEOUT TIMEOUT=600"
HEIGHTS = {'T0': 3.06, 'T1': 3.09, 'T2': 3.21, 'T3': 3.07}


class World:
    """The printer, [kiln_setup] and the user: answers by title"""
    command_error = CommandError

    def __init__(self, center=(28.6, 213.8), answers=None, fail=None,
                 mounted=-1, temp=22., target=0., heights=None, shift=None, unmeasured=0,
                 stuck=False, homed="", xy=None, back_in=(), hands=None,
                 material=None, auto=False, checked=True, impossible=None,
                 plastic=None, mesh=False):
        # fail: what fails, or (what, how often)
        self.log, self.answers = [], answers or {}
        self.fail, self.fails = fail if isinstance(fail, tuple) else (
            fail, 10 ** 6)
        self.moved, self.abort_requested = [], False
        self.done, self.cleared, self.went_on = None, '', False
        self.mesh, self.z_homed = mesh, 'z' in homed
        self.marks_cooling = None
        w = self
        heater = Obj(get_status=lambda e: {'temperature': temp,
                                           'target': target})
        self.on = mounted
        self.tc = Obj(mounted=lambda: w.on, explain=lambda: "T0 away",
                      base_docks=lambda: ([297.] * 4, [55.] * 4),
                      trial_shift=None, dock_shift=lambda: shift or (0., 0.),
                      tool_state=self.tool_state,
                      auto=auto, trying=False,
                      tools_checked=lambda: w.checked,
                      set_checked=lambda: (w.log.append("CHECKED"),
                                           setattr(w, 'checked', True)),
                      why_not_possible=lambda: impossible,
                      get_status=lambda e: {'enabled': not auto or w.checked
                                            or w.tc.trying})
        self.checked = checked
        self.stuck, self.hot = stuck, None
        # hands: {title: what the user does then}, filament at the switches
        self.hands, self.filament = hands or {}, [True] * 4
        self.material = material
        self.back_in, self.docked_now, self.now = list(back_in), False, 0.
        kin = Obj(clear_homing_state=lambda a: setattr(w, 'cleared', a))

        self.temps = [180., 180., 20., 20.]
        cooling = Obj(get_status=lambda e: {'temperature': 250. if self.hot
                                            else self.temps.pop(0)
                                            if self.temps else 20.})

        def manual():
            w.went_on = True
        self.objects = {
            'creator5_toolchange': self.tc,
            'creator5_tool_align': Obj(get_status=lambda e: {
                'enabled': True, 'centers': dict(
                    XY, PROBE=list(center) + [-1.9], **(xy or {}))
                if center else {}, 'heights': dict(heights or HEIGHTS)},
                plastic=lambda t: plastic, shift_heads=lambda dx, dy: w.moved.append((dx, dy))),
            'creator5_nozzle_floor': Obj(get_status=lambda e: {
                'offsets': [[.05 * n, 0., z] for n, z in enumerate(
                    (3.05, 3.1, 3.2, None))],
                'measured': [[.01 * n, .02] for n in range(4)]}),
            'gcode_macro KILN_ALIGN_LAYER': Obj(get_status=lambda e: {
                'unmeasured': unmeasured}),
            'heaters': Obj(get_status=lambda e: {
                'available_heaters': ['heater_bed', 'extruder']},
                lookup_heater=lambda n: heater),
            'gcode': Obj(run_script=self.run_gcode,
                         respond_info=lambda m: None),
            'toolhead': Obj(get_kinematics=lambda: kin, get_status=lambda e: {
                'homed_axes': homed}),
            'kiln_tool_offsets': Obj(run_manual=manual),
            'kiln_materials': Obj(
                temp=lambda n: {'ABS': 260., 'PLA': 220.}.get(
                    self.material, 250.),
                status=lambda n: {'type': self.material}),
            'kiln_setup': self,
            'configfile': Obj(get_status=lambda e: {
                'settings': {'idle_timeout': {'timeout': 600.}}})}
        for n in range(4):
            self.objects['filament_switch_sensor filament_t%d' % n] = Obj(
                get_status=lambda e, n=n: {
                    'filament_detected': self.filament[n]})
        self.steps = {}
        for name in ('extruder', 'extruder1', 'extruder2', 'extruder3'):
            self.objects[name] = cooling

    def tool_state(self, n):
        if self.docked_now:
            return "docked"
        # out of its dock from the first question about it to "Put it back"
        asked = [x for x in self.log if "T%d" % n in x and x[0] == "?"]
        out = asked and "Put" not in asked[-1] and "any" not in asked[-1]
        return "away" if out and not self.stuck else "docked"

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def get_reactor(self):
        return Obj(monotonic=lambda: self.now)

    def register_event_handler(self, event, cb):
        self.connect = cb

    def is_shutdown(self):
        return False

    # kiln_setup's side
    def register_step(self, name, label, handler, **kw):
        self.steps[name] = handler
        return True

    def run_gcode(self, script):
        self.log.append(script)
        if script.startswith("KILN_SET_MATERIAL"):
            self.material = script.split("TYPE=")[1].split()[0]
        if script == "TOOL_RECOVER" or "UNSELECT" in script:
            self.on = -1
        if script.startswith("KILN_TOOL_TEMP"):
            self.hot = not script.endswith("S=0")
        if script.startswith("TOOL_DOCK_SHIFT X="):
            self.tc.trial_shift = script
        if script == "TOOL_DOCK_SHIFT SAVE=1":
            self.tc.trial_shift = None
        # A print's mesh moves Z along with X and Y
        if script == "BED_MESH_CLEAR":
            self.mesh = False
        elif script == "M84":
            self.z_homed = False
        elif script == "G28 Z":
            self.z_homed = True
        elif "G1 X" in script and self.mesh and not self.z_homed:
            raise CommandError("Must home axis first: " + script)
        if self.fail and self.fail in script and self.fails > 0:
            self.fails -= 1
            raise CommandError("failed: " + script)

    def ask(self, title, text, buttons, until=None):
        self.log.append("? " + title)
        self.text = " ".join(text)
        if "nozzle once more" in title:
            self.marks_cooling = self.m.get_status(0.)['tools']
        for key, do in self.hands.items():
            if key in title:
                do(self)
        if until is not None and self.back_in and self.back_in[0] in title:
            self.back_in.pop(0)
            self.docked_now = True      # the hand put it back
            for i in range(40):
                self.now += .1
                got = until()
                if got:
                    self.docked_now = False
                    return got
            raise AssertionError("the dock was not noticed")
        for key, answer in self.answers.items():
            if key in title:
                if isinstance(answer, list):
                    answer = answer.pop(0)
                if answer == "abort":
                    self.abort_requested = True
                    raise CommandError("Aborted")
                assert answer in [b[1] for b in buttons], (title, answer)
                return answer
        return buttons[0][1]

    def status(self, *a, **k):
        pass

    def pause(self, seconds):
        self.log.append("wait")

    def result(self, text):
        self.done = text

    def step_done(self, text):
        self.log.append("done")

    def step_failed(self, text):
        raise CommandError(text)


class Config:
    error = CommandError

    def __init__(self, printer, **options):
        self.printer, self.options = printer, options

    def get_printer(self):
        return self.printer

    def get(self, name, default=None, **kw):
        return self.options.get(name, default)
    getfloat = getfloatlist = get


def go(reference=(28.27, 213.9), step="carriage", params=None, **kw):
    w = World(**kw)
    m = cc.load_config(Config(w, reference=reference))
    w.connect()
    w.m = m
    err = None
    w.tail = []
    try:
        w.steps[step](params or {})
    except CommandError as e:
        err = str(e)
        if w.log and w.log[-1] == IDLE:
            w.log.pop()
    return w, m, err


def at(w, text):
    return next((i for i, x in enumerate(w.log) if text in x), 10 ** 6)


w, m, err = go(answers={"docks are done": "stop"})
check("offered with the bowl and tool changes on", m._available())
check("a clean run", err is None and w.log[-1] == "done"
      and "X +0.33 Y -0.10" in w.done)
check("one look at the grips before anything moves, clean nozzles not asked"
      " for", next(x for x in w.log if x[0] == "?") == "? Is anything in the way?"
      and at(w, "in the way") < at(w, "M84") < at(w, "G28")
      and at(w, "clean") > at(w, "nozzle heights now"))
w, m, err = go(answers={"in the way": "stuck"})
check("something stuck: stops, nothing moved", "Nothing was moved" in err
      and not any("G28" in x or "DOCK" in x for x in w.log))
w, m, err = go(answers={"docks are done": "stop"})
check("plate off, home, home X from home_y, Z, then the pin",
      at(w, "Build plate off") < at(w, "G28 X Y") < at(w, "Y214.000")
      < at(w, "G28 Z") < at(w, "TARGET=PROBE") < at(w, "TOOL_DOCK_SHIFT X"))
check("the shift is the bowl's move",
      "TOOL_DOCK_SHIFT X=0.3300 Y=-0.1000" in w.log)
check("the first look at each dock comes before the fork reaches it",
      [x for x in w.log if "GAP=" in x][:4] == [
          "TOOL_DOCK_LOOK T=0 GAP=38 SPEED=5",
          "TOOL_DOCK_LOOK T=0 GAP=20 SPEED=5",
          "TOOL_DOCK_LOOK T=0 GAP=5 SPEED=5",
          "TOOL_DOCK_LOOK T=1 GAP=38 SPEED=5"])
check("saved after the looks, before the first pick-up",
      at(w, "T3, 38 mm away: do they line up?") < at(w, "SHIFT SAVE=1")
      < at(w, "SELECT_TOOL T=0"))
check("all four tried slowly", sum("SELECT_TOOL T=" in x and
                                   "DOCK_SPEED=10" in x for x in w.log) == 4)
check("Z homes again once the plate is on, and stays homed",
      len(w.log) - 1 - w.log[::-1].index("G28 Z") > at(w, "Build plate on")
      and w.cleared == '')
w, m, err = go(answers={"heights now": "skip"})
check("on to the paper test when asked, the heights skipped", err is None and w.went_on)

w, m, err = go(mounted=2, answers={"is on the carriage": "stop"})
check("a tool on the carriage, stopped: nothing moved",
      err is not None and w.log == ["? T2 is on the carriage"])
for homed, how in (("", "TOOL_RECOVER"), ("xyz", "UNSELECT")):
    w, m, err = go(mounted=2, homed=homed, answers={"docks are": "stop"})
    check("a tool on the carriage (homed '%s'): put back, then on" % homed,
          err is None and at(w, how) < at(w, "in the way"))
# enable: auto: the run is offered before the tool changes are on, and what
# passes in it switches them on
w, m, err = go(auto=True, checked=False, answers={"docks are done": "stop"})
check("auto, not checked: the run is offered", m._available())
w, m, err = go(auto=True, checked=False, step="nozzle_heights", shift=(.33, -.1),
               answers={"nozzles clean": "ok"})
check("auto, not checked: the heights look at the docks and try the tools"
      " first, however little they are off (%s)" % (err,),
      err is None and at(w, "TOOL_DOCK_LOOK") < at(w, "CHECKED") < 10 ** 6
      and w.checked and not w.tc.trying)
w, m, err = go(auto=True, checked=True, step="nozzle_heights", shift=(.33, -.1))
check("auto, checked: the heights go straight to the bowl", err is None
      and at(w, "TOOL_DOCK_LOOK") == 10 ** 6)
w, m, err = go(auto=True, checked=False, answers={"line up": "no"})
check("auto, a dock doesn't line up: not checked, and no tool may change"
      " after it (%s)" % (err,), err and not w.checked and not w.tc.trying
      and at(w, "CHECKED") == 10 ** 6)
w, m, err = go(auto=True, checked=False, fail="SELECT_TOOL T=2")
check("auto, a pick-up fails: not checked (%s)" % (err,), err
      and not w.checked and not w.tc.trying)
w, m, err = go(auto=True, checked=False, impossible="no factory calibration")
check("auto, docks that can't be right: not offered", not m._available())
w, m, err = go(mounted=-2)
check("switches that disagree: nothing asked or moved",
      err is not None and w.log == [])
w, m, err = go(answers={"in the way": "stuck"})
check("a warm nozzle: waits until it is cool, then asks",
      at(w, "wait") < at(w, "in the way"))
w, m, err = go(target=50.)
check("a heater on: nothing asked or moved", err and w.log == [])
w, m, err = go(answers={"heights now": "clean", "T0: clean": "heat",
                        "T1: clean": "end", "docks are": "stop"},
               shift=(.33, -.1))
pins = [i for i, x in enumerate(w.log) if "TARGET=PROBE" in x]
check("clean first, at the heights: by hand after the docks are saved, the"
      " tips looked at, homed and the bowl measured again before a height",
      err is None and at(w, "SHIFT SAVE=1") < at(w, "T=0 S=250")
      < at(w, "T=0 S=0") < at(w, "tips once more") < pins[1]
      < at(w, "HEIGHT TARGET=T0"))
w, m, err = go(answers={"Check the carriage": "stop"})
check("a carriage that catches stops before any move",
      err and not any("G28" in x for x in w.log))
w, m, err = go(center=(30., 213.9))
check("too far off: no dock approached, Z not homed after",
      "more than" in err and w.cleared == "z"
      and not any("DOCK" in x for x in w.log))
w, m, err = go(center=(float('nan'), 213.9))
check("a reading that is no number: the same",
      err and not any("DOCK" in x for x in w.log))
w, m, err = go(fail="TARGET=PROBE")
check("the bowl not measured: Z not homed after", err and w.cleared == "z"
      and not any("DOCK" in x for x in w.log))
for what, answer in (("a no", "no"), ("an abort", "abort")):
    w, m, err = go(answers={"T1, 38 mm away": answer})
    check("%s at a dock: straight out, nothing kept or picked" % (what,),
          err and w.log[-1].startswith("TOOL_DOCK_LOOK OUT=1")
          and w.tc.trial_shift is None and w.cleared == "z"
          and not any("SAVE=1" in x or "SELECT_TOOL" in x for x in w.log))
w, m, err = go(fail="SELECT_TOOL T=1")
check("a failed pick-up: nothing moves after it, the shift is kept",
      err and w.log[-1].startswith("SELECT_TOOL T=1")
      and any("SAVE=1" in x for x in w.log) and w.cleared == "z")

# --- The nozzle heights on the bowl
H = dict(step="nozzle_heights", center=(28.6, 213.8), shift=(.33, -.1))
w, m, err = go(answers={"nozzles clean": "ok", "Go on with": "skip"}, **H)
check("heights: a clean run, saved", err is None
      and "TOOL_ALIGN_SAVE AXES=Z" in w.log and "T1 3.090" in w.done)
check("cools, plate off, the pin first, then each nozzle, plate on, Z",
      at(w, "wait") < at(w, "Build plate off") < at(w, "TARGET=PROBE")
      < at(w, "HEIGHT TARGET=T0") < at(w, "HEIGHT TARGET=T3")
      < at(w, "The nozzle heights") < at(w, "Build plate on")
      and w.log[-4] == "G28 Z")
check("the motors stay on through the questions, the usual timeout after",
      w.log.index("SET_IDLE_TIMEOUT TIMEOUT=3600")
      < at(w, "Build plate off") and w.log[-2] == IDLE)
check("every tool put back", sum("SELECT_TOOL T=" in x for x in w.log)
      == 4 and sum("UNSELECT" in x for x in w.log) == 4)
w, m, err = go(answers={"nozzles clean": "ok", "nozzle heights": "keep"}, **H)
check("not wanted: nothing saved", err is None
      and not any("SAVE" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "T0: clean": "abort"},
               heights=dict(HEIGHTS, T2=3.6), **H)
check("a height far off: cleaning comes first, nothing saved",
      err == "Aborted" and w.log[-1] == "? T0: clean its nozzle?"
      and not any("SAVE" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok",
                        "nozzle heights": ["again", "save"]}, **H)
again = [i for i, x in enumerate(w.log) if x == "? The nozzle heights"]
between = w.log[again[0]:again[1]]
check("measure again: homed, the pin, every nozzle once more, then saved",
      err is None and len(again) == 2 and at(w, "SAVE AXES=Z") > again[1]
      and [x for x in between if "HEIGHT TARGET" in x] == [
          "TOOL_ALIGN_HEIGHT TARGET=T%d" % n for n in range(4)]
      and between.index("G28 X Y") < between.index("G28 Z")
      < between.index("TOOL_ALIGN_HEIGHT TARGET=T0")
      and not any("TOOL_TEMP" in x for x in between))
w, m, err = go(answers={"nozzles clean": "ok",
                        "nozzle heights": ["clean", "keep"],
                        "T0: clean": "skip", "T1: clean": "heat",
                        "T2: clean": "end"}, **H)
again = [i for i, x in enumerate(w.log) if x == "? The nozzle heights"]
between = w.log[again[0]:again[1]]
check("clean first: by hand, a look at the cold tips, homed again before "
      "any tool is picked up", err is None and len(again) == 2
      and [x for x in between if "TOOL_TEMP" in x] == [
          "KILN_TOOL_TEMP T=1 S=250", "KILN_TOOL_TEMP T=1 S=0"]
      and between.index("M84") < between.index("KILN_TOOL_TEMP T=1 S=0")
      < between.index("? Look at the tips once more")
      < between.index("G28 X Y") < between.index("G28 Z")
      < min(i for i, x in enumerate(between) if "SELECT_TOOL T=" in x)
      and not any("SAVE" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "nozzle heights": "clean",
                        "T0: clean": "end", "tips once more": "abort"}, **H)
check("... stopped there: Z doesn't count as homed (the plate is off)",
      err and w.cleared == "z")
w, m, err = go(answers={"nozzles clean": "ok"}, step="nozzle_heights",
               center=(28.6, 213.8))
check("the carriage moved: the docks corrected and tried before the heights"
      " (%s)" % (err,), err is None
      and at(w, "TARGET=PROBE") < at(w, "anything in the way")
      < at(w, "TOOL_DOCK_SHIFT X=0.3300") < at(w, "TOOL_DOCK_LOOK T=3")
      < at(w, "TOOL_DOCK_SHIFT SAVE=1") < at(w, "SELECT_TOOL")
      < at(w, "HEIGHT TARGET=T0") < at(w, "SAVE AXES=Z")
      < at(w, "Build plate on")
      and sum("Build plate off" in x for x in w.log) == 1)
w, m, err = go(answers={"nozzles clean": "ok", "do they line up": "no"},
               step="nozzle_heights", center=(28.6, 213.8))
check("... one doesn't line up: nothing picked up or saved",
      "doesn't line up" in (err or "") and w.cleared == "z"
      and not any("SELECT_TOOL" in x or "SAVE" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok"}, step="nozzle_heights",
               center=(30.6, 213.8))
check("... by too much: no dock approached", "belts" in (err or "")
      and not any("DOCK_LOOK" in x or "SELECT_TOOL" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "keep"},
               fail="HEIGHT TARGET=T1", **H)
check("a failed touch: that tool goes back, and the owner is asked",
      "UNSELECT" in w.log[at(w, "HEIGHT TARGET=T1") + 2]
      and at(w, "? T1 couldn't be measured") < 10 ** 6)
check("... the old heights kept: nothing saved, the plate back on",
      err is None and not any("SAVE" in x for x in w.log)
      and at(w, "Build plate on") < 10 ** 6 and "old heights kept" in w.done
      and not any(x in ("TOOL_ALIGN_HEIGHT TARGET=T2",) for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "clean",
                        "Go on with": "skip"},
               fail=("HEIGHT TARGET=T1", 1), **H)
HT = [x for x in w.log if "HEIGHT TARGET" in x]
i = at(w, "couldn't be measured")
after = w.log[i:]
check("... cleaned: only that tool, then the axes and the pin again, and on"
      " from it", err is None and HT == [
          "TOOL_ALIGN_HEIGHT TARGET=T%d" % n for n in (0, 1, 1, 2, 3)]
      and sum("clean its nozzle" in x for x in after) == 1
      and "? T1: clean its nozzle?" in after
      and at(w, "T1's nozzle once more") > i
      and "G28 X Y" in after and "TOOL_ALIGN_MEASURE TARGET=PROBE" in after
      and any("SAVE AXES=Z" in x for x in after))
check("... cleaned isn't measured: its mark waits for that",
      w.marks_cooling == ['done', 'now', '', ''])
check("... the tools measured before stay, moved by what the pin moved",
      "TOOL_ALIGN_CLEAR" not in after and w.moved == [(0., 0.)])
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "clean",
                        "Go on with": "skip"}, mesh=True,
               fail=("HEIGHT TARGET=T1", 1), **H)
check("... with the last print's mesh still in use too (%s)" % (err,),
      err is None and any("SAVE AXES=Z" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "again",
                        "Go on with": "skip"},
               fail=("HEIGHT TARGET=T1", 2), **H)
check("... measured again as it is, twice: nothing homed or cleaned",
      err is None and sum("couldn't be" in x for x in w.log) == 2
      and "G28 X Y" not in w.log[at(w, "couldn't be"):]
      and any("SAVE AXES=Z" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "abort"},
               fail="HEIGHT TARGET=T1", **H)
check("... stopped there: nothing saved, Z not homed",
      err == "Aborted" and w.cleared == "z"
      and not any("SAVE" in x for x in w.log))
LEFT = {'sides': [0., 0., 0., 0., .103, 0., 0., 0.], 'around': False}
seen = []
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "keep"},
               fail="HEIGHT TARGET=T1", plastic=LEFT, hands={
                   "couldn't be": lambda w: seen.append(
                       (w.text, w.m.get_status(0.)['plastic']))}, **H)
check("... where the plastic is: said (%s), and given to the screen while it"
      " asks" % (seen[0][0][:60],), "side the carriage holds" in seen[0][0]
      and seen[0][1] == dict(LEFT, tool=1)
      and m.get_status(0.)['plastic'] is None)
say = cc.where
check("... in words: %s; %s" % (
    say({'sides': [0, .08, 0, 0, 0, 0, 0, 0], 'around': False}),
    say({'sides': [0.] * 8, 'around': True})),
    say({'sides': [0, .08, 0, 0, 0, 0, 0, 0], 'around': False})
    == "on the side toward its dock and on the side away from the door"
    and say({'sides': [0, 0, 0, 0, 0, 0, .1, 0], 'around': False})
    == "on the side toward the door"
    and say({'sides': [.08, 0, 0, 0, .08, 0, 0, 0], 'around': False})
    == "on the side toward its dock or on the side the carriage holds"
    and say({'sides': [0.] * 8, 'around': True}) == "all around the tip")
w, m, err = go(answers={"nozzles clean": "ok"}, fail="SELECT_TOOL T=2", **H)
check("a tool that isn't picked up is no matter of cleaning", err
      and not any("couldn't be" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok"}, **H)
check("the carriage where it was: nobody is asked about the docks",
      err is None and not any("dock" in x.lower() and x[0] == "?"
                              or "DOCK_LOOK" in x for x in w.log))
RIM = ["TOOL_ALIGN_MEASURE TARGET=T%d" % n for n in range(4)]
w, m, err = go(answers={"nozzles clean": "ok"}, **H)
check("saved: X and Y on the bowl next, the plate still off, then saved too",
      err is None and [x for x in w.log if x in RIM] == RIM
      and at(w, "SAVE AXES=Z") < at(w, "Go on with X and Y?") < at(w, RIM[0])
      < at(w, RIM[3]) < at(w, "X and Y of the nozzles")
      < at(w, "SAVE AXES=XY") < at(w, "Build plate on")
      and "X/Y saved" in w.done)
w, m, err = go(answers={"nozzles clean": "ok", "Go on with": "skip"}, **H)
check("... not now: the plate back on, no rim touched", err is None
      and not any(x in RIM or "AXES=XY" in x for x in w.log)
      and at(w, "Build plate on") < 10 ** 6 and "X/Y" not in w.done)
w, m, err = go(answers={"nozzles clean": "ok", "X and Y of": "keep"}, **H)
check("... measured, the old X and Y kept", err is None
      and not any("AXES=XY" in x for x in w.log) and "X/Y" not in w.done)
w, m, err = go(answers={"nozzles clean": "ok", "T0: clean": "abort"},
               xy={'T2': [16.4, 213.5, 1.2]}, **H)
check("... one far off: cleaning comes first", err == "Aborted"
      and not any("AXES=XY" in x for x in w.log))
w, m, err = go(answers={"nozzles clean": "ok", "couldn't be": "keep"},
               fail=RIM[2], **H)
check("... a failed rim touch, the old X and Y kept: the heights are saved"
      " and said so, the plate back on", err is None
      and not any("AXES=XY" in x for x in w.log)
      and any("SAVE AXES=Z" in x for x in w.log)
      and at(w, "Build plate on") < 10 ** 6 and "X/Y" not in w.done)
w, m, err = go(answers={"nozzles clean": "ok"}, fail=(RIM[2], 1), **H)
check("... cleaned (the first choice): on from that tool, then saved",
      err is None and [x for x in w.log if x in RIM]
      == [RIM[n] for n in (0, 1, 2, 2, 3)] and len(w.moved) == 1
      and "X/Y saved" in w.done)
w, m, err = go(answers={"heights now": "measure"})
check("Tool docks: the heights, X and Y, no paper test after them",
      err is None and [x for x in w.log if x in RIM] == RIM
      and not w.went_on and at(w, "docks are done") == 10 ** 6)
XYB = dict(step="nozzle_xy", center=(28.6, 213.8), shift=(.33, -.1))
w, m, err = go(answers={"nozzles clean": "ok"}, **XYB)
check("X/Y on the bowl: the plate off, the pin first, only X and Y saved, the"
      " plate back on", err is None
      and at(w, "Build plate off") < at(w, "TARGET=PROBE")
      < at(w, "MEASURE TARGET=T0") < at(w, "SAVE AXES=XY")
      < at(w, "Build plate on") and "AXES=Z" not in " ".join(w.log)
      and not any("HEIGHT" in x for x in w.log) and "saved" in w.done)
w, m, err = go(answers={"nozzles clean": "ok", "X and Y of": "keep"}, **XYB)
check("... kept as it was: nothing saved", err is None
      and "SAVE AXES" not in " ".join(w.log) and w.done == "nothing saved")
XYP = dict(step="nozzle_xy")
w, m, err = go(answers={"Where does": "print"}, **XYP)
check("X/Y with a print: asked before it heats, the result refused or shown"
      " before it is saved, no plate off", err is None
      and at(w, "Print four") < at(w, "KILN_ALIGN_CYLINDERS TOOLS=0,1,2,3")
      < at(w, "RESULT REF=0") < at(w, "cylinders are measured")
      < at(w, "RESULT REF=0 APPLY=1") and at(w, "Build plate") > 10 ** 5)
w, m, err = go(answers={"Where does": "print", "are measured": "keep"}, **XYP)
check("... not saved", err is None and "APPLY" not in " ".join(w.log))
w, m, err = go(answers={"Where does": "print"}, unmeasured=1,
               fail="KILN_ALIGN_CYLINDERS TOOLS", **XYP)
check("the pin gave up: measured again on the hot plate, not printed again",
      err is None and at(w, "measurement stopped") < at(w, "_MEASURE TOOLS=")
      < at(w, "RESULT REF=0") and sum(
          x.startswith("KILN_ALIGN_CYLINDERS ") for x in w.log) == 1)
w, m, err = go(answers={"Where does": "print", "stopped": "stop"},
               unmeasured=1, fail="KILN_ALIGN_CYLINDERS TOOLS", **XYP)
check("... given up: the bed off, failed", err is not None
      and at(w, "_CYLINDERS_END") < 10 ** 5 and at(w, "RESULT") > 10 ** 5)
w, m, err = go(answers={"Where does": "print"},
               fail="KILN_ALIGN_CYLINDERS TOOLS", **XYP)
check("the print itself failed: no measuring offered", err is not None
      and at(w, "measurement stopped") > 10 ** 5)

CLEAN = dict(step="nozzle_heights", params={'CLEAN': '1'})
w, m, err = go(answers={"T2: clean": "skip", "T3: clean": "end"}, **CLEAN)
check("cleaning: T0 and T1 heated in the hand and turned off, nothing moves",
      err is None and [x for x in w.log if "TOOL_TEMP" in x] == [
          "KILN_TOOL_TEMP T=0 S=250", "KILN_TOOL_TEMP T=0 S=0",
          "KILN_TOOL_TEMP T=1 S=250", "KILN_TOOL_TEMP T=1 S=0"]
      and all(x[0] == "?" or x in ("M84", "wait") or "TOOL_TEMP" in x
              or x == "done" for x in w.log))
check("the heater goes off before the tool goes back",
      at(w, "T=0 S=0") < at(w, "Put T0 back"))
w, m, err = go(answers={"T0: clean": "heat", "T1: clean": "end",
                        "still in its dock": "skip"}, stuck=True, **CLEAN)
check("a tool still in its dock is not heated", err is None
      and at(w, "still in its dock") < 99
      and not any("TOOL_TEMP" in x for x in w.log))
w, m, err = go(answers={"T0: clean": "heat", "T1: clean": "end",
                        "back in its dock": "ok"},
               back_in=["Wipe T0"], **CLEAN)
check("put back while hot: the heater goes off before the question (%s)"
      % (w.done,), err is None and "T0 cleaned" in w.done and not w.hot
      and at(w, "T=0 S=0") < at(w, "? T0 is back in its dock")
      and at(w, "? Put T0 back") == 10 ** 6)
w, m, err = go(answers={"T0: clean": "heat", "T1: clean": "end",
                        "back in its dock": "skip"},
               back_in=["Wipe T0"], **CLEAN)
check("... and not clean: not counted (%s)" % (w.done,),
      err is None and "no nozzle cleaned" in w.done and not w.hot)
w, m, err = go(answers={"T0: clean": "heat", "T1: clean": "end",
                        "back in its dock": "again"},
               back_in=["Wipe T0"], **CLEAN)
check("... heated again", err is None and "T0 cleaned" in w.done
      and sum("T=0 S=250" in x for x in w.log) == 2 and not w.hot)
w, m, err = go(answers={"T0: clean": "heat", "T1: clean": "end"},
               back_in=["Put T0 back"], **CLEAN)
check("back in its dock: the page goes on by itself", err is None
      and "T0 cleaned" in w.done)
# --- A filament change, step by step ------------------------------------
def fil(n, there):
    return lambda w: w.filament.__setitem__(n, there)


CHANGE = {"Take the old": fil(1, False), "Push the new": fil(1, True)}
w, m, err = go(step="filament_change", params={'T': '1'}, material='ABS',
               answers={"What goes": "PLA"}, hands=CHANGE)
order = ["Take T1 off", "Take the old", "What goes into T1", "Push the new",
         "Put T1 back", "Load T1", "LOAD_FILAMENT T=1 TEMP=260", "come out"]
check("a change: off its dock, cut and out, the new one in, back, loaded"
      " (%s, %s)" % (err, w.done), err is None
      and [at(w, x) for x in order] == sorted(at(w, x) for x in order)
      and at(w, "come out") < 10 ** 6 and w.done == "T1: PLA loaded")
check("... purged at the hotter of the two (ABS out, PLA in)",
      any("T=1 TEMP=260" in x for x in w.log))
check("... the old spool's color and maker forgotten",
      any("TYPE=PLA COLOR= TEMP= SPOOL_ID= VENDOR=" in x for x in w.log))
check("... nothing heats or moves before the last question",
      not any(x.startswith(("G28", "SELECT", "LOAD")) or "S=2" in x
              for x in w.log[:at(w, "? Load T1")]))
w, m, err = go(step="filament_change", params={}, material='PLA',
               answers={"Which toolhead": "t3", "What goes": "PETG"},
               hands={"Take the old": fil(3, False),
                      "Push the new": fil(3, True)})
check("no T=: asked which one", err is None and w.done == "T3: PETG loaded")
w, m, err = go(step="filament_change", params={'T': '7'})
check("T=7: refused (%s)" % (err,), err and "0 to 3" in err)
w, m, err = go(step="filament_change", params={'T': '1'}, stuck=True,
               hands={"still in its dock": lambda w: setattr(
                   w, 'stuck', False), **CHANGE})
check("\"in my hand\" while it is docked: asked again", err is None
      and sum("still in its dock" in x for x in w.log) == 1)
w, m, err = go(step="filament_change", params={'T': '1'}, answers={},
               hands={"There is still": fil(1, False),
                      "Push the new": fil(1, True)})
check("the old one not out yet: said so", err is None
      and at(w, "There is still filament in T1") < at(w, "What goes"))
w, m, err = go(step="filament_change", params={'T': '1'},
               hands={"Take the old": fil(1, False),
                      "sees no filament": fil(1, True)})
check("the new one not at the sensor: said so", err is None
      and at(w, "sensor sees no filament") < at(w, "LOAD_FILAMENT"))
w, m, err = go(step="filament_change", params={'T': '1'}, hands=CHANGE,
               answers={"come out": ["more", "more", "ok"]})
check("purge more, twice", err is None
      and sum("PURGE_FILAMENT T=1" in x for x in w.log) == 2)
w, m, err = go(step="filament_change", params={'T': '1'}, hands=CHANGE,
               answers={"come out": ["none", "ok"]})
check("nothing comes out: off its dock again, pushed in again, loaded again",
      err is None and sum("LOAD_FILAMENT" in x for x in w.log) == 2
      and sum("Push the new" in x for x in w.log) == 2)
w, m, err = go(step="filament_change", params={'T': '1'}, hands={
    "Take the old": lambda w: w.filament.__setitem__(1, False), **CHANGE},
    back_in=["Take the old"])
check("the page goes on by itself once the old one is out", err is None)
w, m, err = go(answers={"Wipe T0": "abort"}, **CLEAN)
check("aborted with a hot nozzle: its heater is turned off",
      err and w.log[-1] == "KILN_TOOL_TEMP T=0 S=0")

print("%d failed" % (fails,) if fails else "all passed")
sys.exit(1 if fails else 0)
