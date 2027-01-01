#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""A long job's output on an FLSun printer's touchscreen (EXPERIMENTAL).

usage: screen-log.py [--title TEXT] [--keep-on-success] -- COMMAND [ARG...]

Runs COMMAND and passes its output on unchanged (to a terminal or a log),
and shows the newest lines on the touchscreen: a title bar, then the
lines in a 6x12 bitmap font, drawn on /dev/fb0 directly (FLSun's T1
kernel has no console on the screen, and Kiln OS turns its one off at the
start). The font is scaled by a whole number so a line holds at least 80
characters: 1x on the T1's 480x272 (21 lines of 80), 2x on the V400 pad's
1024x600 (24 lines of 85). 16, 24 (packed) and 32 bits per pixel. The
screen's program is stopped while COMMAND runs and started again after
it, if it was running:
  - Kiln OS: HelixScreen (/etc/init.d/S70helixscreen)
  - FLSun's system: FLSun's TUI, or HelixScreen put on by DeltaKit
--keep-on-success leaves the last lines up when COMMAND succeeds, for a
COMMAND that restarts the printer at its end.

COMMAND gets KILN_SCREEN_LOG=1, so a script that starts itself through
screen-log.py doesn't do it twice. A screen that can't be drawn on changes
nothing: COMMAND runs all the same. Exit status: COMMAND's.

Runs on Python 3.7 (FLSun's Debian 10) and on Kiln OS's Python.

The way of drawing comes from DeltaKit's updater (screen_log.py, the same
author). The font is the ASCII part of Terminus 6x12
(Lat15-Terminus12x6.psf), Copyright (C) 2020 Dimitar Toshkov Zhekov, SIL
Open Font License 1.1.
"""

import base64
import collections
import fcntl
import os
import signal
import struct
import subprocess
import sys
import threading
import time

FB = "/dev/fb0"
FBIOGET_VSCREENINFO = 0x4600
CHAR_W, CHAR_H = 6, 12
FIRST_CHAR = 0x20
# Terminus 6x12, characters 0x20 to 0x7e: 12 rows of one byte each, the
# leftmost pixel in the top bit.
GLYPHS = base64.b64decode(
    "AAAAAAAAAAAAAAAAAAAgICAgIAAgIAAAAFBQUAAAAAAAAAAAAABQUPhQUPhQUAAAAAAgcKig"
    "cCiocCAAAABIqFAQIChUSAAAAAAgUFAgaJCQaAAAACAgIAAAAAAAAAAAAAAQIEBAQEAgEAAA"
    "AABAIBAQEBAgQAAAAAAAAFAg+CBQAAAAAAAAACAg+CAgAAAAAAAAAAAAAAAgIEAAAAAAAAAA"
    "+AAAAAAAAAAAAAAAAAAgIAAAAAAICBAQICBAQAAAAABwiJioyIiIcAAAAAAgYCAgICAgcAAA"
    "AABwiIgIECBA+AAAAABwiAgwCAiIcAAAAAAIGChIiPgICAAAAAD4gIDwCAiIcAAAAABwgIDw"
    "iIiIcAAAAAD4CAgQECAgIAAAAABwiIhwiIiIcAAAAABwiIiIeAgIcAAAAAAAACAgAAAgIAAA"
    "AAAAACAgAAAgIEAAAAAACBAgQCAQCAAAAAAAAPgAAPgAAAAAAAAAQCAQCBAgQAAAAABwiIgQ"
    "IAAgIAAAAABwiJioqJiAeAAAAABwiIiI+IiIiAAAAADwiIjwiIiI8AAAAABwiICAgICIcAAA"
    "AADgkIiIiIiQ4AAAAAD4gIDwgICA+AAAAAD4gIDwgICAgAAAAABwiICAuIiIcAAAAACIiIj4"
    "iIiIiAAAAABwICAgICAgcAAAAAA4EBAQEJCQYAAAAACIkKDAwKCQiAAAAACAgICAgICA+AAA"
    "AACI2KioiIiIiAAAAACIiMiomIiIiAAAAABwiIiIiIiIcAAAAADwiIiI8ICAgAAAAABwiIiI"
    "iIiocAgAAADwiIiI8KCQiAAAAABwiIBwCAiIcAAAAAD4ICAgICAgIAAAAACIiIiIiIiIcAAA"
    "AACIiIhQUFAgIAAAAACIiIiIqKjYiAAAAACIiFAgIFCIiAAAAACIiFBQICAgIAAAAAD4CBAg"
    "QICA+AAAAABwQEBAQEBAcAAAAABAQCAgEBAICAAAAABwEBAQEBAQcAAAACBQiAAAAAAAAAAA"
    "AAAAAAAAAAAAAPgAQCAAAAAAAAAAAAAAAAAAAHAIeIiIeAAAAACAgPCIiIiI8AAAAAAAAHCI"
    "gICIcAAAAAAICHiIiIiIeAAAAAAAAHCI+ICAeAAAAAAYIHAgICAgIAAAAAAAAHiIiIiIeAhw"
    "AACAgPCIiIiIiAAAACAgAGAgICAgcAAAAAgIABgICAgICEgwAABAQEhQYGBQSAAAAABgICAg"
    "ICAgcAAAAAAAAPCoqKioqAAAAAAAAPCIiIiIiAAAAAAAAHCIiIiIcAAAAAAAAPCIiIiI8ICA"
    "AAAAAHiIiIiIeAgIAAAAALjAgICAgAAAAAAAAHiAcAgI8AAAAAAgIHAgICAgGAAAAAAAAIiI"
    "iIiIeAAAAAAAAIiIUFAgIAAAAAAAAIiIqKiocAAAAAAAAIhQICBQiAAAAAAAAIiIiIiIeAhw"
    "AAAAAPgQIECA+AAAAAAYICBAICAgGAAAAAAgICAgICAgIAAAAABgEBAIEBAQYAAAAAAAAABI"
    "qJAAAAAA")

BACKGROUND = (16, 16, 24)
TEXT = (210, 210, 210)
TITLE_BAR = (40, 90, 160)
TITLE_TEXT = (255, 255, 255)
ERROR_TEXT = (255, 110, 100)
DONE_TEXT = (120, 220, 120)
# Redraws at most this often while lines come in.
INTERVAL = 0.25

# The screen's programs.
KILN_HELIX = "/etc/init.d/S70helixscreen"
QT_DIR = "/home/pi/qt/out_linux"
STARTBOOT = QT_DIR + "/startboot.sh"
HELIX_UNIT_FILE = "/etc/systemd/system/helixscreen.service"
# The V400's stock system has FLSun's KlipperScreen (under X) instead of
# the T1's TUI; DeltaKit puts HelixScreen on either.
FLSUN_UNITS = ("helixscreen", "flsun-screen", "KlipperScreen")
SCREEN_PROGRAMS = ("/home/pi/helixscreen/bin/", "/usr/lib/helixscreen/bin/",
                   QT_DIR + "/TUI", QT_DIR + "/startboot.sh",
                   "/home/pi/KlipperScreen/",
                   "/home/pi/.KlipperScreen-env/bin/")
# The units stop_screen stopped (FLSun's system), for start_screen
STOPPED_UNITS = []


def is_error(line):
    low = line.lower()
    return ("error" in low or "failed" in low or "not installed" in low
            or "refused" in low or "traceback" in low)


class Framebuffer:
    """Just enough of /dev/fb0: its size, its pixel layout and whole-frame
    writes."""

    def __init__(self, path=FB):
        self.fd = os.open(path, os.O_RDWR)
        try:
            info = fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))
            v = struct.unpack("40I", info)
            self.width, self.height = v[0], v[1]
            self.yoffset = v[5]
            self.bpp = v[6]
            # (offset, length) of red, green and blue in a pixel
            self.fields = ((v[8], v[9]), (v[11], v[12]), (v[14], v[15]))
            if self.bpp not in (16, 24, 32):
                raise OSError("%d bits per pixel is not supported" % self.bpp)
        except OSError:
            os.close(self.fd)
            raise
        self.bytes_pp = self.bpp // 8
        stride = self.width * self.bytes_pp
        try:
            with open("/sys/class/graphics/%s/stride"
                      % os.path.basename(path)) as f:
                stride = int(f.read()) or stride
        except (OSError, ValueError):
            pass
        self.stride = stride

    def pixel(self, rgb):
        value = 0
        mask = 0
        for c, (offset, length) in zip(rgb, self.fields):
            value |= (c >> (8 - length)) << offset
            mask |= ((1 << length) - 1) << offset
        if self.bytes_pp == 4:
            value |= 0xff000000 & ~mask  # opaque alpha, if there is one
        return (value & ((1 << self.bpp) - 1)).to_bytes(self.bytes_pp,
                                                        "little")

    def write(self, frame):
        os.pwrite(self.fd, frame, self.yoffset * self.stride)

    def close(self):
        os.close(self.fd)


class Painter:
    """Turns lines of text into a frame for a Framebuffer."""

    def __init__(self, fb):
        self.fb = fb
        # whole-number scale that keeps at least 80 characters a line
        self.scale = max(1, fb.width // (80 * CHAR_W))
        self.cw, self.ch = CHAR_W * self.scale, CHAR_H * self.scale
        self.cols = fb.width // self.cw
        self.rows = fb.height // self.ch
        self.pad = fb.stride - fb.width * fb.bytes_pp
        self._tables = {}  # (fg, bg): each character's pixel rows

    def _table(self, fg, bg):
        key = (fg, bg)
        if key not in self._tables:
            on, off = self.fb.pixel(fg), self.fb.pixel(bg)
            table = []
            k = self.scale
            for i in range(len(GLYPHS) // CHAR_H):
                g = GLYPHS[i * CHAR_H:(i + 1) * CHAR_H]
                rows = []
                for b in g:
                    row = b"".join((on if b & (0x80 >> x) else off) * k
                                   for x in range(CHAR_W))
                    rows.extend([row] * k)
                table.append(rows)
            self._tables[key] = table
        return self._tables[key]

    def text_row(self, text, fg, bg):
        """The CHAR_H pixel rows of one line of text, padded to the width."""
        table = self._table(fg, bg)
        text = text[:self.cols].ljust(self.cols)
        idx = [(ord(c) if FIRST_CHAR <= ord(c) < 0x7f else ord("?"))
               - FIRST_CHAR for c in text]
        fill = (self.fb.pixel(bg) * (self.fb.width - self.cols * self.cw)
                + bytes(self.pad))
        return b"".join(b"".join(table[i][r] for i in idx) + fill
                        for r in range(self.ch))

    def frame(self, title, lines):
        """title on a bar at the top, then lines (text, color) below."""
        out = [self.text_row(" " + title, TITLE_TEXT, TITLE_BAR)]
        body = lines[-(self.rows - 1):]
        for text, color in body:
            out.append(self.text_row(text, color, BACKGROUND))
        for _ in range(self.rows - 1 - len(body)):
            out.append(self.text_row("", TEXT, BACKGROUND))
        left = self.fb.height - self.rows * self.ch
        if left:
            out.append((self.fb.pixel(BACKGROUND) * self.fb.width
                        + bytes(self.pad)) * left)
        return b"".join(out)


def _cmdline(pid):
    try:
        with open("/proc/%s/cmdline" % pid, "rb") as f:
            return [a.decode(errors="replace")
                    for a in f.read().split(b"\0") if a]
    except OSError:
        return []


def screen_pids():
    """The screen's programs that are running. FLSun's TUI may be what
    started the job (its "update from USB"); it is stopped all the same, or
    it would draw over the lines (main() keeps the job from going with it)."""
    pids = []
    for p in os.listdir("/proc"):
        if not p.isdigit() or int(p) == os.getpid():
            continue
        if any(a.startswith(SCREEN_PROGRAMS) for a in _cmdline(p)[:2]):
            pids.append(int(p))
    return pids


def _quiet(cmd):
    try:
        return subprocess.call(cmd, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    except OSError:
        return 127


def stop_screen():
    """Stops the screen's program; returns what start_screen needs to start
    it again, or None when none was running."""
    kind = None
    if os.path.exists(KILN_HELIX):
        if screen_pids():
            kind = "kiln"
            _quiet([KILN_HELIX, "stop"])
    else:
        try:
            with open("/proc/self/cgroup") as f:
                own = f.read()
        except OSError:
            own = ""
        for unit in FLSUN_UNITS:
            if _quiet(["systemctl", "is-active", "--quiet",
                       unit + ".service"]) == 0:
                kind = "flsun"
                STOPPED_UNITS.append(unit)
            if "/%s.service" % unit in own:
                # the job runs in that unit (the screen started it):
                # stopping the unit would stop the job too
                continue
            _quiet(["systemctl", "stop", unit + ".service"])
            _quiet(["systemctl", "reset-failed", unit + ".service"])
        if screen_pids():
            kind = "flsun"
    # what is left (a watchdog starts it again, so all at once)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        pids = screen_pids()
        if not pids:
            break
        for pid in pids:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        time.sleep(3)
    return kind


def start_screen(kind):
    if kind == "kiln":
        _quiet([KILN_HELIX, "start"])
        return
    if not os.path.exists(STARTBOOT) and STOPPED_UNITS:
        # no FLSun start script (the V400): start again what was running
        for unit in STOPPED_UNITS:
            _quiet(["systemctl", "start", unit + ".service"])
        return
    try:
        with open(STARTBOOT, "rb") as f:
            helix = b"helix-launcher" in f.read()
    except OSError:
        helix = False
    if helix and os.path.exists(HELIX_UNIT_FILE):
        _quiet(["systemctl", "start", "helixscreen.service"])
        return
    # as rc.local starts it at boot, after /etc/profile (FLSun's screen
    # needs its Qt paths); RemainAfterExit keeps the program, which its
    # start script puts in the background, from being stopped
    # (flsun-screen may still be there: the job ran in it)
    for unit in ("flsun-screen", "flsun-screen-again"):
        if _quiet(["systemd-run", "--unit=" + unit, "-p", "RemainAfterExit=yes",
                   "--description=Touchscreen (started again by screen-log.py)",
                   "/bin/sh", "-c", '. /etc/profile; exec "$0"',
                   STARTBOOT]) == 0:
            return


class ScreenLog:
    """The lines on the screen. Drawing happens on a thread, so a burst of
    lines costs one redraw. Never raises: a screen that can't be drawn on
    leaves the job alone."""

    def __init__(self, title):
        self.title = title
        self.kind = None
        self._fb = None
        self._painter = None
        self._lines = collections.deque(maxlen=200)
        self._partial = ""  # the line being written (no newline yet)
        self._dirty = threading.Event()
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        try:
            fb = Framebuffer()
        except OSError as e:
            return "the screen can't be drawn on (%s)" % e
        try:
            self.kind = stop_screen()
        except Exception as e:  # carry on without the screen
            fb.close()
            return "the screen's program could not be stopped (%s)" % e
        self._fb = fb
        self._painter = Painter(fb)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._dirty.set()
        return None

    def _wrap(self, text):
        cols = self._painter.cols
        text = text.replace("\t", "    ")
        out = []
        while True:
            out.append(text[:cols])
            text = text[cols:]
            if not text:
                return out
            text = "    " + text  # continued lines are indented

    def feed(self, text):
        """Output as it comes: lines end at \\n; a \\r starts its line again
        (progress counters)."""
        if self._thread is None:
            return
        with self._lock:
            for i, part in enumerate(text.split("\n")):
                if i:
                    self._add(self._partial)
                    self._partial = ""
                if "\r" in part:
                    part = part.rsplit("\r", 1)[1]
                    self._partial = part
                else:
                    self._partial += part
        self._dirty.set()

    def _add(self, line):
        color = ERROR_TEXT if is_error(line) else TEXT
        for piece in self._wrap(line):
            self._lines.append((piece, color))

    def finish(self, final, ok, keep):
        """Shows final for a moment, then gives the screen back, unless
        keep (the job restarts the printer)."""
        if self._thread is None:
            return
        with self._lock:
            if self._partial:
                self._add(self._partial)
                self._partial = ""
            self._lines.append(("", TEXT))
            for piece in self._wrap(final):
                self._lines.append((piece, DONE_TEXT if ok else ERROR_TEXT))
        self._dirty.set()
        time.sleep(1 + INTERVAL)
        if keep:
            return
        time.sleep(3 if ok else 15)
        self._done.set()
        self._dirty.set()
        self._thread.join(5)
        self._thread = None
        self._fb.close()
        if self.kind:
            try:
                start_screen(self.kind)
            except Exception as exc:
                print("screen-log: starting the screen again failed: %s"
                      % exc, file=sys.stderr)

    def _run(self):
        while not self._done.is_set():
            self._dirty.wait()
            if self._done.is_set():
                break
            self._dirty.clear()
            with self._lock:
                lines = list(self._lines)
                if self._partial:
                    lines += [(p, TEXT) for p in self._wrap(self._partial)]
            try:
                self._fb.write(self._painter.frame(self.title, lines))
            except OSError:
                return
            time.sleep(INTERVAL)


def main():
    args = sys.argv[1:]
    title = "Kiln OS"
    keep = False
    while args and args[0] != "--":
        if args[0] == "--title" and len(args) > 1:
            title = args[1]
            args = args[2:]
        elif args[0] == "--keep-on-success":
            keep = True
            args = args[1:]
        else:
            sys.exit(__doc__)
    cmd = args[1:]
    if not cmd:
        sys.exit(__doc__)
    # PYTHONUNBUFFERED: a Python COMMAND's lines as they are printed
    env = dict(os.environ, KILN_SCREEN_LOG="1", PYTHONUNBUFFERED="1")

    # The screen's program may be what started this (FLSun's "update from
    # USB"): stopping it must not stop the job, so no hang-ups here and the
    # job in a session of its own; a gone terminal only ends the echo.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    show = ScreenLog(title)
    why = show.start()
    try:
        child = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, env=env,
                                 start_new_session=True,
                                 # a caller's lock goes on to COMMAND
                                 # (kiln-flsun-factory)
                                 close_fds=False)
    except OSError as e:
        show.finish("%s could not start: %s" % (cmd[0], e), False, False)
        sys.exit(127)

    def forward(sig, _frame):
        try:
            child.send_signal(sig)
        except OSError:
            pass
    signal.signal(signal.SIGINT, forward)
    signal.signal(signal.SIGTERM, forward)

    out = sys.stdout.buffer
    if why:
        try:
            out.write(("screen-log: %s; the job runs without it\n"
                       % why).encode())
            out.flush()
        except OSError:
            pass
    fd = child.stdout.fileno()
    while True:
        try:
            data = os.read(fd, 4096)
        except InterruptedError:
            continue
        if not data:
            break
        if out is not None:
            try:
                out.write(data)
                out.flush()
            except OSError:
                out = None
        show.feed(data.decode("utf-8", "replace"))
    rc = child.wait()
    if rc == 0:
        show.finish("Done.", True, keep)
    else:
        show.finish("Stopped with an error (exit status %d): the lines "
                    "above say why." % rc, False, False)
    sys.exit(rc if rc >= 0 else 128 - rc)


if __name__ == "__main__":
    main()
