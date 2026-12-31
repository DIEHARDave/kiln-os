#!/usr/bin/env python3
"""MOTOR_RIPPLE_CALIBRATE where a harmonic doesn't answer the test push the
way the solve assumes (klipper/creator5/extras/creator5_ripple_calibrate.py):
a smaller push the next time, the neighboring speeds' correction, and saying
which spot is still rough. The numbers are a Creator 5 Pro's (2026-12-31): Y
at 30 mm/s forward kept an old 4x correction through six passes, 2,900 nm,
while 15 and 60 mm/s had moved on; their value took it to 100 nm. On a
stand-in motor and stand-in captures: no numpy, no printer.

usage: python3 tools/test_creator5_ripple_stuck.py
"""
import cmath
import importlib.util
import math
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


SPEEDS = (15., 30., 60., 90.)
OLD, RIGHT = 1.6 + 11.2j, -5. - 1.j     # mrad, cos + j sin
STUCK = (4, 30., 0)                     # harmonic, mm/s, forward
NM_PER_MRAD = 230.


class Motor:
    stepper_name = 'stepper_y'
    sense_offset = (74, 85)

    def __init__(self, start):
        self.ripple = [((0., 0.), (0., 0.))] * 8
        self.knots = [[] for _ in range(8)]
        for k in rc.HARMONICS:
            self.set_ripple_schedule(k, [
                (v,) + tuple((c.real, c.imag) for c in (
                    start(k, v, 0), start(k, v, 1))) for v in SPEEDS])

    def set_ripple_schedule(self, k, knots):
        self.knots[k - 1] = [tuple(kn) for kn in knots]

    def ripple_hz(self, v):
        return v / 40.484 * 50

    def ripple_text(self):
        return "terms"


class Plant:
    """The captures: each harmonic's vibration from the terms in use"""
    def __init__(self, answer, right=lambda k, v, d: RIGHT):
        self.answer, self.right = answer, right
        self.n, self.pushes = 0, []
        self.noise, self.at30, self.bumps = 20., 0, ()

    def capture(self, chip, dq, m, v, path, orders, passes=3, reuse=False,
                settle=None):
        self.n += 1
        cap = rc.Capture(m.ripple_hz(v), 1600.)
        for k in orders:
            w2 = (2. * math.pi * k * cap.fe) ** 2 * 1e-6
            for d, dn in enumerate(rc.DIRS):
                term = rc.term_at(m, k, v, d)
                off = term - self.right(k, v, d)
                if k == 4:
                    if (k, v, d) == STUCK:
                        self.pushes.append(abs(term - OLD))
                        off = self.answer(off)
                    amp = off * NM_PER_MRAD * w2
                else:
                    amp = 0j            # nothing to correct
                cap.p[(dn, k)] = [amp, .4j * amp, 0j]
                cap.noise[(dn, k)] = self.noise * w2
        self.at30 += v == 30.
        if v == 30. and self.at30 in self.bumps:
            cap.p[('fwd', 4)] = [9000. * (2. * math.pi * 4 * cap.fe) ** 2
                                 * 1e-6, 0j, 0j]
        return cap


class Gcmd:
    def __init__(self):
        self.said = []

    def respond_info(self, text):
        self.said.append(text)


def old_at_stuck(k, v, d):
    return 0j if k != 4 else OLD if (k, v, d) == STUCK else RIGHT


def run(answer, start=old_at_stuck, passes=3, noise=20., bumps=(), **plant):
    m, g, p = Motor(start), Gcmd(), Plant(answer, **plant)
    p.noise, p.bumps = noise, bumps
    r = rc.RippleCalibrate.__new__(rc.RippleCalibrate)
    r._capture = p.capture
    before, after = r._calibrate(g, None, None, m, {
        k: list(SPEEDS) for k in rc.HARMONICS}, passes, None)
    return m, g, p, before, after, r


def left(m, right=lambda k, v, d: RIGHT):
    return abs(rc.term_at(m, 4, 30., 0) - right(4, 30., 0)) * NM_PER_MRAD


# As the solve assumes: twice the push, twice the answer
m, g, p, before, after, r = run(lambda off: off)
check("an even answer: right the first time (%.0f nm left)" % left(m),
      left(m) < 60. and not r.rough.get('stepper_y'))

# A big push answers wrong (the vibration's timing turns with its size), a
# small one right
m, g, p, before, after, r = run(
    lambda off: off * cmath.exp(1j * 2.2 * max(0., abs(off) - 16.) / 10.),
    start=lambda k, v, d: 0j if k != 4 else OLD,
    right=lambda k, v, d: RIGHT if (k, v, d) == STUCK else OLD)
big, small = max(p.pushes), min(x for x in p.pushes if x > .5)
check("a big push answers wrong: smaller ones next (%.0f, down to %.1f"
      " mrad), no longer rough (%.0f nm left)" % (big, small,
                                          abs(rc.term_at(m, 4, 30., 0) - RIGHT)
                                          * NM_PER_MRAD),
      small < big / 8. and abs(rc.term_at(m, 4, 30., 0) - RIGHT)
      * NM_PER_MRAD < rc.ROUGH_NM)


# No push of any size answers right from here; only near the right value
# does it. Its neighbors' value is near
def nonsense(off):
    if abs(off) < 4.:
        return off
    return 13. * cmath.exp(1j * 7.3 * abs(off) ** 2)


m, g, p, before, after, r = run(nonsense)
check("no push answers right: the neighboring speeds' correction (%.0f nm"
      " before, %.0f left)" % (13. * NM_PER_MRAD, left(m)), left(m) < 200.)
check("... and it says so", any("neighbor" in t for t in g.said))
check("... the other corrections stay", all(
    abs(rc.term_at(m, 4, v, d) - RIGHT) < .5 for v in SPEEDS for d in (0, 1)))
m, g, p, before, after, r = run(nonsense, passes=1)
check("... with one pass too (%.0f nm left)" % left(m), left(m) < 200.)

# On a noisy spot, two checks (the 4th capture of a pass) spoiled by a bump:
# the push gets too small to see, then grows again and finds it (djvalic)
m, g, p, before, after, r = run(
    lambda off: off, start=lambda k, v, d: 0j if k != 4 else OLD, passes=4,
    right=lambda k, v, d: RIGHT if (k, v, d) == STUCK else OLD, noise=900.,
    bumps=(4, 8))
check("a push too small to see grows again (%.0f nm left)" % left(m),
      left(m) < 60. and any("doesn't move" in t for t in g.said))

# Nothing helps: the old value stays and the end names the spot


def far(k, v, d):
    return 40. + 40.j if (k, v, d) == STUCK else RIGHT


m, g, p, before, after, r = run(nonsense, right=far)
check("nothing helps: the value it had stays",
      abs(rc.term_at(m, 4, 30., 0) - OLD) < .2)
rough = r.rough.get('stepper_y') or []
check("... and the end names the spot: %s" % (rough,),
      len(rough) == 1 and "30 mm/s" in rough[0] and "forward" in rough[0])
check("... in the console too", any(
    "still rough" in t and "30 mm/s" in t for t in g.said))


# A good run leaves 550 to 880 nm at some spots (a Creator 5 Pro, 2026-12-31):
# worth a try with the neighbors' correction, not worth naming
def little(off):
    return 880. / NM_PER_MRAD * cmath.exp(1j * 7.3 * abs(off) ** 2)


m, g, p, before, after, r = run(little, right=far)
check("about 880 nm left (%.0f with noise): the neighbors' correction"
      " tried" % (after,), after > rc.ROUGH_NM and any(
          "neighbor" in t for t in g.said))
check("... and the spot isn't named", r.rough.get('stepper_y') == []
      and not any("still rough" in t for t in g.said))


# The screen's run says it and offers to measure again
class Setup:
    def __init__(self, r, runs, answers):
        self.r, self.runs, self.answers = r, list(runs), list(answers)
        self.asked, self.saved = [], False

    def ask(self, title, text, buttons):
        self.asked.append((title, "\n".join(text), [b[1] for b in buttons]))
        return self.answers.pop(0)

    def status(self, *a, **k):
        pass

    def run_gcode(self, script):
        if script == "MOTOR_RIPPLE_CALIBRATE":
            self.r.results = {'stepper_x': (72501., 3558.),
                              'stepper_y': (62661., 7569.)}
            self.r.rough = self.runs.pop(0)

    def result(self, text):
        pass

    step_done = result

    def save_and_restart(self, text):
        self.saved = True


r = rc.RippleCalibrate.__new__(rc.RippleCalibrate)
r.printer = type("P", (), {"lookup_object":
                           staticmethod(lambda n, d=None: d)})()
r.setup = s = Setup(r, [{'stepper_y': ["30 mm/s forward (4x, 2921 nm)"]}, {}],
                    ["ok", "again", "save"])
r._step({})
check("the screen names it: %s" % (s.asked[1][1].split("\n")[:3],),
      "30 mm/s forward" in s.asked[1][1] and "again" in s.asked[1][2])
check("... and a clean second run doesn't", "30 mm/s" not in s.asked[2][1]
      and "again" not in s.asked[2][2] and s.saved)

print("%d failed" % fails if fails else "all passed")
raise SystemExit(bool(fails))
