#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""When the FLSUN printers ask their questions at start (kiln_flsun_mcu.py)

A pretend clock and Moonraker: each question has to come late enough that
HelixScreen, which connects to Moonraker by itself, gets it.
Usage: python3 tools/test_flsun_prompt_wait.py
"""
import importlib.util
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("mcu", os.path.join(
    ROOT, "buildroot/package/kiln-flsun-mcu/src/klippy/kiln_flsun_mcu.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
FAILED = []


def check(name, got, want):
    print("%s %s" % ("ok  " if got == want else "FAIL", name))
    if got != want:
        print("     got %s, want %s" % (got, want))
        FAILED.append(name)


class Questions(mod.KilnFlsunMcu):
    """The class without its config and commands: only the questions' time"""

    def __init__(self, clients, answered, prints):
        self.ready_time, self.started, self.shown = 0., False, None
        self.prompted, self.ask_at = set(), None
        self.clients, self.answered, self.prints = clients, answered, prints
        self.now, self.asked = 0., []
        self.reactor = types.SimpleNamespace(NEVER="never")

    def _printing(self, eventtime):
        return self.prints is not None and eventtime >= self.prints

    def _resume_due(self, eventtime):
        return self.answered is None or eventtime < self.answered

    def _subscribers(self):
        if self.clients is None:
            return None
        return {c for c in self.clients if c <= self.now}

    def _startup_prompt(self, eventtime):
        self.shown = "resume" if self._resume_due(eventtime) else "mcu"
        self.asked.append((int(eventtime), self.shown))
        return self.shown


def asked(clients, answered=None, prints=None, until=200):
    q = Questions(clients, answered, prints)
    wake = 0.
    for t in range(until):
        q.now = float(t)
        if t >= wake:
            wake = q._startup_step(float(t))
            if wake == "never":
                break
    return q.asked


def main():
    check("once, 10 s after Moonraker connects",
          asked([3]), [(13, "resume")])
    check("again for a Moonraker that connects again",
          asked([3, 40]), [(13, "resume"), (50, "resume")])
    check("the next question right after the answer",
          asked([3], answered=30), [(13, "resume"), (30, "mcu")])
    check("no Moonraker: after 120 s", asked([]), [(120, "resume")])
    check("one that connects just before that: once, for the screen",
          asked([115]), [(125, "resume")])
    check("Klipper doesn't say who listens: after 15 s",
          asked(None), [(15, "resume")])
    check("none once a print runs", asked([3], prints=8), [])
    print("%d failed" % len(FAILED))
    return bool(FAILED)


if __name__ == "__main__":
    sys.exit(main())
