# [kiln_sound_outputs]: the speaker module (ad5x_sound.py), for a
# printer with more than a PWM buzzer, played by /usr/bin/kiln-sound on the
# output it names: the buzzer (here an active one on a GPIO line) or a sound
# card (the codec). It is also printer.kiln_sound, the name every printer's
# speaker has. docs/sound.md
#
# What it has besides ad5x_sound.py's commands:
# M300 [S<Hz>] [P<ms>]          S0 is a rest. Beeps sent together play one
#                               after the other, as in Marlin (a tune in
#                               G-code)
# SOUND_SETUP [OUTPUT=buzzer|codec]   where every sound goes; HelixScreen's
#     sounds follow it (OUTPUT_FILE, kiln-sound-pcm). Default: the buzzer.
# printer.kiln_sound also has outputs (the ones S35ad5x-sound found) and
# output (the one in use).
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import os

from . import ad5x_sound

PLAYER = "/usr/bin/kiln-sound"
# The output in use, for HelixScreen's player (kiln-sound-pcm)
OUTPUT_FILE = "/run/ad5x-sound/output"
# Output names (kiln-sound): conf keys that give each, the buzzer first
OUTPUT_KEYS = (("buzzer", ("PWM", "GPIO")), ("codec", ("PCM",)))
# M300: how long to wait for more beeps before playing (a tune arrives at
# once), and the most that may wait
TONE_GATHER = .05
MAX_TONES = 128


class OutputsSound(ad5x_sound.AD5XSound):
    def __init__(self, config):
        self.speaker_conf = config.get('speaker_conf',
                                       ad5x_sound.SPEAKER_CONF)
        self.output_file = config.get('output_file', OUTPUT_FILE)
        self._conf_seen = None      # (mtime, [outputs]) of speaker_conf
        self.output = None          # the owner's choice; None: the first
        # M300: [(Hz, ms)] given to the player last or about to be, and the
        # reactor time it was (None: not yet)
        self.tones = []
        self.tones_t0 = None
        ad5x_sound.AD5XSound.__init__(self, config)
        self.player = config.get('player', PLAYER)
        self.tone_timer = self.reactor.register_timer(self._play_tones,
                                                      self.reactor.NEVER)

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

    @speaker.setter
    def speaker(self, value):
        pass                        # AD5XSound's own look at the conf file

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
        ad5x_sound.AD5XSound._load(self)
        sv = self.printer.lookup_object('save_variables', None)
        v = sv.allVariables.get(ad5x_sound.VARIABLE) if sv else None
        if isinstance(v, dict) and isinstance(v.get('output'), str):
            self.output = v['output']
        self._write_output()

    def _settings(self):
        val = {'enabled': self.enabled, 'volume': self.volume,
               'events': self.events}
        if self.output is not None:
            val['output'] = self.output
        return val

    def _save(self):
        if self.printer.lookup_object('save_variables', None) is None:
            return
        self.gcode.run_script_from_command(
            "SAVE_VARIABLE VARIABLE=%s VALUE=\"%r\""
            % (ad5x_sound.VARIABLE, self._settings()))

    # Playing
    def _run(self, args):
        if not self.speaker or not self.enabled:
            return False
        return ad5x_sound.AD5XSound._run(
            self, args + ["--output", self.current_output()])

    def stop(self):
        self.tones = []
        ad5x_sound.AD5XSound.stop(self)

    def play_file(self, name):
        if self.find(name) is None:
            return False
        # A tune replaces the beeps still to play
        self.tones = []
        return ad5x_sound.AD5XSound.play_file(self, name)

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

    def cmd_SOUND_SETUP(self, gcmd):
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
            self._save()
        ad5x_sound.AD5XSound.cmd_SOUND_SETUP(self, gcmd)
        outs = self.outputs()
        if outs:
            gcmd.respond_info("Output: %s%s" % (
                self.current_output(), " (of %s)" % ", ".join(outs)
                if len(outs) > 1 else ""))

    def get_status(self, eventtime):
        st = ad5x_sound.AD5XSound.get_status(self, eventtime)
        st['outputs'] = self.outputs()
        st['output'] = self.current_output()
        return st


def load_config(config):
    obj = OutputsSound(config)
    config.get_printer().add_object("kiln_sound", obj)
    return obj
