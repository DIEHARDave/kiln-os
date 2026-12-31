# Support for the Flashforge AD5M bed load cells
#
# The AD5M's weighing electronics answer the same H1 (tare) and H7 (read)
# commands as the AD5X's weighing board, but through the main board's Klipper
# firmware (CONFIG_FLASHFORGE_LOADCELL) instead of a serial port of their own.
# Everything above that link is ad5x_weight.py's.
#
# On top of it, a guard for every probing move ([probe]'s, whichever command
# started it), because the probe pin only works after a tare and a missed
# trigger drives the nozzle into the bed:
# - before the move: tared at most tare_max_age ago (tares itself if not),
#   and the probe pin open; if either fails the move does not start
# - during the move: the force is read all the time. Above max_probe_force
#   without a trigger, or no reading for guard_blind_time, shuts Klipper down
# - a reading only counts when its raw count changed: a working load cell's
#   always does (150 different ones in a row, measured 2026-12-30), a frozen
#   one repeats itself. Grams don't show it, they often stay at 0
#
# Copyright (C) 2026  ad5x-open contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import re
import mcu
from . import ad5x_weight

WeightError = ad5x_weight.WeightError

RESPONSE = ("flashforge_loadcell_response status=%s command=%s value=%i"
            " raw_response=%s")
COMMANDS = {"H1": "flashforge_loadcell_h1", "H7": "flashforge_loadcell_h7"}

class AD5MWeight(ad5x_weight.AD5XWeight):
    def __init__(self, config):
        # Set before the base class, which registers the event handlers
        self.cmds = {}
        self.reply = None
        self.waiting = None
        ad5x_weight.AD5XWeight.__init__(self, config)
        self.tare_max_age = config.getfloat('tare_max_age', 60., above=0.)
        self.max_probe_force = config.getint('max_probe_force', 1500,
                                             minval=100)
        self.guard_blind_time = config.getfloat('guard_blind_time', .7,
                                                above=0.)
        # A tare only counts if this many readings after it stay near zero,
        # so one taken while something presses on the bed is not accepted
        self.tare_checks = config.getint('tare_checks', 5, minval=1)
        self.tare_time = None
        self.guard_timer = None
        self.guard_seen = 0.
        self.guard_peak = self.last_probe_peak = 0
        self.guard_samples = 0
        self.guard_raw = None
        self.mcu = mcu.get_printer_mcu(self.printer, config.get('mcu', 'mcu'))
        self.mcu.register_serial_response(self._bg_response, RESPONSE)
        self.printer.register_event_handler("homing:homing_move_begin",
                                            self._probe_begin)
        self.printer.register_event_handler("homing:homing_move_end",
                                            self._probe_end)
        self.printer.register_event_handler("klippy:shutdown",
                                            self._guard_stop)
    # Link (in place of the serial port's). fd is only a "connected" mark
    # here, which the base class checks.
    def _handle_connect(self):
        for name, msg in COMMANDS.items():
            cmd = self.mcu.try_lookup_command(msg)
            if cmd is None:
                raise self.printer.config_error(
                    "ad5m_weight: the firmware of mcu '%s' has no load cell"
                    " command (%s)" % (self.mcu.get_name(), msg))
            self.cmds[name] = cmd
        self.fd = -1
    def _close_fd(self):
        self.fd = None
    def _bg_response(self, params):
        # Klipper calls this in the serial thread, not the main one
        self.reactor.register_async_callback(
            lambda eventtime: self._handle_response(params))
    def _handle_response(self, params):
        def text(key):
            v = params.get(key, b"")
            return v.decode("ascii", "replace") if isinstance(v, bytes) else v
        if self.waiting is None or text('command') != self.waiting:
            return
        self.reply = (text('status'), text('raw_response').strip(),
                      params.get('value', 0))
        self.waiting = None
        self.rx_event.complete(True)
    def _request(self, cmd, attempts=None, timeout=None):
        """Send cmd, return the reply's text (caller holds the mutex)."""
        if self.fd is None:
            raise WeightError("load cell not connected")
        if cmd not in self.cmds:
            raise WeightError("only %s are supported here"
                              % (", ".join(sorted(self.cmds)),))
        if attempts is None:
            attempts = self.send_attempts
        if timeout is None:
            timeout = self.reply_timeout
        why = "no reply"
        for attempt in range(attempts):
            self.reply, self.waiting = None, cmd
            self.rx_event = self.reactor.completion()
            self.cmds[cmd].send()
            self.rx_event.wait(self.reactor.monotonic() + timeout)
            self.waiting = None
            if self.fd is None:
                raise WeightError("load cell not connected")
            if self.reply is not None:
                status, raw, value = self.reply
                if status == "ok":
                    self.reply_value = value
                    return raw
                why = "status '%s', '%s'" % (status, raw)
            logging.info("ad5m_weight: %s: %s (attempt %d)", cmd, why,
                         attempt + 1)
        raise WeightError("%s to %s" % (why, cmd))
    def _read_weight(self):
        self._request("H7")
        self.last_weight = self.reply_value
        return self.last_weight
    def _raw_count(self, text):
        # "command H7 ok. 8596371 17 g": the count before the grams
        m = re.search(r"ok\.?\s+(-?\d+)\s+-?\d+", text)
        return None if m is None else int(m.group(1))
    def _tare(self):
        self.tare_time = None
        for attempt in range(self.tare_attempts):
            self._request("H1")
            raws = set()
            for check in range(self.tare_checks):  # noqa: B007 (logged below)
                self.reactor.pause(self.reactor.monotonic() + .1)
                w = self._read_weight()
                raws.add(self._raw_count(self.reply[1]))
                if abs(w) >= self.tare_tolerance:
                    break
            else:
                if len(raws) == 1 and self.tare_checks > 1 \
                   and None not in raws:
                    raise WeightError("the load cell's reading is frozen (%d,"
                                      " %d times)" % (raws.pop(),
                                                      self.tare_checks))
                self.tare_time = self.reactor.monotonic()
                logging.info("ad5m_weight: tared, reading %d", w)
                return w
            logging.info("ad5m_weight: tare attempt %d, reading %d after %d"
                         " good ones", attempt + 1, w, check)
        raise WeightError("bed weight cannot be cleared (still %d g after %d"
                          " tries). Is something pressing on the bed?"
                          % (w, self.tare_attempts))
    # Probe guard
    def _probe_endstop(self, hmove):
        for es, name in hmove.endstops:
            if name == "probe":
                return es
        return None
    def _probe_begin(self, hmove):
        es = self._probe_endstop(hmove)
        if es is None:
            return
        toolhead = self.printer.lookup_object('toolhead')
        toolhead.wait_moves()
        now = self.reactor.monotonic()
        if self.tare_time is None or now - self.tare_time > self.tare_max_age:
            self._run(self._tare)
        else:
            # The link works, and nothing presses on the bed yet
            w = self._run(self._read_weight)
            if abs(w) > self.max_probe_force / 2:
                raise self.printer.command_error(
                    "ad5m_weight: %d g on the bed before probing. Not"
                    " probing: is the nozzle or anything else on it?" % (w,))
        if es.query_endstop(toolhead.get_last_move_time()):
            raise self.printer.command_error(
                "ad5m_weight: the probe is triggered after a tare. Not"
                " probing.")
        self._guard_stop()
        self.guard_seen = self.reactor.monotonic()
        self.guard_peak = self.guard_samples = 0
        self.guard_raw = None
        self.guard_timer = self.reactor.register_timer(self._guard_event,
                                                       self.reactor.NOW)
    def _probe_end(self, hmove):
        if self._probe_endstop(hmove) is not None:
            self._guard_stop()
            self.last_probe_peak = self.guard_peak
            logging.info("ad5m_weight: probe move done, peak %d g in %d"
                         " readings", self.guard_peak, self.guard_samples)
    def _guard_stop(self, *args):
        if self.guard_timer is not None:
            self.reactor.unregister_timer(self.guard_timer)
            self.guard_timer = None
    def _guard_event(self, eventtime):
        timer = self.guard_timer
        try:
            with self.mutex:
                self._request("H7", attempts=1, timeout=self.monitor_timeout)
                w = self.last_weight = self.reply_value
                raw = self._raw_count(self.reply[1])
        except WeightError:
            w = None
        if timer is None or self.guard_timer is not timer:
            return self.reactor.NEVER       # the move ended meanwhile
        now = self.reactor.monotonic()
        if w is not None:
            if raw is None or raw != self.guard_raw:
                self.guard_seen = now
            self.guard_raw = raw
            self.guard_samples += 1
            self.guard_peak = max(self.guard_peak, abs(w))
            if abs(w) > self.max_probe_force:
                self._guard_stop()
                self.printer.invoke_shutdown(
                    "ad5m_weight: %d g on the bed while probing and no"
                    " trigger: stopped" % (w,))
                return self.reactor.NEVER
        if now - self.guard_seen > self.guard_blind_time:
            self._guard_stop()
            self.printer.invoke_shutdown(
                "ad5m_weight: no new load cell reading for %.1f s while"
                " probing: stopped" % (now - self.guard_seen,))
            return self.reactor.NEVER
        return now + .01
    def get_status(self, eventtime):
        st = ad5x_weight.AD5XWeight.get_status(self, eventtime)
        st['tared'] = (self.tare_time is not None
                       and eventtime - self.tare_time <= self.tare_max_age)
        st['probe_peak'] = self.last_probe_peak
        return st

def load_config(config):
    return AD5MWeight(config)
