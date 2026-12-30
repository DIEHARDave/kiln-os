#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests the AD5M's board step (board/ad5m/S60ad5m-boards) and boot_eboard
--strict, with a pseudo-terminal as the toolhead board and a folder as
/sys/class/gpio. Needs nothing but Python and sh."""
import os
import pty
import subprocess
import sys
import tempfile
import threading
import time
import tty

TOOLS = os.path.dirname(os.path.abspath(__file__))
STEP = os.path.join(TOOLS, "../buildroot/board/ad5m/S60ad5m-boards")
failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print("%s %s%s" % ("ok  " if ok else "FAIL", name,
                       "" if ok else ": got %r, want %r" % (got, want)))


def board(chunks, ack=b"\x06", args=("--strict",)):
    """Run boot_eboard against a board that sends CHUNKS over and over.
    Returns its exit code and the bytes it sent."""
    master, slave = pty.openpty()
    tty.setraw(master)
    sent = []
    stop = threading.Event()

    def talk():
        while not stop.is_set() and not sent:
            for c in chunks:
                os.write(master, c)
                time.sleep(0.02)
            time.sleep(0.02)

    def hear():
        while True:
            try:
                d = os.read(master, 64)
            except OSError:
                return
            sent.append(d)
            if ack:
                os.write(master, ack)

    for f in (talk, hear):
        threading.Thread(target=f, daemon=True).start()
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "boot_eboard.py"),
                        "--port", os.ttyname(slave), "--tries", "6", *args],
                       stderr=subprocess.DEVNULL, timeout=60, check=False)
    stop.set()
    return r.returncode, b"".join(sent)


def read(path):
    with open(path) as f:
        return f.read()


def step(gpio):
    """Run the board step on a copy of /sys/class/gpio (None: no GPIO).
    Returns its exit code, its output and the levels in order."""
    with tempfile.TemporaryDirectory() as d:
        g = os.path.join(d, "gpio")
        if gpio:
            for pin in ("205", "206"):
                os.makedirs(os.path.join(g, "gpio" + pin))
        log = os.path.join(d, "log")
        text = read(STEP)
        for old, new in (
                ("G=/sys/class/gpio", "G=" + g),
                ('> "$G/gpio$1/direction"',
                 '> "$G/gpio$1/direction" && echo "$1 $2" >> ' + log),
                ("boot_eboard --port", "echo boot_eboard --port")):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        r = subprocess.run(["sh", "-c", text, "S60", "start"],
                           capture_output=True, text=True, timeout=20,
                           check=False)
        pins = read(log).splitlines() if os.path.exists(log) else []
        return r.returncode, r.stdout, pins


rc, sent = board([b"Ready\r\n"])
check("waiting board: started", (rc, sent), (0, b"A"))
rc, sent = board([b"Re", b"ady\r", b"\n"])
check("'Ready' in pieces: started", (rc, sent), (0, b"A"))
rc, sent = board([b"~\x05\x11\x8f\x08~", b"\x10\x00Rea"])
check("Klipper already running: nothing sent", (rc, sent), (2, b""))
rc, sent = board([])
check("silent board: nothing sent", (rc, sent), (2, b""))
rc, sent = board([b"Ready\r\n"], ack=None)
check("no answer to 'A': 1", (rc, set(sent)), (1, set(b"A")))
rc, sent = board([b"noise"], args=())
check("without --strict any byte is answered", (rc, sent[:1]), (0, b"A"))

rc, out, pins = step(True)
check("step: BOOT0 low before the reset pulse", (rc, pins),
      (0, ["206 low", "205 low", "205 high"]))
check("step: then the toolhead, strict", "boot_eboard --port /dev/ttyS1"
      in out and "--strict" in out, True)
rc, out, pins = step(False)
check("step without GPIO: says so, exits 0",
      (rc, pins, "main board left as it is" in out), (0, [], True))
sys.exit(1 if failed else 0)
