# Sound

The AD5X has a small piezo speaker on pin PC12, driven by PWM channel 13
(the stock UI plays its tone tables there; it never uses the audio codec).
The Creator 5's buzzer, on its main board, is on the same pin and channel
(section "The Creator 5"). The FLSUN V400's pad has two outputs: an active
buzzer on a GPIO line and the A133's codec, whose EAR jack takes a speaker
(section "The FLSUN V400"). Kiln OS plays chimes on print events, `M300`
beeps and MIDI files on the printer's output, and HelixScreen plays its
own UI sounds on the same one.

None of this is tied to one printer. A printer's `device.toml` names what
it has, as parameters of `"sound.buzzer"`, and `S35ad5x-sound` (package
`kiln-system`) sets it up at start:

| Parameters | What | Output |
|---|---|---|
| `pwm_chip`, `pwm_channel` | a buzzer on a PWM channel of the SoC | `buzzer` |
| `gpio_chip`, `gpio_line` | an active buzzer on a GPIO line | `buzzer` |
| `card` | a sound card with a speaker output, its ALSA id | `codec` |

e.g. `"sound.buzzer" = { present = true, pwm_chip = 0, pwm_channel = 13 }`.
A printer whose description names none of them gets no sound from it.

## What it can do

A piezo on a PWM pin makes a square wave at one pitch at a time, so a
"song" is a list of notes: a MIDI file. `ad5x-sound` plays one note at a
time, the highest of those sounding together (usually the melody), and
skips drum tracks. Real audio (WAV) is not possible on this hardware.
Volume is the duty cycle (100 = 50 % duty, the loudest a square wave gets);
lower values are quieter, unevenly. Stock has on/off only.

An active buzzer sounds at its own pitch while it is on: it plays a tune's
rhythm, not its notes, and volume has no effect (0 is silent). Notes that
follow each other with no rest get a short one between them.

A sound card plays the same notes as a square wave at any pitch (the
loudest a small speaker gets), the volume its amplitude. The player
streams them to `aplay` on the card's default device.

## Using it

From the touch screen: **Settings > Sound > Printer Sounds**: on/off,
volume, and for each event the sound it plays (or Off), with a play
button to hear it; on a printer with two outputs also **Sound Output**
(Buzzer or Speaker).

From the console (Fluidd, HelixScreen, macros, slicer G-code):

```
M300 S1000 P200                  beep: S Hz (S0: a rest), P milliseconds
PLAY_MIDI FILE=complete.mid      a MIDI file (zMod's command name)
PLAY_SOUND EVENT=complete        what an event plays
SOUND_STOP
SOUND_SETUP                      settings and the sound files
SOUND_SETUP ENABLE=0             all printer sounds off
SOUND_SETUP VOLUME=40
SOUND_SETUP OUTPUT=codec         where sounds go (a printer with two)
SOUND_SETUP COMPLETE=mytune.mid PAUSED=0
```

`M300` beeps sent together (a tune in a macro or a slicer's G-code: they
reach Klipper at once) play one after the other, as in Marlin; a sound
event or `PLAY_MIDI` replaces the beeps still to play.

Events: `startup` (Klipper ready; off by default), `start` (print
started), `complete`, `error` (failed, or Klipper shut down),
`cancelled` (off by default), `paused` (filament runout, IFS problem,
`PAUSE`), `refill` (IFS auto-refill switched slots).

Settings are kept in the save variable `ad5x_sound`;
`printer.ad5x_sound` shows `speaker`, `outputs` (the ones found),
`output` (the one in use), `enabled`, `volume`, `events`, `files`,
`playing`.

## Choosing the output

On a printer with both a buzzer and a sound card, Sound Output on the
screen (Printer Sounds) or `SOUND_SETUP OUTPUT=buzzer` / `OUTPUT=codec`
picks where every sound goes: beeps,
event tunes and MIDI files, and HelixScreen's UI sounds too. Without a
choice, the buzzer (it needs nothing plugged in). The choice is kept with
the other settings; Klipper writes the output in use to
`/run/ad5x-sound/output` for the screen.

## Your own sounds

Put `.mid` files in the config folder's `midi/` (Fluidd: Configuration,
create the folder `midi`, upload), then pick them on the screen or with
`SOUND_SETUP <EVENT>=<file>` / `PLAY_MIDI FILE=<file>`. A file of yours
with the name of a shipped one replaces it. MIDI files found online vary
a lot: one with the melody on its own track (often piano) works best.
Playback stops after 10 minutes.

The shipped sounds (`start`, `complete`, `error`, `paused`, `refill`,
`startup`, `beep`) are short chimes of our own, written by
`tools/make_sounds.py` into `klipper/sounds/` (installed in
`/usr/share/ad5x/sounds`).

## How it fits together

| Part | What |
|---|---|
| `kernel-ingenic66/flashforge-x2600.dtsi` | `&pwm` with `pinctrl-0 = <&pwm13_pc>`: PC12 muxed to PWM 13 (the driver doesn't mux pins itself); the AD5X's and the Creator 5's device trees both include it |
| `device.toml` | `"sound.buzzer"` and its parameters (above): what the printer has (device.json `feature_params`; [devices.md](devices.md)) |
| `S35ad5x-sound` | Reads them from device.json (`lib/device.sh`'s `kiln_feature_param`) and writes `/run/ad5x-sound.conf`: `PWM=pwmchipN/pwmM` (the channel exported and given to user `klipper`), `GPIO=gpiochipN:L` (the chip is there), `PCM=default` (the card is in `/proc/asound/cards`); no file means no sound (e.g. the AD5X on the stock kernel). Runs on every printer |
| `/usr/bin/ad5x-sound` | The player: `tone FREQ MS`, `tones HZ:MS...`, `play FILE.mid`, `notes FILE.mid` (prints the notes), `pcm RATE` (raw audio on stdin), `outputs`, `stop`; `--output buzzer\|codec`; one at a time |
| `klipper/common/extras/ad5x_sound.py` (`[ad5x_sound]`, `[kiln_sound]`) | `M300`, `PLAY_MIDI`, `PLAY_SOUND`, `SOUND_STOP`, `SOUND_SETUP`, event sounds (watches `print_stats` and `ifs.refill`), the output in use |
| HelixScreen patch `0007` | Its sysfs PWM sound backend on our build (`HELIX_PWM_SOUND=<chip>:<channel>` from `S70helixscreen`, read from the conf file), and the Printer Sounds card |
| HelixScreen patch `0142`, `/usr/libexec/kiln-sound-pcm` | Its PCM pipe backend on a build whose image has `aplay` (the V400's): `S70helixscreen` names `kiln-sound-pcm` as the player (`HELIX_PCM_PLAYER`) when the conf file has `GPIO=` or `PCM=`; it plays the screen's sounds with `aplay` (codec) or as on/off on the buzzer (`ad5x-sound pcm`), as `/run/ad5x-sound/output` says |
| HelixScreen patch `0144` (V400) | The Sound Output row in Printer Sounds, shown when the object lists more than one output: `SOUND_SETUP OUTPUT=` |
| `buildroot/board/common/users.table` | User `klipper` is in group `audio` (`/dev/snd`) |

Never write the channel's `polarity`: this kernel driver applies it to
channel 0. HelixScreen and `ad5x-sound` share the channel, so a tap during
a chime cuts into it.

zMod compatibility: `M300` and `PLAY_MIDI FILE=` work as in zMod; zMod's
`MIDI_START`/`MIDI_END` settings map to `SOUND_SETUP START=`/`COMPLETE=`.

## Another printer

A printer whose buzzer is on a PWM channel or a GPIO line of the SoC, or
that has a sound card, needs no code of its own: its device tree muxes
the pin (a PWM channel), its `device.toml` names what it has (above), and
its Klipper config has `[kiln_sound]`. `S35ad5x-sound`,
`/usr/bin/ad5x-sound`, Klipper's module and HelixScreen take it from
there (`tools/test_buzzer_device.py` checks every `device.toml` in the
tree). A sound card's mixer and default device are the board's (the
V400's `S34kiln-codec` and `asound.conf`).

## The Creator 5

The buzzer on the Creator 5's main board is on PC12, PWM channel 13, the
AD5X's pin and channel (OpenCreator's hardware notes say the same; stock
plays it with its `cmd_pwm` tool). Everything above runs unchanged: the
shared device tree muxes the pin, `S35ad5x-sound` runs on both printers
with the channel from the Creator 5's `device.toml`, HelixScreen gets
`HELIX_PWM_SOUND=0:13`, and the Klipper module is
`[kiln_sound]` in `klipper/creator5/creator5.cfg` (the same module as
`[ad5x_sound]` under Kiln's name, `printer.kiln_sound`; HelixScreen patch
`0129` shows Printer Sounds for it). A 2.5 kHz tone on PWM 13 sounded on
the bench 5 Pro (2026-12-13).

Stock also loads the X2600's internal codec with a speaker amplifier
enable on PE17 (`spk_gpio`). On the bench 5 Pro nothing sounds from it:
with a sound card for the codec in Kiln's kernel, a stream playing, the
codec's output stage powered and PE17 high, there was no sound
(2026-12-13). Likely no speaker is fitted; Kiln OS doesn't drive the
codec.

## The FLSUN V400

The Speeder Pad has both kinds of output (`"sound.buzzer" = { present =
true, gpio_chip = 0, gpio_line = 11, card = "audiocodec" }`):

- **The buzzer**: an active buzzer on the A133's PL11 (R_PIO, line 11 of
  `gpiochip0` under FLSun's kernel; FLSun's device tree doesn't describe
  it). The board's udev rule gives group `klipper` the chip; the player
  holds the line only while it plays. `kiln-v400-beep` sounds it from a
  root shell.
- **The codec**: the A133's own, card `audiocodec` under FLSun's 4.9
  kernel. Its driver switches the amplifier (PH7) on for each sound; the
  amplifier feeds the EAR jack, nothing on the pad itself. With a passive
  speaker there, the line output and the headphone outputs together at
  full gain were the loudest (either alone was too quiet in a workshop,
  the differential line output gave nothing; 2026-12-21), so
  `S34kiln-codec` turns them all on at full gain and the player's volume
  does the rest. `/etc/asound.conf` makes the card the default device
  through dmix: the card plays one stream, and Klipper's player and the
  screen's sounds may overlap. Nothing holds the card between sounds, so
  the amplifier is off then. Mainline has no driver for this codec.

The V400's config has `[kiln_sound]` and a `BEEP` macro (its command from
before, on `M300`); HelixScreen patch `0143` shows Printer Sounds for
`kiln_sound`, as `0129` does on the Creator 5, and `0144` adds its Sound
Output row. The buzzer is the default output.
