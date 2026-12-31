#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests the AD5M's board step (board/ad5m/S60ad5m-boards), what
S99kiln-boot does when it asks for the power switch, and boot_eboard
--strict, with a pseudo-terminal as the toolhead board, a folder as
/sys/class/gpio and a stand-in for ad5m-mcu (test_ad5m_mcu.py tests that).
Needs nothing but Python and sh."""
import importlib.machinery
import importlib.util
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
LAST = os.path.join(TOOLS, "../buildroot/board/ad5m/S99kiln-boot")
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


def stand_in(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + text + "\n")
    os.chmod(path, 0o755)


def step(gpio, says="", code=0, what="start"):
    """Run the board step on a copy of /sys/class/gpio (None: no GPIO), with
    an ad5m-mcu that prints SAYS and exits with CODE. Returns its exit code,
    its output, the levels in order and the files it left."""
    with tempfile.TemporaryDirectory() as d:
        g = os.path.join(d, "gpio")
        if gpio:
            for pin in ("205", "206"):
                os.makedirs(os.path.join(g, "gpio" + pin))
        log = os.path.join(d, "log")
        stand_in(d, "ad5m-mcu", "echo mcu $* >> %s/calls\necho '%s'\nexit %d"
                 % (d, says, code))
        text = read(STEP)
        for old, new in (
                ("G=/sys/class/gpio", "G=" + g),
                ('> "$G/gpio$1/direction"',
                 '> "$G/gpio$1/direction" && echo "$1 $2" >> ' + log),
                ("L=/data/ad5x/mcu", "L=%s/state" % d),
                ("RUN=/run/kiln-boot", "RUN=%s/run" % d)):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        r = subprocess.run(["sh", "-c", text, "S60", what],
                           capture_output=True, text=True, timeout=20,
                           env={"PATH": d + ":" + os.environ["PATH"]},
                           check=False)
        pins = read(log).splitlines() if os.path.exists(log) else []
        left = sorted(n for sub in ("state", "run")
                      if os.path.isdir(os.path.join(d, sub))
                      for n in os.listdir(os.path.join(d, sub)))
        return r.returncode, r.stdout, pins, left + [
            read(d + "/calls").strip()]


def last(switch_off, running, asks=None, calls=False):
    """S99kiln-boot start. Returns the commands it ran and if it's done;
    with ASKS, the starts before that ended in the picture: only what is
    left of that count and of the starts that weren't confirmed."""
    with tempfile.TemporaryDirectory() as d:
        for name, code in (("kiln-boot", 0), ("ad5m-mcu", 0), ("screen", 0),
                           ("kiln-update", 0), ("reboot", 0), ("sync", 0)):
            stand_in(d, name, "echo %s $* >> %s/calls\nexit %d"
                     % (name, d, code))
        os.mkdir(d + "/run")
        with open(d + "/cmdline", "w") as f:
            f.write("x init=/kiln/start\n")
        with open(d + "/running", "w") as f:
            f.write(running + "\n")
        for name, text in (("starts", "2"), ("asks", asks)):
            if asks is not None and text:
                with open(d + "/" + name, "w") as f:
                    f.write(text + "\n")
        if switch_off:
            open(d + "/run/switch-off", "w").close()
        subprocess.run(["sh", LAST, "start"], check=True, timeout=20, env={
            "PATH": d + ":" + os.environ["PATH"], "KILN_BOOT_DIR": d,
            "KILN_BOOT_RUN": d + "/run", "KILN_BOOT_CMDLINE": d + "/cmdline",
            "KILN_BOOT_SCREEN": "screen",
            "KILN_BOOT_MOONRAKER": "http://127.0.0.1:9"})
        end = time.monotonic() + 15
        while not os.path.exists(d + "/run/done") and time.monotonic() < end:
            time.sleep(.05)
        ran = [c for c in read(d + "/calls").splitlines()
               if c.strip() != "sync"]
        if asks is not None and not calls:
            return tuple(read(d + n).strip() if os.path.exists(d + n)
                         else "" for n in ("/asks", "/starts"))
        return ran, os.path.exists(d + "/run/done"), \
            os.path.exists(d + "/confirmed")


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

rc, out, pins, left = step(True, "ad5m-mcu: ready")
check("step: BOOT0 low before the reset pulse", (rc, pins),
      (0, ["206 low", "205 low", "205 high"]))
check("step: then ad5m-mcu, its log", ("ad5m-mcu: ready" in out, left),
      (True, ["last-start.txt", "mcu boot"]))
rc, out, pins, left = step(True, "ad5m-mcu: main board: writing v1")
check("step: a start that wrote keeps its log", (rc, left),
      (0, ["last-start.txt", "last-write.txt", "mcu boot"]))
check("step: the power switch is needed: noted, exits 0",
      (lambda r: (r[0], r[3]))(step(True, "x", 3)),
      (0, ["last-start.txt", "switch-off", "mcu boot"]))
check("step: a board that can't be used: exits 0, not noted",
      (lambda r: (r[0], r[3]))(step(True, "x", 1)),
      (0, ["last-start.txt", "mcu boot"]))
rc, out, pins, left = step(False)
check("step without GPIO: says so, exits 0",
      (rc, pins, "main board left as it is" in out), (0, [], True))
check("shutdown: release, no pins",
      (lambda r: (r[0], r[2], r[3]))(step(True, what="stop")),
      (0, [], ["mcu release"]))

check("last script: such a start doesn't count, five times in a row",
      [last(True, "a", n) for n in ("", "1", "4", "5", "x")],
      [("1", ""), ("2", ""), ("5", ""), ("6", "2"), ("1", "")])
check("last script: a confirmed start ends that count",
      last(False, "a", "4")[0], "")
check("last script: a usual start is confirmed", last(False, "a"),
      (["kiln-boot confirm", "kiln-update keep"], True, True))
check("last script: power switch: Kiln next, the picture, not confirmed",
      last(True, "a"),
      (["kiln-boot arm", "screen stop", "ad5m-mcu ask"], True, False))
check("last script: after five of these Kiln isn't made the next start",
      last(True, "a", "5", calls=True)[0], ["screen stop", "ad5m-mcu ask"])

loader = importlib.machinery.SourceFileLoader(
    "kiln_boot", os.path.join(os.path.dirname(LAST), "kiln-boot"))
kb = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("kiln_boot", loader))
loader.exec_module(kb)
for confirmed, running, want in (
        (False, "a", True), (True, "a", False), (True, "b try", True),
        (True, "b back try", False), (True, None, True)):
    with tempfile.TemporaryDirectory() as kb.BASE:
        for name, text in (("confirmed", "" if confirmed else None),
                           ("running", running)):
            if text is not None:
                with open(os.path.join(kb.BASE, name), "w") as f:
                    f.write(text + "\n")
        check("network needed: confirmed %s, running %s" % (
            confirmed, running), kb.network_counts(), want)
check("last script: an update's first start doesn't wait for the switch",
      last(True, "b try")[0][0], "kiln-boot confirm")
sys.exit(1 if failed else 0)
