#!/usr/bin/env python3
"""The touch sensors' rest value (klipper/creator5/extras/
creator5_rise_trigger.py): after a firm touch the bowl settles over a few
seconds and the next touch waits for it; one that stays off is an error.
On stand-ins.

usage: python3 tools/test_creator5_rise_trigger.py
"""
import importlib
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
extras = types.ModuleType("extras")
extras.__path__ = [os.path.join(ROOT, "klipper", "creator5", "extras")]
sys.modules["extras"] = extras
sys.modules["extras.trigger_analog"] = types.ModuleType("extras.trigger_analog")
eddy = types.ModuleType("extras.creator5_eddy")
eddy.FreqCountSensor, eddy.FLAG_FREQ, eddy.MAX_RAW = object, 1, 1 << 28
sys.modules["extras.creator5_eddy"] = eddy
rt = importlib.import_module("extras.creator5_rise_trigger")
fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print("%s %s" % ("ok  " if ok else "FAIL", name))


class CommandError(Exception):
    pass


def trigger(direction, settles):
    """A trigger whose sensor reads settles(t) Hz off its rest at t s"""
    now = [0.]
    t = rt.RiseTrigger.__new__(rt.RiseTrigger)
    t.printer = types.SimpleNamespace(
        command_error=CommandError,
        get_reactor=lambda: types.SimpleNamespace(monotonic=lambda: now[0]))
    t.name, t.delta, t.direction = "bowl", 600., direction
    t.session_rest = None
    sos = types.SimpleNamespace(set_filter_design=lambda d: None,
                                set_offset_scale=lambda o, s: None)
    t.trig = types.SimpleNamespace(
        get_sos_filter=lambda: sos, set_raw_range=lambda lo, hi: None,
        set_trigger=lambda kind, v: None)
    t.sensor = types.SimpleNamespace(convert_frequency_to_raw=lambda f: f)

    def rest_value():
        now[0] += .4
        return 1391450. + settles(now[0])
    t.rest_value = rest_value
    return t, now


for direction in ("either", "rise"):
    t, now = trigger(direction, lambda s: 0. if s < 1. else 900. * .5 ** (s - 1.))
    t.arm("first")
    now[0] = 1.
    rest = t.arm("second")
    check("%s: 900 Hz off after a touch: waited %.1f s, then armed at %+.0f"
          % (direction, now[0] - 1., rest - 1391450.),
          1. < now[0] - 1. < 4. and abs(rest - 1391450.) <= 300.)
t, now = trigger("either", lambda s: 0. if s < 1. else -900.)
t.arm("first")
now[0] = 1.
try:
    t.arm("second")
    check("one that stays off is an error", False)
except CommandError as e:
    check("one that stays off is an error after %.0f s (%s)"
          % (now[0] - 1., e), "still reads pressed" in str(e)
          and now[0] - 1. >= rt.SETTLE_TIME)
t, now = trigger("rise", lambda s: 0. if s < 1. else -900.)
t.arm("first")
now[0] = 1.
t.arm("second")
check("rise only: lower than before isn't a press", now[0] < 1.5)
print("%d failed" % fails if fails else "all passed")
sys.exit(bool(fails))
