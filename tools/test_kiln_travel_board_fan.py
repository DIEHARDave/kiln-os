#!/usr/bin/env python3
# kiln_travel and kiln_board_fan (klipper/creator5/extras): the travel speed
# and the main board fan's speed, saved in save_variables, against fakes (no
# Klipper needed); the Creator 5's config sections and the modules that
# move at the travel speed.
import configparser
import os
import shlex
import sys
import importlib
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, os.path.join(ROOT, 'klipper', 'common', 'extras'))
sys.path.insert(0, os.path.join(ROOT, 'klipper', 'creator5', 'extras'))
import kiln_travel  # noqa: E402
import kiln_board_fan  # noqa: E402

FAILED = []


def check(name, ok):
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    if not ok:
        FAILED.append(name)


class CommandError(Exception):
    pass


class GCmd:
    def __init__(self, params):
        self.params = params
        self.said = []

    def get_float(self, name, default=None):
        return float(self.params[name]) if name in self.params else default

    def get_int(self, name, default=None):
        return int(self.params[name]) if name in self.params else default

    def error(self, msg):
        return CommandError(msg)

    def respond_info(self, msg):
        self.said.append(msg)


class SaveVariables:
    def __init__(self, saved):
        self.vars = dict(saved)

    def get_status(self, et):
        return {'variables': dict(self.vars)}


class GCode:
    def __init__(self, p):
        self.p, self.commands = p, {}

    def register_command(self, name, fn, desc=None):
        self.commands[name] = fn

    def run_script_from_command(self, script):
        args = shlex.split(script)
        assert args[0] == 'SAVE_VARIABLE', script
        kv = dict(a.split('=', 1) for a in args[1:])
        self.p.sv.vars[kv['VARIABLE']] = float(kv['VALUE'])
        self.p.saves.append(script)


class ControllerFan:
    """Mainline controller_fan's attributes and its once-a-second callback
    (klippy/extras/controller_fan.py)"""
    def __init__(self, fan_speed=1., idle_speed=None, idle_timeout=5):
        self.fan_speed = fan_speed
        self.idle_speed = fan_speed if idle_speed is None else idle_speed
        self.idle_timeout = idle_timeout
        self.last_on = idle_timeout
        self.active = False
        self.speed = 0.

    def callback(self):
        speed = 0.
        if self.active:
            self.last_on = 0
            speed = self.fan_speed
        elif self.last_on < self.idle_timeout:
            speed = self.idle_speed
            self.last_on += 1
        self.speed = speed


class Reactor:
    NOW, NEVER = 0., float('inf')

    def __init__(self):
        self.now = 100.
        self.timers = {}

    def monotonic(self):
        return self.now

    def register_timer(self, fn, when=NEVER):
        t = len(self.timers)
        self.timers[t] = [fn, when]
        return t

    def update_timer(self, t, when):
        self.timers[t][1] = self.now if when == self.NOW else when

    def advance(self, seconds, fans=()):
        """Run time forward in 0.5 s steps: due timers, then (each whole
        second) the fans' callbacks"""
        end = self.now + seconds
        while self.now < end - 1e-9:
            self.now += .5
            for t in self.timers.values():
                while t[1] <= self.now:
                    t[1] = t[0](self.now)
            if abs(self.now - round(self.now)) < 1e-9:
                for f in fans:
                    f.callback()


class ConfigError(Exception):
    pass


class Printer:
    def __init__(self, saved=None, objects=None):
        self.sv = SaveVariables(saved or {})
        self.gcode = GCode(self)
        self.saves = []
        self.handlers = {}
        self.reactor = Reactor()
        self.objects = {'save_variables': self.sv, 'gcode': self.gcode}
        self.objects.update(objects or {})

    def lookup_object(self, name, default=Exception):
        if name in self.objects:
            return self.objects[name]
        if default is Exception:
            raise KeyError(name)
        return default

    def load_object(self, config, name):
        return self.objects[name]

    def register_event_handler(self, event, fn):
        self.handlers[event] = fn

    def config_error(self, msg):
        return ConfigError(msg)

    def get_reactor(self):
        return self.reactor

    def is_shutdown(self):
        return False

    def connect(self):
        self.handlers['klippy:connect']()


class Config:
    def __init__(self, printer, opts, printer_opts=None,
                 name='kiln_board_fan'):
        self.printer, self.opts, self.name = printer, opts, name
        self.printer_opts = printer_opts or {}

    def get_printer(self):
        return self.printer

    def get_name(self):
        return self.name

    def get(self, name, default=None):
        return self.opts.get(name, default)

    def getfloat(self, name, default=None, minval=None, maxval=None,
                 above=None):
        v = float(self.opts[name]) if name in self.opts else default
        if v is None:
            return v
        if (minval is not None and v < minval) or (
                maxval is not None and v > maxval) or (
                above is not None and v <= above):
            raise ConfigError("%s out of range" % (name,))
        return v

    def getsection(self, name):
        assert name == 'printer'
        return Config(self.printer, self.printer_opts)

    def error(self, msg):
        return ConfigError(msg)


def run(p, cmd, **params):
    g = GCmd({k: str(v) for k, v in params.items()})
    try:
        p.gcode.commands[cmd](g)
        return None, g.said
    except CommandError as e:
        return str(e), g.said


# --- kiln_travel ------------------------------------------------------------
def travel(saved=None, opts=None, max_velocity=600.):
    p = Printer(saved)
    kt = kiln_travel.KilnTravel(Config(p, opts or {},
                                       {'max_velocity': max_velocity}))
    p.objects['kiln_travel'] = kt
    p.connect()
    return p, kt


p, kt = travel()
st = kt.get_status(0)
check("travel: 600 mm/s by default, feedrate 36000, 100 to max_velocity",
      st == {'speed': 600., 'feedrate': 36000., 'default': 600.,
             'min_speed': 100., 'max_speed': 600.})
p, kt = travel({'travel_speed': 350.})
check("travel: the saved speed at the start", kt.get_speed() == 350.)
for bad in (50., 700., 'fast'):
    p, kt = travel({'travel_speed': bad})
    check("travel: a saved %r outside the range is not used" % (bad,),
          kt.get_speed() == 600.)
p, kt = travel()
err, _ = run(p, 'SET_TRAVEL_SPEED', SPEED=250)
check("SET_TRAVEL_SPEED SPEED=250: used and saved (%s, %s)"
      % (err, p.saves),
      err is None and kt.get_speed() == 250.
      and kt.get_status(0)['feedrate'] == 15000.
      and p.saves == ['SAVE_VARIABLE VARIABLE=travel_speed VALUE=250.0'])
err, _ = run(p, 'SET_TRAVEL_SPEED', SPEED=250)
check("SET_TRAVEL_SPEED: the same speed again saves nothing",
      err is None and len(p.saves) == 1)
for bad in (99, 601, 0):
    err, _ = run(p, 'SET_TRAVEL_SPEED', SPEED=bad)
    check("SET_TRAVEL_SPEED SPEED=%s refused (%s), the speed kept"
          % (bad, err), err is not None and kt.get_speed() == 250.)
err, _ = run(p, 'SET_TRAVEL_SPEED', SPEED=400, SAVE=0)
check("SET_TRAVEL_SPEED SAVE=0: used, not saved",
      err is None and kt.get_speed() == 400. and len(p.saves) == 1)
err, _ = run(p, 'SET_TRAVEL_SPEED', RESET=1)
check("SET_TRAVEL_SPEED RESET=1: the default, saved",
      err is None and kt.get_speed() == 600.
      and p.sv.vars['travel_speed'] == 600.)
err, said = run(p, 'SET_TRAVEL_SPEED')
check("SET_TRAVEL_SPEED alone reports (%s)" % (said,),
      err is None and said and '600' in said[0])
p, kt = travel(max_velocity=400., opts={'speed': '400'})
check("travel: max_speed follows max_velocity",
      kt.get_status(0)['max_speed'] == 400.)
p, kt = travel(max_velocity=215.)
st = kt.get_status(0)
check("travel: a printer slower than speed (max_velocity 215): the default"
      " is its top speed, not a config error (%s)" % (st,),
      st['default'] == 215. and st['speed'] == 215.
      and st['max_speed'] == 215. and st['feedrate'] == 215. * 60.)
p, kt = travel(saved={'travel_speed': 600.}, max_velocity=215.)
check("travel: ... a saved 600 above it: not used, the capped default",
      kt.get_status(0)['speed'] == 215.)
try:
    travel(max_velocity=80.)
    ok = False
except ConfigError:
    ok = True
check("travel: max_velocity below min_speed is a config error", ok)


# --- kiln_board_fan ---------------------------------------------------------
def board(saved=None, opts=None, fan=None):
    fan = fan or ControllerFan()
    p = Printer(saved, {'controller_fan board_fan': fan})
    bf = kiln_board_fan.KilnBoardFan(Config(p, opts or {}))
    p.connect()
    return p, bf, fan


p, bf, fan = board()
check("board fan: 100 %% by default, min 50, fan_speed untouched (%s)"
      % (bf.get_status(0),),
      bf.get_status(0) == {'speed': 100., 'default': 100.,
                           'min_speed': 50., 'fan': 'board_fan',
                           'testing': False}
      and fan.fan_speed == 1. and fan.idle_speed == 1.)
p, bf, fan = board({'board_fan_speed': 70.})
check("board fan: the saved 70 % at the start: fan_speed and idle_speed"
      " 0.7", bf.speed == 70. and abs(fan.fan_speed - .7) < 1e-9
      and abs(fan.idle_speed - .7) < 1e-9)
for bad in (40., 120., 'loud'):
    p, bf, fan = board({'board_fan_speed': bad})
    check("board fan: a saved %r outside the range is not used" % (bad,),
          bf.speed == 100. and fan.fan_speed == 1.)
p, bf, fan = board()
err, _ = run(p, 'SET_BOARD_FAN', SPEED=60)
check("SET_BOARD_FAN SPEED=60: applied and saved (%s, %s)" % (err, p.saves),
      err is None and abs(fan.fan_speed - .6) < 1e-9
      and abs(fan.idle_speed - .6) < 1e-9
      and p.saves == ['SAVE_VARIABLE VARIABLE=board_fan_speed VALUE=60.0'])
for bad in (49, 101, 0):
    err, _ = run(p, 'SET_BOARD_FAN', SPEED=bad)
    check("SET_BOARD_FAN SPEED=%s refused (%s), the speed kept"
          % (bad, err), err is not None and abs(fan.fan_speed - .6) < 1e-9)
err, _ = run(p, 'SET_BOARD_FAN', RESET=1)
check("SET_BOARD_FAN RESET=1: back to 100 %, saved",
      err is None and fan.fan_speed == 1.
      and p.sv.vars['board_fan_speed'] == 100.)
p, bf, fan = board(fan=ControllerFan(0.8, 0.4))
err, _ = run(p, 'SET_BOARD_FAN', SPEED=60)
check("board fan: a config's fan_speed 0.8 is the default, idle_speed kept"
      " at half of it", bf.default == 80. and err is None
      and abs(fan.fan_speed - .6) < 1e-9 and abs(fan.idle_speed - .3) < 1e-9)
p, bf, fan = board(fan=ControllerFan(0.3))
check("board fan: a config's fan_speed under min_speed starts at min_speed",
      bf.default == 50. and abs(fan.fan_speed - .5) < 1e-9)
try:
    p = Printer()
    kiln_board_fan.KilnBoardFan(Config(p, {'fan': 'nope'}))
    p.connect()
    ok = False
except ConfigError:
    ok = True
check("board fan: a missing [controller_fan] is a config error", ok)
try:
    board(fan=ControllerFan(idle_timeout=0))
    ok = False
except ConfigError:
    ok = True
check("board fan: an idle_timeout of 0 is a config error (no fan test)", ok)

# The fan test: idle printer, fan off; TEST runs it at the setting
p, bf, fan = board({'board_fan_speed': 60.})
r = p.reactor
r.advance(10, [fan])
check("fan test: the idle fan is off first", fan.speed == 0.)
err, said = run(p, 'SET_BOARD_FAN', TEST=10)
r.advance(1, [fan])
check("SET_BOARD_FAN TEST=10: the idle fan runs at the 60 %% setting (%s, %s)"
      % (err, said), err is None and abs(fan.speed - .6) < 1e-9
      and bf.get_status(0)['testing'])
r.advance(8, [fan])
check("fan test: still running after 9 s",
      abs(fan.speed - .6) < 1e-9 and bf.get_status(0)['testing'])
r.advance(2 + fan.idle_timeout + 1, [fan])
check("fan test: over after 10 s, then off after idle_timeout",
      fan.speed == 0. and not bf.get_status(0)['testing'])
err, _ = run(p, 'SET_BOARD_FAN', SPEED=80, TEST=5)
r.advance(1, [fan])
check("SET_BOARD_FAN SPEED=80 TEST=5: saved, and the test runs at 80 %",
      err is None and abs(fan.speed - .8) < 1e-9
      and p.sv.vars['board_fan_speed'] == 80.)
err, _ = run(p, 'SET_BOARD_FAN', TEST=0)
r.advance(fan.idle_timeout + 2, [fan])
check("SET_BOARD_FAN TEST=0: the test stops, the fan goes off",
      err is None and fan.speed == 0. and not bf.get_status(0)['testing'])
for bad in (-1, 61):
    err, _ = run(p, 'SET_BOARD_FAN', TEST=bad)
    check("SET_BOARD_FAN TEST=%s refused (%s)" % (bad, err), err is not None)
p, bf, fan = board(fan=ControllerFan(1., 0.5))
run(p, 'SET_BOARD_FAN', TEST=3)
p.reactor.advance(1, [fan])
check("fan test with an idle_speed of half: the test runs at the setting,"
      " idle_speed back to half after", abs(fan.speed - 1.) < 1e-9)
p.reactor.advance(4, [fan])
check("  ... and after it", abs(fan.idle_speed - .5) < 1e-9)
fan.active = True
p.reactor.advance(1, [fan])
check("board fan: with the motors on the fan runs at the setting as before",
      fan.speed == 1.)


# --- The power supply's fan: a second one, faster with the load --------------
class Heater:
    def __init__(self):
        self.power = self.target = 0.

    def get_status(self, eventtime):
        return {'power': self.power, 'target': self.target}


def psu(saved=None):
    fan = ControllerFan(idle_timeout=60)
    hot = [Heater() for _ in range(4)]
    motors = {'stepper_x': False, 'stepper_y': False}
    p = Printer(saved, {
        'controller_fan psu_fan': fan, 'heaters': types.SimpleNamespace(
            lookup_heater=lambda n: hot[int(n[1:])]),
        'stepper_enable': types.SimpleNamespace(
            lookup_enable=lambda n: types.SimpleNamespace(
                is_motor_enabled=lambda: motors[n]))})
    f = kiln_board_fan.load_config_prefix(Config(p, {
        'min_speed': 30., 'default_speed': 30.,
        'load_heaters': 'h0, h1, h2, h3', 'label': 'Power supply fan',
        'load_steppers': 'stepper_x, stepper_y'}, name='kiln_board_fan psu'))
    p.connect()
    p.handlers['klippy:ready']()

    def go(seconds=3):
        fan.active = any(motors.values()) or any(h.target for h in hot)
        p.reactor.advance(seconds, [fan])
        return round(fan.speed * 100.)
    return p, f, fan, hot, motors, go


p, f, fan, hot, motors, go = psu()
check("psu fan: off with nothing on, 30 % by default", go() == 0
      and f.speed == f.default == 30.)
motors['stepper_x'] = True
check("psu fan: the motors alone: the setting", go() == 30)
hot[1].target = 245.
check("psu fan: a hotend with a target: 50 % at least", go() == 50)
hot[1].power = 1.
check("psu fan: motors and one hotend at full power, 75 W of 120: 62 %% (%s)"
      % (f.get_status(0),), go() == 62 and f.get_status(0)['watts'] == 75.)
hot[2].target, hot[2].power = 245., 1.
check("psu fan: two: 100 %", go() == 100)
for h in hot:
    h.target = h.power = 0.
motors['stepper_x'] = False
check("psu fan: all off: on at 80 % at most for 60 s", go(50) == 80)
check("  ... then off", go(15) == 0)
motors['stepper_x'] = True
check("psu fan: back to the setting with the motors", go() == 30)
err, _ = run(p, 'SET_PSU_FAN', SPEED=70)
check("SET_PSU_FAN SPEED=70: applied and saved under its own name (%s)"
      % (p.saves,), err is None and go() == 70
      and p.saves == ['SAVE_VARIABLE VARIABLE=psu_fan_speed VALUE=70.0'])
hot[0].target, hot[0].power, hot[1].power = 200., 1., 1.
check("psu fan: the setting is its least, the load still goes above", go()
      == 100)
check("SET_PSU_FAN SPEED=29 refused", run(p, 'SET_PSU_FAN', SPEED=29)[0])
check("the board's command isn't this fan's", 'SET_BOARD_FAN' not in
      p.gcode.commands if hasattr(p.gcode, 'commands') else True)
p, f, fan, hot, motors, go = psu({'psu_fan_speed': 40.})
run(p, 'SET_PSU_FAN', TEST=5)
check("SET_PSU_FAN TEST=5: runs at the saved 40 % with nothing on",
      go(2) == 40)

# --- The board's fan: faster on a hot board ----------------------------------
def warm(saved=None, sensor=True, **opts):
    fan, chip = ControllerFan(idle_timeout=5), {'temperature': 40.}
    objects = {'controller_fan board_fan': fan}
    if sensor:
        objects['temperature_sensor mainboard'] = types.SimpleNamespace(
            get_status=lambda et: dict(chip))
    p = Printer(saved, objects)
    o = {'min_speed': 40., 'default_speed': 40.,
         'temperature_sensor': 'mainboard'}
    o.update(opts)
    f = kiln_board_fan.KilnBoardFan(Config(p, o))
    p.connect()
    p.handlers['klippy:ready']()

    def go(temp, on=True, seconds=3):
        chip['temperature'], fan.active = temp, on
        p.reactor.advance(seconds, [fan])
        return round(fan.speed * 100.)
    return p, f, go


p, f, go = warm()
got = [go(t) for t in (0., 40., 54.4, 54.5, 56., 58., 60., 64.9, 65., 90.)]
check("board fan by temperature: the setting, then the ramp to 100 %% at 65 C"
      " (%s)" % (got,), got == [40, 40, 40, 40, 40, 53, 67, 99, 100, 100])
check("  ... and back down as it cools", go(50.) == 40)
check("  ... status has the temperature and the speed now (%s)"
      % (f.get_status(0),), f.get_status(0)['temperature'] == 50.
      and f.get_status(0)['running'] == 40.
      and 'watts' not in f.get_status(0))
check("  ... the setting itself doesn't move", go(65.) == 100
      and f.speed == 40. and not p.saves)
check("  ... motors off on a hot board: the ramp's speed, then off",
      go(65., on=False, seconds=3) == 100
      and go(65., on=False, seconds=8) == 0)
run(p, 'SET_BOARD_FAN', SPEED=80)
check("  ... a higher setting stays the least", go(60.) == 80
      and go(65.) == 100)
try:
    warm(sensor=False)
    check("  ... a missing sensor is a config error", False)
except ConfigError as e:
    check("  ... a missing sensor is a config error (%s)" % (e,), True)
try:
    warm(full_temp=50.)
    check("  ... full_temp below ramp_temp refused", False)
except ConfigError:
    check("  ... full_temp below ramp_temp refused", True)


# --- The modules that travel --------------------------------------------------
extras = types.ModuleType("extras")
extras.__path__ = [os.path.join(ROOT, "klipper", d, "extras")
                   for d in ("creator5", "common")]
sys.modules["extras"] = extras
tc = importlib.import_module("extras.creator5_toolchange")
import purge_box as pb  # noqa: E402
import kiln_nozzle_wipe as nw  # noqa: E402


class KT:
    def __init__(self, speed):
        self.speed = speed

    def get_speed(self):
        return self.speed


def mod(**attrs):
    o = types.SimpleNamespace(**attrs)
    return o


for name, fn, attr in (
        ("creator5_toolchange", tc.Creator5Toolchange._travel
         if hasattr(tc, 'Creator5Toolchange') else None, 'travel_speed'),
        ("purge_box", pb.PurgeBox._xy_speed, 'speed'),
        ("kiln_nozzle_wipe", nw.KilnNozzleWipe._travel
         if hasattr(nw, 'KilnNozzleWipe') else None, 'travel_speed')):
    if fn is None:
        check("%s: has a travel speed method" % (name,), False)
        continue
    without = mod(printer=Printer(), **{attr: 100.})
    with_kt = mod(printer=Printer(objects={'kiln_travel': KT(320.)}),
                  **{attr: 100.})
    check("%s: [kiln_travel]'s speed where configured, its own %s without"
          % (name, attr),
          fn(without) == 100. and fn(with_kt) == 320.)


# --- The Creator 5's config ---------------------------------------------------
def read(path):
    cp = configparser.RawConfigParser(strict=False)
    with open(path) as f:
        cp.read_string(f.read())
    return cp


cfg = read(os.path.join(ROOT, 'klipper', 'creator5', 'creator5.cfg'))
pcfg = read(os.path.join(ROOT, 'klipper', 'creator5', 'print.cfg'))
check("creator5.cfg: [kiln_travel] speed 600 (max_velocity), min 100",
      cfg.has_section('kiln_travel')
      and float(cfg.get('kiln_travel', 'speed')) == 600.
      and float(cfg.get('kiln_travel', 'min_speed')) == 100.
      and float(cfg.get('printer', 'max_velocity')) == 600.)
check("creator5.cfg: both fans have a setting, OpenCreator's speeds the least"
      " and the default",
      all(cfg.get(sec, 'fan') == fan
          and float(cfg.get(sec, 'min_speed')) == low
          and float(cfg.get(sec, 'default_speed')) == low
          and cfg.has_section('controller_fan ' + fan)
          for sec, fan, low in (
              ('kiln_board_fan', 'board_fan', 40.),
              ('kiln_board_fan psu', 'heater_board_fan', 30.))))
check("no travel speed of their own left in the modules' sections",
      not cfg.has_option('creator5_toolchange', 'travel_speed')
      and not cfg.has_option('purge_box', 'speed')
      and not pcfg.has_option('kiln_nozzle_wipe', 'travel_speed'))
with open(os.path.join(ROOT, 'klipper', 'creator5', 'print.cfg')) as f:
    text = f.read()
check("print.cfg: no fixed 600 mm/s (F36000) travel left",
      '36000' not in text)

print("all passed" if not FAILED else "%d failed" % len(FAILED))
sys.exit(1 if FAILED else 0)
