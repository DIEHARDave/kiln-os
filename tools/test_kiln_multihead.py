#!/usr/bin/env python3
"""kiln_multihead_change, _align and _offsets (klipper/common/extras) with a
printer that is not the Creator 5: the U1 starting points in docs/multihead
on a simulated U1-like machine (docks along X, heads latched by a slide, an
extruder and a contact per head), and with printers that have one to four
carriages. The Creator 5's own tests cover the shared code with its docks and
grip motor.

usage: python3 tools/test_kiln_multihead.py
"""
import importlib
import logging
import math
import os
import random
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
extras = types.ModuleType("extras")
extras.__path__ = [os.path.join(ROOT, "klipper", "common", "extras"),
                   os.path.join(ROOT, "docs", "multihead")]
sys.modules["extras"] = extras
tc = importlib.import_module("extras.u1_toolchange")
ta = importlib.import_module("extras.u1_tool_align")
mo = importlib.import_module("extras.kiln_multihead_offsets")
mc = importlib.import_module("extras.kiln_multihead_change")
logging.disable(logging.CRITICAL)
fails = 0
DOCK_X = [35., 102.7, 170.2, 237.7]
SLIDE = [1, -1, -1, -1]
CHANGE = {'enable': True, 'dry_run': False,
          'dock_x': "35, 102.7, 170.2, 237.7", 'dock_y': 332.2,
          'slide': "1, -1, -1, -1",
          'seated_buttons': "seated_t0, seated_t1, seated_t2, seated_t3"}


def check(name, ok):
    global fails
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    fails += not ok


class Err(Exception):
    pass


class Config:
    error = Err

    def __init__(self, p, opts):
        self.p, self.opts = p, opts

    def get_printer(self):
        return self.p

    def get(self, name, default=Err):
        v = self.opts.get(name, default)
        if v is Err:
            raise Err("missing " + name)
        return v if v is None else str(v)

    def getfloat(self, name, default=Err, **kw):
        v = self.opts.get(name, default)
        if v is Err:
            raise Err("missing " + name)
        return v if v is None else float(v)

    def getint(self, name, default=None, **kw):
        return int(self.opts.get(name, default))

    def getboolean(self, name, default=None):
        return self.opts.get(name, default)


class GCmd:
    error = Err

    def __init__(self, p, params):
        self.p, self.params = p, params

    def get(self, name, default=None):
        return self.params.get(name, default)

    def get_int(self, name, default=None):
        return int(self.params.get(name, default))

    def respond_info(self, msg):
        self.p.said.append(msg)


class Touch:
    """Head n's contact: a ring touched from inside, a floor below"""
    def __init__(self, p, n):
        self.p, self.n = p, n

    def add_stepper(self, s):
        self.p.steppers += 1

    def query_endstop(self, t):
        return False


class Printer:
    """Printer, G-code, toolhead and the machine in one"""
    error = command_error = Err
    NEVER = 9e9

    def __init__(self, on=-1, contacts_fail=0):
        self.pos, self.homed = [100., 100., 20., 0.], 'xyz'
        self.origin_z = 0.
        self.on, self.contacts_fail = on, contacts_fail
        self.in_dock = [n != on for n in range(4)]
        self.connected = on >= 0
        self.moves, self.ran, self.said, self.steppers = [], [], [], 0
        self.commands, self.handlers, self.vars = {}, {}, {}
        self.hit, self.shift, self.used = [], [(0., 0., 0.)] * 4, []
        self.objects = {'gcode': self, 'toolhead': self, 'gcode_move': self,
                        'homing': self, 'pins': self, 'save_variables':
                        types.SimpleNamespace(get_status=lambda t: {
                            'variables': self.vars})}
        for n in range(4):
            self.objects['extruder%s' % (n or '',)] = self
            for kind in ('dock', 'grip', 'seated'):
                self.objects['gcode_button %s_t%d' % (kind, n)] = (
                    types.SimpleNamespace(get_status=lambda t, k=kind, n=n: {
                        'state': 'PRESSED' if self.reads(k, n)
                        else 'RELEASED'}))

    def reads(self, kind, n):
        if kind == 'dock':
            return self.in_dock[n]
        return self.on == n and (kind == 'seated' or self.connected)

    # printer, reactor, gcode
    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def add_object(self, name, obj):
        self.objects[name] = obj

    def register_event_handler(self, event, cb):
        self.handlers.setdefault(event, []).append(cb)

    def register_command(self, name, cb, desc=None):
        self.commands[name] = cb

    def get_reactor(self):
        return self

    config_error = Err

    def is_shutdown(self):
        return False

    def monotonic(self):
        return self.__dict__.setdefault('now', 0.)

    def pause(self, until):
        self.now = until

    def respond_info(self, msg):
        self.said.append(msg)

    def run_script_from_command(self, script):
        self.ran.append(script)
        if script.startswith("SAVE_VARIABLE"):
            name, value = script[len("SAVE_VARIABLE VARIABLE="):].split(
                " VALUE=")
            self.vars[name] = eval(value)

    def reset_last_position(self):
        pass

    # toolhead
    def get_status(self, t):
        return {'homed_axes': self.homed, 'axis_maximum': (271., 335., 275.),
                'homing_origin': (0., 0., self.origin_z, 0.)}

    def get_position(self):
        return list(self.pos)

    def get_last_move_time(self):
        return 0.

    def get_kinematics(self):
        return types.SimpleNamespace(get_steppers=lambda: [1, 2, 3])

    def wait_moves(self):
        pass

    def manual_move(self, coord, speed):
        old = list(self.pos)
        for i, v in enumerate(coord):
            if v is not None:
                self.pos[i] = v
        self.moves.append((tuple(self.pos[:3]), speed))
        dx, dy = self.pos[0] - old[0], self.pos[1] - old[1]
        if max(old[1], self.pos[1]) > 250. and dx and dy:
            self.hit.append("slanted near the docks")
        if self.pos[1] < 332. or not dx:
            if (old[1] > 332.) != (self.pos[1] > 332.) and self.on < 0 \
                    and min(abs(self.pos[0] - x) for x in DOCK_X) > .01 \
                    and self.pos[1] > 332.:
                self.hit.append("in beside a dock")
            return
        for n, x in enumerate(DOCK_X):      # a slide in dock n
            if abs(old[0] - x) < .01 and self.in_dock[n] \
                    and abs(self.pos[0] - x - SLIDE[n] * 10.) < .01:
                self.on, self.in_dock[n] = n, False
                self.connected = self.contacts_fail <= 0
                self.contacts_fail -= 1
            elif self.on == n and abs(self.pos[0] - x) < .01:
                self.on, self.in_dock[n] = -1, True

    # the ring
    def setup_pin(self, kind, pin):
        return Touch(self, int(pin[-1]))

    def probing_move(self, endstop, to, speed, check_movement=True):
        self.used.append(endstop.n)
        dx, dy, dz = self.shift[endstop.n]
        cx, cy, floor, start = 13.1 + dx, 232.8 + dy, dz, self.pos[:3]
        if to[2] < start[2] - 1e-9:
            if to[2] > floor:
                raise Err("No trigger on probe after full movement")
            self.pos[2] = floor
            return list(self.pos[:3])
        d = [to[i] - start[i] for i in (0, 1)]
        f = [start[0] - cx, start[1] - cy]
        a = d[0] ** 2 + d[1] ** 2
        b = 2. * (f[0] * d[0] + f[1] * d[1])
        c = f[0] ** 2 + f[1] ** 2 - 36.
        k = (-b + math.sqrt(b * b - 4. * a * c)) / (2. * a)
        if k > 1.:
            raise Err("No trigger on probe after full movement")
        self.pos[0], self.pos[1] = start[0] + k * d[0], start[1] + k * d[1]
        return list(self.pos[:3])


def changer(options=None, **kw):
    p = Printer(**kw)
    p.objects['kiln_multihead_offsets'] = mo.load_config(Config(p, {}))
    mod = tc.load_config(Config(p, dict(CHANGE, **(options or {}))))
    for cb in p.handlers["klippy:connect"]:
        cb()
    return p, mod


def run(p, cmd, **params):
    try:
        p.commands[cmd](GCmd(p, params))
    except Err as e:
        return str(e)
    return None


# --- Changing heads
for first in (-1, 0, 2):
    for to in range(4):
        if to == first:
            continue
        p, mod = changer(on=first)
        p.vars['tool_offset_t%d' % to] = [.1, -.2, .3]
        err = run(p, "SELECT_TOOL", T=str(to))
        check("from %d to T%d (%s, %s)" % (first, to, err, p.hit),
              err is None and p.on == to and not p.hit
              and mod.tool_number() == to
              and p.in_dock == [n != to for n in range(4)]
              and p.pos[:3] == [100., 100., 20.]
              and p.ran[-1] == "SET_GCODE_OFFSET X=0.1000 Y=-0.2000 Z=0.3000"
              " MOVE=0")
        view = p.objects['toolchanger']
        p.origin_z = .3
        check("T%d: the screens are told its height" % to,
              view.get_status(0.)['head_z_offset'] == .3)
        p.origin_z = .25
        check("T%d: a babystep leaves it" % to,
              view.get_status(0.)['head_z_offset'] == .3)
        p.origin_z = 0.
        check("T%d: an offset cleared (a print start) has no height in it"
              % to, view.get_status(0.)['head_z_offset'] == 0.)
check("its own extruder, no shared motor", any(
    r == "ACTIVATE_EXTRUDER EXTRUDER=extruder3" for r in p.ran)
    and not any("SYNC_EXTRUDER" in r for r in p.ran))
p, mod = changer(on=1)
err = run(p, "UNSELECT_TOOL")
check("put back (%s)" % (err,), err is None and p.on == -1 and all(p.in_dock))
check("seen by kiln_tools and the screens",
      p.objects['toolchanger'].mounted() == -1
      and p.objects['tool T1'].get_status(0.)['detect_state'] == 'absent')
p, mod = changer({'dry_run': True})
run(p, "SELECT_TOOL", T="0")
check("a dry run shows the slide and moves nothing", not p.moves and any(
    "MOVE X=45.000 SPEED=10.0" in ln for ln in mod.last_plan))
p, mod = changer({'enable': False})
err = run(p, "SELECT_TOOL", T="0")
check("off by default: refused (%s)" % (err,), err and not p.moves)
p, mod = changer()
p.pos[:2] = [60., 300.]
err = run(p, "SELECT_TOOL", T="2")
check("begun between the docks: out first, never back in (%s)" % (err,),
      err is None and p.moves[0][0][:2] == (60., 250.)
      and p.pos[:2] == [60., 250.] and not p.hit)

# Contacts that don't reach the carriage
p, mod = changer(contacts_fail=1)
err = run(p, "SELECT_TOOL", T="1")
check("no contact: stops, heaters off, no retry by default (%s)" % (err,),
      err and "TURN_OFF_HEATERS" in p.ran and mod.status == 'error'
      and p.on == 1)
p, mod = changer({'change_retries': 2}, contacts_fail=1)
p.vars['tool_offset_t1'] = [.1, 0., 0.]
err = run(p, "SELECT_TOOL", T="1")
check("change_retries: put back, picked up again, and on (%s)" % (err,),
      err is None and p.on == 1 and mod.tool_number() == 1
      and p.pos[:2] == [100., 100.] and "TURN_OFF_HEATERS" not in p.ran
      and p.ran[-1].startswith("SET_GCODE_OFFSET X=0.1"))
p, mod = changer({'change_retries': 2}, contacts_fail=9)
err = run(p, "SELECT_TOOL", T="1")
check("change_retries: gives up after 2 (%s)" % (err,), err
      and p.contacts_fail == 6 and "TURN_OFF_HEATERS" in p.ran)
p, mod = changer({'change_retries': 2}, contacts_fail=1)
p.in_dock[3] = False
err = run(p, "SELECT_TOOL", T="1")
check("another head missing: no retry", err and p.contacts_fail == 0)

# --- Several carriages
class Carriages(Printer):
    """Any number of carriages on one gantry: each parks past the end of X
    while another works, heads dock at Y 300, a lock holds them"""
    def __init__(self, layout, fixed=()):
        Printer.__init__(self)
        self.layout, self.fixed, self.working = layout, fixed, 0
        self.hold = [c[0] if set(c) & set(fixed) else -1 for c in layout]
        count = sum(len(c) for c in layout)
        self.docked = [n not in fixed for n in range(count)]
        self.xs = [self.park(c) for c in range(len(layout))]
        self.xs[0], self.pos = 100., [100., 100., 20., 0.]
        self.sensors, self.stuck = {}, False
        for n in range(count):
            self.objects['extruder%s' % (n or '',)] = self
            self.sensors[n] = types.SimpleNamespace(
                runout_helper=types.SimpleNamespace(sensor_enabled=True))
            self.objects['filament_motion_sensor m%d' % n] = self.sensors[n]
            for kind in ('dock', 'grip'):
                self.objects['gcode_button %s_t%d' % (kind, n)] = (
                    types.SimpleNamespace(get_status=lambda t, k=kind, n=n: {
                        'state': 'PRESSED' if (
                            self.docked[n] if k == 'dock' else n in self.hold)
                        else 'RELEASED'}))

    @staticmethod
    def park(c):
        return -20. - 5. * c

    def manual_move(self, coord, speed):
        old = list(self.pos)
        self.pos = [o if v is None else v for o, v in zip(old, coord)] \
            + old[len(coord):]
        self.moves.append((tuple(self.pos[:3]), speed))
        self.xs[self.working] = self.pos[0]
        for c, x in enumerate(self.xs):
            if c != self.working and x != self.park(c):
                self.hit.append("carriage %d isn't parked" % (c,))
        if max(old[1], self.pos[1]) > 250. and old[0] != self.pos[0]:
            self.hit.append("sideways between the docks")
        if old[1] < 300. <= self.pos[1]:
            n = round((self.pos[0] - 40.) / 30.)
            if (self.hold[self.working] == -1) != self.docked[n]:
                self.hit.append("T%d's dock is %s" % (
                    n, "taken" if self.docked[n] else "empty"))

    def run_script_from_command(self, script):
        self.ran.append(script)
        words = dict(w.split('=') for w in script.split() if '=' in w)
        if script.startswith("SAVE_GCODE_STATE"):
            self.saved = list(self.pos)
        elif script.startswith("RESTORE_GCODE") and words['MOVE'] == '1':
            self.manual_move(self.saved[:3], 10.)
        elif script.startswith("SET_DUAL_CARRIAGE"):
            if not self.stuck:
                self.working = int(words['CARRIAGE'])
                self.pos[0] = self.xs[self.working]
        elif script.startswith("LOCK") and self.pos[1] >= 300.:
            n, on = round((self.pos[0] - 40.) / 30.), words['ON'] == '1'
            if on and self.docked[n]:
                if n not in self.layout[self.working]:
                    self.hit.append("T%d isn't this carriage's" % (n,))
                self.hold[self.working], self.docked[n] = n, False
            elif not on and self.hold[self.working] == n:
                self.hold[self.working], self.docked[n] = -1, True
        elif script.startswith("SET_FILAMENT_SENSOR"):
            self.sensors[int(words['SENSOR'][1:])].runout_helper \
                .sensor_enabled = words['ENABLE'] == '1'


def machine(layout, fixed=(), **options):
    p = Carriages(layout, fixed)

    class Change(mc.MultiheadChange):
        NAME = "test_change"
        TOOLS = sum(len(c) for c in layout)
        CARRIAGES, FIXED = layout, fixed

        def docks(self):
            return [40. + 30. * n for n in range(self.tools)]

        def in_lane(self, pos):
            return pos[1] <= 250.

        def lane_return(self, pos):
            return pos[0], min(pos[1], 250.)

        def active_carriage(self):
            return p.working

        def lane(self, there):
            return [] if there else [('move', None, 250., None, 100.)]

        def at_dock(self, x, on):
            return [('move', x, 250., None, 100.),
                    ('move', None, 300., None, 20.),
                    ('gcode', "LOCK ON=" + on),
                    ('move', None, 250., None, 20.)]

        def drop_steps(self, docks, n, lane=False):
            return (self.sensor_off(n) + self.lane(lane)
                    + self.at_dock(docks[n], '0') + [('check', n, mc.DOCKED)])

        def pick_steps(self, docks, n, released=False, lane=False):
            return (self.lane(lane) + self.at_dock(docks[n], '1')
                    + [('check', n, mc.CARRIAGE)] + self.activate_steps(n)
                    + self.sensor_on(n))

        def switch_steps(self, docks, old, new, lane=False):
            return self.lane(lane) + [
                ('move', p.park(old), None, None, 100.),
                ('gcode', "SET_DUAL_CARRIAGE CARRIAGE=%d" % (new,))]

    opts = {'enable': True, 'dry_run': False, 'motion_sensors': ", ".join(
        "m%d" % n for n in range(Change.TOOLS))}
    opts.update(options)
    mod = Change(Config(p, opts))
    for cb in p.handlers["klippy:connect"]:
        cb()
    mod.follow_carriage()
    return p, mod


M1D = ((0,), (1, 2, 3, 4, 5, 6))
rng = random.Random(7)
for name, layout, fixed in (
        ("a fixed head and a changer (as the Sovol M1D)", M1D, (0,)),
        ("three carriages with two heads each",
         ((0, 1), (2, 3), (4, 5)), ()),
        ("four carriages, no docks", ((0,), (1,), (2,), (3,)), (0, 1, 2, 3)),
        ("changers and a fixed head, heads not in order",
         ((5, 1, 3), (0,), (2, 4, 6, 7)), (0,)),
        ("one carriage, given", ((0, 1, 2, 3),), ())):
    p, mod = machine(layout, fixed)
    count, bad = mod.tools, []
    for i in range(400):
        held, was = list(p.hold), p.working
        use, y = held[was], rng.choice([40., 180., 250., 280.])
        p.pos[:3] = [rng.uniform(0., 200.), y, rng.uniform(.2, 40.)]
        p.xs[was], start, p.ran, p.moves = p.pos[0], list(p.pos), [], []
        n, put = rng.randrange(count), rng.random() < .3
        err = run(p, "UNSELECT_TOOL" if put else "SELECT_TOOL", T=str(n))
        c = mod.carriage_of(n)
        want = list(held)
        if not put:
            want[c], use, was = n, n, c
        elif len(layout) == 1:
            want[0] = use = -1      # T= is ignored: the head in use
        elif n not in fixed and held[c] == n:
            want[c] = -1
            use = -1 if c == was else use
        ok = (err is None and not p.hit and p.hold == want and p.working == was
              and mod.tool_number() == mod.mounted() == use
              and p.docked == [k not in want for k in range(count)]
              and all(p.sensors[k].runout_helper.sensor_enabled == (k == use)
                      for k in range(count)))
        if p.moves:
            # back where it was, or in the lane beside it
            ok = ok and p.pos[:3] == [start[0], min(start[1], 250.), start[2]]
        else:
            ok = ok and p.hold == held
        views = [p.objects['tool T%d' % k].get_status(0.)
                 for k in range(count)]
        ok = ok and [v['mounted'] for v in views] == [
            k in want for k in range(count)] and [
                v['active'] for v in views] == [k == use
                                                for k in range(count)]
        if not ok:
            bad.append((i, n, put, err, list(p.hit), p.hold, want))
            break
    check("%s: 400 changes, nothing lost or in the way %s" % (name, bad),
          not bad)

p, mod = machine(M1D, (0,))
run(p, "SELECT_TOOL", T="3")
p.moves, p.ran = [], []
err = run(p, "SELECT_TOOL", T="0")
check("T3 to T0: only the carriages switch, T3 stays on (%s)" % (err,),
      err is None and p.hold == [0, 3]
      and max(m[0][1] for m in p.moves) <= 250.
      and "ACTIVATE_EXTRUDER EXTRUDER=extruder" in p.ran
      and not any(r.startswith("LOCK") for r in p.ran))
run(p, "SELECT_TOOL", T="3")
check("and back to T3 without its dock", p.hold == [0, 3]
      and not any(r.startswith("LOCK") for r in p.ran))
st = p.objects['toolchanger'].get_status(0.)
check("the status names the carriages (%s, %s)" % (
    st.get('carriage'), st.get('carriages')),
      (st['carriage'], st['carriages']) == (1, [0, 3]))
p.said = []
run(p, "TOOLCHANGE_INFO")
check("TOOLCHANGE_INFO too", "carriage 1 (active): T3" in p.said[-1])
run(p, "SELECT_TOOL", T="0")
p.moves = []
err = run(p, "UNSELECT_TOOL")
check("a fixed head isn't put back (%s)" % (err,),
      err is None and not p.moves and "no dock" in p.said[-1])
p.stuck = True
err = run(p, "SELECT_TOOL", T="4")
check("the carriage that didn't switch: stops, heaters off (%s)" % (err,),
      err and "carriage 0 is active" in err and "TURN_OFF_HEATERS" in p.ran
      and p.hold == [0, 3])
p, mod = machine(M1D, (0,))
p.hold[1], p.docked[2] = -1, False
p.moves = []
err = run(p, "SELECT_TOOL", T="2")
check("a head that is nowhere: refused, nothing moves (%s)" % (err,),
      err and not p.moves and mod.mounted() == -2)
for what, layout, fixed in (("a head twice", ((0, 1), (1, 2)), ()),
                            ("one missing", ((0,), (2,)), ()),
                            ("a fixed head with others", ((0, 1), (2,)),
                             (0,))):
    try:
        machine(layout, fixed)
        ok = False
    except Err:
        ok = True
    check("CARRIAGES with %s: refused" % (what,), ok)

# One head on one carriage, the plain printer (the AD5X), needs no module of
# its own, no switches and no docks; nothing it is asked moves
p = Printer()
p.objects = {k: v for k, v in p.objects.items() if k in (
    'gcode', 'toolhead', 'gcode_move', 'extruder', 'save_variables')}
before = set(p.objects)
mod = mc.load_config(Config(p, {}))
check("one head: in use at once, before Klipper has connected",
      (mod.tool_number(), mod.mounted()) == (0, 0))
for cb in p.handlers["klippy:connect"]:
    cb()
check("one head: no tool changer for the screens (%s)" % (
    sorted(set(p.objects) - before),), set(p.objects) == before)
errs = [run(p, "SELECT_TOOL", T="0"), run(p, "UNSELECT_TOOL"),
        run(p, "TOOLCHANGE_INFO")]
check("one head: every command answers and nothing moves (%s)" % (errs,),
      errs == [None] * 3 and not p.moves and not p.ran)
err = run(p, "SELECT_TOOL", T="1")
check("one head: there is no T1 (%s)" % (err,), err and not p.moves)
st = mod.get_status(0.)
check("one head: the status is the one-carriage one (%s)" % (sorted(st),),
      'carriages' not in st and st['tool_number'] == 0
      and st['docks'] == ["carriage"])
kt = importlib.import_module("extras.kiln_tools")
tools = object.__new__(kt.KilnTools)
tools.printer, tools.changer, tools.hotends = p, None, ['extruder']
tools.count = 1
p.get_extruder = lambda: types.SimpleNamespace(get_name=lambda: 'extruder')
check("one head: kiln_tools says the same without a changer",
      tools.mounted() == mod.mounted() == 0)


class OneAlign(ta.U1ToolAlign):
    TOOLS = 1


p.objects.update(homing=p, pins=p)
align = OneAlign(Config(p, {'enable': True, 'contact_pins': "c0"}))
p.on = 0
errs = [run(p, "TOOL_ALIGN_MEASURE", TARGET="T0"), run(p, "TOOL_ALIGN_SAVE")]
check("one head measured: no offsets, nothing saved (%s)" % (errs,),
      errs == [None] * 2 and not p.vars and "T0" in align.centers
      and "one head" in p.said[-1])

# Measuring reads the head in use, on whichever carriage it is
p, mod = machine(M1D, (0,))
align = object.__new__(ta.U1ToolAlign)
align.printer = align.gcode = p
for n in (0, 4, 0):
    run(p, "SELECT_TOOL", T=str(n))
    align.check_carriage("T%d" % n)
try:
    align.check_carriage("T4")
    ok = False
except Err:
    ok = True
check("TOOL_ALIGN_MEASURE T4 needs T4 in use, not only held", ok
      and p.hold == [0, 4])

# --- Measuring
p = Printer()
p.shift = [(0., 0., 0.), (.31, -.12, .08), (-.2, .15, -.05), (0., .4, .1)]
p.objects['kiln_multihead_offsets'] = store = mo.load_config(Config(p, {}))
p.objects['toolchanger'] = types.SimpleNamespace(
    mounted=lambda: p.on, explain=lambda: "test")
mod = ta.load_config(Config(p, {
    'enable': True, 'contact_pins': "c0, c1, c2, c3"}))
p.handlers["klippy:mcu_identify"][0]()
check("each head's contact stops X, Y and Z", p.steppers == 12)
err = run(p, "TOOL_ALIGN_MEASURE", TARGET="T0")
check("no head on the carriage: refused, nothing moves (%s)" % (err,),
      err and not p.moves)
for n in range(4):
    p.on, p.used = n, []
    err = run(p, "TOOL_ALIGN_MEASURE", TARGET="T%d" % n)
    check("T%d measured with its own contact (%s)" % (n, err),
          err is None and set(p.used) == {n} and len(p.used) == 15)
check("no PROBE target", run(p, "TOOL_ALIGN_MEASURE", TARGET="PROBE"))
err = run(p, "TOOL_ALIGN_SAVE")
check("saved, T0 at 0 (%s): %s" % (err, p.vars), err is None and all(
    max(abs(a - b) for a, b in zip(store.tool_offset(n), p.shift[n])) < .001
    for n in range(4)))
p.on, p.shift[2] = 2, (0., 0., 0.)
run(p, "TOOL_ALIGN_MEASURE", TARGET="T2")
p.vars['tool_offset_t2'] = [0., 0., .7]
run(p, "TOOL_ALIGN_SAVE", AXES="XY")
check("AXES=XY keeps the height", store.tool_offset(2)[2] == .7)

# --- Offsets
p.vars['tool_offset_t3'] = [0., 9., 0.]
check("a saved offset out of range isn't used", store.tool_offset(3) is None)
p.vars['tool_offset_t3'] = [float('nan'), 0., 0.]
check("nor one that is no number", store.tool_offset(3) is None)
try:
    store.set_tool_offset(3, x=.1)
    ok = False
except Err:
    ok = True
check("X alone needs a height first", ok)

print("%d failed" % (fails,) if fails else "all passed")
sys.exit(1 if fails else 0)
