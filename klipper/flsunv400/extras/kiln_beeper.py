# SPDX-License-Identifier: GPL-3.0-or-later
"""The FLSUN V400 Speeder Pad's on-board buzzer, for Klipper.

An active buzzer behind a transistor on the A133's PL11 (R_PIO, line 11 of
/dev/gpiochip0): high sounds it at its own pitch, low stops it, so a beep
has a length but no frequency. FLSun's device tree doesn't describe it.

The line is taken through the GPIO character device (udev gives group
klipper access to gpiochip0, 63-kiln-beeper.rules) the first time a beep is
asked for, and held while Klipper runs; the kernel sets the pin back to
disabled when Klipper lets it go.

    [kiln_beeper]
    #gpiochip: /dev/gpiochip0
    #line: 11
    #max_duration: 5000     (ms, the longest single beep)

    BEEP [DURATION=<ms>] [COUNT=<n>] [PAUSE=<ms>]
    BEEP REST=<ms>          (a silence, for M300 S0)

Beeps and rests queue up behind each other and don't hold up the G-code
queue (an M300 tune plays in order). Klipper stopping or shutting down
silences it.
"""
import fcntl
import logging
import os
import struct

# linux/gpio.h, the v1 line handle interface (Linux 4.8+)
_GPIO_MAGIC = 0xB4
_HANDLE_REQUEST = struct.Struct("<64I I 64B 32s I i")
_HANDLE_DATA_SIZE = 64
_REQUEST_OUTPUT = 1 << 1
MAX_QUEUE = 64


def _iowr(nr, size):
    return (3 << 30) | (size << 16) | (_GPIO_MAGIC << 8) | nr


GET_LINEHANDLE = _iowr(0x03, _HANDLE_REQUEST.size)
SET_LINE_VALUES = _iowr(0x09, _HANDLE_DATA_SIZE)


class KilnBeeper:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.chip = config.get("gpiochip", "/dev/gpiochip0")
        self.line = config.getint("line", 11, minval=0, maxval=63)
        self.max_ms = config.getint("max_duration", 5000, minval=1)
        self.lfd = None
        self.on = False
        # (state, seconds) steps still to play
        self.steps = []
        self.timer = self.reactor.register_timer(self._step)
        gcode = self.printer.lookup_object("gcode")
        gcode.register_command("BEEP", self.cmd_BEEP,
                               desc=self.cmd_BEEP_help)
        self.printer.register_event_handler("klippy:shutdown", self._silence)
        self.printer.register_event_handler("klippy:disconnect", self._close)

    def _open(self):
        if self.lfd is not None:
            return
        fd = os.open(self.chip, os.O_RDWR)
        try:
            values = [self.line] + [0] * 63
            req = bytearray(_HANDLE_REQUEST.pack(
                *values, _REQUEST_OUTPUT, *([0] * 64), b"kiln-beeper", 1, 0))
            fcntl.ioctl(fd, GET_LINEHANDLE, req)
            self.lfd = _HANDLE_REQUEST.unpack(bytes(req))[-1]
        finally:
            os.close(fd)

    def _set(self, value):
        if self.lfd is None:
            return
        data = bytearray(_HANDLE_DATA_SIZE)
        data[0] = 1 if value else 0
        try:
            fcntl.ioctl(self.lfd, SET_LINE_VALUES, data)
            self.on = bool(value)
        except OSError:
            logging.exception("kiln_beeper: can't set the buzzer line")

    def _step(self, eventtime):
        if not self.steps:
            self._set(0)
            return self.reactor.NEVER
        value, secs = self.steps.pop(0)
        self._set(value)
        return eventtime + secs

    def _silence(self):
        self.steps = []
        self._set(0)

    def _close(self):
        self._silence()
        if self.lfd is not None:
            os.close(self.lfd)
            self.lfd = None

    cmd_BEEP_help = ("Sound the pad's buzzer (DURATION ms, COUNT, PAUSE ms;"
                     " REST ms: a silence in the queue)")

    def cmd_BEEP(self, gcmd):
        rest = gcmd.get_int("REST", 0, minval=0, maxval=self.max_ms)
        dur = gcmd.get_int("DURATION", 100, minval=1, maxval=self.max_ms)
        count = gcmd.get_int("COUNT", 1, minval=1, maxval=20)
        pause = gcmd.get_int("PAUSE", 100, minval=0, maxval=self.max_ms)
        try:
            self._open()
        except OSError as e:
            raise gcmd.error("BEEP: can't use the buzzer (%s line %d): %s"
                             % (self.chip, self.line, e))
        if len(self.steps) >= MAX_QUEUE:
            raise gcmd.error("BEEP: too many beeps waiting")
        idle = not self.steps and not self.on
        if rest:
            self.steps.append((0, rest / 1000.0))
        else:
            for i in range(count):
                self.steps.append((1, dur / 1000.0))
                self.steps.append(
                    (0, pause / 1000.0 if i < count - 1 else 0.05))
        if idle:
            self.reactor.update_timer(self.timer, self.reactor.NOW)

    def get_status(self, eventtime):
        return {"beeping": self.on or bool(self.steps)}


def load_config(config):
    return KilnBeeper(config)
