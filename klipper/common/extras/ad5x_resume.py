# Power-loss recovery: resume a print that a power cut (or a crash) ended
#
# While a print from the virtual SD card runs, its state is taken at every
# new layer and every `interval` seconds (only when the file has moved on),
# always between two G-code lines so that the file position, the G-code
# state and the toolhead's position belong together. It holds:
#   file and byte position, G-code position and offsets, coordinate modes,
#   speed and flow factors, feed rate, heater targets, part fan, pressure
#   advance, velocity limits, the bed mesh in use, the toolhead position
#   (bed mesh applied: the real Z), the IFS slot and tool map.
# Z isn't homed after a power cut, only set to the saved Z, so the file must
# say where the nozzle really is: one layer off, and all the rest is printed
# one layer too high.
#   - A new layer is the first line that moves in X or Y with filament at
#     another Z (MIN_LAYER): not a Z hop, nor the way to the purge box. A
#     vase rises all the time: every 0.04 mm.
#     The state is the one before that line. At most four in four
#     seconds, in a vase one a second. Within a layer also when the bed mesh
#     has moved the nozzle by MESH_STEP, at most every MESH_EVERY seconds.
#     The state every `interval` seconds is taken at such a line too, so
#     never in a Z hop. A file whose lines aren't understood (no spaces, all
#     in macros) is saved between any two lines, only every `interval`.
#   - Klipper reads the file up to about a second ahead of the nozzle. A
#     state ahead of the nozzle would skip moves and could set Z a layer
#     above where the nozzle stopped, so it goes to `state_file`.tmp at once
#     but is renamed to `state_file` only when the moves before it are
#     carried out: at a new layer, when the nozzle leaves the old one (only
#     travel is left then), told by the print time of that move.
#   - What remains: from there until the rename is on the eMMC (one commit of
#     its journal) a power cut finds the old layer. A cut in a Z hop goes on
#     higher by the hop: hops aren't written, there can be a hundred a layer.
#     Only when the nozzle stays up (a colour change) its Z goes into the
#     file, after 1 to 2 s (its G-code Z tells: the bed mesh changes the real
#     one on the way to the box), again when it rests at another real Z, and
#     leaves it as soon as the way down is queued: otherwise the nozzle would
#     go into the part by that much.
#   - A pause lifts the nozzle: once its macro is through and Z rests, that Z
#     goes into the file, if the Z motors' step count confirms it. Any move
#     of Z after that, RESUME's too, marks the file as not to be continued
#     until Z is back or the file is printed again.
# The state is taken in Klipper's reactor; turning it into JSON, writing,
# fsync and rename run in a thread of their own (StateWriter): an fsync on
# the eMMC can take most of a second, and Klipper plans its steps only
# about half a second ahead, so a write in the reactor could stop a print
# with "Timer too close". At most one write is under way and the newest
# state waits behind it (older ones are dropped).
# A print that completes or is cancelled removes the file (in the same
# thread: the print's last moves may still run). One that ends
# any other way (power cut, shutdown, error) leaves it, and after the next
# start `printer.ad5x_resume.available` is true.
#
# RESUME_INTERRUPTED CONFIRM=1 continues it. The nozzle must still be over
# the print where it stopped (the Z axis holds its position without power;
# don't move the bed or the toolhead in between):
#   heat the bed; Z is set to where it stopped (no Z homing: that would
#   probe into the print), lifted, X and Y homed; the bed mesh, offsets,
#   limits, pressure advance and IFS state restored; the nozzle heated,
#   moved above the resume point and lowered; the file continues from the
#   saved position (moves of up to about `interval` seconds are printed
#   again).
# The saved Z has the bed mesh of the saved X and Y in it, and at the cut the
# nozzle can have been seconds of moves away. The steps counted since the
# start say where it was once X and Y are homed (_stopped_at), and Z is put
# right by what the mesh has between the two places.
# The power can go again in the middle of that: the file says that the print
# can't be continued before Z goes up or down, and has the real Z (and X and
# Y) while the nozzle rests in between.
# CLEAR_INTERRUPTED forgets it.
# With Kiln's IFS module it refuses while the toolhead has no filament, or
# when a power cut in a colour change left it unknown whose filament is in
# there; FORCE=1 goes on (to pause at once and load, or without filament).
# The loaded slot is the IFS module's own record (saved at every load), never
# the file's older one. The print's tool map comes back with the first line
# of the file, after the print's start has reset it.
# Z must not have moved since: it is set, not homed, so after a G28 (the bed
# at the bottom) or a jog the print would go on in the air or in the part.
# The Z motor's own step count says so, whatever moved it (a move, homing,
# FORCE_MOVE; SET_KINEMATIC_POSITION doesn't change it), and homing Z ends it
# at once. RESUME_INTERRUPTED then refuses and says why, `available` turns
# false and `blocked` holds the reason; it is kept in the state file too, as
# a restart of Klipper starts the count anew. The file stays until
# CLEAR_INTERRUPTED or a new print. In a pause, Z counts from where the
# pause's own lift left it.
#
# home_all (a delta's config sets it): the carriages don't hold their place
# without power, and homing goes up, away from the print, so the resume homes
# every axis instead of setting Z. It heats the bed first (a cooled bed lets
# the part go), warms the nozzle to `soften` (what it touches comes loose
# instead of tearing), lifts it slowly, homes (G28), primes a line at the
# bed's edge and comes down on the resume point. Where Z was or went since
# doesn't matter then: nothing above about Z hops, lifts and moved Z applies,
# the file has the layer's state and is never refused for its Z. As homing Z
# doesn't end the old print's file either, the start of another print does.
#
# The slicer's layer count (SET_PRINT_STATS_INFO), when it sent one, is
# restored with the file too (home_all only so far).
#
# [ad5x_resume]
# state_file: /home/klipper/printer_data/print_resume.json
# interval: 10          # seconds between saves within a layer
# lift: 5               # mm Z lift before homing X and Y
# prime: 3              # mm extruded before continuing
# home_all: False       # G28 of all axes (True on a delta)
# soften: 140           # with home_all: nozzle C before it moves (0: off)
# prime_x, prime_y:     # with home_all: the middle of the prime line
#                       # (default X0, Y -(print_radius - 10))
#
# Written for Kiln OS (AD5X). This file may be distributed under the terms
# of the GNU GPLv3 license.
import json
import logging
import math
import os
import threading
import time

FORMAT = 1
# A new layer: the G-code Z of a line that prints differs this much (mm) from
# the last state's (0.04 mm layers count, with room for rounding)
MIN_LAYER = .039
# ... or the toolhead's Z, bed mesh included (also a Z lift kept in the file)
MESH_STEP = .1
# At most this many new layers in as many seconds: the eMMC, with layers
# under a second (Klipper reads the file in bursts: not one a second)
TAKES = 4
# Seconds from a state to one taken only for the bed mesh's Z: they don't count
# as new layers, whose states they delayed on an uneven bed
MESH_EVERY = 5.
# How often to look whether a macro lifts the nozzle off the layer, or one that
# stayed up comes down again (s)
LIFT_LOOK = .1
# A write (open to rename) that takes longer is logged: a slow eMMC
SLOW_WRITE = .3
# How long klippy's exit or restart waits for a write under way
FLUSH_TIMEOUT = 5.
# Z further than this (mm) from where the print stopped: no resume. While a
# print of this Klipper session runs, the place it stopped is only known to
# the last look (each second), maybe in the middle of a Z hop
Z_MOVED = .05
Z_MOVED_PRINT = 1.
# The nozzle up at rest this far (mm) from the Z on file: written again
Z_SAME = .02
# A Z offset lowered in a pause by more than this (mm) isn't resumed with:
# moves of up to `interval` seconds are printed again, and the nozzle would
# press into them by as much
STEP_KEPT = .1
LIFT_MOVED = "the nozzle was being lifted or lowered when it stopped"
PAUSE_MOVED = "Z moved after the print was paused"
RESUME_MOVED = "it was being continued and the nozzle was on its way up or down"
# Further than this (mm) off the axes: the steps don't tell where it stopped
XY_OFF = 5.
# home_all: the slow lift off the print before G28 (mm, mm/min), the prime
# line's length and height, the filament pulled back after it (mm)
FREE_LIFT, FREE_SPEED = 3., 120.
PRIME_LINE, PRIME_Z = 40., .3
RETRACT = .8
# How long a resume waits for the refusal to be on the eMMC before Z moves (s)
WRITE_WAIT = 2.


class StateWriter:
    """Writes the state file in a thread of its own so that Klipper's
    reactor never waits for the eMMC.

    The reactor hands over a state with submit() (it returns at once). At
    most one write is under way; a state handed over meanwhile replaces any
    still waiting, so the newest one is written next and nothing piles up.

    submit(held=True): a state the nozzle hasn't reached yet. The thread
    writes and syncs the temporary file (the slow part) and leaves it there;
    release() has it renamed, drop() forgets it.

    remove() (a print completed or cancelled, CLEAR_INTERRUPTED) hands the
    removal over the same way. One thread does both, in the order they were
    asked for: remove() drops a state that waits and bumps the epoch, so a
    write of an older epoch still under way drops its file instead of
    renaming it; a state handed over after it waits until the file is gone.
    The thread touches no Klipper object; it reports to the log through the
    reactor's async callback (thread-safe)."""

    def __init__(self, path, reactor):
        self.path = path
        self.reactor = reactor
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        # Held while the file is renamed or removed: by the thread, and by
        # stop() when it gives up on it. Never taken in the reactor
        self.files = threading.Lock()
        self.waiting = None     # (epoch, state, number): not started
        self.held = []          # (number, state): not released, oldest first
        self.number = 0         # of the last held state
        self.prepared = None    # the held state in the temporary file ...
        self.prepare_time = None    # ... how long that took, None: failed
        self.removing = None    # the epoch of a removal not done yet
        self.busy = False       # a write or a removal under way
        self.epoch = 0          # bumped by remove()
        self.stopping = False
        self.thread = None

    def submit(self, st, held=False):
        """Returns the state's number for release()"""
        with self.lock:
            if self.stopping:
                return None
            if held:
                self.number += 1
                self.held.append((self.number, st))
            else:
                self.waiting = (self.epoch, st, None)
            self._wake()
            return self.number

    def release(self, number):
        """The nozzle is there: this held state is the file's now, the ones
        before it are out of date. False: it isn't held any more"""
        found = False
        with self.lock:
            for n, st in self.held:
                if n == number and not self.stopping:
                    self.waiting = (self.epoch, st, n)
                    found = True
            self.held = [h for h in self.held if h[0] > number]
            self._wake()
        return found

    def drop(self, number=None):
        """This held state isn't needed any more; without a number none is:
        the print stopped before they were reached."""
        with self.lock:
            if self.held:
                self.held = [h for h in self.held
                             if number is not None and h[0] != number]
                self._wake()

    def remove(self):
        """Have the thread remove the file: drops what waits and voids a
        write under way, so no older state can come back."""
        with self.lock:
            if self.stopping:
                return
            self.epoch += 1
            self.waiting = None
            self.held = []
            self.removing = self.epoch
            self._wake()

    def _wake(self):
        # The lock is held
        if self.thread is None:
            self.thread = threading.Thread(
                target=self._run, name="ad5x_resume-writer")
            self.thread.daemon = True
            self.thread.start()
        self.cond.notify_all()

    def idle(self):
        with self.lock:
            return (self.waiting is None and self.removing is None
                    and not self.busy)

    def flush(self, timeout=FLUSH_TIMEOUT):
        """Wait until nothing waits or is under way (or timeout); True if
        all was done. For klippy's exit and the tests, never for the
        reactor while it runs."""
        end = time.monotonic() + timeout
        with self.lock:
            while (self.waiting is not None or self.removing is not None
                   or self.busy):
                left = end - time.monotonic()
                if left <= 0. or self.thread is None:
                    return False
                self.cond.wait(left)
            return True

    def stop(self, timeout=FLUSH_TIMEOUT):
        """Klippy's exit or restart: do what is due, then end the thread.
        The next Klipper start (a restart) has a writer of its own: past
        the timeout the thread's work is void, so it can't touch the next
        start's file, and a removal it didn't get to is done here (nothing
        moves any more)."""
        with self.lock:
            # The reactor has stopped: its async callbacks won't run
            self.exiting = True
            self.held = []
        done = self.flush(timeout)
        with self.lock:
            self.stopping = True
            owed = self.removing is not None
            if not done:
                self.epoch += 1
                self.waiting = self.removing = None
            self.cond.notify_all()
            t = self.thread
        if owed and self.files.acquire(timeout=1.):
            try:
                self._unlink()
            finally:
                self.files.release()
        if t is not None and t is not threading.current_thread():
            t.join(max(0., timeout))
        if not done:
            logging.warning("ad5x_resume: %s not written within %.0f s of "
                            "Klipper's exit", self.path, timeout)
        return done

    exiting = False

    def _report(self, level, msg, *args):
        text = "ad5x_resume: " + msg % args
        if self.exiting:
            logging.log(level, "%s", text)
            return
        try:
            self.reactor.register_async_callback(
                lambda e: logging.log(level, "%s", text))
        except Exception:
            # The reactor is gone (klippy's exit): the logging module is
            # thread-safe
            logging.log(level, "%s", text)

    def _next(self):
        """The thread's next job (the lock is held): what to call, or None.
        The removal first: what waits was handed over after it"""
        if self.removing is not None:
            return self._remove_one, (self.removing,)
        if self.waiting is not None:
            job, self.waiting = self.waiting, None
            return self._write_one, job
        if self.held and self.prepared is None:
            return self._prepare, self.held[0]
        if self.prepared is not None and self.prepared not in [
                n for n, _ in self.held]:
            return self._discard, ()
        return None

    def _run(self):
        while True:
            with self.lock:
                job = self._next()
                while job is None:
                    if self.stopping:
                        return
                    self.cond.wait()
                    job = self._next()
                removing = self.removing
                self.busy = True
            try:
                job[0](*job[1])
            except Exception as e:
                self._report(logging.ERROR, "writer: %s: %s",
                             type(e).__name__, e)
            finally:
                with self.lock:
                    self.busy = False
                    if removing is not None and self.removing == removing:
                        self.removing = None
                    self.cond.notify_all()

    def _unlink(self):
        # files is held
        try:
            os.unlink(self.path)
            return True
        except OSError:
            return False

    def _remove_one(self, epoch):
        """Remove the file, then fsync its folder: without it the removal
        reaches the eMMC with the journal's next commit, seconds later, and
        a power cut in between would offer the finished print."""
        with self.files:
            with self.lock:
                if self.removing != epoch:
                    return      # asked for again, or stop() has done it
            if not self._unlink():
                return
        self._sync_folder("the removal")

    def _sync_folder(self, what):
        try:
            fd = os.open(os.path.dirname(self.path) or ".", os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as e:
            self._report(logging.INFO, "can't sync %s of %s: %s", what,
                         self.path, e)

    def _write_tmp(self, st):
        with open(self.path + ".tmp", "w") as f:
            json.dump(st, f)
            f.flush()
            os.fsync(f.fileno())

    def _prepare(self, number, st):
        """A held state into the temporary file; one that fails is written,
        and its error reported, once it is released."""
        start = time.monotonic()
        self.prepared, self.prepare_time = number, None
        try:
            self._write_tmp(st)
        except Exception:
            return
        self.prepare_time = time.monotonic() - start

    def _discard(self):
        self.prepared = None
        try:
            os.unlink(self.path + ".tmp")
        except OSError:
            pass

    def _void(self, epoch, st):
        """Asked at the last moment, the lock held: st must not come on file
        any more, the print was removed or the nozzle has left st's height
        (a refusal waits)"""
        return epoch != self.epoch or (
            self.waiting is not None and bool(self.waiting[1].get('blocked'))
            and not st.get('blocked'))

    def _write_one(self, epoch, st, number=None):
        """The safe way: a temporary file, fsync, rename, then the folder's
        fsync: without it the rename reaches the eMMC with the journal's next
        commit, up to 5 s later (blocks this thread for as long as the eMMC
        takes)."""
        start = time.monotonic()
        tmp = self.path + ".tmp"
        prepared, self.prepared = self.prepared, None
        try:
            if (number is not None and prepared == number
                    and self.prepare_time is not None):
                start -= self.prepare_time
            else:
                self._write_tmp(st)
            with self.files:
                with self.lock:
                    void = self._void(epoch, st)
                if not void:
                    os.rename(tmp, self.path)
                    tmp = None
        except OSError as e:
            self._report(logging.INFO, "can't save %s: %s", self.path, e)
            return
        finally:
            if tmp is not None:
                # Void, or a failed write: drop the file
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        if tmp is None:
            self._sync_folder("the new state")
        took = time.monotonic() - start
        if took > SLOW_WRITE:
            self._report(logging.WARNING, "saving %s took %.3f s (slow "
                         "storage; Klipper went on meanwhile)", self.path,
                         took)


def print_move(line):
    """The words of a G0-G3 line that moves in X or Y with an E, as slicers
    write it ("G1 X1 Y2 E.3 ; text"): {letter: value}, else None"""
    words = line.split(';', 1)[0].split()
    if not words or words[0] not in ('G1', 'G0', 'G2', 'G3'):
        return None
    try:
        move = {w[0]: float(w[1:]) for w in words[1:]}
    except ValueError:
        return None
    return move if 'E' in move and ('X' in move or 'Y' in move) else None


def check_state(st):
    """None if st is a state RESUME_INTERRUPTED can use, else why not."""
    def num(v):
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(v))

    def nums(v, n, exact=True):
        return (isinstance(v, list) and (len(v) == n if exact
                                         else len(v) >= n)
                and all(num(x) for x in v[:n]))
    if not isinstance(st, dict):
        return "not a JSON object"
    if st.get('format') != FORMAT:
        return "format %r, not %d" % (st.get('format'), FORMAT)
    if not isinstance(st.get('file'), str) or not st['file']:
        return "no file"
    p = st.get('position')
    if not isinstance(p, int) or isinstance(p, bool) or p < 0:
        return "no file position"
    # gcode_position: X, Y, Z, E and, since Klipper v0.14, any extra axes
    # (manual_stepper GCODE_AXIS); axis_map says where E is
    for key, n, exact in (('gcode_position', 4, False),
                          ('homing_origin', 3, False),
                          ('toolhead_position', 3, True),
                          ('axis_maximum', 3, False)):
        if not nums(st.get(key), n, exact):
            return "no %s" % (key,)
    am = st.get('axis_map')
    if am is not None and not (isinstance(am, dict) and all(
            isinstance(k, str) and isinstance(i, int)
            and not isinstance(i, bool) and i >= 0 for k, i in am.items())):
        return "bad axis_map"
    ei = e_index(st)
    if ei >= len(st['gcode_position']) or not num(st['gcode_position'][ei]):
        return "no gcode_position E"
    for key in ('time', 'speed_factor', 'extrude_factor', 'speed', 'fan'):
        if not num(st.get(key)):
            return "no %s" % (key,)
    for key in ('absolute_coordinates', 'absolute_extrude'):
        if not isinstance(st.get(key), bool):
            return "no %s" % (key,)
    v = st.get('velocity')
    if not (isinstance(v, list) and len(v) == 4 and nums(v[:3], 3)
            and (v[3] is None or num(v[3]))):
        return "no velocity limits"
    h = st.get('heaters')
    if not isinstance(h, dict) or not all(num(t) for t in h.values()):
        return "no heater targets"
    pa = st.get('pressure_advance')
    if pa is not None and not (isinstance(pa, list) and len(pa) == 2 and (
            pa[0] is None or nums(pa, 2))):
        return "bad pressure_advance"
    for key in ('before_pause', 'left_out'):
        v = st.get(key)
        if v is not None and not (isinstance(v, list) and len(v) == 2 and
                                  num(v[0]) and (v[1] is None or num(v[1]))):
            return "bad Z offset step"
    mesh = st.get('mesh')
    if mesh is not None:
        pts = mesh.get('points') if isinstance(mesh, dict) else None
        if not (isinstance(mesh, dict) and isinstance(mesh.get('params'), dict)
                and isinstance(mesh.get('name'), str)
                and isinstance(pts, list) and pts
                and all(isinstance(r, list) and r and len(r) == len(pts[0])
                        and all(num(z) for z in r) for r in pts)):
            return "bad bed mesh"
    ifs = st.get('ifs')
    if ifs is not None and not (isinstance(ifs, dict) and isinstance(
            ifs.get('channel'), int) and not isinstance(ifs['channel'], bool)):
        return "bad IFS state"
    lay = st.get('layer')
    if lay is not None and not (isinstance(lay, list) and len(lay) == 2 and all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0
            for n in lay)):
        return "bad layer"
    if st.get('top_z') is not None and not num(st['top_z']):
        return "bad top_z"
    return None


def e_index(st):
    """Where E is in st's gcode_position: by the saved axis_map (Klipper
    v0.14 can put extra axes before it), else 3 (older states, Klipper
    builds without axis_map)."""
    am = st.get('axis_map')
    if isinstance(am, dict) and 'E' in am:
        return am['E']
    return 3


class Ad5xResume:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        self.state_file = os.path.expanduser(config.get(
            'state_file', '/home/klipper/printer_data/print_resume.json'))
        self.interval = config.getfloat('interval', 10., minval=1.)
        self.lift = config.getfloat('lift', 5., minval=0.)
        self.prime = config.getfloat('prime', 3., minval=0.)
        self.home_all = config.getboolean('home_all', False)
        if self.home_all:
            self.soften = config.getfloat('soften', 140., minval=0.)
            # The front of a delta's bed; without a print_radius the config
            # has to say where
            radius = config.getsection('printer').getfloat('print_radius',
                                                           None)
            at = ({}, {}) if radius is None else (
                {'default': 0.}, {'default': 10. - radius})
            self.prime_x = config.getfloat('prime_x', **at[0])
            self.prime_y = config.getfloat('prime_y', **at[1])
        self.top_z = None          # the print's highest G-code Z so far
        self.saved = None          # state of an interrupted print
        self.last_pos = None       # file position of the last save
        self.last_state = None     # print_stats state seen last
        self.resuming = False
        self.timer = None
        self.on_file = None        # the state last read or handed over
        self.running = False       # on_file is the running print's
        self.blocked = ""          # why on_file can't be continued any more
        self.taken = []            # [number, state, mark]: not on file yet
        self.take_times = [None] * TAKES    # of the last states
        self.layer = None          # (G-code Z, toolhead Z) of the last state
        self.leave = None          # the mark of the way off that layer
        self.want = False          # `interval` is over
        self.stays_up = None       # (G-code Z, toolhead Z, mark): above it
        # on_file has the Z of up there: (that G-code Z, the state to go on
        # file when it changes, number)
        self.lifted = None
        # The G-code Z the file's last line left, None: it is moving Z
        self.line_z = None
        # The nozzle isn't known to be at on_file's Z, the file refuses
        # (_offer); where it goes: (G-code Z, position, mark)
        self.lifting, self.rise = False, None
        self.ready = None          # (number, state) prepared for up there
        # The newest state taken before a lift: that may be over in the G-code
        # and still queued when the state's own moves are carried out
        self.before_lift = 0
        self.ended_up = False      # the print ended so
        self.looking = False       # lift_timer runs
        # In a pause at rest, on_file with its Z: the layer's state
        self.paused = None
        # (Z offset, the saved one) at the file's last line: from there on a
        # pause's steps count (in the state: "before_pause")
        self.line_offset = None
        # (step, the saved Z offset before it): a pause's step this print was
        # continued without, until the user sets it again
        self.left_out = None
        self.map_due = None        # the state whose tool map comes back
        self.z_base = None         # the Z motors' positions where it stopped
        self.z_offsets = []        # ... less where Klipper has them
        self.z_limit = Z_MOVED
        self.z_homed = False
        self.z_lifted = 0.         # a resume that failed left Z this far off
        # {stepper: its position} where the nozzle was when the power went or
        # a resume put it; None: the state is of this Klipper session's print
        self.xy_base = None
        self.moves = False         # a resume moves Z, the file says so
        # A resume has set X and Y to the state's place and not homed them
        # yet (None: neither)
        self.xy_false = None
        # The power cut stopped a strand on its way (the IFS module's
        # strand_open at the start), until a print runs or a slot is loaded.
        # In the file too ("strand_cut": the slot): the IFS module settles it
        # within seconds, a second start wouldn't know
        self.strand_cut = False
        # In a pause: the last (toolhead position, its _mark()) seen, and
        # whether the IFS module's load or unload may have moved Z since
        self.rests, self.ifs_moved = None, False
        self.writer = StateWriter(self.state_file, self.reactor)
        self.printer.register_event_handler("klippy:ready", self._ready)
        # Exit or restart: the reactor has stopped, a write under way ends
        # before the next start reads the file
        self.printer.register_event_handler("klippy:disconnect",
                                            self._disconnect)
        self.printer.register_event_handler("homing:home_rails_begin",
                                            self._home_begin)
        for cmd, desc in (
                ("RESUME_INTERRUPTED", "Continue the print a power cut "
                 "ended: CONFIRM=1 (the nozzle must still be where it "
                 "stopped)"),
                ("CLEAR_INTERRUPTED", "Forget the interrupted print")):
            self.gcode.register_command(cmd, getattr(self, "cmd_" + cmd),
                                        desc=desc)

    # --- state file ---------------------------------------------------------
    def _load(self, report=False):
        try:
            with open(self.state_file) as f:
                st = json.load(f)
        except OSError:
            return None
        except ValueError as e:
            st, why = None, "not JSON (%s)" % (e,)
        else:
            why = check_state(st)
        if why is None:
            return st
        # A file a crash cut short, or one edited by hand: never a shutdown
        msg = ("Interrupted print: %s can't be resumed: %s. CLEAR_INTERRUPTED "
               "removes it." % (self.state_file, why))
        logging.warning("ad5x_resume: %s", msg)
        if report:
            self.gcode.respond_info(msg)
        return None

    def _write(self, st):
        # Returns at once: the writer's thread writes it (StateWriter)
        self.on_file = st
        self.writer.submit(st)

    def _disconnect(self):
        try:
            # What moved since the last look: the next start can't tell
            self._at_exit()
            self._watch_z()
        except Exception:
            logging.exception("ad5x_resume: Z at exit")
        self.writer.stop()

    def _at_exit(self):
        """A RESTART between two lines of a print: its moves are done and the
        nozzle rests, on the layer or above it"""
        if not self.running or self.on_file is None or self.home_all:
            return                  # (or Klipper never was ready)
        z = self.toolhead.get_position()[2]
        if (self.z_homed or self.last_state not in ("printing", "paused")
                or self.paused is not None or self.printer.is_shutdown()
                or not self._rests() or not self._z_known(z)):
            return
        self._release(self.reactor.monotonic())
        self._ends_here()
        self.lifting, self.blocked = False, ""

    def _ends_here(self):
        """No line moves the nozzle any more: the state goes on file with the
        Z it comes to rest at, once it does (_watch_z)"""
        pos = self.toolhead.get_position()
        if (abs(pos[2] - self.on_file['toolhead_position'][2]) >= MESH_STEP
                or self.lifting):
            if not self.lifting and not self.blocked:
                self.writer.submit(dict(self.on_file, blocked=LIFT_MOVED))
            self.on_file = self._with_pos(self.on_file, pos)
        self.ended_up = True

    def _remove(self):
        # Returns at once: the writer's thread removes it, behind a write
        # still under way (which is void) and before any later state
        self.saved = self.on_file = None
        self.running = False
        self.blocked = ""
        self.taken = []
        self.lifted = self.paused = self.map_due = None
        self.left_out = self.top_z = None
        self.lifting = False
        self.writer.remove()

    # --- has Z moved? -------------------------------------------------------
    def _z_steppers(self):
        toolhead = self.printer.lookup_object('toolhead', None)
        kin = getattr(toolhead, 'get_kinematics', lambda: None)()
        return [s for s in kin.get_steppers()
                if s.is_active_axis('z')] if kin is not None else []

    def _z_position(self):
        """Each Z motor's step count in mm. Klipper keeps it through
        homing, FORCE_MOVE and SET_KINEMATIC_POSITION."""
        return [s.get_mcu_position() * s.get_step_dist()
                for s in self._z_steppers()]

    def _z_offset(self):
        """Each Z motor's position less the one Klipper has for it: the same
        until Z is homed, set, or moved behind its back (FORCE_MOVE)."""
        return [s.get_mcu_position() * s.get_step_dist()
                - s.get_commanded_position() for s in self._z_steppers()]

    def _z_known(self, z):
        """The steps say what Klipper says: the nozzle is at Z z, in the
        print's own height. Never on a delta (its motors aren't at Z)."""
        now = self._z_offset()
        return (bool(now) and len(now) == len(self.z_offsets)
                and all(abs(n - o) <= Z_MOVED
                        for n, o in zip(now, self.z_offsets))
                and all(abs(s.get_commanded_position() - z) <= Z_MOVED
                        for s in self._z_steppers()))

    def _z_moves(self):
        """The steps under way are far from where Klipper will have Z: down
        and up again between two looks, which its Z alone doesn't show. (Never
        on a delta: its motors aren't at Z.)"""
        z = self.toolhead.get_position()[2]
        return any(abs(s.get_commanded_position() - z) > Z_MOVED_PRINT
                   for s in self._z_steppers() if not s.is_active_axis('x'))

    def _xy_here(self):
        """The nozzle is where the state on file has it, or stood when the
        power went (_stopped_at)"""
        toolhead = self.printer.lookup_object('toolhead', None)
        kin = getattr(toolhead, 'get_kinematics', lambda: None)()
        self.xy_base = {s.get_name(): s.get_mcu_position() * s.get_step_dist()
                        for s in kin.get_steppers()} if kin else None

    def _stopped_at(self):
        """X and Y of the nozzle at _xy_here(), once X and Y are homed: from
        where it is now back by the steps made since. None: not on the bed."""
        kin = self.toolhead.get_kinematics()
        pos = kin.calc_position({
            s.get_name(): (s.get_commanded_position()
                           + self.xy_base[s.get_name()]
                           - s.get_mcu_position() * s.get_step_dist())
            for s in kin.get_steppers()})
        # (the machine's range: the status has the safe area for jogs, without
        # the cutter and the purge box)
        for p, low, high in zip(pos[:2], kin.axes_min, kin.axes_max):
            if not low - XY_OFF <= p <= high + XY_OFF:
                return None
        return pos[:2]

    def _wait_moves(self):
        """The queued moves done (as M400), so the step count has them.
        Only in a G-code command, never in the timer."""
        wait = getattr(self.printer.lookup_object('toolhead', None),
                       'wait_moves', None)
        if wait is not None:
            wait()

    def _z_here(self, limit=Z_MOVED):
        """The print stopped, or goes on, where Z is now."""
        self.z_base = self._z_position()
        self.z_limit = limit
        self.z_homed = False
        self.z_lifted = 0.

    def _z_moved(self):
        now = self._z_position()
        if not self.z_base or len(now) != len(self.z_base):
            return 0.
        return max((n - b for n, b in zip(now, self.z_base)), key=abs)

    def _home_begin(self, homing_state, rails):
        zs = self._z_steppers()
        if not any(s in zs for r in rails for s in r.get_steppers()):
            return
        self.z_homed = True
        # A power cut from here on finds it in the file
        self._watch_z()

    def _watch_z(self):
        """Whether the print in the state file can still be continued:
        self.blocked, the file and one console line when that changes."""
        st = self.on_file
        if (st is None or self.moves or self.home_all
                or st.get('blocked') and self.blocked):
            # (blocked in an earlier session: for good)
            return
        if ((self.lifting and self.running or self.ended_up)
                and not self.z_homed and not self._rests()):
            return                  # (the file refuses)
        if (self.ended_up and not self.z_homed
                and not self.printer.is_shutdown()
                and self._z_known(self.toolhead.get_position()[2])):
            # Where the print's last moves have left the nozzle
            pos = self.toolhead.get_position()
            self.on_file = st = self._with_pos(st, pos)
            self._z_here()
        moved = self._z_moved() - self.z_lifted
        why = ""
        if self.z_homed:
            why = "Z was homed after it stopped"
        elif abs(moved) > self.z_limit:
            # (the moves a shutdown cut off, the pause's own lift, the IFS
            # module's in it: nobody else moved it)
            why = (LIFT_MOVED if self.printer.is_shutdown() or self.running
                   and (self.paused is None or self.ifs_moved) else
                   "Z moved %.2f mm after it stopped" % (moved,))
        elif self.paused is not None and self._pause_left():
            why = PAUSE_MOVED       # (queued: the nozzle is on its way)
        if not why and (self.blocked or self.ended_up):
            # Z is back, or only on its way through there (a shutdown cut
            # the moves off: nobody knows where)
            if not self.printer.is_shutdown() and self._rests():
                self.blocked, self.ended_up = "", False
                self.writer.submit(st)
            return
        self.ended_up = False
        if bool(why) == bool(self.blocked):
            return
        self.blocked = why
        self.writer.submit(dict(st, blocked=why))
        if not self.resuming and self.last_state not in (
                "printing", "paused"):
            self.gcode.respond_info(self._blocked_text(st, why))

    def _rests(self):
        """No move is queued or under way"""
        return (self.printer.is_shutdown() or self.mcu.is_fileoutput()
                or self.toolhead.lookahead.get_last() is None
                and self.toolhead.print_time
                <= self.mcu.estimated_print_time(self.reactor.monotonic()))

    def _blocked_text(self, st, why):
        return ("Interrupted print: %s can't be continued any more: %s, so "
                "the nozzle's height over the print is lost. "
                "CLEAR_INTERRUPTED forgets it." % (
                    os.path.basename(st['file']), why))

    # --- recording ----------------------------------------------------------
    def _ready(self):
        self.saved = self.on_file = self._load(report=True)
        self._z_here()
        self._xy_here()
        st = self.saved
        cut = (getattr(self.printer.lookup_object('ifs', None),
                       'strand_open', 0) or st and st.get('strand_cut'))
        self.strand_cut = bool(cut)
        if cut and st is not None and st.get('strand_cut') != cut:
            self.saved = self.on_file = dict(st, strand_cut=cut)
            self.writer.submit(self.on_file)
        if self.saved is not None:
            self.blocked = str(self.saved.get('blocked') or "")
        if self.blocked:
            self.gcode.respond_info(self._blocked_text(self.saved,
                                                       self.blocked))
        elif self.saved is not None:
            self.gcode.respond_info(
                "Interrupted print: %s at Z %.2f (%s). RESUME_INTERRUPTED "
                "CONFIRM=1 continues it, CLEAR_INTERRUPTED forgets it." % (
                    os.path.basename(self.saved['file']),
                    self.saved['gcode_position'][2],
                    time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(self.saved['time']))))
        self.timer = self.reactor.register_timer(self._tick,
                                                 self.reactor.NOW)
        self.toolhead = self.printer.lookup_object('toolhead')
        self.mcu = self.printer.lookup_object('mcu')
        self.gcode_move = self.printer.lookup_object('gcode_move')
        self.vsd = self.printer.lookup_object('virtual_sdcard', None)
        self.release_timer = self.reactor.register_timer(self._release)
        self.lift_timer = self.reactor.register_timer(self._watch_down)
        if self.vsd is not None and not self.mcu.is_fileoutput():
            self._watch_lines()

    # --- the lines of the file ----------------------------------------------
    def _watch_lines(self):
        """_before_line for each line of the file: the SD reader hands them
        to gcode.run_script one by one, the G-code lock free until then."""
        run_script = self.gcode.run_script
        mutex = self.gcode.get_mutex()

        def run(script):
            line = self.vsd.is_cmd_from_sd() and not mutex.test()
            if line:
                try:
                    self._before_line(script)
                except Exception:
                    logging.exception("ad5x_resume")
            run_script(script)
            if line and self.line_z is None:
                self.line_z = self.gcode_move.last_position[2]
        self.gcode.run_script = run

    def _before_line(self, line):
        # Runs for every line of a print: nearly all end at the first return
        z = self.gcode_move.homing_position[2]
        if (self.line_offset is None or z != self.line_offset[0]
                or self.layer is None):
            self.line_offset = (z, self._saved_offset())
        if self.map_due is not None:
            self._restore_map()
        layer = self.layer
        gz = self.gcode_move.last_position[2]
        tz = self.toolhead.get_position()[2]
        new = layer is None or abs(gz - layer[0]) >= MIN_LAYER
        same = not new and (
            abs(tz - layer[1]) < MESH_STEP or self.saved_at is not None
            and self.reactor.monotonic() - self.saved_at < MESH_EVERY)
        has_z = 'Z' in line
        if has_z and line.lstrip()[:1] in ('G', 'g'):
            self.line_z = None
            if layer is None:
                self._leaves_start()
        elif same or not self._up():
            self.line_z = gz        # (a macro's lift stays one until then)
        if (line[:1] in ('T', 't') and layer is not None and not self._up()
                and self._changes(line)):
            # Everything before the colour change is printed: a print
            # continued after it must not print that again in the new colour
            self._take(self.reactor.monotonic(), self._mark())
            if self.taken:              # (the change lifts the nozzle)
                self.before_lift = self.taken[-1][0] or 0
            self.want, self.leave = True, None
            return
        if same and not self.want and not has_z and self.leave is None:
            return
        if has_z:
            self.stays_up = None
            self.z_line = True
        move = print_move(line)
        if move is not None:
            gm = self.gcode_move.get_status()
            e = 0.
            if gm['absolute_coordinates'] and gm['absolute_extrude']:
                e = gm['gcode_position'][gm.get('axis_map', {}).get('E', 3)]
            if move['E'] <= e:
                move = None         # a wipe: filament back
        if move is None:
            if has_z and self.leave is None:
                self.leave = self._mark()
            return
        self.line_z = gz
        mark, self.leave = self.leave, None
        if (layer is None or self.lifting or self.blocked or self.lifted
                or self.paused):
            # It isn't on its way there yet, or (layer 1) it comes from
            # wherever the print's start or a command after it left it
            mark = None
        # (lifted: the file has the Z of up there, this line is on the layer)
        if same and not self.want and self.lifted is None:
            return
        now = self.reactor.monotonic()
        # (a vase, Z in the lines that print: one a second, evenly)
        n = 1 if has_z else TAKES
        last = self.take_times[-n]
        if new and last is not None and now - last < n:
            return                  # (the next line sees the same)
        if self._take(now, mark or self._mark()):
            self.layer = (gz, tz)
            if new:
                self.take_times = self.take_times[1:] + [now]

    def _leaves_start(self):
        """The file moves Z before its first line that prints: a state from
        where the print's start left the nozzle doesn't fit any more"""
        if self.taken:
            self.before_lift = self.taken[-1][0] or 0
        if (self.running and not self.lifting and not self.blocked
                and self.lifted is None and self.paused is None):
            self._offer(self.on_file)

    def _changes(self, line):
        """line is a tool change of the IFS to a slot that isn't loaded"""
        tool = line[1:].split(';')[0].strip()
        ifs = self._ifs_state(self.reactor.monotonic())
        return (ifs is not None and tool.isdigit()
                and int(tool) < len(ifs['tool_map'])
                and ifs['tool_map'][int(tool)] != ifs['channel'])

    def _mark(self):
        """A list that gets the print time at which the moves queued so far
        end, once Klipper has planned them."""
        mark = [None]

        def planned(print_time):
            mark[0] = print_time
            self.reactor.update_timer(self.release_timer, self.reactor.NOW)
        # (toolhead.register_lookahead_callback would restart the print time
        # when nothing is queued)
        last = self.toolhead.lookahead.get_last()
        if last is None:
            mark[0] = self.toolhead.print_time
        else:
            last.timing_callbacks.append(planned)
        return mark

    def _take(self, now, mark):
        """The state now, to go on file when the nozzle is at the mark"""
        st = self.snapshot(now)
        if st is None:
            return False
        if self.home_all:
            gz = st['gcode_position'][2]
            self.top_z = st['top_z'] = max(gz, gz if self.top_z is None
                                           else self.top_z)
        self.last_pos = st['position']
        self.saved_at = now
        self.want = False
        self.taken.append([self.writer.submit(st, held=True), st, mark])
        self.reactor.update_timer(self.release_timer, self.reactor.NOW)
        return True

    def _forget_taken(self):
        self.taken = []
        self.layer = self.leave = self.stays_up = self.lifted = None
        self.paused = self.line_z = None
        self.lifting = self.want = self.ended_up = False

    def _release(self, eventtime):
        """The states whose moves are carried out: the newest one goes on
        file"""
        if not self.taken:
            return self.reactor.NEVER
        state = self.printer.lookup_object('print_stats').get_status(
            eventtime)['state']
        if (state not in ("printing", "paused")
                or self.printer.is_shutdown()):
            # Ended some other way (error, shutdown): the moves queued before
            # a taken state may not have run; keep the last written one
            self._forget_taken()
            self.writer.drop()
            return self.reactor.NEVER
        print_time = self.mcu.estimated_print_time(eventtime)
        done = [t for t in self.taken
                if t[2][0] is not None and t[2][0] <= print_time]
        if done:
            number, st, _ = done[-1]
            del self.taken[:self.taken.index(done[-1]) + 1]
            if not self.home_all and (
                    self._up() or number is not None
                    and number <= self.before_lift):
                # (the lift is queued already)
                for t in done:
                    self.writer.drop(t[0])
                if self.lifted is not None:
                    self.writer.drop(self.lifted[2])
                self._offer(st)
            else:
                self.on_file, self.blocked, self.lifting = st, "", False
                self.writer.release(number)
            self.lifted = self.paused = None
            self.ended_up = False
            self.saved = None       # this print's file replaces an older one
            self.running = True
        left = [t[2][0] - print_time for t in self.taken
                if t[2][0] is not None]
        if not left:
            return self.reactor.NEVER
        return eventtime + max(.001, min(left))

    def _with_pos(self, st, pos):
        return dict(st, toolhead_position=list(pos[:3]))

    # --- the height on file -------------------------------------------------
    # The file offers a height only while the nozzle is known to be at it:
    # the moves that brought it there are carried out and none that leaves is
    # queued. Whoever finds that this may have changed calls _offer() and the
    # file refuses; it offers again from _watch_up, _watch_lift, _watch_pause
    # and _release, each at a mark, or from _watch_z with no move left. A
    # refusal overtakes an offer still being written (StateWriter._void).
    def _offer(self, st):
        """st goes on file once the nozzle is at its Z (or with the Z it
        rests at above it); until then the file refuses"""
        refuses = self.lifting or self.blocked
        self.on_file, self.blocked = st, ""
        self.lifting, self.rise = True, None
        self.want = self.layer is not None
        if not refuses:
            self.writer.submit(dict(st, blocked=LIFT_MOVED))
        self._look()

    def _up(self):
        """Z is higher than the file's last line left it: a macro's lift"""
        return (self.line_z is not None and
                self.gcode_move.last_position[2] - self.line_z >= MESH_STEP)

    def _above(self, st, gz):
        """The G-code Z gz isn't the layer's, or not that of st: a Z hop of
        the file, or a macro that ended somewhere else (st of a tool change
        can be in a hop itself)"""
        return (self.layer is not None
                and abs(gz - self.layer[0]) >= MESH_STEP
                or abs(gz - st['gcode_position'][2]
                       - st['homing_origin'][2]) >= MESH_STEP)

    def _hold(self, gz, st):
        """As soon as Z leaves gz the file refuses, then st (_watch_down)"""
        self.lifted = (gz, st, self.writer.submit(
            st if st.get('blocked') else dict(st, blocked=LIFT_MOVED),
            held=True))
        self._look()

    def _look(self):
        self.looking = True
        self.reactor.update_timer(self.lift_timer,
                                  self.reactor.monotonic() + LIFT_LOOK)

    def _watch_up(self, eventtime):
        """A macro lifts the nozzle (a colour change, a pause) or brings it
        down: the file refuses at once, and has the real Z when that is done.
        (A Z hop is a line of the file: _watch_lift.)"""
        if (self.last_state not in ("printing", "paused") or not self.running
                or self.paused is not None and not self.blocked
                or self.printer.is_shutdown()):
            self.looking = False
            return self.reactor.NEVER
        again = eventtime + LIFT_LOOK
        gz = self.gcode_move.last_position[2]
        up = self._up()
        if self.blocked or not up and not self.lifting:
            return again
        if not self.lifting:
            self._offer(self.on_file)
        if up and self.taken:
            self.before_lift = self.taken[-1][0] or 0
        if self.taken or self.last_state == "paused":
            self.rise = None        # (_release, _watch_pause have its Z)
            self._prepare(None)
            return again
        if self.rise is None or abs(self.rise[0] - gz) >= MIN_LAYER:
            pos = self.toolhead.get_position()[:3]
            self.rise = (gz, pos, self._mark())
            self._prepare(self._at(self.on_file, gz, pos))
            return again
        _, pos, mark = self.rise    # (None again whenever Z moves)
        if (mark[0] is None
                or mark[0] > self.mcu.estimated_print_time(eventtime)):
            return again
        self.lifting, st = False, self.on_file
        self.on_file = self._at(st, gz, pos)
        self._prepare(self.on_file)
        number, self.ready = self.ready[0], None
        if not self.writer.release(number):
            self.writer.submit(self.on_file)
        if self.on_file is not st:  # (not down on the layer)
            self._hold(gz, st)
        return again

    def _at(self, st, gz, pos):
        """st for a nozzle that rests at pos: as it is on its layer"""
        if self._up() or self._above(st, gz):
            return self._with_pos(st, pos)
        return st

    def _prepare(self, st):
        """The eMMC's part of the work for st is done while the nozzle is
        still on its way (it goes on file with release())"""
        if self.ready is not None and self.ready[1] != st:
            self.writer.drop(self.ready[0])
            self.ready = None
        if self.ready is None and st is not None:
            self.ready = (self.writer.submit(st, held=True), st)

    def _watch_lift(self, eventtime):
        """The nozzle stays above the layer (a colour change): its real Z
        into the file. Each second, so a Z hop is over before it counts."""
        gz = self.gcode_move.last_position[2]
        pos = self.toolhead.get_position()[:3]
        z = pos[2]
        if (self.layer is None or self.taken or not self.running
                or self.lifting
                or self.printer.is_shutdown()   # (the moves were cut off)
                or abs(gz - self.layer[0]) < MESH_STEP
                or self.lifted is not None
                and abs(z - self.on_file['toolhead_position'][2]) < Z_SAME):
            self.stays_up = None
            return
        up = self.stays_up
        if (up is None or abs(up[0] - gz) >= MIN_LAYER
                # (written already: again only where it rests)
                or self.lifted is not None and up[1][2] != z):
            self.stays_up = (gz, pos, self._mark())
            return
        reached = up[2][0]
        if (reached is None
                or reached > self.mcu.estimated_print_time(eventtime)):
            return
        self.stays_up = None
        st = self.on_file
        self._write(self._with_pos(st, up[1]))
        if self.lifted is None:
            self._hold(gz, st)

    def _watch_down(self, eventtime):
        """The way down is queued: the file refuses before the nozzle leaves.
        (With the Z of up there a resume would go down into the part.)"""
        # (a line of the file with a Z too: down and up again between two
        # looks, less than _z_moves tells)
        moves, self.z_line = self._z_moves() or self.z_line, False
        if moves:
            self.rise = self.rests = None
        if self.lifted is None:
            return self._watch_up(eventtime)
        gz, st, number = self.lifted
        if not (moves or (self._pause_left() if self.paused is not None else
                          abs(self.gcode_move.last_position[2] - gz)
                          >= MIN_LAYER)):
            return eventtime + LIFT_LOOK
        self.writer.release(number)
        self.lifted = None
        if self.paused is not None:
            self.blocked = PAUSE_MOVED
        else:
            self.on_file, self.lifting, self.rise = st, True, None
            self.want = self.layer is not None
        return self._watch_up(eventtime)

    def _offset(self):
        """The Z offset now"""
        return self.gcode_move.get_status(
            self.reactor.monotonic())['homing_origin'][2]

    def _saved_offset(self):
        """The Z offset saved for the next print (None: none), without a step
        that this print was continued without"""
        if self.left_out is not None:
            return self.left_out[1]
        sv = self.printer.lookup_object('save_variables', None)
        z = sv.allVariables.get('zoffset') if sv is not None else None
        z = z.get('z') if isinstance(z, dict) else None
        return (z if isinstance(z, (int, float)) and not isinstance(z, bool)
                and math.isfinite(z) else None)

    def _with_offset(self, st):
        """st with the Z offset of now, the nozzle as much higher or lower,
        and with the one from before the pause"""
        z = self._offset()
        o, pos = list(st['homing_origin']), list(st['toolhead_position'])
        before = list(self.line_offset or st.get('before_pause')
                      or (o[2], None))
        if z == before[0]:
            before = None
        gone = self.left_out is None and 'left_out' in st
        if z == o[2] and before == st.get('before_pause') and not gone:
            return st
        st = {k: v for k, v in st.items()
              if k != 'before_pause' and not (gone and k == 'left_out')}
        st['homing_origin'] = o[:2] + [z] + o[3:]
        st['toolhead_position'] = pos[:2] + [pos[2] + (z - o[2])]
        if before is not None:
            st['before_pause'] = before
        return st

    def _z_step(self, z):
        """A Z offset step made in the pause, and Z z is where the pause left
        it or as much higher or lower: nothing else has moved it"""
        if self.paused is None:
            return False
        step = self._offset() - self.on_file['homing_origin'][2]
        off = z - self.on_file['toolhead_position'][2]
        return step != 0. and min(abs(off), abs(off - step)) < Z_SAME

    def _pause_left(self):
        """Z is on its way from where the pause left it"""
        return abs(self.toolhead.get_position()[2]
                   - self.on_file['toolhead_position'][2]) > Z_MOVED

    def _watch_pause(self, eventtime):
        """The pause's own lift, once its macro is through and Z rests: that
        Z into the file, and Z counts as moved from there on (_watch_z).
        The same for each height the IFS module's load or unload in a pause
        rests at (a refill, IFS_LOAD), while it runs and back from it.
        Not known for certain (homed, FORCE_MOVE, a shutdown that cut the
        moves off): _watch_z as it is."""
        busy = bool(getattr(self.printer.lookup_object('ifs', None), 'busy',
                            False))
        self.ifs_moved = self.paused is not None and (busy or self.ifs_moved)
        pos = self.toolhead.get_position()[:3]
        z = pos[2]
        step = self._z_step(z)
        if (self.z_homed or self.printer.is_shutdown() or self.taken
                or self.blocked and self.paused and not self.ifs_moved
                and not step
                or self.paused and self.lifted and not step
                or self.gcode.get_mutex().test() and not busy):
            self.rests = None
            return
        if self.rests is None or self.rests[0][2] != z:
            self.rests = (pos, self._mark())
        pos, mark = self.rests
        rest = mark[0]
        if (rest is None or rest > self.mcu.estimated_print_time(eventtime)
                or not self._z_known(z)):
            return
        if self.paused is None:
            st = self.on_file
            if self.lifted is not None:
                st = self.lifted[1]
                self.writer.drop(self.lifted[2])
            moved = self._with_offset(st)
            up = self._with_pos(moved, pos)
            if (self.blocked or self.lifting or moved is not st or abs(
                    z - self.on_file['toolhead_position'][2]) >= Z_SAME):
                self.writer.submit(up)
            self.lifting = False
            self.paused, self.on_file, self.blocked = moved, up, ""
            self._z_here()
        elif self.blocked or step:
            if self.lifted is not None:
                self.writer.drop(self.lifted[2])
            self.paused = self._with_offset(self.paused)
            self.on_file = self._with_pos(self._with_offset(self.on_file), pos)
            self.blocked = ""
            self.writer.submit(self.on_file)
            self._z_here()
        elif self._pause_left():
            return
        self.rests = None
        if not busy:
            self.ifs_moved = False
        self._hold(self.gcode_move.last_position[2],
                   dict(self.on_file, blocked=PAUSE_MOVED))

    def _pause_over(self):
        """The file is printed again: the layer's own state"""
        up, st = self.on_file, self.paused
        if self.lifted is not None:
            self.writer.drop(self.lifted[2])
        self.paused = self.lifted = None
        # (the print goes on with the pause's step: it is the print's now)
        step = 'before_pause' in st
        if step:
            st = {k: v for k, v in st.items() if k != 'before_pause'}
        if self.blocked or step or abs(up['toolhead_position'][2]
                               - st['toolhead_position'][2]) >= Z_SAME:
            self._offer(st)
        self.on_file = st
        self.want = self.layer is not None

    def _watch_strand(self):
        """A slot loaded all the way (or named by the user) since the power
        cut stopped a strand on its way: that is over, in the file too"""
        st = self.on_file
        if self.resuming or self.lifting or not (
                self.strand_cut or st is not None and st.get('strand_cut')):
            return
        ifs = self.printer.lookup_object('ifs', None)
        if (ifs is None or not ifs.channel or getattr(ifs, 'busy', False)
                or getattr(ifs, 'channel_source', "") == "adopted"
                or getattr(ifs, 'strand_open', 0)
                or getattr(ifs, 'tube_left', 0)
                or getattr(ifs, 'end_loose', False)
                or getattr(ifs, '_head_empty', bool)()):
            return
        self.strand_cut = False
        if st is None or not st.get('strand_cut'):
            return
        whole = self._whole
        self.saved, self.paused = whole(self.saved), whole(self.paused)
        self.on_file = st = whole(st)
        self.writer.submit(dict(st, blocked=self.blocked) if self.blocked
                           else st)
        if self.lifted is not None:
            gz, back, number = self.lifted
            self.writer.drop(number)
            self._hold(gz, whole(back))

    def _whole(self, st):
        """st without its cut strand"""
        return st and {k: v for k, v in st.items() if k != 'strand_cut'}

    def _watch_ifs(self, eventtime):
        """Since the state was taken a tool was sent to another slot, or a
        colour change loaded one"""
        st = self.on_file
        if (self.map_due is not None or self.blocked or self.lifting
                or not st.get('ifs')):
            return
        now = self._ifs_state(eventtime)
        if now is None:
            return
        if not now['channel']:
            now['channel'] = st['ifs']['channel']   # (in the change)
        if now == st['ifs']:
            return
        self._write(dict(st, ifs=now))
        if self.paused is not None:
            self.paused = dict(self.paused, ifs=now)
        if self.lifted is not None:
            gz, back, number = self.lifted
            self.writer.drop(number)
            self._hold(gz, dict(back, ifs=now))

    def _tick(self, eventtime):
        try:
            self._check(eventtime)
        except Exception:
            logging.exception("ad5x_resume")
        # (_check may have waited for the G-code lock)
        return self.reactor.monotonic() + (
            1. if self.last_state in ("printing", "paused")
            or self.on_file is not None else self.interval)

    def _check(self, eventtime):
        ps = self.printer.lookup_object('print_stats')
        state = ps.get_status(eventtime)['state']
        prev, self.last_state = self.last_state, state
        if prev in ("printing", "paused") and state not in (
                "printing", "paused"):
            self.running = False
            up = self.lifting           # (_watch_z has the word)
            if (self.on_file is not None and self.paused is None
                    and not self.home_all and not self.blocked
                    and not self.printer.is_shutdown()):
                self._ends_here()
                up = up or self.ended_up
            self._forget_taken()
            self.ended_up = up
            self.writer.drop()
        if (self.home_all and self.on_file is not None and not self.running
                and not self.resuming and state == "printing"
                and prev not in ("printing", "paused")):
            # Another print starts: the bed was cleared for it. (Without
            # home_all its homing of Z ends the old one.)
            self._forget_taken()
            self._remove()
        if state in ("complete", "cancelled") and prev != state:
            self._remove()
            self.last_pos = None
            return
        self._watch_strand()
        if self.home_all:
            pass                    # (its Z doesn't matter)
        elif state == "printing" and self.running:
            # Not while a new print starts and the file is an older one's
            if self.paused is not None:
                self._pause_over()
            elif self.blocked:
                # A pause's lift, undone by its RESUME
                st = self.on_file
                if self.lifted is not None:
                    _, st, number = self.lifted
                    self.lifted = None
                    self.writer.drop(number)
                self._offer(st)
            self._z_here(Z_MOVED_PRINT)
            self.z_offsets = self._z_offset()
            self.xy_base, self.strand_cut = None, False
            self._watch_lift(eventtime)
            if not self.looking:
                self.looking = True
                self.reactor.update_timer(self.lift_timer, self.reactor.NOW)
        else:
            if state == "paused" and self.running:
                self._watch_pause(eventtime)
            self._watch_z()
        if state in ("printing", "paused") and self.running:
            self._watch_ifs(eventtime)
        if state != "printing":
            return
        vsd = self.printer.lookup_object('virtual_sdcard')
        if not vsd.is_active():
            return
        if (self.saved_at is not None
                and eventtime - self.saved_at < self.interval):
            return
        if vsd.get_status(eventtime)['file_position'] == self.last_pos:
            return
        if self.layer is not None:
            self.want = True        # at the next line that prints
            return
        # Between two lines: the SD reader holds the G-code lock for a whole
        # line, so this waits for the end of the current one (a move waiting
        # for room in the queue, or a macro, a heater wait)
        with self.gcode.get_mutex():
            now = self.reactor.monotonic()
            if (ps.get_status(now)['state'] != "printing"
                    or not vsd.is_active() or vsd.is_cmd_from_sd()
                    or self._up()):
                return
            if vsd.get_status(now)['file_position'] == self.last_pos:
                return
            if self._take(now, self._mark()):
                # Before layer 1 no line of the file has set it: a lift that
                # follows (a command that waited for PRINT_START's end)
                # counts from here
                self.line_z = self.gcode_move.last_position[2]
    saved_at = None
    z_line = False      # the file moved Z since _watch_down's last look

    def snapshot(self, eventtime):
        lookup = self.printer.lookup_object
        vsd = lookup('virtual_sdcard')
        path = vsd.file_path()
        if not path:
            return None
        gm = lookup('gcode_move').get_status(eventtime)
        toolhead = lookup('toolhead')
        th = toolhead.get_status(eventtime)
        heaters = {}
        for name in ('extruder', 'heater_bed'):
            obj = lookup(name, None)
            if obj is not None:
                heaters[name] = obj.get_status(eventtime)['target']
        if not heaters.get('extruder', 1.):
            # Turned off by hand in a print (the bed too): a resume needs what
            # it printed with so far
            st = (self.taken[-1][1] if self.taken else
                  self.on_file if self.running else None)
            if st is not None and st['heaters'].get('extruder'):
                heaters = dict(st['heaters'])
        ext = lookup('extruder', None)
        pa = None
        if ext is not None:
            es = ext.get_status(eventtime)
            pa = [es.get('pressure_advance'), es.get('smooth_time')]
        fan = lookup('fan_generic fanM106', None) or lookup('fan', None)
        mesh = None
        bm = lookup('bed_mesh', None)
        if bm is not None and bm.get_mesh() is not None:
            zm = bm.get_mesh()
            mesh = {'name': bm.get_status(eventtime).get('profile_name') or
                    # A copy: the writer's thread reads it later
                    "resume", 'params': dict(zm.get_mesh_params()),
                    'points': zm.get_probed_matrix()}
        return {
            'format': FORMAT,
            'time': time.time(),
            'file': path,
            'position': vsd.get_status(eventtime)['file_position'],
            'gcode_position': list(gm['gcode_position']),
            'axis_map': dict(gm['axis_map']) if 'axis_map' in gm else None,
            'homing_origin': list(gm['homing_origin']),
            'absolute_coordinates': gm['absolute_coordinates'],
            'absolute_extrude': gm['absolute_extrude'],
            'speed_factor': gm['speed_factor'],
            'extrude_factor': gm['extrude_factor'],
            'speed': gm['speed'],
            'toolhead_position': list(toolhead.get_position()[:3]),
            'axis_maximum': list(th['axis_maximum'])[:3],
            'velocity': [th['max_velocity'], th['max_accel'],
                         th['square_corner_velocity'],
                         th.get('minimum_cruise_ratio')],
            'heaters': heaters,
            'pressure_advance': pa,
            'fan': fan.get_status(eventtime)['speed'] if fan else 0.,
            'mesh': mesh,
            'ifs': self._ifs_state(eventtime),
            **({'left_out': list(self.left_out)} if self.left_out else {}),
            **({'layer': self._layer_count(eventtime)}
               if self.home_all else {}),
        }

    def _layer_count(self, eventtime):
        """[total, current] as the slicer told print_stats, or None"""
        info = self.printer.lookup_object('print_stats').get_status(
            eventtime).get('info') or {}
        if not info.get('total_layer'):
            return None
        return [info['total_layer'], info.get('current_layer') or 0]

    def _ifs_state(self, eventtime):
        ifs = self.printer.lookup_object('ifs', None)
        if ifs is None:
            return None
        tool_map = ifs.get_status(eventtime)['tool_map']
        return {'channel': ifs.channel,
                'tool_map': [tool_map[str(t)] for t in range(len(tool_map))]}

    def get_status(self, eventtime):
        s = self.saved
        return {
            'available': s is not None and not self.blocked,
            'blocked': self.blocked if s is not None else "",
            'file': os.path.basename(s['file']) if s else "",
            'z': s['gcode_position'][2] if s else 0.,
            'time': s['time'] if s else 0.,
            # The saved Z offset to count the user's next step from, while
            # a pause's step is left out (ad5x.cfg, SET_GCODE_OFFSET)
            'zoffset_base': self.left_out[1] if self.left_out else None,
        }

    # --- resuming -----------------------------------------------------------
    def resume_script(self, st, sd_path):
        """The G-code that continues saved state st (a list of lines)."""
        f = lambda v: "%.4f" % (v,)
        tx, ty, tz = st['toolhead_position']
        az = self._real_z(tz)
        gx, gy, gz = st['gcode_position'][:3]
        ge = st['gcode_position'][e_index(st)]
        ox, oy, oz = st['homing_origin'][:3]
        # The lower of the saved and this config's top of Z: a state saved
        # before an update that lowered position_max (v1.1.1: 230 -> 220)
        maxz = st['axis_maximum'][2]
        toolhead = self.printer.lookup_object('toolhead', None)
        if toolhead is not None:
            maxz = min(maxz, toolhead.get_status(
                self.reactor.monotonic())['axis_maximum'][2])
        lift = max(0., min(self.lift, maxz - tz - 1.))
        bed = st['heaters'].get('heater_bed', 0.)
        nozzle = st['heaters'].get('extruder', 0.)
        out = []
        up = max(tz + lift, az)
        if self.home_all:
            out += self._home_script(st, f, maxz)
        else:
            if bed:
                out.append("M190 S%s" % f(bed))
            # Z where the print stopped (bed mesh included), X/Y as they were
            out.append("SET_KINEMATIC_POSITION X=%s Y=%s Z=%s" % (
                f(tx), f(ty), f(az)))
            out += ["G90", "_KILN_RESUME_Z MOVES=1"]
            if lift:
                out.append("G1 Z%s F600" % f(up))
            # Back off a pressed Y endstop here (_HOME_ZXY would set Z to 0)
            out += ["QUERY_ENDSTOPS", "_KILN_RESUME_Y_BACKOFF", "G28 X",
                    "G28 Y"]
        mesh = st.get('mesh')
        if mesh:
            out.append("_KILN_RESUME_MESH")
            if up > maxz - 1. and not self.home_all:
                # At the top of Z: the mesh would take the way to the resume
                # point past it
                out.append("G1 Z%s F600" % f(max(gz, maxz - 1.)))
        else:
            out.append("BED_MESH_CLEAR")
        if not self.home_all:
            out.append("_KILN_RESUME_Z MOVES=0")
        # Klipper's own (ad5x.cfg's wrapper renames it): the print's live
        # offset back, not saved as the print Z offset
        out.append("_SET_GCODE_OFFSET X=%s Y=%s Z=%s" % (
            f(ox), f(oy), f(oz)))
        v = st['velocity']
        lim = "SET_VELOCITY_LIMIT VELOCITY=%s ACCEL=%s " \
              "SQUARE_CORNER_VELOCITY=%s" % (f(v[0]), f(v[1]), f(v[2]))
        if v[3] is not None:
            lim += " MINIMUM_CRUISE_RATIO=%s" % (f(v[3]),)
        out.append(lim)
        pa = st.get('pressure_advance')
        if pa and pa[0] is not None:
            out.append("SET_PRESSURE_ADVANCE ADVANCE=%s SMOOTH_TIME=%s" % (
                f(pa[0]), f(pa[1])))
        if nozzle:
            out.append("M109 S%s" % f(nozzle))
        if self.home_all:
            out += self._edge_prime_script(st, f, maxz)
        else:
            # Above the resume point, prime, then down onto it. A point in the
            # purge box (the file's own change G-code was there already): along
            # Y into it, as _PURGE_BOX goes; one move in X and Y from the homing
            # corner would pass the waste chute lever (Discord report #7)
            front = self._box_front()
            if front is not None and gy + oy > front + .5:
                out += ["G90", "G1 X%s Y%s F6000" % (f(gx), f(front - oy)),
                        "G1 Y%s F3000" % f(gy)]
            else:
                out += ["G90", "G1 X%s Y%s F6000" % (f(gx), f(gy))]
            out += ["M83", "G1 E%s F300" % f(self.prime),
                    "_KILN_RESUME_Z MOVES=1", "G1 Z%s F600" % f(gz),
                    "_KILN_RESUME_Z MOVES=0"]
        if st['absolute_extrude']:
            out += ["M82", "G92 E%s" % f(ge)]
        else:
            out.append("M83")
        if not st['absolute_coordinates']:
            out.append("G91")
        out += ["M220 S%s" % f(st['speed_factor'] * 100.),
                "M221 S%s" % f(st['extrude_factor'] * 100.),
                "M106 S%d" % round(st['fan'] * 255.),
                "G1 F%s" % f(st['speed'])]     # mm/min, as gcode_move has it
        rel = os.path.relpath(st['file'], sd_path)
        # (M23 only finds files at the top of the gcodes folder)
        out.append("_KILN_RESUME_SELECT FILE=\"%s\"" % (rel,))
        if st.get('layer'):
            # (opening the file cleared it)
            out.append("SET_PRINT_STATS_INFO TOTAL_LAYER=%d CURRENT_LAYER=%d"
                       % tuple(st['layer']))
        out.append("M26 S%d" % (st['position'],))
        # A PAUSE sent while nothing printed, or a runout's in the heating
        # above (it sends its own before it waits for this script): with the
        # pause still on record no later one would stop this print
        if self.printer.lookup_object('pause_resume', None) is not None:
            out.append("CLEAR_PAUSE")
        out.append("M24")
        # The nozzle-hit guard plugin watches the rest of the print as it
        # did before the power cut (PRINT_START armed it, and isn't run
        # again): armed once M24 has the file running (plugin API 1.19)
        guard = self.printer.lookup_object('ad5x_nozzle_guard', None)
        if guard is not None and getattr(guard, 'enabled', False):
            out.append("NOZZLE_GUARD ARM=1")
        return out

    def _box_front(self):
        """Y of the purge box's front edge, as ad5x.cfg's _KILN_LEAVE_BOX has
        it (the .5 above too); None on a printer without that box"""
        box = self.printer.lookup_object('gcode_macro _PURGE_BOX_POS', None)
        if box is None:
            return None
        return 220. + float(box.get_status(self.reactor.monotonic())['dy'])

    def _home_script(self, st, f, maxz):
        """home_all: bed and nozzle warm, slowly off the print, home"""
        tx, ty, tz = st['toolhead_position']
        bed = st['heaters'].get('heater_bed', 0.)
        soft = min(self.soften, st['heaters'].get('extruder', 0.))
        out = []
        # The bed is hot before anything moves: a cooled one lets PLA go, and
        # the lift takes the part along
        if bed:
            out.append("M140 S%s" % f(bed))
        if soft > 0.:
            out.append("M104 S%s" % f(soft))
        if bed:
            out.append("M190 S%s" % f(bed))
        if soft > 0.:
            out.append("TEMPERATURE_WAIT SENSOR=extruder MINIMUM=%s"
                       % f(soft - 5.))
        # G28's fast climb pulls at the part, so a slow lift first
        toolhead = self.printer.lookup_object('toolhead')
        homed = toolhead.get_status(self.reactor.monotonic())['homed_axes']
        z = tz
        if set('xyz') <= set(homed):
            # Homed since the print stopped (or it stopped without a restart):
            # the nozzle's place is known, and up there it needs no lift
            z = toolhead.get_position()[2]
        else:
            # Taken as the saved place: on a delta straight up is the same
            # move of all carriages wherever X and Y are
            out.append("SET_KINEMATIC_POSITION X=%s Y=%s Z=%s" % (
                f(tx), f(ty), f(tz)))
        if z < tz + FREE_LIFT and z + FREE_LIFT < maxz:
            out += ["G91", "G1 Z%s F%s" % (f(FREE_LIFT), f(FREE_SPEED))]
        return out + ["G90", "G28"]

    def _edge_prime_script(self, st, f, maxz):
        """home_all: from the top to the bed's edge, a prime line there (over
        the print it leaves a blob the first moves drag along), then above
        everything printed to the resume point and down onto it"""
        gx, gy, gz = st['gcode_position'][:3]
        ox, oy, oz = st['homing_origin'][:3]
        # (room for the mesh: cut while the print started, homed at the top)
        highest = maxz - oz - 1.
        gz = min(gz, highest)
        # (objects printed one by one: a finished one is higher)
        top = min(max(gz, st.get('top_z') or gz) + max(self.lift, 1.), highest)
        toolhead = self.printer.lookup_object('toolhead')
        cone = toolhead.get_status(self.reactor.monotonic()).get(
            'cone_start_z', maxz)
        if top + oz > cone:
            # A delta doesn't reach the edge that high: primed in the middle
            # above the print, where the nozzle comes down, and across low
            # (the higher, the less far out it can go)
            return ["G90", "G1 X%s Y%s Z%s F6000" % (f(-ox), f(-oy), f(top)),
                    "M83", "G1 E%s F300" % f(self.prime),
                    "G1 E%s F2400" % f(-RETRACT),
                    "G1 Z%s F1200" % f(min(top, gz + 1.)),
                    "G1 X%s Y%s F6000" % (f(gx), f(gy)),
                    "G1 Z%s F600" % f(gz), "G1 E%s F1200" % f(RETRACT)]
        px, py = self.prime_x - ox, self.prime_y - oy
        return ["G90", "G1 X%s Y%s Z%s F6000" % (
                    f(px - PRIME_LINE / 2.), f(py), f(top)),
                "G1 Z%s F1200" % f(PRIME_Z - oz), "M83",
                "G1 X%s E%s F1200" % (f(px + PRIME_LINE / 2.), f(self.prime)),
                "G1 E%s F2400" % f(-RETRACT), "G1 Z%s F1200" % f(top),
                "G1 X%s Y%s F6000" % (f(gx), f(gy)), "G1 Z%s F600" % f(gz),
                "G1 E%s F1200" % f(RETRACT)]

    def _real_z(self, tz):
        """Where Z is now, tz where the state has it: the same print's
        Klipper still knows it. Else also up by a resume that failed."""
        toolhead = getattr(self, 'toolhead', None)
        if toolhead is not None and self.xy_base is None:
            z = toolhead.get_position()[2]
            if self._z_known(z):
                return z
        return tz + self.z_lifted

    def _refuse_head(self, gcmd, st, ifs):
        """Refused while the toolhead is empty for certain (Kiln's IFS
        module says so): the print would go on without filament. The same
        when a power cut in a colour change left a strand there that isn't
        known to be through to the nozzle: no slot recorded (or no record at
        all), another one than the print's only guessed at the start, the
        strand cut while it moved, or an old end loose in there; or when an
        unload failed after its cut in this session (cut_source, over once
        the slot is loaded). A load needs all axes homed, and homing Z would
        lose the print's place, so the way there is a pause: PAUSE waits for
        the end of the resume's script and comes before the file's next
        line."""
        empty = getattr(ifs, '_head_empty', None)
        if empty is None:
            return
        # What the power cut left of a strand on its way, if the toolhead
        # sensor has reported: the slot recorded is only right after that
        settle = getattr(ifs, '_settle_strand_open', None)
        if settle is not None:
            settle()
        force = gcmd.get_int('FORCE', 0, minval=0, maxval=1)
        if getattr(ifs, 'strand_open', 0) and not force:
            raise gcmd.error(
                "RESUME_INTERRUPTED: the toolhead's filament sensor hasn't "
                "reported yet, wait a few seconds and send it again")
        chan = (st.get('ifs') or {}).get('channel') or 0
        now = ifs.channel
        loose = getattr(ifs, 'end_loose', False)
        guess = getattr(ifs, 'channel_source', "") == "adopted"
        cut = getattr(ifs, 'cut_source', "")
        hint = ""
        if empty() or getattr(ifs, 'tube_left', 0):
            why = "the toolhead has no filament"
            what = ("Load %s there (IFS_LOAD SLOT=%s; new filament into the "
                    "slot before that if it ran out)"
                    % ("slot %d" % (chan,) if chan else "the print's slot",
                       chan or "n"))
        elif now and (loose or self.strand_cut or cut):
            why = ("only a loose end of filament is in the toolhead" if loose
                   else "the unload of slot %d failed, so its filament may be "
                   "cut and not reach the nozzle" % (now,) if cut
                   else "the power went while filament was on its way in or "
                   "out of the toolhead, so it isn't known whether it is "
                   "through to the nozzle")
            what = "Load it again there: IFS_LOAD SLOT=%d FORCE=1" % (
                chan or now,)
            if not loose:
                hint = (" If you know that it is in the nozzle: "
                        "RESUME_INTERRUPTED CONFIRM=1 FORCE=1 without the "
                        "PAUSE")
        elif (chan and now != chan and (not now or guess)
              or not now and self.strand_cut):
            why = ("it isn't known whether the filament in the toolhead is "
                   "through to the nozzle%s (did the power go in a colour "
                   "change?)" % ("" if now else ", nor from which slot it is",))
            what = ("Load it again there: %sIFS_LOAD SLOT=%s FORCE=1" % (
                "" if now else "IFS_SET_CHANNEL CHANNEL=n with the slot it "
                "is from, then ", now or "n"))
            if chan:
                hint = (" If you know that it is slot %d's and in the "
                        "nozzle: IFS_SET_CHANNEL CHANNEL=%d instead, then "
                        "RESUME_INTERRUPTED CONFIRM=1" % (chan, chan))
        else:
            if chan and now and now != chan:
                gcmd.respond_info(
                    "RESUME_INTERRUPTED: slot %d is in the toolhead, not "
                    "slot %d as when the print's place was saved: it goes on "
                    "with slot %d until the file changes the filament"
                    % (now, chan, now))
            return
        if force:
            gcmd.respond_info("RESUME_INTERRUPTED: FORCE=1, although " + why)
            return
        raise gcmd.error(
            "RESUME_INTERRUPTED: %s, and it can't be loaded yet: that homes "
            "Z, and the print's place would be lost. Send RESUME_INTERRUPTED "
            "CONFIRM=1 FORCE=1 and, while it still heats, PAUSE: it then "
            "pauses before it prints. %s, then RESUME.%s" % (why, what, hint))

    def _leave_out(self, gcmd, st):
        """st without a Z offset step from the pause that would press the
        nozzle into the lines printed again (STEP_KEPT)"""
        before = st.get('before_pause')
        if before is not None:
            st = {k: v for k, v in st.items() if k != 'before_pause'}
            o = st['homing_origin']
            step = o[2] - before[0]
            if step < -STEP_KEPT - 1e-6:    # (exactly -0.1 is kept)
                st.pop('left_out', None)
                st['homing_origin'] = o[:2] + [before[0]] + o[3:]
                st['left_out'] = [step, before[1]]
        if st.get('left_out') is not None:
            gcmd.respond_info(
                "RESUME_INTERRUPTED: The Z offset step of %.2f mm from the "
                "pause was left out, so the nozzle can't press into the "
                "print. Set it again while the print runs."
                % (st['left_out'][0],))
        return st

    def _saved_map(self, st, ifs):
        """The tool map in st as far as this IFS has its tools and slots,
        None without one"""
        saved = (st.get('ifs') or {}).get('tool_map')
        if ifs is None or not isinstance(saved, list):
            return None
        now = list(ifs.tool_map)
        slots = getattr(ifs, 'channels', ())
        return [s if type(s) is int and s in slots else n
                for s, n in zip(saved, now)] + now[len(saved):]

    def _tell_map(self, gcmd, st, ifs):
        """The slots this print has for its tools, before it goes on: they
        may have been changed while the power was off."""
        tool_map = self._saved_map(st, ifs)
        moved = [(t, s) for t, s in enumerate(tool_map or [])
                 if s != t + 1]
        if not moved:
            return
        gcmd.respond_info("RESUME_INTERRUPTED: this print's tool map: "
                          + ", ".join("T%d -> slot %d" % m for m in moved))
        status = getattr(ifs, 'last_status', {})
        if 'silk_state' not in status:
            return
        full = ifs._mask(status['silk_state'])
        for t, s in moved:
            if s not in full and s != ifs.channel:
                gcmd.respond_info(
                    "RESUME_INTERRUPTED: slot %d (T%d) has no filament: put "
                    "it in before the print needs it" % (s, t))

    def _restore_map(self):
        """A continued print's tool map, once it has started. Not earlier:
        the map belongs to one print, and a resume that fails must leave none
        behind."""
        st, self.map_due = self.map_due, None
        now = self.reactor.monotonic()
        if (self.vsd.get_status(now)['file_position'] != st['position']
                or os.path.basename(self.vsd.file_path() or "")
                != os.path.basename(st['file'])):
            return                  # (another print)
        ifs = self.printer.lookup_object('ifs', None)
        tool_map = self._saved_map(st, ifs)
        if tool_map is None:
            return
        # The IFS module's own start of a print first: IFS_MAP_MODE
        # MODE=loaded maps the tools anew there
        ifs._catch_print_start(now)
        ifs.tool_map = tool_map

    def cmd_RESUME_INTERRUPTED(self, gcmd):
        # (a file about to be removed is no interrupted print any more)
        st = self.saved or self.on_file
        if st is None and self.writer.removing is None:
            st = self._load()
        if st is None:
            raise gcmd.error("RESUME_INTERRUPTED: no interrupted print")
        ps = self.printer.lookup_object('print_stats')
        if ps.get_status(self.reactor.monotonic())['state'] in (
                "printing", "paused"):
            raise gcmd.error("RESUME_INTERRUPTED: a print is running")
        setup = self.printer.lookup_object('kiln_setup', None)
        refusal = setup.print_refusal() if setup is not None else None
        if refusal is not None:
            raise gcmd.error("RESUME_INTERRUPTED: " + refusal)
        self._wait_moves()
        self._watch_z()
        if self.blocked:
            raise gcmd.error("RESUME_INTERRUPTED: " + self._blocked_text(
                st, self.blocked))
        ifs = self.printer.lookup_object('ifs', None)
        if ifs is not None and getattr(ifs, 'tube_blocked', False):
            # A strand left in the tube by an unload or find that didn't
            # finish: the print's next load would push against it
            raise gcmd.error(
                "RESUME_INTERRUPTED: filament sits in the IFS tube above the "
                "toolhead sensor: IFS_FIND_HEAD_SLOT SLOT=n (the slot it is "
                "from) pulls it back, or IFS_SET_CHANNEL CHANNEL=0 once it "
                "is pulled out by hand; then resume")
        if not os.path.isfile(st['file']) or \
                os.path.getsize(st['file']) < st['position']:
            raise gcmd.error("RESUME_INTERRUPTED: %s is gone or changed"
                             % (st['file'],))
        self._refuse_head(gcmd, st, ifs)
        self._tell_map(gcmd, st, ifs)
        st = self._leave_out(gcmd, st)
        if not gcmd.get_int('CONFIRM', 0):
            need = ("The bed must not have moved and the nozzle must still "
                    "be over the print.")
            if self.home_all:
                need = ("The print must still be stuck to the bed; the "
                        "printer homes first.")
            gcmd.respond_info(
                "RESUME_INTERRUPTED: %s at Z %.2f, byte %d. %s "
                "RESUME_INTERRUPTED CONFIRM=1 to continue." % (
                    os.path.basename(st['file']), st['gcode_position'][2],
                    st['position'], need))
            return
        vsd = self.printer.lookup_object('virtual_sdcard')
        self.pending = st
        script = self.resume_script(st, vsd.sdcard_dirname)
        logging.info("ad5x_resume: %s", "\n".join(script))
        gcmd.respond_info("Resuming %s from Z %.2f" % (
            os.path.basename(st['file']), st['gcode_position'][2]))
        self.on_file = st
        self._forget_taken()
        self.map_due = None
        self.resuming, self.xy_false = True, None
        lifted = self.z_lifted
        try:
            self.gcode.run_script_from_command("\n".join(script))
        except Exception:
            if self.xy_false:
                # X and Y are only where the state has them: with them homed
                # the next move could drive the head into the frame
                self.toolhead.get_kinematics().clear_homing_state("xy")
            # Its own moves are known: it can be tried again, unless Z was
            # homed meanwhile or Klipper restarts first
            if not self.z_homed and not self.home_all:
                self._wait_moves()
                st = self.on_file       # (as of up there: cmd_RESUME_Z)
                self.z_lifted = self._z_moved()
                self.z_limit = Z_MOVED
                self.z_offsets = self._z_offset()
                self.blocked = ("Z moved %.2f mm in a resume that failed"
                                % (self.z_lifted,)
                                if abs(self.z_lifted) > Z_MOVED else "")
                self.writer.submit(dict(st, blocked=self.blocked))
                self.blocked = ""
            raise
        finally:
            self.resuming = self.moves = False
        # The file runs: Z is on the print again
        self.saved = self.xy_base = None
        self.running = True
        self.top_z = st.get('top_z')
        self.map_due, self.left_out = st, st.get('left_out')
        self._z_here(Z_MOVED_PRINT)
        self.z_offsets = self._z_offset()
        if self.mcu.is_fileoutput():
            if self.blocked or lifted:
                self.writer.submit(self.on_file)
            self.blocked = ""
            return
        self._goes_on()
        # The SD reader has the print started in a moment, but this command
        # holds the G-code lock: no line of the file and no other command
        # runs before the map is back, so whatever the user maps later stays
        ps = self.printer.lookup_object('print_stats')
        for _ in range(100):
            now = self.reactor.monotonic()
            if ps.get_status(now)['state'] == "printing":
                self._restore_map()
                self.last_state = "printing"    # (a PAUSE can be next)
                if not self.home_all:
                    self._look()
                break
            self.reactor.pause(now + .01)
    pending = None

    def _goes_on(self):
        """The file runs on where the nozzle is now, or will be in a moment"""
        self.line_z = gz = self.gcode_move.last_position[2]
        self.layer = (gz, self.toolhead.get_position()[2])
        if not self.home_all:
            self._offer(self.on_file)

    def restore_mesh(self):
        """_KILN_RESUME_MESH: the bed mesh of the interrupted print (an
        adaptive mesh isn't a saved profile)."""
        st = self.pending
        mesh = st and st.get('mesh')
        if not mesh:
            return
        from . import bed_mesh
        try:
            zm = bed_mesh.ZMesh(mesh['params'], mesh['name'])
            zm.build_mesh(mesh['points'])
        except Exception as e:
            # Stops the resume script here, before the nozzle goes down
            raise self.gcode.error("RESUME_INTERRUPTED: can't rebuild the "
                                   "saved bed mesh: %s" % (e,))
        bm = self.printer.lookup_object('bed_mesh')
        bm.set_mesh(zm)
        if self.home_all:
            return                  # (Z is homed)
        # The saved Z is that of the saved X and Y. When the power went the
        # nozzle was somewhere else, and with the mesh at another Z
        at = self._stopped_at() if self.xy_base else None
        if at is None:
            return
        x, y = st['toolhead_position'][:2]
        dz = ((zm.calc_z(*at) - zm.calc_z(x, y))
              * bm.get_z_factor(st['gcode_position'][2]))
        logging.info("ad5x_resume: stopped at X%.1f Y%.1f, Z %.3f mm off the "
                     "saved one by the bed mesh", at[0], at[1], dz)
        if abs(dz) > Z_SAME / 2.:
            self.gcode.run_script_from_command(
                "SET_KINEMATIC_POSITION Z=%.4f"
                % (self.toolhead.get_position()[2] + dz,))

    def resume_z(self, moves):
        """_KILN_RESUME_Z, for a second power cut in the resume. MOVES=1: Z is
        about to move, the file says so first; MOVES=0: the nozzle rests, X and
        Y are homed: its real place goes into the file."""
        st = self.pending
        if st is None or not self.resuming:
            return
        if moves and self.xy_false is None:
            self.xy_false = True
        self._wait_moves()
        self.moves = moves
        if not moves:
            self.xy_false = False
        if moves:
            self.blocked = RESUME_MOVED
            self.writer.submit(dict(self.on_file, blocked=RESUME_MOVED))
        else:
            self.blocked = ""
            self.saved = self.on_file = self._with_pos(
                st, self.toolhead.get_position())
            self.writer.submit(self.on_file)
            self._z_here(Z_MOVED_PRINT)
            self._xy_here()
        if not moves or self.mcu.is_fileoutput():
            return
        end = self.reactor.monotonic() + WRITE_WAIT
        while not self.writer.idle() and self.reactor.monotonic() < end:
            self.reactor.pause(self.reactor.monotonic() + .02)

    def step_set(self):
        """_KILN_Z_STEP_SET: the user has set the Z offset again, or another
        print starts with the saved one"""
        self.left_out = None

    def cmd_CLEAR_INTERRUPTED(self, gcmd):
        self._remove()
        gcmd.respond_info("Interrupted print forgotten")


def load_config(config):
    obj = Ad5xResume(config)
    gcode = obj.gcode

    def mesh(gcmd):
        obj.restore_mesh()

    def backoff(gcmd):
        q = obj.printer.lookup_object('query_endstops', None)
        last = q.get_status(0.)['last_query'] if q else {}
        # Klipper names the Y endstop after its rail, "stepper_y" (issue
        # #114); "y" is still accepted in case a later Klipper changes it
        if last.get('stepper_y') or last.get('y'):
            # The head is at the endstop, wherever the state has it: the way
            # off it must not leave the axis (at the cutter Y is -8)
            hi = obj.toolhead.get_kinematics().rails[1].get_homing_info()
            gcode.run_script_from_command(
                "SET_KINEMATIC_POSITION Y=%.4f\nG91\nG1 Y%d F600\nG90"
                % (hi.position_endstop, -20 if hi.positive_dir else 20))
    def resume_z(gcmd):
        obj.resume_z(bool(gcmd.get_int('MOVES', minval=0, maxval=1)))
    def select(gcmd):
        vsd = obj.printer.lookup_object('virtual_sdcard')
        vsd._reset_file()
        vsd._load_file(gcmd, gcmd.get('FILE'), check_subdirs=True)
    gcode.register_command("_KILN_RESUME_SELECT", select)
    gcode.register_command("_KILN_RESUME_MESH", mesh)
    gcode.register_command("_KILN_RESUME_Y_BACKOFF", backoff)
    gcode.register_command("_KILN_RESUME_Z", resume_z)
    gcode.register_command("_KILN_Z_STEP_SET", lambda gcmd: obj.step_set())
    # Kiln's name too (docs/devices.md, "Kiln names"): [ad5x_resume] is also
    # printer.kiln_resume on the AD5X, for good; another printer's config has
    # [kiln_resume] (kiln_resume.py) and only that name
    if config.get_name() == "ad5x_resume":
        config.get_printer().add_object("kiln_resume", obj)
    return obj
