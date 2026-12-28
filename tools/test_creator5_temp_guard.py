#!/usr/bin/env python3
"""The hotend sensors' guard (klipper/creator5/extras/creator5_temp_guard.py):
a reading outside the range shuts Klipper down after `count` in a row, and
with sensor_in_nozzle the shutdown message names the tool whose nozzle is
most likely missing, whichever check saw it. On stand-ins.

usage: python3 tools/test_creator5_temp_guard.py
"""
import importlib.util
import os
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("guard", os.path.join(
    ROOT, "klipper", "creator5", "extras", "creator5_temp_guard.py"))
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print("%s %s" % ("ok  " if ok else "FAIL", name))


def world(in_nozzle, bed=False):
    """Four hotends and a chamber sensor on the guarded board"""
    w = types.SimpleNamespace(state="ready", handlers={}, trips=[], feed={})

    def sensor(name):
        s = types.SimpleNamespace(
            mcu_adc=types.SimpleNamespace(get_mcu=lambda: types.SimpleNamespace(
                get_name=lambda: "eheaterboard")),
            temperature_callback=lambda t, v: None)
        s.setup_callback = lambda cb: w.feed.__setitem__(name, cb)
        return types.SimpleNamespace(sensor=s, min_temp=0., max_temp=330.)
    heaters = {n: sensor(n) for n in
               ("extruder", "extruder1", "extruder2", "extruder3")}
    chamber = sensor("chamber")

    def update(old, new):
        if old == w.state:
            w.state = new
    w.printer = types.SimpleNamespace(
        register_event_handler=lambda e, cb: w.handlers.__setitem__(e, cb),
        load_object=lambda c, n: None,
        lookup_object=lambda n, d=None: types.SimpleNamespace(heaters=heaters),
        lookup_objects=lambda n: [("temperature_sensor chamber", chamber)],
        get_state_message=lambda: (w.state, "shutdown"),
        update_error_msg=update, invoke_async_shutdown=w.trips.append)
    opts = {'sensor_in_nozzle': in_nozzle}
    config = types.SimpleNamespace(
        get_printer=lambda: w.printer, error=Exception,
        get=lambda n, d=None: d, getint=lambda n, d, **k: d,
        getboolean=lambda n, d: opts.get(n, d))
    w.guard = guard.load_config(config)
    w.handlers["klippy:connect"]()
    return w


def shutdown(w, msg):
    w.state = msg
    w.handlers["klippy:analyze_shutdown"](msg, {})
    return w.state


w = world(True)
for t in (25., -150., -150., -150.):
    w.feed["extruder1"](0., t)
check("three readings outside the range: not yet", not w.trips)
w.feed["extruder1"](0., -150.)
check("the fourth shuts down", len(w.trips) == 1 and "extruder1" in w.trips[0])
got = shutdown(w, "MCU shutdown")
check("the message names the tool and its nozzle first, Klipper's after",
      got.startswith("T1: ") and "nozzle" in got
      and got.endswith("MCU shutdown"))
w = world(True)
for n in w.feed:
    w.feed[n](0., 200.)
check("every nozzle in: Klipper's message as it is",
      shutdown(w, "Lost communication") == "Lost communication")
w.feed["extruder"](0., 340.)
check("too hot isn't a missing nozzle", shutdown(w, "x") == "x")
w = world(True)
w.feed["chamber"](0., -150.)
check("nor is another sensor", shutdown(w, "x") == "x")
w = world(True)
w.feed["extruder"](0., -150.)
w.feed["extruder3"](0., -150.)
check("two at once", shutdown(w, "x").startswith("T0, T3: "))
w = world(False)
w.feed["extruder"](0., -150.)
check("a printer whose nozzle has no sensor: Klipper's message as it is",
      shutdown(w, "x") == "x")
print("%d failed" % fails if fails else "all passed")
raise SystemExit(bool(fails))
