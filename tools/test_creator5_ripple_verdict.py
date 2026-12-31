#!/usr/bin/env python3
"""What the ripple calibration tells the owner at its end (klipper/creator5/
extras/creator5_ripple_calibrate.py): how much ripple went, and measuring
again when too little did. On stand-ins.

usage: python3 tools/test_creator5_ripple_verdict.py
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("ripple", os.path.join(
    ROOT, "klipper", "creator5", "extras", "creator5_ripple_calibrate.py"))
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)
fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print("%s %s" % ("ok  " if ok else "FAIL", name))


check("most of it gone", rc.verdict(3400., 400.)
      == ("88 % less ripple than before", True))
check("too little gone", rc.verdict(3400., 2200.)
      == ("only 35 % less ripple than before", False))
check("nothing gone", rc.verdict(3400., 3400.)[1] is False)
check("smooth already", rc.verdict(500., 490.)
      == ("it was smooth already", True))
check("nothing to measure", rc.verdict(0., 0.)[1])
check("a little left of a little is fine", rc.verdict(1500., 900.)[1])


class Setup:
    """kiln_setup's side: the answers in turn"""
    def __init__(self, ripple, runs, answers):
        self.r, self.runs, self.answers = ripple, list(runs), list(answers)
        self.asked, self.end, self.saved = [], None, False

    def ask(self, title, text, buttons):
        self.asked.append((title, "\n".join(text), [b[1] for b in buttons]))
        got = self.answers.pop(0)
        assert got in self.asked[-1][2], (title, got)
        return got

    def status(self, *a, **k):
        pass

    def run_gcode(self, script):
        if script == "MOTOR_RIPPLE_CALIBRATE":
            x, y = self.runs.pop(0)
            self.r.results = {'stepper_x': x, 'stepper_y': y}

    def result(self, text):
        self.end = text

    def step_done(self, text):
        pass

    def save_and_restart(self, text):
        self.saved = True


def go(runs, answers):
    r = rc.RippleCalibrate.__new__(rc.RippleCalibrate)
    r.printer = type("P", (), {"lookup_object":
                               staticmethod(lambda n, d=None: d)})()
    r.results = {}
    r.setup = s = Setup(r, runs, answers)
    r._step({})
    return s


GOOD, BAD = (3400., 400.), (3400., 2200.)
s = go([(GOOD, GOOD)], ["ok", "save"])
check("a good run: says how much, saves", s.saved
      and "X motor: 88 % less" in s.asked[1][1]
      and "again" not in s.asked[1][2])
s = go([(BAD, GOOD), (GOOD, GOOD)], ["ok", "again", "save"])
check("a poor one offers to measure again first", s.saved
      and "only a little" in s.asked[1][0] and s.asked[1][2][0] == "again"
      and "only a little" not in s.asked[2][0])
s = go([(BAD, GOOD)], ["ok", "drop"])
check("... or not to keep it", not s.saved and s.end == "not kept")
print("%d failed" % fails if fails else "all passed")
raise SystemExit(bool(fails))
