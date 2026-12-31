#!/usr/bin/env python3
"""Where plastic sticks out on a nozzle, from its touches on the alignment
bowl's rim against the probe pin's (klipper/creator5/extras/
creator5_tool_align.py, plastic()). The touches are a Creator 5 Pro's of
2026-12-31, when T0, T2 and T3 were refused and passed once wiped.

usage: python3 tools/test_creator5_plastic.py
"""
import importlib
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("extras")
pkg.__path__ = [os.path.join(ROOT, "klipper", *d) for d in (
    ("creator5", "extras"), ("common", "extras"))]
sys.modules["extras"] = pkg
ta = importlib.import_module("extras.creator5_tool_align")
fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print("%s %s" % ("ok  " if ok else "FAIL", name))


# Eight touches a circle, the first toward +X, on around by +Y
PIN_1 = [(35.5106, 213.9059), (33.4236, 218.8656), (28.4701, 220.9968),
    (23.4558, 218.9176), (21.4335, 213.9096), (23.4953, 208.9373),
    (28.4676, 206.8502), (33.5009, 208.8726)]  # PROBE p2
T0_LEFT = [(22.9806, 213.6476), (20.9062, 218.5946), (15.9590, 220.7195),
    (10.9384, 218.6719), (9.1054, 213.6508), (11.0157, 208.7041),
    (15.9565, 206.5729), (21.0404, 208.5699)]  # T0 p2
PIN_2 = [(35.5106, 213.9312), (33.4236, 218.8782), (28.4701, 221.0094),
    (23.4558, 218.9429), (21.4397, 213.9285), (23.4952, 208.9499),
    (28.4676, 206.8628), (33.5072, 208.8915)]  # PROBE p2
T0_WIPED = [(22.9806, 213.6223), (20.9188, 218.5946), (15.9527, 220.7385),
    (10.9132, 218.6593), (8.8782, 213.6260), (10.9653, 208.6411),
    (15.9502, 206.5666), (21.0215, 208.5510)]  # T0 p2
T1 = [(22.6899, 213.8123), (20.6028, 218.7846), (15.6367, 220.9285),
    (10.6224, 218.8241), (8.5748, 213.8160), (10.6493, 208.8311),
    (15.6343, 206.7314), (20.7055, 208.7410)]  # T1 p2
T2_FILM = [(22.6273, 213.5473), (20.5149, 218.5702), (15.4856, 220.7142),
    (10.4335, 218.5972), (8.3544, 213.5451), (10.4417, 208.4970),
    (15.4835, 206.3656), (20.6304, 208.4003)]  # T2 p2
PIN_3 = [(35.5106, 213.9059), (33.4173, 218.8593), (28.4638, 220.9905),
    (23.4495, 218.9240), (21.4272, 213.9033), (23.4953, 208.9373),
    (28.4613, 206.8439), (33.4946, 208.8789)]  # PROBE p2
T0_LATER = [(22.9554, 213.6224), (20.9062, 218.5946), (15.9338, 220.7322),
    (10.9006, 218.6467), (8.8593, 213.6198), (10.9464, 208.6348),
    (15.9313, 206.5477), (21.0026, 208.5447)]  # T0 p2
T2_WIPED = [(22.5579, 213.5159), (20.4771, 218.5071), (15.4794, 220.6448),
    (10.4463, 218.5467), (8.3924, 213.5197), (10.4858, 208.5158),
    (15.4771, 206.4098), (20.5293, 208.4636)]  # T2 p2
T3_BOTH = [(22.6019, 213.5979), (20.3762, 218.4821), (15.4987, 220.4743),
    (10.6105, 218.4832), (8.6068, 213.5950), (10.3912, 208.4971),
    (15.4964, 206.2393), (20.8011, 208.2926)]  # T3 p1
PIN_4 = [(35.4980, 213.9059), (33.4236, 218.8656), (28.4638, 220.9905),
    (23.4558, 218.9176), (21.4272, 213.9033), (23.5016, 208.9436),
    (28.4676, 206.8502), (33.4946, 208.8789)]  # PROBE p2
T3_WIPED = [(22.5962, 213.3264), (20.5343, 218.3239), (15.5429, 220.4805),
    (10.4908, 218.3888), (8.4433, 213.3302), (10.5367, 208.3263),
    (15.5469, 206.2392), (20.5801, 208.2994)]  # T3 p2


def found(mine, pin):
    a = ta.Creator5ToolAlign.__new__(ta.Creator5ToolAlign)
    a.touched = {k: v for k, v in (("T0", mine), ("PROBE", pin)) if v}
    return a.plastic("T0")


def sides(f):
    return [i * 45 for i, mm in enumerate(f['sides']) if mm] if f else None


f = found(T0_LEFT, PIN_1)
check("T0: one side, the carriage's: %s" % (f,),
      sides(f) == [180] and not f['around'])
f = found(T3_BOTH, PIN_3)
check("T3: that side and the one across: %s" % (f,),
      sides(f) == [0, 180] and not f['around'])
f = found(T2_FILM, PIN_2)
check("T2: all around, no side: %s" % (f,), f['around'] and sides(f) == [])
for name, mine, pin in (("T0 wiped", T0_WIPED, PIN_2), ("T1", T1, PIN_2),
                        ("T0 later", T0_LATER, PIN_3),
                        ("T2 wiped", T2_WIPED, PIN_3),
                        ("T3 wiped", T3_WIPED, PIN_4)):
    check("%s: nothing" % (name,), found(mine, pin) is None)
check("no pin, no touches or too few of them: nothing", found(T0_LEFT, None)
      is None and found(None, PIN_1) is None
      and found(T0_LEFT[:5], PIN_1) is None)
print("%d failed" % fails if fails else "all passed")
raise SystemExit(bool(fails))
