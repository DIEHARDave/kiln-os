# The printer's speaker: beeps (M300), MIDI files (PLAY_MIDI, zMod's name)
# and sounds on print events, played by /usr/bin/ad5x-sound in the
# background on the output it names: the buzzer (a PWM channel, or an active
# buzzer on a GPIO line) or a sound card (the codec)
#
# M300 [S<Hz>] [P<ms>]          a beep (default 1000 Hz, 100 ms); S0 is a
#                               rest. Beeps sent together play one after
#                               the other, as in Marlin (a tune in G-code)
# PLAY_MIDI FILE=<name.mid>     a MIDI file from the printer's config folder
#                               midi/ (yours) or the image's sounds
# PLAY_SOUND EVENT=<event>      what that event plays
# SOUND_STOP
# SOUND_SETUP [ENABLE=0|1] [VOLUME=0-100] [OUTPUT=buzzer|codec]
#     [<EVENT>=<file>|0]   no parameters: list the settings and the files
# Events: startup, start (print started), complete, error (failed or
# Klipper shut down), cancelled, paused (runout, IFS problem, ...),
# refill (IFS auto-refill switched slots). <EVENT>=0 silences one.
# OUTPUT: where every sound goes on a printer with both (the V400: its
# buzzer, or the codec's EAR jack); HelixScreen's sounds follow it
# (OUTPUT_FILE, kiln-sound-pcm). Default: the buzzer.
# Settings: save variable ad5x_sound. printer.ad5x_sound: speaker (the image
# found one), outputs (the ones it found), output, enabled, volume, events,
# files, playing.
# The player is stopped and started by a thread of its own (PlayerWorker):
# a player still playing takes up to 0.5 s to stop, and Klipper's reactor
# must not wait for it during a print (MCU "Timer too close").
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import os
import subprocess
import threading
import time

VARIABLE = "ad5x_sound"
PLAYER = "/usr/bin/ad5x-sound"
SPEAKER_CONF = "/run/ad5x-sound.conf"
# The output in use, for HelixScreen's player (kiln-sound-pcm)
OUTPUT_FILE = "/run/ad5x-sound/output"
# Output names (ad5x-sound): conf keys that give each, the buzzer first
OUTPUT_KEYS = (("buzzer", ("PWM", "GPIO")), ("codec", ("PCM",)))
# M300: how long to wait for more beeps before playing (a tune arrives at
# once), and the most that may wait
TONE_GATHER = .05
MAX_TONES = 128
SHIPPED = "/usr/share/ad5x/sounds"
USER = "/home/klipper/printer_data/config/midi"
EVENTS = ("startup", "start", "complete", "error", "cancelled", "paused",
          "refill")
DEFAULTS = {"startup": "", "start": "start.mid", "complete": "complete.mid",
            "error": "error.mid", "cancelled": "", "paused": "paused.mid",
            "refill": "refill.mid"}
# print_stats state -> event
STATE_EVENTS = {"printing": "start", "complete": "complete", "error": "error",
                "cancelled": "cancelled", "paused": "paused"}
# How long a player has to end after SIGTERM before SIGKILL
STOP_WAIT = .5
# How long klippy's exit or restart waits for the worker
EXIT_WAIT = 2.
STOP = "stop"


class PlayerWorker:
    """Runs the player in a thread of its own, one at a time: each request
    (argv to play, or STOP) first stops the player still running (SIGTERM,
    up to STOP_WAIT, then SIGKILL) and waits for it to end, so a new one
    never finds the speaker still held. A request made while another is
    being carried out replaces any still waiting (the newest wins, no
    queue). submit() never waits: the reactor hands over and goes on."""

    def __init__(self, reactor):
        self.reactor = reactor
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.waiting = None     # argv or STOP, not taken yet
        self.busy = False
        self.proc = None        # the player started last (the thread's)
        self.exiting = False
        self.thread = None

    def submit(self, request):
        with self.lock:
            if self.exiting:
                return
            self.waiting = request
            if self.thread is None:
                self.thread = threading.Thread(target=self._run,
                                               name="ad5x_sound")
                self.thread.daemon = True
                self.thread.start()
            self.cond.notify_all()

    def playing(self):
        p = self.proc
        return p is not None and p.poll() is None

    def idle(self, timeout):
        """Wait until nothing waits or runs (the tests, klippy's exit)."""
        end = time.monotonic() + timeout
        with self.lock:
            while self.waiting is not None or self.busy:
                left = end - time.monotonic()
                if left <= 0.:
                    return False
                self.cond.wait(left)
            return True

    def close(self, timeout=EXIT_WAIT):
        """klippy's exit or restart: stop the player, end the thread."""
        self.submit(STOP)
        self.idle(timeout)
        with self.lock:
            self.exiting = True
            self.cond.notify_all()
            t = self.thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    def _log(self, msg):
        if self.exiting:
            logging.info("ad5x_sound: %s", msg)
            return
        try:
            self.reactor.register_async_callback(
                lambda e: logging.info("ad5x_sound: %s", msg))
        except Exception:
            logging.info("ad5x_sound: %s", msg)

    def _run(self):
        while True:
            with self.lock:
                while self.waiting is None and not self.exiting:
                    self.cond.wait()
                if self.waiting is None:
                    return
                request, self.waiting = self.waiting, None
                self.busy = True
            try:
                self._stop()
                if request != STOP:
                    try:
                        self.proc = subprocess.Popen(
                            request, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True)
                    except OSError as e:
                        self._log(e)
            except Exception as e:
                self._log("%s: %s" % (type(e).__name__, e))
            finally:
                with self.lock:
                    self.busy = False
                    self.cond.notify_all()

    def _stop(self):
        p = self.proc
        if p is None:
            return
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.proc = None


class AD5XSound:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        self.player = config.get('player', PLAYER)
        self.shipped_dir = config.get('shipped_dir', SHIPPED)
        self.user_dir = config.get('user_dir', USER)
        self.speaker_conf = config.get('speaker_conf', SPEAKER_CONF)
        self.output_file = config.get('output_file', OUTPUT_FILE)
        self._conf_seen = None      # (mtime, [outputs]) of speaker_conf
        self.enabled = True
        self.volume = 70
        self.output = None          # the owner's choice; None: the first
        self.events = dict(DEFAULTS)
        self.worker = PlayerWorker(self.reactor)
        self.state = None
        self.refill = None
        # M300: [(Hz, ms)] given to the player last or about to be, and the
        # reactor time it was (None: not yet)
        self.tones = []
        self.tones_t0 = None
        self.tone_timer = self.reactor.register_timer(self._play_tones)
        self.printer.register_event_handler("klippy:connect", self._load)
        self.printer.register_event_handler("klippy:ready", self._ready)
        self.printer.register_event_handler("klippy:disconnect",
                                            self.worker.close)
        self.printer.register_event_handler("klippy:shutdown",
                                            lambda: self.play_event("error"))
        for cmd, desc in (
                ("M300", "Beep: S=Hz (0: a rest) P=ms"),
                ("PLAY_MIDI", "Play a MIDI file: FILE="),
                ("PLAY_SOUND", "Play an event's sound: EVENT="),
                ("SOUND_STOP", "Stop the sound"),
                ("SOUND_SETUP", "Speaker settings: ENABLE= VOLUME= "
                 "OUTPUT=buzzer|codec <EVENT>=<file>|0")):
            self.gcode.register_command(cmd, getattr(self, "cmd_" + cmd),
                                        desc=desc)

    # Outputs: what S35ad5x-sound found (its conf file), read again when the
    # file changes
    def outputs(self):
        try:
            mtime = os.stat(self.speaker_conf).st_mtime
        except OSError:
            return []
        if self._conf_seen is None or self._conf_seen[0] != mtime:
            keys = set()
            try:
                with open(self.speaker_conf) as f:
                    for line in f:
                        key, sep, val = line.strip().partition("=")
                        if sep and val:
                            keys.add(key)
            except OSError:
                pass
            self._conf_seen = (mtime, [name for name, k in OUTPUT_KEYS
                                       if keys & set(k)])
        return list(self._conf_seen[1])

    @property
    def speaker(self):
        return bool(self.outputs())

    def current_output(self):
        """The output sounds go to: the owner's choice when the printer has
        it, else its first (the buzzer)."""
        outs = self.outputs()
        if self.output in outs:
            return self.output
        return outs[0] if outs else None

    def _write_output(self):
        # For HelixScreen's sounds (kiln-sound-pcm); a printer without the
        # folder (no conf file) has nothing to tell
        try:
            tmp = self.output_file + ".tmp"
            with open(tmp, "w") as f:
                f.write((self.current_output() or "") + "\n")
            os.rename(tmp, self.output_file)
        except OSError:
            pass

    # Settings
    def _load(self):
        sv = self.printer.lookup_object('save_variables', None)
        v = sv.allVariables.get(VARIABLE) if sv is not None else None
        if isinstance(v, dict):
            if isinstance(v.get('enabled'), bool):
                self.enabled = v['enabled']
            if isinstance(v.get('volume'), int):
                self.volume = max(0, min(100, v['volume']))
            if isinstance(v.get('output'), str):
                self.output = v['output']
            for e in EVENTS:
                if isinstance(v.get('events', {}).get(e), str):
                    self.events[e] = v['events'][e]
        self._write_output()

    def _save(self):
        if self.printer.lookup_object('save_variables', None) is None:
            return
        val = {'enabled': self.enabled, 'volume': self.volume,
               'events': self.events}
        if self.output is not None:
            val['output'] = self.output
        self.gcode.run_script_from_command(
            "SAVE_VARIABLE VARIABLE=%s VALUE=\"%r\"" % (VARIABLE, val))

    def files(self):
        names = set()
        for d in (self.shipped_dir, self.user_dir):
            try:
                names |= {f for f in os.listdir(d)
                          if f.lower().endswith(('.mid', '.midi'))}
            except OSError:
                pass
        return sorted(names)

    def find(self, name):
        name = os.path.basename(name or "")
        for d in (self.user_dir, self.shipped_dir):
            p = os.path.join(d, name)
            if name and os.path.isfile(p):
                return p
        return None

    # Playing
    def _run(self, args):
        if not self.speaker or not self.enabled:
            return False
        # The worker stops the one playing, then starts this one
        self.worker.submit([self.player] + args +
                           ["--volume", str(self.volume),
                            "--output", self.current_output()])
        return True

    def stop(self):
        self.tones = []
        self.worker.submit(STOP)

    def play_file(self, name):
        path = self.find(name)
        if path is None:
            return False
        # A tune replaces the beeps still to play
        self.tones = []
        return self._run(["play", path])

    def play_event(self, event):
        name = self.events.get(event)
        if name:
            self.play_file(name)

    # Print events
    def _ready(self):
        self.play_event("startup")
        self.reactor.register_timer(self._watch, self.reactor.NOW)

    def _watch(self, eventtime):
        ps = self.printer.lookup_object('print_stats', None)
        if ps is not None:
            state = ps.get_status(eventtime).get('state')
            if state != self.state:
                if self.state is not None and state in STATE_EVENTS and \
                        not (state == "printing" and self.state == "paused"):
                    self.play_event(STATE_EVENTS[state])
                self.state = state
        ifs = self.printer.lookup_object('ifs', None)
        if ifs is not None:
            refill = ifs.get_status(eventtime).get('refill')
            if refill and refill != self.refill and self.refill is not None:
                self.play_event("refill")
            self.refill = refill or ""
        return eventtime + 1.

    # M300: beeps queue up as in Marlin. A tune in G-code reaches Klipper
    # all at once (M300 doesn't wait), so beeps are gathered for
    # TONE_GATHER and given to one player; a beep that comes while one
    # plays starts a new player with what the old one had still to play
    # and the new beep after it
    def _tones_left(self, now):
        if self.tones_t0 is None:
            return list(self.tones)
        done = (now - self.tones_t0) * 1000.
        left = []
        for hz, ms in self.tones:
            if done >= ms:
                done -= ms
                continue
            left.append((hz, ms - done))
            done = 0.
        return left

    def _play_tones(self, eventtime):
        if self.tones:
            self.tones_t0 = eventtime
            self._run(["tones"] + ["%.0f:%.0f" % t for t in self.tones])
        return self.reactor.NEVER

    # Commands
    def cmd_M300(self, gcmd):
        hz = gcmd.get_float('S', 1000., minval=0., maxval=20000.)
        ms = gcmd.get_float('P', 100., minval=0., maxval=10000.)
        if 0. < hz < 20.:
            raise gcmd.error("M300: S is 0 (a rest) or 20 to 20000 Hz")
        if ms <= 0 or not self.speaker or not self.enabled:
            return
        now = self.reactor.monotonic()
        left = self._tones_left(now)
        if len(left) >= MAX_TONES:
            raise gcmd.error("M300: too many beeps waiting")
        left.append((hz, ms))
        self.tones, self.tones_t0 = left, None
        self.reactor.update_timer(self.tone_timer, now + TONE_GATHER)

    def cmd_PLAY_MIDI(self, gcmd):
        name = gcmd.get('FILE', 'complete.mid')
        if self.find(name) is None:
            raise gcmd.error("No MIDI file '%s'. Files: %s (yours go in "
                             "the config folder's midi/)"
                             % (name, ", ".join(self.files()) or "none"))
        if not self.speaker:
            raise gcmd.error("This system found no speaker")
        if not self.enabled:
            gcmd.respond_info("Sound is off (SOUND_SETUP ENABLE=1)")
            return
        self.play_file(name)

    def cmd_PLAY_SOUND(self, gcmd):
        event = gcmd.get('EVENT').lower()
        if event not in EVENTS:
            raise gcmd.error("EVENT is one of " + ", ".join(EVENTS))
        self.play_event(event)

    def cmd_SOUND_STOP(self, gcmd):
        self.stop()

    def cmd_SOUND_SETUP(self, gcmd):
        changed = False
        if gcmd.get('ENABLE', None) is not None:
            self.enabled = gcmd.get_int('ENABLE', minval=0, maxval=1) == 1
            changed = True
        if gcmd.get('VOLUME', None) is not None:
            self.volume = gcmd.get_int('VOLUME', minval=0, maxval=100)
            changed = True
        out = gcmd.get('OUTPUT', None)
        if out is not None:
            out = out.lower()
            outs = self.outputs()
            if out not in outs:
                raise gcmd.error("OUTPUT is one of: %s"
                                 % (", ".join(outs) or "none (no speaker)"))
            if out != self.current_output():
                self.stop()
            self.output = out
            self._write_output()
            changed = True
        for e in EVENTS:
            val = gcmd.get(e.upper(), None)
            if val is None:
                continue
            val = "" if val in ("0", "") else os.path.basename(val)
            if val and self.find(val) is None:
                raise gcmd.error("No MIDI file '%s'. Files: %s"
                                 % (val, ", ".join(self.files())))
            self.events[e] = val
            changed = True
        if changed:
            self._save()
        outs = self.outputs()
        gcmd.respond_info(
            "Speaker: %s, sound %s, volume %d\n%s\nFiles: %s" % (
                "none found" if not outs else
                "output %s%s" % (self.current_output(), " (of %s)"
                                 % ", ".join(outs) if len(outs) > 1 else ""),
                "on" if self.enabled else "off", self.volume,
                "\n".join("  %s: %s" % (e, self.events[e] or "-")
                          for e in EVENTS),
                ", ".join(self.files()) or "none"))

    def get_status(self, eventtime):
        return {'speaker': self.speaker, 'enabled': self.enabled,
                'outputs': self.outputs(), 'output': self.current_output(),
                'volume': self.volume, 'events': dict(self.events),
                'files': self.files(),
                'playing': self.worker.playing()}


def load_config(config):
    obj = AD5XSound(config)
    # Kiln's name too (docs/devices.md, "Kiln names"): [ad5x_sound] is also
    # printer.kiln_sound on the AD5X, for good; another printer's config has
    # [kiln_sound] (kiln_sound.py) and only that name
    if config.get_name() == "ad5x_sound":
        config.get_printer().add_object("kiln_sound", obj)
    return obj
