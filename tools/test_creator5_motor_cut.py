#!/usr/bin/env python3
# creator5_motor on main board firmware from before open loop's current cut
# below the hold current (no STEPGLUE_CUT_BELOW_HOLD): the hold current
# stays at 1.0 A or less, with one message for the board.
import os
import sys
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(ROOT, 'klipper', 'creator5', 'extras'))
import creator5_motor as cm  # noqa: E402

fails = 0


def check(name, ok):
    global fails
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    fails += not ok


class Err(Exception):
    pass


class GCmd:
    error = Err

    def __init__(self, **params):
        self.params, self.said = params, []

    def get_float(self, name, default=None):
        return self.params.get(name, default)

    def respond_info(self, msg):
        self.said.append(msg)


def board(new):
    consts = {'STEPGLUE': '1', 'STEPGLUE_STAGEC': '1'}
    if new:
        consts['STEPGLUE_CUT_BELOW_HOLD'] = '1'
    return types.SimpleNamespace(get_constants=lambda: consts,
                                 is_fileoutput=lambda: True)


def motor(mcu, name, run, hold, said):
    m = object.__new__(cm.Creator5Motor)
    obj = types.SimpleNamespace(respond_info=said.append,
                                wait_moves=lambda: None)
    m.printer = types.SimpleNamespace(lookup_object=lambda n, d=None: obj)
    m.stepper_name, m.mcu, m.sent = name, mcu, []
    m.run_current, m.hold_wanted = run, hold
    m.hold_current = run if hold is None else hold
    m.hold_delay, m.max_current, m.old_cut = .5, 2., False
    m.query_cmd = None
    m._velocity_now = lambda: None
    m.oid = 1
    m.set_current_cmd = types.SimpleNamespace(send=m.sent.append)
    m._check_cut()
    return m


for new in (True, False):
    said, mcu = [], board(new)
    x, y, z = [motor(mcu, 'stepper_' + a, run, hold, said) for a, run, hold in
               (('x', 1.8, None), ('y', 1.8, None), ('z', 1., 1.))]
    for m in (x, y, z):
        m._handle_ready()
    want = 1.8 if new else 1.
    what = "new" if new else "old"
    check("%s firmware: X and Y hold %.1f A, Z 1.0 A" % (what, want),
          (x.hold_current, y.hold_current, z.hold_current)
          == (want, want, 1.))
    check("%s firmware: %s" % (what, "no message" if new else "one message,"
                               " naming X and Y only"),
          said == [] if new else len(said) == 1
          and "stepper_x and stepper_y hold" in said[0]
          and "stepper_z" not in said[0])
    x.cmd_MOTOR_SET_CURRENT(GCmd(CURRENT=.8))
    low = x.hold_current
    x.cmd_MOTOR_SET_CURRENT(GCmd(CURRENT=1.8))
    check("%s firmware: MOTOR_SET_CURRENT down and up: hold %.1f, %.1f A"
          % (what, low, x.hold_current), (low, x.hold_current) == (.8, want)
          and x.sent[-1] == [1, 1800, round(want * 1000), 500])
    g = GCmd(HOLDCURRENT=1.5)
    x.cmd_MOTOR_SET_CURRENT(g)
    check("%s firmware: HOLDCURRENT=1.5 gives %.1f A" % (what,
                                                         x.hold_current),
          x.hold_current == (1.5 if new else 1.)
          and any("limited" in s for s in g.said) != new)

# The firmware's side has the constant
with open(os.path.join(ROOT, 'klipper', 'creator5', 'motor', 'stepglue',
                       'stepglue_klipper.c')) as f:
    check("stepglue_klipper.c declares it",
          'DECL_CONSTANT("STEPGLUE_CUT_BELOW_HOLD", 1);' in f.read())

print("%d failed" % (fails,) if fails else "all passed")
sys.exit(1 if fails else 0)
