#!/usr/bin/env python3
"""creator5_dock_zone (klipper/creator5/extras/creator5_dock_zone.py), the
Creator 5 tool docks' area that only the tool change enters: the geometry
(paths, not only end points; the edges outside), the tool change's
allowance, homing, unhomed axes, the slow way straight out of a dock, the
config checks, and the area against creator5.cfg, the measured docks, the
purge spot and the wiper's keep_out. The tool change's side (its gate, its
moves) is in test_creator5_toolchange.py; the print macros' moves are
checked against the area in test_creator5_print_macros.py.

usage: python3 tools/test_creator5_dock_zone.py
"""
import configparser
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "klipper", "creator5", "extras"))
import creator5_dock_zone as dz  # noqa: E402

logging.disable(logging.CRITICAL)
fails = 0


def check(name, cond):
    global fails
    print("%s %s" % ("ok  " if cond else "FAIL", name))
    fails += not cond


class ConfigError(Exception):
    pass


class MoveError(Exception):
    pass


class Config:
    error = ConfigError

    def __init__(self, printer, opts=None):
        self.printer, self.opts = printer, opts or {}

    def get_printer(self):
        return self.printer

    def get(self, name, default):
        return self.opts.get(name, default)

    def getfloat(self, name, default, above=None, maxval=None):
        v = float(self.opts.get(name, default))
        if (above is not None and v <= above) or (maxval is not None
                                                  and v > maxval):
            raise ConfigError("%s out of range" % (name,))
        return v


class Move:
    def __init__(self, start, end):
        self.start_pos = tuple(start) + (0.,) * (4 - len(start))
        self.end_pos = tuple(end) + (0.,) * (4 - len(end))
        self.accel, self.speed = 3000., None

    def move_error(self, msg):
        return MoveError(msg)

    def limit_speed(self, speed, accel):
        self.speed = speed
        self.accel = min(self.accel, accel)


class Kin:
    def __init__(self):
        self.limits = [(-5., 310.), (-5., 257.), (-2., 262.)]
        self.checked = []

    def check_move(self, move):
        self.checked.append(move)


class Toolhead:
    def __init__(self):
        self.kin = Kin()
        self.pos = [150., 100., 20., 0.]

    def get_kinematics(self):
        return self.kin

    def get_position(self):
        return list(self.pos)


class Rail:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


class Changer:
    def __init__(self, approach_x=250.):
        self.approach_x = approach_x


class GCmd:
    def __init__(self, params):
        self.params = params

    def get(self, name, default):
        return self.params.get(name, default)


class GCode:
    """Klipper's register_command: func None takes the old one off"""
    def __init__(self, printer):
        self.printer = printer
        self.commands = {}

    def register_command(self, cmd, func, when_not_ready=False, desc=None):
        if func is None:
            return self.commands.pop(cmd, None)
        if cmd in self.commands:
            raise ConfigError("gcode command %s already registered" % (cmd,))
        self.commands[cmd] = func


class Printer:
    def __init__(self, changer=True, approach_x=250.):
        self.handlers = {}
        self.objects = {'toolhead': Toolhead(), 'gcode': GCode(self)}
        self.homed = []     # the G28s that reached safe_z_home's/homing's
        self.objects['gcode'].commands['G28'] = (
            lambda gcmd: self.homed.append(sorted(gcmd.params)))
        if changer:
            self.objects['creator5_toolchange'] = Changer(approach_x)

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def register_event_handler(self, event, cb):
        self.handlers.setdefault(event, []).append(cb)

    def send(self, event, *args):
        for cb in self.handlers.get(event, []):
            cb(*args)

    def config_error(self, msg):
        return ConfigError(msg)

    command_error = MoveError


def make(opts=None, **kw):
    p = Printer(**kw)
    zone = dz.load_config(Config(p, opts))
    p.send("klippy:connect")
    return p, zone


def move(p, start, end):
    """Through the kinematics' check_move: the error text, or None"""
    m = Move(start, end)
    try:
        p.objects['toolhead'].kin.check_move(m)
    except MoveError as e:
        return str(e)
    return None


# Measured docks (Creator 5 Pro, stock's extruder.json via unit.cfg)
DOCK_X = [297.3943, 296.9713, 296.9082, 297.3249]
DOCK_Y = [55.6661, 105.36, 155.4572, 205.1493]

# --- The area --------------------------------------------------------------
p, zone = make()
check("default area: X 256-400 Y -10-250, and X 276-400 Y 240-270",
      zone.boxes == ((256., -10., 400., 250.), (276., 240., 400., 270.))
      and zone.x_min == 256.)
check("every measured dock inside it",
      zone.covers((DOCK_X, DOCK_Y)) is None)
err = zone.covers((DOCK_X, DOCK_Y[:3] + [275.]))
check("a dock outside it: named (%s)" % (err,),
      err and err.startswith("T3's dock (X 297.3, Y 275.0) is outside"))

ok = [((100., 100.), (250., 250.), "over the plate"),
      ((150., 100.), (250., 100.), "out to the docks' lane at X 250"),
      ((250., 30.), (250., 255.), "along the lane"),
      ((250., 250.), (274., 250.), "in to the purge spot along Y 250"),
      ((274., 250.), (274., 255.), "the purge spot's Y offset (250-255)"),
      ((274., 255.), (250., 255.), "out of the purge spot"),
      ((250., -5.), (250., 255.), "the whole lane"),
      ((256., -5.), (256., 255.), "along its X edge, end to end"),
      ((256., 100.), (256., 200.), "along its X edge"),
      ((274., 250.), (274., 257.), "up from the purge spot to Y's maximum"),
      ((276., 250.), (276., 260.), "along the back box's X edge")]
for a, b, what in ok:
    err = move(p, a, b)
    check("allowed: %s (%s)" % (what, err), err is None)
bad = [((150., 105.36), (297., 105.36), "into T1's dock"),
       ((262., -20.), (262., 255.), "past every dock, both ends outside"),
       ((250., 10.), (300., 10.), "the front strip, before T0"),
       ((250., -5.), (262., -5.), "the front strip at Y's minimum"),
       ((300., 10.), (300., 29.), "within the front strip"),
       ((250., 100.), (270., 100.), "just past X 256"),
       ((274., 255.), (274., 249.), "down from the purge spot toward T3"),
       ((200., 0.), (310., 140.), "a diagonal through the area"),
       ((250., 250.), (274., 249.99), "a purge spot 0.01 mm into it"),
       ((274., 255.), (290., 255.), "on from the purge spot into the back"
        " step"),
       ((250., 250.), (300., 250.), "along Y 250 past the purge spot (the"
        " boxes overlap: no edge between them)"),
       ((280., 260.), (280., 245.), "within the back corner")]
for a, b, what in bad:
    err = move(p, a, b)
    check("refused: %s (%s)" % (what, err),
          err and err.startswith("Move out of range: X") and
          "only a tool change goes there" in err)
check("refusals counted in the status, the last one kept",
      zone.get_status()['refused'] == len(bad)
      and "tool docks' area" in zone.get_status()['last_refused'])
err = move(p, (297., 105.36, 20.), (297., 105.36, 30.))
check("a Z-only move inside the area (the bed down): allowed (%s)" % (err,),
      err is None)
err = move(p, (297., 105.36, 20., 0.), (297., 105.36, 20., 5.))
check("an E-only move: allowed", err is None)
check("Klipper's own check_move still runs after the area's",
      len(p.objects['toolhead'].kin.checked) == len(ok) + 2)

# --- Straight out of a dock --------------------------------------------------
p, zone = make()
m = Move((297., 105.36), (240., 105.36))
p.objects['toolhead'].kin.check_move(m)
check("from inside, straight out along -X: allowed at exit_speed 20",
      m.speed == 20.)
m = Move((297., 105.36), (280., 105.36))
p.objects['toolhead'].kin.check_move(m)
check("... also when it ends still inside", m.speed == 20.)
for a, b in [((297., 105.36), (297., 120.)), ((297., 105.36),
                                                    (240., 106.)),
                   ((280., 105.36), (297., 105.36))]:
    err = move(p, a, b)
    check("from inside, not straight out (%s -> %s): refused" % (a, b),
          err is not None)
p, zone = make({'keep_out': '256, -10, 400, 250\n276, 240, 400, 270\n'
                            '100, 100, 150, 150'}, approach_x=50.)
err = move(p, (297., 120.), (50., 120.))
check("straight out along -X into another box (a custom one at X 100-150):"
      " refused (%s)" % (err,), err is not None)
m = Move((290., 260.), (260., 260.))
p.objects['toolhead'].kin.check_move(m)
check("straight out of the corner box along -X: allowed at exit_speed",
      m.speed == 20.)
p, zone = make({'exit_speed': '10'})
m = Move((297., 105.36), (200., 105.36))
p.objects['toolhead'].kin.check_move(m)
check("exit_speed: 10", m.speed == 10.)

# --- The tool change's allowance --------------------------------------------
p, zone = make()
with zone.tool_change():
    err = move(p, (250., 105.36), (297., 105.36))
    st = zone.get_status()['tool_change']
check("inside tool_change(): into a dock allowed (%s)" % (err,),
      err is None and st)
check("after it: refused again", zone.depth == 0 and
      move(p, (250., 105.36), (297., 105.36)) is not None)
try:
    with zone.tool_change():
        raise RuntimeError("check failed")
except RuntimeError:
    pass
check("an error inside ends the allowance", zone.depth == 0)
with zone.tool_change():
    with zone.tool_change():
        pass
    err = move(p, (250., 105.36), (297., 105.36))
check("nested: the outer one still allows", err is None and zone.depth == 0)

# --- Homing and unhomed axes --------------------------------------------------
p, zone = make()
kin = p.objects['toolhead'].kin
p.send("homing:home_rails_begin", None, [])
err = move(p, (465., 105.), (0., 105.))
p.send("homing:home_rails_end", None, [])
check("X homing's first move (made-up start through the area): let through (%s)"
      % (err,), err is None)
check("after homing: checked again",
      move(p, (250., 105.), (297., 105.)) is not None)
kin.limits[0] = (1., -1.)
err = move(p, (0., 100.), (0., 150.))
check("X unhomed: a Y move refused (the head may be in a dock) (%s)"
      % (err,), err and "wait for X to be homed" in err)
kin.limits[0] = (-5., 310.)
kin.limits[1] = (1., -1.)
err = move(p, (100., 0.), (270., 0.))
check("Y unhomed: X past 256 refused (%s)" % (err,),
      err and "with Y unhomed" in err)
check("Y unhomed: X up to 256 allowed", move(p, (100., 0.), (256., 0.))
      is None)
kin.limits[1] = (-5., 257.)
kin.limits[2] = (1., -1.)
check("Z unhomed: X/Y checked as usual",
      move(p, (100., 100.), (200., 100.)) is None
      and move(p, (100., 100.), (300., 100.)) is not None)

# --- Homing: a failed one, Y along the docks --------------------------------
def home(p, axis, x=150.):
    """home_rails_begin for one rail with the head at X x: the error, or
    None"""
    p.objects['toolhead'].pos[0] = x
    try:
        p.send("homing:home_rails_begin", object(),
               [Rail('stepper_' + axis)])
    except MoveError as e:
        return str(e)
    return None


p, zone = make()
check("X homing: its first move, from the made-up X past the axis end,"
      " straight along -X through the area: let through",
      home(p, 'x', x=297.) is None
      and move(p, (465., 105.), (0., 105.)) is None)
err = move(p, (300., 105.), (250., 105.))
m = Move((300., 105.), (250., 105.))
p.objects['toolhead'].kin.check_move(m)
check("... any other move while homing is checked as usual (a -X move from"
      " inside at exit_speed; into a dock refused)",
      err is None and m.speed == 20.
      and move(p, (150., 105.), (297., 105.)) is not None)
# A G28 that fails: no home_rails_end
check("a failed homing (no home_rails_end) leaves the area checking every"
      " move: into a dock, refused",
      zone.homing and move(p, (150., 105.), (297., 105.)) is not None
      and move(p, (150., 105.), (300., 105.)) is not None)
p.send("stepper_enable:motor_off")
check("... and Klipper's motor off after it ends the homing state",
      zone.homing is False)
p, zone = make()
check("homing ends: back to the usual checks",
      home(p, 'x') is None and (p.send("homing:home_rails_end", None, [])
                                or True)
      and zone.homing is False
      and move(p, (465., 105.), (0., 105.)) is not None)
p, zone = make()
err = home(p, 'y', x=297.)
check("G28 Y with the head past X 256 (in a dock): refused before"
      " anything moves (%s)" % (err,),
      err and err.startswith("Homing refused: G28 Y with the head at X"
                             " 297.000") and zone.homing is False)
check("G28 Y with the head at X 256 or less: runs", home(p, 'y', x=256.)
      is None and move(p, (256., 390.), (256., 0.)) is None)
p, zone = make()
p.objects['toolhead'].kin.limits[0] = (1., -1.)
err = home(p, 'y', x=0.)
check("G28 Y with X unhomed: refused (%s)" % (err,),
      err and "waits for X to be homed" in err)
check("G28 Z (no X/Y rail): not refused", home(p, 'z', x=297.) is None)


# --- G28 itself: G28 Y checked before anything moves -------------------------
def g28(p, x=150., **axes):
    """The G28 command with the head at X x: the error, or None"""
    p.objects['toolhead'].pos[0] = x
    p.homed[:] = []
    try:
        p.objects['gcode'].commands['G28'](GCmd(axes))
    except MoveError as e:
        return str(e)
    return None


p, zone = make()
err = g28(p, x=297., Y='0')
check("G28 Y with the head past X 256: refused by G28 itself, nothing"
      " homed or hopped, so Klipper keeps the motors on (%s)" % (err,),
      err and err.startswith("Homing refused: G28 Y with the head at X"
                             " 297.000") and p.homed == []
      and zone.homing is False)
check("... counted in the status", zone.get_status()['refused'] == 1)
p.objects['toolhead'].kin.limits[0] = (1., -1.)
err = g28(p, x=0., Y='0')
check("G28 Y with X unhomed: refused by G28 itself (%s)" % (err,),
      err and "G28 X first" in err and p.homed == [])
check("G28 Y Z with X unhomed: refused too",
      g28(p, x=0., Y='0', Z='0') is not None and p.homed == [])
for axes, what in (({'X': '0', 'Y': '0'}, "G28 X Y"), ({}, "plain G28"),
                   ({'X': '0'}, "G28 X"), ({'Z': '0'}, "G28 Z")):
    err = g28(p, x=297., **axes)
    check("%s with X unhomed, the head maybe in a dock: passed on (X homes"
          " first) (%s)" % (what, err), err is None
          and p.homed == [sorted(axes)])
p.objects['toolhead'].kin.limits[0] = (-5., 310.)
err = g28(p, x=256., Y='0')
check("G28 Y at X 256: passed on (%s)" % (err,), err is None
      and p.homed == [['Y']])

# --- The fast path: same answers, less work ---------------------------------
import random  # noqa: E402
import timeit  # noqa: E402
p, zone = make()
kin = p.objects['toolhead'].kin
rnd = random.Random(5)
diff = 0
for i in range(20000):
    a = (rnd.uniform(-10., 320.), rnd.uniform(-10., 275.))
    b = (rnd.uniform(-10., 320.), rnd.uniform(-10., 275.))
    if i % 4 == 0:
        b = (a[0], b[1])
    if i % 8 == 1:
        a, b = (256., a[1]), (rnd.choice((256., 250.)), b[1])
    for homed in ((True, True), (False, True), (True, False)):
        kin.limits[0] = (-5., 310.) if homed[0] else (1., -1.)
        kin.limits[1] = (-5., 257.) if homed[1] else (1., -1.)
        got = move(p, a, b)
        zone.x_front = -1e9     # no fast path: the full check
        want = move(p, a, b)
        zone.x_front = zone.x_min + dz.EPS
        diff += (got is None) != (want is None)
check("fast path: the same answer as the full check for 60,000 random"
      " moves, homed and not (%d differ)" % (diff,), diff == 0)
kin.limits[0], kin.limits[1] = (-5., 310.), (-5., 257.)
m = Move((100., 100., 1., 0.), (180., 150., 1., 2.))
n = 50000
fast = min(timeit.repeat(lambda: zone._check(m), number=n, repeat=3)) / n
zone.x_front = -1e9
full = min(timeit.repeat(lambda: zone._check(m), number=n, repeat=3)) / n
zone.x_front = zone.x_min + dz.EPS
check("fast path: a print move checked in %.2f us, %.1fx quicker than the"
      " full check's %.2f us" % (fast * 1e6, full / fast, full * 1e6),
      fast < full / 2.)

# --- Config ---------------------------------------------------------------
for opts, what in [({'keep_out': '256, 30, 250, 250'}, "x_min >= x_max"),
                   ({'keep_out': '256, -10, 400, 250\n276, 240, 270, 270'},
                    "the second box x_min >= x_max"),
                   ({'keep_out': '256, -10, 400, 250\nnope'}, "not numbers"),
                   ({'keep_out': '\n'}, "no box"),
                   ({'keep_out': '256, 250, 400, 30'}, "y_min >= y_max"),
                   ({'keep_out': '256, 30, 400'}, "three values"),
                   ({'exit_speed': '0'}, "exit_speed 0"),
                   ({'exit_speed': '150'}, "exit_speed past 100")]:
    try:
        make(opts)
        err = None
    except ConfigError as e:
        err = str(e)
    check("config refused: %s (%s)" % (what, err), err is not None)
try:
    make(approach_x=260.)
    err = None
except ConfigError as e:
    err = str(e)
check("approach_x inside the area: config error (%s)" % (err,),
      err and "approach_x 260.0 is inside" in err)
p, zone = make(changer=False)
check("no tool change: the area still applies",
      move(p, (250., 100.), (297., 100.)) is not None)

# --- The config files -----------------------------------------------------
cfg = configparser.RawConfigParser(strict=False, inline_comment_prefixes=('#',))
cfg.read(os.path.join(ROOT, "klipper", "creator5", "creator5.cfg"))
check("creator5.cfg loads [creator5_dock_zone] with the default area",
      cfg.has_section('creator5_dock_zone')
      and not cfg.has_option('creator5_dock_zone', 'keep_out'))
check("... and the docks' lane and purge spot outside it",
      cfg.getfloat('purge_box', 'clear_x') <= 256.
      and cfg.getfloat('purge_box', 'y') >= 250.)
pr = configparser.RawConfigParser(strict=False, inline_comment_prefixes=('#',))
pr.read(os.path.join(ROOT, "klipper", "creator5", "print.cfg"))
wipe = tuple(tuple(float(v) for v in line.split(','))
             for line in pr.get('kiln_nozzle_wipe', 'keep_out').splitlines()
             if line.strip())
check("the wiper's keep_out is the same area (%s)" % (wipe,),
      wipe == zone.boxes)

print("%d failed" % (fails,) if fails else "all passed")
sys.exit(1 if fails else 0)
