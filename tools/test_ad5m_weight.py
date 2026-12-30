# Tests ad5m_weight.py with Klipper's real reactor and a pretend load cell.
# Usage: python3 test_ad5m_weight.py KLIPPY_DIR
# (its extras/ needs ad5x_weight.py and ad5m_weight.py)
import importlib
import os
import sys
import threading
import types

sys.path.insert(0, sys.argv[1])
import reactor


class CmdError(Exception):
    pass


class Cell:
    """The board: replies from another thread, like Klipper's serial thread."""

    def __init__(s):
        s.w = 60
        s.raw = 8596371
        s.frozen = False
        s.alive = True
        s.tares = 0
        s.cb = None
        s.stuck = False
        s.status = b"ok"
        s.after = []

    def send(s, name):
        if not s.alive:
            return
        if name == "H1":
            s.tares += 1
            if not s.stuck:
                s.w = 0
        elif s.after:
            s.w = s.after.pop(0)  # readings while the bed is pressed
        s.raw += not s.frozen
        p = {
            'status': s.status,
            'command': name.encode(),
            'value': s.w,
            'raw_response': b"command %s ok. %d %d g \r\n"
            % (name.encode(), s.raw, s.w),
        }
        threading.Timer(0.005, s.cb, (p,)).start()


class MCU:
    def __init__(s, cell, have=True):
        s.cell = cell
        s.have = have

    def get_name(s):
        return 'mcu'

    def register_serial_response(s, cb, msg, oid=None):
        s.cell.cb = cb

    def try_lookup_command(s, msg):
        if not s.have:
            return None
        n = msg.split('_')[-1].upper()
        return types.SimpleNamespace(send=lambda: s.cell.send(n))


class Endstop:
    trig = False

    def query_endstop(s, t):
        return s.trig


class Config:
    def __init__(s, pr, **k):
        s.pr = pr
        s.k = k
        s.error = CmdError

    def get_printer(s):
        return s.pr

    def get(s, n, d=None):
        return s.k.get(n, d)

    getint = getfloat = lambda s, n, d=None, **kw: s.k.get(n, d)


class Printer:
    command_error = config_error = CmdError

    def __init__(s, r):
        s.r = r
        s.h = {}
        s.down = None
        s.waits = 0
        s.gc = types.SimpleNamespace(
            register_command=lambda *a, **k: None, error=CmdError
        )

        def wait():
            s.waits += 1

        s.th = types.SimpleNamespace(
            wait_moves=wait, get_last_move_time=lambda: 0.0
        )

    def get_reactor(s):
        return s.r

    def lookup_object(s, n, d=None):
        return {'gcode': s.gc, 'toolhead': s.th}[n]

    def register_event_handler(s, e, cb):
        s.h.setdefault(e, []).append(cb)

    def send_event(s, e, *a):
        [cb(*a) for cb in s.h.get(e, [])]

    def invoke_shutdown(s, m):
        s.down = m
        s.send_event("klippy:shutdown")


mod_mcu = types.ModuleType("mcu")
sys.modules["mcu"] = mod_mcu
mod = importlib.import_module("extras.ad5m_weight")
r = reactor.Reactor()
fails = []


def setup(have=True, **k):
    cell = Cell()
    pr = Printer(r)
    m = MCU(cell, have)
    mod_mcu.get_printer_mcu = lambda p, n: m
    k.setdefault('reply_timeout', 0.1)
    k.setdefault('send_attempts', 2)
    w = mod.AD5MWeight(Config(pr, **k))
    pr.send_event("klippy:connect")
    return cell, pr, w


def hm(name="probe"):
    return types.SimpleNamespace(endstops=[(Endstop(), name)])


def raises(f, *a):
    try:
        f(*a)
    except CmdError as e:
        return str(e)
    return None


def check(what, ok):
    print("%s %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        fails.append(what)


def pause(t):
    r.pause(r.monotonic() + t)


def tests(ev):
    cell, pr, w = setup()
    check("reads grams", w._run(w._read_weight) == 60)
    check(
        "tare zeroes",
        w._run(w._tare) == 0 and w.get_status(r.monotonic())['tared'],
    )
    w._monitor_sample(1.0, *w._run(w._monitor_read))
    check("raw count parsed", w.mon_raw == cell.raw)
    cell, pr, w = setup()
    h = hm()
    pr.send_event("homing:homing_move_begin", h)
    check(
        "untared probe move tares itself first",
        cell.tares == 1 and pr.waits == 1,
    )
    cell.w = 700
    pause(0.15)
    cell.w = 0
    pr.send_event("homing:homing_move_end", h)
    pause(0.1)
    check(
        "normal probe: no shutdown, peak kept",
        pr.down is None and w.last_probe_peak == 700 and w.guard_timer is None,
    )
    pr.send_event("homing:homing_move_begin", h)
    check("fresh tare is not repeated", cell.tares == 1)
    pr.send_event("homing:homing_move_end", h)
    w.tare_time -= 100
    pr.send_event("homing:homing_move_begin", h)
    check("old tare is repeated", cell.tares == 2)
    cell.w = -1600
    pause(0.15)
    check(
        "force without trigger shuts down",
        pr.down and "1600 g" in pr.down and w.guard_timer is None,
    )
    cell, pr, w = setup()
    h = hm()
    pr.send_event("homing:homing_move_begin", h)
    cell.alive = False
    pause(1.5)
    check(
        "dead load cell while probing shuts down",
        pr.down and "no new load cell reading" in pr.down,
    )
    cell, pr, w = setup()
    h = hm()
    pr.send_event("homing:homing_move_begin", h)
    cell.alive = False
    pause(0.35)
    cell.alive = True
    pause(0.4)
    pr.send_event("homing:homing_move_end", h)
    check("one missed reading does not", pr.down is None)
    cell, pr, w = setup()
    pr.send_event("homing:homing_move_begin", hm())
    cell.frozen = True
    pause(1.0)
    check(
        "a reading that freezes while probing shuts down",
        pr.down and "no new load cell reading" in pr.down,
    )
    cell, pr, w = setup()
    pr.send_event("homing:homing_move_begin", hm())
    cell.frozen = True
    pause(0.35)
    cell.frozen = False
    pause(0.6)
    check("a few same readings do not", pr.down is None)
    cell, pr, w = setup()
    cell.frozen = True
    check(
        "a frozen load cell can't be tared",
        "frozen"
        in str(raises(pr.send_event, "homing:homing_move_begin", hm()) or ""),
    )
    cell, pr, w = setup()
    cell.stuck = True
    cell.w = 400
    e = raises(pr.send_event, "homing:homing_move_begin", hm())
    check(
        "tare that never zeroes blocks the move",
        e
        and "cannot be cleared" in e
        and w.guard_timer is None
        and not w.get_status(r.monotonic())['tared'],
    )
    cell, pr, w = setup()
    cell.after = [0, 0, 1241, -1683, 510, 0]
    check(
        "tare during a press is not accepted",
        w._run(w._tare) == 0 and cell.tares == 4 and not cell.after,
    )
    cell, pr, w = setup()
    cell.alive = False
    check(
        "silent load cell blocks the move",
        raises(pr.send_event, "homing:homing_move_begin", hm()),
    )
    cell, pr, w = setup()
    cell.status = b"error"
    check(
        "error status blocks the move",
        raises(pr.send_event, "homing:homing_move_begin", hm()),
    )
    cell, pr, w = setup()
    w._run(w._tare)
    cell.w = 900
    check(
        "weight on a tared bed blocks the move",
        "before probing"
        in (raises(pr.send_event, "homing:homing_move_begin", hm()) or ""),
    )
    cell, pr, w = setup()
    h = hm()
    h.endstops[0][0].trig = True
    check(
        "probe stuck triggered blocks the move",
        "triggered"
        in (raises(pr.send_event, "homing:homing_move_begin", h) or ""),
    )
    cell, pr, w = setup()
    pr.send_event("homing:homing_move_begin", hm("stepper_x"))
    check(
        "X/Y/Z homing is left alone", cell.tares == 0 and w.guard_timer is None
    )
    check(
        "firmware without load cell is refused",
        raises(lambda: setup(have=False)),
    )
    check("H2/H3 (calibration) refused", raises(w._run, w._request, "H2 S500"))
    r.end()


def guarded(ev):
    try:
        tests(ev)
    except BaseException:
        import traceback

        traceback.print_exc()
        fails.append("crash")
        r.end()


r.register_callback(guarded)
r.run()
print("%d failed" % len(fails))
sys.stdout.flush()

os._exit(bool(fails))
