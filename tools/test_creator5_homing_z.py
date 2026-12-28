#!/usr/bin/env python3
# The bed's last known Z over G28 (creator5_toolchange's _KILN_Z_LIFT and
# event handlers), with Klipper's own homing.py and safe_z_home.py at
# klipper.mk's revision, from firmware/builds/klipper-mainline: they decide
# which events come, and Z homes through the probe. Skipped without it.
import importlib.util
import os
import re
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
REPO = os.path.join(ROOT, 'firmware', 'builds', 'klipper-mainline')
EXTRAS = os.path.join(ROOT, 'klipper', 'creator5', 'extras')
STEP = .01
ZMAX = 262.
fails = 0


def check(name, ok):
    global fails
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    fails += not ok


with open(os.path.join(ROOT, 'buildroot', 'package', 'klipper',
                       'klipper.mk')) as f:
    REV = re.search(r'^KLIPPER_VERSION\s*=\s*(\S+)', f.read(), re.M).group(1)


def klipper(name):
    r = subprocess.run(['git', '-C', REPO, 'show',
                        '%s:klippy/extras/%s.py' % (REV, name)],
                       capture_output=True, text=True)
    if r.returncode:
        print("skipped: no firmware/builds/klipper-mainline checkout with %s"
              % (REV[:9],))
        sys.exit(0)
    mod = types.ModuleType(name)
    mod.__package__ = 'extras'
    sys.modules['extras.' + name] = mod
    exec(compile(r.stdout, name + '.py', 'exec'), mod.__dict__)
    return mod


pkg = types.ModuleType('extras')
pkg.__path__ = []
sys.modules['extras'] = pkg
sys.modules['extras.manual_probe'] = pkg.manual_probe = types.ModuleType(
    'manual_probe')
homing, safe_z_home = klipper('homing'), klipper('safe_z_home')
sys.path.insert(0, EXTRAS)
spec = importlib.util.spec_from_file_location(
    'creator5_toolchange', os.path.join(EXTRAS, 'creator5_toolchange.py'))
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)


class Err(Exception):
    pass


class GCmd:
    error = Err

    def __init__(self, **params):
        self.params, self.said = params, []

    def get(self, name, default=None):
        return self.params.get(name, default)

    def get_int(self, name, default=None):
        return int(self.params.get(name, default))

    def get_command(self):
        return 'G28'

    def respond_info(self, msg):
        self.said.append(msg)


class Stepper:
    def __init__(self, printer, axis):
        self.p, self.axis = printer, axis

    def get_name(self):
        return 'stepper_' + 'xyz'[self.axis]

    def is_active_axis(self, axis):
        return axis == 'xyz'[self.axis]

    def get_step_dist(self):
        return STEP

    def get_mcu_position(self, cmd_pos=None):
        return round(self.p.real[self.axis] / STEP)

    def get_past_mcu_position(self, print_time):
        return self.get_mcu_position()

    def mcu_to_commanded_position(self, pos):
        return self.p.pos[self.axis]

    def get_commanded_position(self):
        return self.p.pos[self.axis]

    def calc_position_from_coord(self, coord):
        return coord[self.axis]


class Endstop:
    """Triggers where the axis really is at 0"""
    def __init__(self, stepper):
        self.stepper = stepper

    def get_steppers(self):
        return [self.stepper]

    def home_start(self, *a, **kw):
        return 'completion'

    def home_wait(self, end):
        return 1.


class ProbeEndstop(Endstop):
    def get_position_endstop(self):
        return 0.


class Printer:
    """Printer, toolhead, kinematics, probe and gcode in one; real: where
    each axis really is, pos: what Klipper thinks"""
    command_error = error = Err

    def __init__(self, bed, known=None):
        self.real, self.pos = [50., 50., bed], [0., 0., 0., 0.]
        self.homed, self.handlers, self.lifts = '', {}, []
        self.stop_at = None     # Z homing stops with the bed at this height
        self.steppers = [Stepper(self, a) for a in range(3)]
        self.rails = [types.SimpleNamespace(
            get_endstops=lambda e=(ProbeEndstop if a == 2 else Endstop)(
                self.steppers[a]), a=a: [(e, 'xyz'[a])],
            get_homing_info=lambda: types.SimpleNamespace(
                speed=5., retract_speed=5., retract_dist=2.,
                second_homing_speed=2.))
            for a in range(3)]
        self.szh = szh = object.__new__(safe_z_home.SafeZHoming)
        szh.printer, szh.gcode = self, self
        szh.home_x_pos = szh.home_y_pos = 130.
        szh.z_hop, szh.z_hop_speed, szh.speed = 10., 3., 100.
        szh.max_z, szh.move_to_previous = ZMAX, False
        ph = object.__new__(homing.PrinterHoming)
        ph.printer = self
        szh.prev_G28 = ph.cmd_G28
        self.mod = mod = object.__new__(tc.Creator5Toolchange)
        mod.printer, mod.reactor = self, self
        mod.homed_z, mod.saved_z = known, None
        mod.z_valid, mod.home_hop = True, None
        mod.homes_z = mod.lifted = False
        mod.recover_margin, mod.recover_min_lift = 3., 2.
        for event, name in (
                ("homing:home_rails_begin", '_homing_begin'),
                ("homing:homing_move_begin", '_homing_move_begin'),
                ("homing:home_axes", '_homing_done'),
                ("toolhead:set_position", '_position_set'),
                ("gcode:command_error", '_homing_failed')):
            self.handlers[event] = getattr(mod, name)

    def lookup_object(self, name, default=None):
        if name == 'motion_report':
            return None
        return self.szh if name == 'safe_z_home' else self

    def send_event(self, event, *args):
        if event in self.handlers:
            self.handlers[event](*args)
        self.mod._note_z(0.)        # its timer may run at any of them

    # reactor, printer, gcode
    def monotonic(self):
        return 0.

    def get_reactor(self):
        return self

    def get_start_args(self):
        return {}

    def is_shutdown(self):
        return False

    def motor_off(self):
        self.homed = ''

    def create_gcode_command(self, command, line, params):
        return GCmd(**params)

    # toolhead
    def get_position(self):
        return list(self.pos)

    def set_position(self, pos, homing_axes=''):
        self.pos = list(pos)
        self.homed = "".join(sorted(set(self.homed) | set(homing_axes)))
        self.send_event("toolhead:set_position")

    def _go(self, coord):
        for a, v in enumerate(coord[:3]):
            if v is not None:
                self.real[a] += v - self.pos[a]
                self.pos[a] = v
        self.real[2] = min(self.real[2], ZMAX)      # the bottom stop

    def move(self, coord, speed):
        self._go(coord)

    def manual_move(self, coord, speed):
        if coord[2:]:
            self.lifts.append(coord[2] - self.pos[2])
        self._go(coord)

    def drip_move(self, coord, speed, completion):
        for a in range(3):
            if coord[a] != self.pos[a]:
                if a == 2 and self.stop_at is not None:
                    self._go([None, None,
                              self.pos[2] + self.stop_at - self.real[2]])
                    raise Err("stopped")
                self._go([None] * a + [self.pos[a] - self.real[a]])

    def get_status(self, eventtime):
        return {'homed_axes': self.homed, 'axis_maximum': (310., 257., ZMAX)}

    def get_last_move_time(self):
        return 0.

    def flush_step_generation(self):
        pass

    def dwell(self, t):
        pass

    # kinematics
    def get_kinematics(self):
        return self

    def get_steppers(self):
        return self.steppers

    def calc_position(self, spos):
        return [spos['stepper_' + a] for a in 'xyz']

    def clear_homing_state(self, axes):
        self.homed = "".join(a for a in self.homed if a not in axes)

    def home(self, state):
        for a in state.get_axes():
            force, to = [None] * 4, [None] * 4
            force[a], to[a] = 393., 0.
            state.home_rails([self.rails[a]], force, to)

    # probe
    def start_probe_session(self, gcmd):
        return self

    def run_probe(self, gcmd):
        hmove = homing.HomingMove(
            self, [(self.rails[2].get_endstops()[0][0], 'probe')])
        hmove.homing_move(self.pos[:2] + [-2., 0.], 5., probe_pos=True)

    def pull_probed_results(self):
        return [types.SimpleNamespace(bed_z=self.pos[2])]

    def end_probe_session(self):
        pass

    def g28(self, axes=''):
        """The G28 macro (probe-common.cfg); the lifts it made"""
        self.lifts = []
        try:
            self.mod.cmd_LIFT(GCmd(HOMES_Z=int(not axes or 'Z' in axes)))
            self.szh.cmd_G28(GCmd(**{a: '' for a in axes}))
        except Err as e:
            self.send_event("gcode:command_error")
            return str(e)
        self.mod._note_z(0.)
        return None


def near(a, b):
    return a is not None and abs(a - b) < .05


# A print start: G28 X Y, then G28 Z
p = Printer(255., known=255.)
err = p.g28('XY')
check("near the bottom, G28 X Y: a 4 mm lift, the bed at 259 known (%s, %s)"
      % (p.lifts, p.mod.known_z()), err is None and near(p.lifts[0], 4.)
      and near(p.mod.known_z(), 259.) and near(p.real[2], 259.))
err = p.g28('Z')
check("then G28 Z: 2 mm, and the full 10 mm down after homing (%s, bed %.2f)"
      % (err, p.real[2]), err is None and near(p.lifts[0], 2.)
      and near(p.real[2], 10.))
check("the bed is followed again (%s)" % (p.mod.known_z(),),
      near(p.mod.known_z(), 10.))
p.manual_move([None, None, .2], 5.)
p.mod._note_z(0.)
p.motor_off()
err = p.g28()
check("the bed at 0.2, motors off, G28: 10 mm down, not 2 (%s)" % (p.lifts,),
      err is None and near(p.lifts[0], 10.) and near(p.mod.known_z(), 10.))

# Interrupted
for axes in ('', 'Z'):
    p = Printer(255., known=255.)
    if axes:
        p.g28('XY')
    p.stop_at = 120.
    err = p.g28(axes)
    check("G28 %s stopped at Z 120: the bed's height is unknown (%s)"
          % (axes, p.mod.known_z()), err and p.mod.known_z() is None)
    p.stop_at = None
    p.g28('XY')
    check("   the next lift is the full 10 mm (%s)" % (p.lifts[0],),
          near(p.lifts[0], 10.) and p.mod.known_z() is None)
    err = p.g28('Z')
    check("   and a G28 Z follows the bed again (%s)" % (p.mod.known_z(),),
          err is None and near(p.mod.known_z(), 10.))

# Refused: G28 Z without X and Y comes after the lift, and the lift counts
p = Printer(240., known=240.)
err = p.g28('Z')
check("G28 Z without X/Y: refused, its lift counted (%s, bed %.0f)"
      % (p.mod.known_z(), p.real[2]),
      err and near(p.mod.known_z(), p.real[2]) and p.szh.z_hop == 10.)
p.mod.cmd_LIFT(GCmd(HOMES_Z=0))
p.send_event("gcode:command_error")
check("refused before the lift: nothing added", near(p.mod.known_z(), 250.))

# Probing with Z homed (a mesh) keeps the known height
p = Printer(100.)
p.g28()
p.mod.cmd_LIFT(GCmd(HOMES_Z=1))
p.send_event("gcode:command_error")     # a G28 refused before it moved
p.run_probe(None)
p.mod._note_z(0.)
check("a probe with Z homed: still followed (%s)" % (p.mod.known_z(),),
      p.mod.z_valid and near(p.mod.known_z(), 0.))

# The macro tells _KILN_Z_LIFT whether Z homes
with open(os.path.join(ROOT, 'klipper', 'creator5', 'probe-common.cfg')) as f:
    expr = re.search(r'_KILN_Z_LIFT HOMES_Z=\{(.*)\}', f.read()).group(1)
got = [eval(expr, {'params': dict.fromkeys(a, '')})
       for a in ('', 'Z', 'XYZ', 'X', 'XY')]
check("G28's HOMES_Z for '', Z, XYZ, X, XY: %s" % (got,),
      got == [1, 1, 1, 0, 0])

print("%d failed" % (fails,) if fails else "all passed")
sys.exit(1 if fails else 0)
