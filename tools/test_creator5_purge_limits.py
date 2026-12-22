#!/usr/bin/env python3
# The Creator 5's purge spot never moves toward the docked T3: at X 274,
# Y 250 the held tool is 1 mm or less from T3's latch handle (checked on the
# printer 2026-12-22). creator5.cfg's [purge_box] keeps the spot at Y 255 or
# above, within Y's travel, with X fixed, and the wiper's keep_out in
# print.cfg runs to that same edge. Also: the extruder's rotation_distance
# and its driver's setup go together.
import configparser
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "klipper", "creator5")


def section(path, name):
    cp = configparser.RawConfigParser(strict=False,
                                      inline_comment_prefixes=("#",))
    text, keep = [], False
    with open(path) as f:
        for line in f:
            if line.startswith("["):
                keep = line.strip() == "[%s]" % (name,)
            if keep:
                text.append(line)
    cp.read_string("".join(text))
    return cp[name]


def nums(value):
    return [float(v)
            for v in value.replace("\n", " ").replace(",", " ").split()]


fails = []
box = section(os.path.join(DIR, "creator5.cfg"), "purge_box")
x, y = float(box["x"]), float(box["y"])
lo_x, hi_x = nums(box.get("offset_x", "-10, 10"))
lo_y, hi_y = nums(box.get("offset_y", "-10, 10"))
if (x, y) != (274., 255.):
    fails.append("factory spot moved to X%g Y%g: check its gap to T3 on the"
                 " printer first" % (x, y))
if y + lo_y < 255.:
    fails.append("purge spot can go to Y %g, toward the docked T3"
                 % (y + lo_y,))
if (lo_x, hi_x) != (0., 0.):
    fails.append("purge spot X range %g..%g: X spots are not measured"
                 % (lo_x, hi_x))
y_max = float(section(os.path.join(DIR, "creator5.cfg"),
                      "stepper_y")["position_max"])
if y + hi_y > y_max:
    fails.append("purge spot can go to Y %g, past Y's end %g"
                 % (y + hi_y, y_max))
wipe = section(os.path.join(DIR, "print.cfg"), "kiln_nozzle_wipe")
ko = nums(wipe["keep_out"])
if ko[3] != y + lo_y:
    fails.append("wiper keep_out ends at Y %g, purge spot's lowest Y is %g"
                 % (ko[3], y + lo_y))

# rotation_distance 18.2 is measured at the driver's 16 microsteps: with
# Kiln's toolhead firmware only [tmc2209 extruder] sets those
ext = section(os.path.join(DIR, "creator5.cfg"), "extruder")
if (float(ext["rotation_distance"]), int(ext["microsteps"])) != (18.2, 16):
    fails.append("extruder rotation_distance %s at %s microsteps: measure"
                 " the feed again" % (ext["rotation_distance"],
                                      ext["microsteps"]))
tmc = section(os.path.join(DIR, "probe-kiln.cfg"), "tmc2209 extruder")
if (tmc["uart_pin"], tmc["tx_pin"]) != ("eboard:PB11", "eboard:PB10"):
    fails.append("the extruder driver's UART pins changed")
for name in ("creator5.cfg", "probe-stock.cfg", "probe-common.cfg",
             "z-no-probe.cfg"):
    with open(os.path.join(DIR, name)) as f:
        if any(line.startswith("[tmc2209 extruder]") for line in f):
            fails.append("%s sets up the extruder's driver: only with Kiln's"
                         " toolhead firmware (probe-kiln.cfg)" % (name,))

for f in fails:
    print("FAIL:", f)
print("%d failures" % (len(fails),) if fails else "ok")
sys.exit(1 if fails else 0)
