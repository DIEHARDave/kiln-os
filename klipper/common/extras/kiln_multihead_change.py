# Changing heads on a printer with several (tool changers, "multi-head"):
# the part that is the same whatever the docks look like and however a head
# locks. docs/multihead.md explains it and how to add a printer.
#
# A printer's own module subclasses MultiheadChange and says how a head is
# put back and picked up, as a list of steps; everything around that is
# here:
#
# - which head is on the carriage, from two switches per head (dock, grip),
#   as `toolchanger` and `tool T<n>` objects with klipper-toolchanger's
#   field names (what HelixScreen, Mainsail and Fluidd read) and Kiln's own
#   interface for kiln_tools (mounted(), explain());
# - SELECT_TOOL T=<n>, UNSELECT_TOOL and TOOLCHANGE_INFO;
# - the checks before anything moves, the plan (a list of steps, which a
#   dry run only shows), running it, the switches checked on the way, and
#   the stop when something is wrong: G-code modes put back, heaters off,
#   nothing else moves;
# - the G-code offset of the head picked up, and its motion sensor.
#
# A printer has one carriage or several (CARRIAGES), each with its own
# heads. One is active: its head is the one in use, and the others keep
# theirs, parked. A change to a head on another carriage switches to that
# carriage (switch_steps) and swaps heads there only when it holds another
# one. A head without a dock (FIXED) is a carriage of its own.
#
# One head on one carriage is the plain case, any ordinary printer (the
# AD5X; its T0 to T3 are filaments for the one head, not heads). It is what
# [kiln_multihead_change] itself gives, without a printer's module: T0 is
# always in use, there are no docks or switches, and nothing ever moves. No
# `toolchanger` is published then: the screens would show a tool changer.
#
# Options here (a printer's module adds its own):
#   #enable: False        # no change runs at all until True
#   #dry_run: True        # show the planned steps instead of running them
#   #homed_axes: xyz      # axes that must be homed
#   #travel_z: 10         # Z at least this before any X/Y travel (mm)
#   #z_hop: 0             # lift before travelling (mm), capped below Z max
#   #travel_speed: 100    # mm/s; [kiln_travel]'s speed where there is one
#   #dock_speed: 20       # mm/s, into and out of a dock
#   #return_z_speed: 10
#   #check_delay: 0.2     # s before the switches are read
#   #check_timeout: 1     # s they may take after that
#   #dock_buttons: dock_t0, ...   # [gcode_button]s: head n in its dock
#   #grip_buttons: grip_t0, ...   # head n held by the carriage
#   #extruders: extruder, extruder1, ...
#   #fans: fan, fan, ...
#   #motion_sensors: ...  # [filament_motion_sensor]s, one per head
#   #sensor_delay: 3      # s after the start before they follow the carriage
#   #change_retries: 0    # only where the printer's module has retry_steps:
#                         # how often a failed change is tried again
#
# Our own code (moved from the Creator 5's module); no klipper-toolchanger,
# Snapmaker, OpenCreator or Flashforge code.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import contextlib
import logging

# mm of filament a picked-up head's motion sensor always lets through
SENSOR_LEFT_MIN = 5.
# What a head's two switches say (dock: in its dock; grip: seated against
# the carriage)
DOCKED, CARRIAGE, AWAY, CONFLICT = "docked", "carriage", "away", "conflict"
# Both switches closed: normal only with the carriage at that head's dock
# (gripped, not yet out; or back in, not yet released). A check step's
# name for it.
IN_DOCK = "in dock, gripped"


class ToolView:
    """`tool T<n>`: one tool, klipper-toolchanger's field names."""
    def __init__(self, owner, number):
        self.owner, self.number = owner, number
        self.name = "T%d" % (number,)

    def get_status(self, eventtime):
        state = self.owner.tool_state(self.number)
        mounted = state == CARRIAGE
        active = mounted and self.owner.on_active(self.number)
        return {'name': self.name, 'tool_number': self.number,
                'extruder': self.owner.extruders[self.number],
                'fan': self.owner.fans[self.number],
                'active': active, 'mounted': mounted,
                'detect_state': 'present' if mounted else 'absent',
                'dock_state': state}


class ToolchangerView:
    """`toolchanger`: the changer as klipper-toolchanger names it, plus
    Kiln's tool changer interface (mounted(), explain(): kiln_tools)."""
    def __init__(self, owner):
        self.owner = owner

    def mounted(self):
        return self.owner.mounted()

    def explain(self):
        return self.owner.explain()

    def get_status(self, eventtime):
        o = self.owner
        status = {'status': o.status, 'tool_number': o.tool_number(),
                  'tool_numbers': list(range(o.tools)),
                  'tool_names': ["T%d" % (n,) for n in range(o.tools)],
                  # The mounted head's height inside the live Z offset
                  # (gcode_move.homing_origin): the rest of it is what
                  # somebody adjusted. A screen shows that part
                  'head_z_offset': o.head_z_offset()}
        status.update(o.carriage_status())
        return status


class MultiheadChange:
    """A printer's module: subclass, set NAME, and give at least docks(),
    in_lane(), lane_return(), drop_steps() and pick_steps() (a printer
    whose heads are all FIXED: only in_lane() and lane_return(); with one
    head: nothing). Steps are tuples:

      ('move', x, y, z, speed)   toolhead move, None: that axis stays
      ('check', n, state)        head n's switches must read DOCKED,
                                 CARRIAGE or IN_DOCK, else the change stops
      ('gcode', line)            any G-code (a grip motor, a pin)
      ('offset', line, z)        the head's G-code offset, z its height
      ('phase', name, n)         what the status shows
      ('sensor_note', n), ('sensor_reset', n)   by sensor_off/sensor_on
      ('carriage', c)            carriage c must be the active one (added
                                 after switch_steps)
    """
    NAME = "kiln_multihead_change"      # the config section
    TOOLS = 4
    # The heads of each carriage, ((0,), (1, 2, 3)): every head once. None:
    # one carriage for all. With several, give active_carriage() and
    # switch_steps() too
    CARRIAGES = None
    # Heads without a dock, each alone on its carriage. The only head of a
    # printer is always one
    FIXED = ()
    RETRIES = False     # the module has retry_steps (option change_retries)
    MOTION_SENSORS = None   # the default of motion_sensors; None: optional

    # --- What a printer's module gives -------------------------------------
    def docks(self):
        """The dock positions, in any form its own steps use; None: not
        set (check_docks then says what is missing), or no docks"""
        if len(self.fixed) == self.tools:
            return None
        raise NotImplementedError

    def in_lane(self, pos):
        """True when the head at pos may go straight to in front of a dock"""
        raise NotImplementedError

    def lane_return(self, pos):
        """(x, y) to return to after a change that began at pos: pos itself,
        or the nearest place clear of the docks"""
        raise NotImplementedError

    def drop_steps(self, docks, n, lane=False):
        """Head n from the carriage into its dock, ending in the lane"""
        raise NotImplementedError

    def pick_steps(self, docks, n, released=False, lane=False):
        """Head n onto the carriage, ending in the lane. released: the same
        plan's drop just opened the lock"""
        raise NotImplementedError

    def active_carriage(self):
        """With several carriages: the one that moves and prints now, as
        Klipper has it (its dual_carriage status)"""
        raise NotImplementedError

    def switch_steps(self, docks, old, new, lane=False):
        """With several carriages: park carriage old out of the way with
        the head it holds, and make new the active one, ending in the lane.
        lane: the head may go straight there (in_lane)"""
        raise NotImplementedError

    def activate_steps(self, n):
        """After head n is held: its extruder. Printers whose heads share
        one motor add theirs"""
        return [('gcode', "ACTIVATE_EXTRUDER EXTRUDER=%s"
                 % (self.extruders[n],))]

    def check_setup(self):
        """None, or why no change can run (a missing section)"""
        return None

    def check_docks(self):
        """None, or why the docks can't be used"""
        if self.docks() is None and len(self.fixed) < self.tools:
            return "dock positions not set"
        return None

    def dock_moves(self):
        """A context for the change's moves, for a printer that refuses
        other moves near its docks"""
        return contextlib.nullcontext()

    def tool_floor(self, n):
        """The lowest Z head n may be at, or None"""
        return None

    def tool_offset(self, n):
        """Head n's (x, y, z) G-code offset, or None: not measured"""
        store = self.printer.lookup_object('kiln_multihead_offsets', None)
        return None if store is None else store.tool_offset(n)

    def after_failure(self):
        """The printer's own clean-up after a failed change (a lock motor's
        current); nothing may move"""

    def retry_steps(self, target, error, rest):
        """With RETRIES and change_retries: every step from where the failed
        change left the carriage to its end, or None to stop. rest: the
        plan's last steps (the way back, the head's offset), to end with.
        Look at the switches (tool_state) first: only a state that is known
        to be safe may be tried again."""
        return None

    # --- The shared part ---------------------------------------------------
    def __init__(self, config):
        self.tools = self.TOOLS
        self.fixed = (0,) if self.tools == 1 else tuple(self.FIXED)
        self.carriages = tuple(tuple(c) for c in (
            self.CARRIAGES or (range(self.tools),)))
        if (sorted(n for c in self.carriages for n in c)
                != list(range(self.tools))
                or any(len(c) != 1 for c in self.carriages
                       if set(c) & set(self.fixed))):
            raise config.error("%s: CARRIAGES must have every head once, a"
                               " FIXED one alone" % (self.NAME,))
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        self.read_enable(config)
        self.recover = False
        self.change_retries = (config.getint('change_retries', 0, minval=0,
                                             maxval=5)
                               if self.RETRIES else 0)
        self.z_hop = config.getfloat('z_hop', 0., minval=0., maxval=20.)
        # mm: with Z homed, the bed goes down at least to this (the pin's
        # frame) before any X/Y travel, never up
        self.travel_z = config.getfloat('travel_z', 10., minval=0.)
        self.travel_speed = config.getfloat('travel_speed', 100., above=0.,
                                            maxval=600.)
        self.dock_speed = config.getfloat('dock_speed', 20., above=0.,
                                          maxval=100.)
        self.return_speed = config.getfloat('return_z_speed', 10., above=0.)
        self.homed_axes = config.get('homed_axes', 'xyz').lower()
        if not self.homed_axes or set(self.homed_axes) - set('xyz'):
            raise config.error("%s: homed_axes: x, y and z only"
                               % (self.NAME,))
        self.check_delay = config.getfloat('check_delay', 0.2, minval=0.,
                                           maxval=5.)
        # s the switches may take after check_delay to read as expected
        self.check_timeout = config.getfloat('check_timeout', 1., minval=0.,
                                             maxval=5.)
        # Names of the config's own objects
        each = range(self.tools)
        self.dock_buttons = self._names(
            config, 'dock_buttons', ", ".join(
                "-" if n in self.fixed else "dock_t%d" % n for n in each))
        self.grip_buttons = self._names(
            config, 'grip_buttons', ", ".join(
                "-" if n in self.fixed else "grip_t%d" % n for n in each))
        self.extruders = self._names(
            config, 'extruders', ", ".join("extruder%s" % (n or '')
                                           for n in each))
        self.fans = self._names(config, 'fans', ", ".join(["fan"]
                                                          * self.tools))
        # Per head, at its last drop: how much filament its motion sensor
        # would still have let through without a pulse, and the runout
        # position that was measured against (_note_sensor)
        self.sensor_left = {}
        self.motion_sensors = self._names(config, 'motion_sensors',
                                          self.MOTION_SENSORS)
        self.sensor_delay = config.getfloat('sensor_delay', 3., minval=0.,
                                            maxval=30.)
        # None until connected: no switch is known. Without docks nothing
        # has to be
        self.buttons = None
        if len(self.fixed) == self.tools:
            self.buttons = [None] * (2 * self.tools)
        self.status = 'ready'
        self.phase = ''
        self.target_tool = -1
        self.last_error = ''
        self.last_plan = []
        # The Z a change last set as the head's G-code offset. Whoever saves
        # a new height for the mounted head and moves the live offset with it
        # keeps this in step
        self.applied_z = 0.
        if self.tools > 1:
            self.printer.add_object('toolchanger', ToolchangerView(self))
            for n in range(self.tools):
                self.printer.add_object('tool T%d' % (n,), ToolView(self, n))
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        self.printer.register_event_handler("klippy:ready",
                                            self._handle_ready)
        self.register_commands("SELECT_TOOL", "UNSELECT_TOOL",
                               "TOOLCHANGE_INFO")

    def read_enable(self, config):
        """Whether changes run; a printer's module may decide it otherwise"""
        self.enable = config.getboolean('enable', False)
        self.dry_run = config.getboolean('dry_run', True)

    def why_off(self):
        """Why no change runs; None when they do"""
        if self.enable:
            return None
        return "tool change is off ([%s] enable: False)" % (self.NAME,)

    def register_commands(self, *names):
        """cmd_<name> and cmd_<name>_help as G-code commands"""
        for cmd in names:
            self.gcode.register_command(cmd, getattr(self, "cmd_" + cmd),
                                        desc=getattr(self, "cmd_%s_help"
                                                     % (cmd,)))

    def _handle_ready(self):
        # The switches are reported shortly after the start (until then
        # every one reads released): follow the carriage then
        self.reactor.register_timer(
            self.follow_carriage,
            self.reactor.monotonic() + self.sensor_delay)

    def _names(self, config, option, default):
        """One name per tool; default None: the option may be left out"""
        text = config.get(option, default)
        if text is None:
            return []
        names = [n.strip() for n in text.split(',')]
        if len(names) != self.tools or not all(names):
            raise config.error("%s: %s needs %d names"
                               % (self.NAME, option, self.tools))
        return names

    def _floats(self, config, option, count):
        text = config.get(option, None)
        if text is None:
            return None
        try:
            values = [float(v) for v in text.split(',')]
        except ValueError:
            raise config.error("%s: %s: numbers"
                               % (self.NAME, option))
        if len(values) != count:
            raise config.error("%s: %s needs %d values"
                               % (self.NAME, option, count))
        return values

    def _handle_connect(self):
        self.buttons = []
        for i, name in enumerate(self.dock_buttons + self.grip_buttons):
            if i % self.tools in self.fixed:
                self.buttons.append(None)
                continue
            obj = self.printer.lookup_object('gcode_button ' + name, None)
            if obj is None:
                raise self.printer.config_error(
                    "%s: no [gcode_button %s]" % (self.NAME, name))
            self.buttons.append(obj)
        for name in self.extruders:
            if self.printer.lookup_object(name, None) is None:
                raise self.printer.config_error(
                    "%s: no [%s]" % (self.NAME, name))
        for name in self.motion_sensors:
            if self._motion_sensor(name) is None:
                raise self.printer.config_error(
                    "%s: no [filament_motion_sensor %s]"
                    % (self.NAME, name))

    def _motion_sensor(self, name):
        return self.printer.lookup_object('filament_motion_sensor ' + name,
                                          None)

    def _sensor_step(self, n, enable):
        return ('gcode', "SET_FILAMENT_SENSOR SENSOR=%s ENABLE=%d"
                % (self.motion_sensors[n], 1 if enable else 0))

    def sensor_off(self, n):
        """Steps before head n's drop: its motion sensor off"""
        if n >= len(self.motion_sensors):
            return []
        return [('sensor_note', n), self._sensor_step(n, False)]

    def sensor_on(self, n):
        """Steps after head n is picked up: its motion sensor on"""
        if n >= len(self.motion_sensors):
            return []
        return [self._sensor_step(n, True), ('sensor_reset', n)]

    def follow_carriage(self, eventtime=None):
        """Each motion sensor on only while its tool is on the carriage
        (none when the switches disagree)"""
        tool = self.tool_number()
        for n, name in enumerate(self.motion_sensors):
            sensor = self._motion_sensor(name)
            if sensor is not None:
                sensor.runout_helper.sensor_enabled = (n == tool)
        return self.reactor.NEVER

    # What the switches say
    def _pressed(self, index):
        st = self.buttons[index].get_status(self.reactor.monotonic())
        return st.get('state') == 'PRESSED'

    def tool_state(self, number):
        if self.buttons is None:
            return AWAY
        if number in self.fixed:
            return CARRIAGE
        dock = self._pressed(number)
        grip = self._pressed(self.tools + number)
        if dock and grip:
            return CONFLICT
        if grip:
            return CARRIAGE
        return DOCKED if dock else AWAY

    # Carriages
    def carriage_of(self, number):
        """Which carriage head `number` belongs to"""
        return next(i for i, c in enumerate(self.carriages) if number in c)

    def active(self):
        return 0 if len(self.carriages) == 1 else self.active_carriage()

    def on_active(self, number):
        return self.carriage_of(number) == self.active()

    def held(self, carriage):
        """The head on that carriage, -1 none, -2 more than one"""
        on = [n for n in self.carriages[carriage]
              if self.tool_state(n) == CARRIAGE]
        return -2 if len(on) > 1 else on[0] if on else -1

    def carriage_status(self):
        """For the status, with several carriages"""
        if len(self.carriages) == 1:
            return {}
        return {'carriage': self.active(),
                'carriages': [self.held(c)
                              for c in range(len(self.carriages))]}

    def tool_number(self):
        """The head in use (the active carriage's), -1 none, -2 the
        switches disagree (a head both docked and gripped, or two on one
        carriage)."""
        if self.buttons is None:
            return -1
        if any(self.tool_state(n) == CONFLICT for n in range(self.tools)):
            return -2
        held = [self.held(c) for c in range(len(self.carriages))]
        return -2 if -2 in held else held[self.active()]

    def mounted(self):
        """Kiln's tool changer interface (kiln_tools): the head in use with
        every other one docked or held by another carriage; -1 the active
        carriage empty, the rest the same; -2 anything else (a head away or
        both its switches pressed, two on one carriage, before the switches
        have reported)"""
        if self.buttons is None:
            return -2
        held = [self.held(c) for c in range(len(self.carriages))]
        if -2 in held or any(self.tool_state(n) != DOCKED
                             for n in range(self.tools) if n not in held):
            return -2
        return held[self.active()]

    def explain(self):
        """What each tool's switches say, for an error"""
        words = {DOCKED: "docked", CARRIAGE: "on the carriage",
                 AWAY: "away", CONFLICT: "both switches"}
        text = ", ".join("T%d %s" % (n, words[self.tool_state(n)])
                         for n in range(self.tools))
        if len(self.carriages) > 1:
            text += "; carriage %d active" % (self.active(),)
        return text

    def get_status(self, eventtime):
        status = {'enabled': self.enable, 'dry_run': self.dry_run,
                  'status': self.status, 'phase': self.phase,
                  'tool_number': self.tool_number(),
                  'target_tool': self.target_tool,
                  'docks': [self.tool_state(n) for n in range(self.tools)],
                  'last_error': self.last_error,
                  'last_plan': list(self.last_plan)}
        status.update(self.carriage_status())
        return status

    # Gates: every one before anything moves
    def _gate(self, axes=None, recovering=False):
        """None when a change may run, else why not. `axes`: the axes that
        must be homed (homed_axes when None). `recovering`: a put-back after
        a restart, which runs with changes off where the printer has one
        (self.recover)."""
        if recovering:
            if not self.recover:
                return ("tool recovery is off ([%s]"
                        " recover: False)" % (self.NAME,))
        elif self.why_off() is not None:
            return self.why_off()
        why = self.check_setup()
        if why is not None:
            return why
        now = self.reactor.monotonic()
        toolhead = self.printer.lookup_object('toolhead')
        homed = toolhead.get_status(now).get('homed_axes', '')
        if axes is None:
            axes = self.homed_axes
        missing = [a for a in axes if a not in homed]
        if missing:
            return "home the printer first (%s not homed)" % (
                "".join(missing),)
        if self.tool_number() == -2:
            return ("the dock and grip switches disagree (%s)"
                    % (", ".join("T%d %s" % (n, s) for n, s in enumerate(
                        [self.tool_state(n) for n in range(self.tools)])),))
        return self.check_docks()

    def _travel(self):
        """mm/s for travel: [kiln_travel]'s setting where configured
        (capped at travel_speed's 600 limit), else travel_speed"""
        kt = self.printer.lookup_object('kiln_travel', None)
        if kt is None:
            return self.travel_speed
        return min(kt.get_speed(), 600.)

    def _swap(self, docks, current, target, lane, put=None):
        """The steps between the lift and the way back. put: a head on
        another carriage to put back, `current` in use again after"""
        now = self.active()
        want = self.carriage_of(target if put is None else put) \
            if target >= 0 or put is not None else now
        if want == now:
            steps = []
            if current >= 0:
                steps += self.drop_steps(docks, current, lane)
            if target >= 0:
                steps += self.pick_steps(docks, target, released=current >= 0,
                                         lane=current >= 0 or lane)
            return steps
        steps = [('phase', 'switching', target)]
        if current >= 0:
            steps += self.sensor_off(current)
        steps += (self.switch_steps(docks, now, want, lane)
                  + [('carriage', want)])
        if put is not None:
            steps += (self.drop_steps(docks, put, True)
                      + self.switch_steps(docks, want, now, True)
                      + [('carriage', now)])
        else:
            held = self.held(want)
            if held != target:
                if held >= 0:
                    steps += self.drop_steps(docks, held, True)
                return steps + self.pick_steps(docks, target,
                                               released=held >= 0, lane=True)
        # The head was there already: only its extruder and sensor
        return steps + ([] if target < 0 else self.activate_steps(target)
                        + self.sensor_on(target))

    def plan(self, current, target, back=True, put=None):
        """Steps from `current` (-1: none) to `target` (-1: none), the
        heads in use before and after. put: only put this one back, held by
        another carriage (target is current then).
        back: return to where the head was (False: stay in the docks'
        lane, for a caller whose next move takes its own
        safe way)."""
        toolhead = self.printer.lookup_object('toolhead')
        now = self.reactor.monotonic()
        status = toolhead.get_status(now)
        pos = toolhead.get_position()
        docks = self.docks()
        z_homed = 'z' in status.get('homed_axes', '')
        # The tool picked up must not end below its floor (its nozzle's
        # drop below the probe, tool_floor): the bed goes down to it first, and
        # stays there
        ret_z = pos[2]
        low = self.tool_floor(target) if z_homed and target >= 0 else None
        if low is not None:
            ret_z = max(ret_z, low)
        steps = [('gcode', "SAVE_GCODE_STATE NAME=%s" % (self.NAME,))]
        if z_homed:
            # Down to travel_z before any X/Y travel (never up), so the
            # nozzle doesn't cross the plate or a part at print height
            z = max(ret_z, min(self.travel_z,
                               status['axis_maximum'][2] - 0.001))
            if self.z_hop > 0.:
                # As the IFS swap's lift on the AD5X: at most to just below
                # the top of Z
                zmax = status['axis_maximum'][2]
                z = max(z, min(pos[2] + self.z_hop, zmax - 0.001))
            if z > pos[2]:
                steps.append(('move', None, None, z, self.dock_speed))
        steps += self._swap(docks, current, target, self.in_lane(pos), put)
        # Back from the docks' lane in one diagonal (lane_return: clear
        # of the docks), then Z (and the G-code state) with the restore. Z
        # stays where it is when it isn't homed, and at the new tool's
        # floor when that is lower
        steps.append(('phase', '', -1))
        if not back:
            steps.append(('gcode', "RESTORE_GCODE_STATE NAME=%s MOVE=0"
                          % (self.NAME,)))
            return steps + [self._offset_step(target)]
        back = self.lane_return(pos)
        steps.append(('move', back[0], back[1], None, self._travel()))
        if z_homed and ret_z == pos[2] and back == (pos[0], pos[1]):
            steps.append(('gcode', "RESTORE_GCODE_STATE NAME=%s MOVE=1"
                          " MOVE_SPEED=%.3f" % (self.NAME,
                                                self.return_speed)))
        else:
            if z_homed:
                steps.append(('move', None, None, ret_z, self.return_speed))
            steps.append(('gcode', "RESTORE_GCODE_STATE NAME=%s MOVE=0"
                          % (self.NAME,)))
        # The tool's G-code offset, after the restore (which brings back
        # the old one): X/Y from tool alignment, Z its nozzle's height
        # (tool_offset). None without a measured
        # height: 0, so a print's first layer is refused by the floor
        # instead of printed at a guessed height. MOVE=0: nothing moves,
        # the next move goes where the G-code means.
        steps.append(self._offset_step(target))
        return steps

    def _offset_step(self, target):
        off = self.tool_offset(target) if target >= 0 else None
        off = off or (0., 0., 0.)
        return ('offset', "SET_GCODE_OFFSET X=%.4f Y=%.4f Z=%.4f MOVE=0"
                % tuple(off), off[2])

    def head_z_offset(self):
        """The part of the live Z offset that is the head's height: 0 after
        something cleared the whole offset (a print start), until the next
        change"""
        gm = self.printer.lookup_object('gcode_move', None)
        if gm is None or not gm.get_status(None)['homing_origin'][2]:
            return 0.
        return self.applied_z

    @staticmethod
    def describe(step):
        kind = step[0]
        if kind in ('gcode', 'offset'):
            return step[1]
        if kind == 'move':
            axes = " ".join("%s=%.3f" % (a, v)
                            for a, v in zip("XYZ", step[1:4]) if v is not None)
            return "MOVE %s SPEED=%.1f" % (axes, step[4])
        if kind == 'check':
            return "CHECK T%d %s" % (step[1], step[2])
        if kind == 'carriage':
            return "CHECK carriage %d active" % (step[1],)
        if kind == 'sensor_note':
            return "NOTE SENSOR T%d" % (step[1],)
        if kind == 'sensor_reset':
            return "RESET SENSOR T%d" % (step[1],)
        return "PHASE %s" % (step[1] or "done",)

    # Running a plan
    def _note_sensor(self, n):
        """Before a drop: remember how far the tool's filament may still
        go without a pulse. A visit shorter than detection_length would
        otherwise never see a stopped spool: 2026-12-23, a tangle, 48 mm
        a visit against 50"""
        self.sensor_left.pop(n, None)
        if n >= len(self.motion_sensors):
            return
        sensor = self._motion_sensor(self.motion_sensors[n])
        runout_pos = getattr(sensor, 'filament_runout_pos', None)
        if runout_pos is None:
            return
        # The position is read at the current time: the print's last moves
        # must be over
        self.printer.lookup_object('toolhead').wait_moves()
        runout_pos = sensor.filament_runout_pos
        self.sensor_left[n] = (runout_pos - sensor._get_extruder_pos(),
                               runout_pos)

    def _reset_sensor(self, n):
        """The picked-up tool's motion sensor: filament present, its runout
        distance counted from here (enabling it alone keeps a stale runout
        from when it was off, and a runout then is never seen), less what
        the tool had used without a pulse before its drop. Whole when the
        wheel turned in between (filament loaded or freed by hand)"""
        if n >= len(self.motion_sensors):
            return
        sensor = self._motion_sensor(self.motion_sensors[n])
        if sensor is None:
            return
        update = getattr(sensor, '_update_filament_runout_pos', None)
        if update is not None:
            left, noted = self.sensor_left.pop(n, (None, None))
            turned = noted != getattr(sensor, 'filament_runout_pos', None)
            update()
            if left is not None and not turned:
                # Never used up already: a runout during the change is not
                # acted on, and is reported only once
                left = min(max(left, SENSOR_LEFT_MIN),
                           sensor.detection_length)
                sensor.filament_runout_pos -= sensor.detection_length - left
        sensor.runout_helper.filament_present = True

    def _check(self, number, want):
        """The switches must read `want` within check_timeout s (polled,
        after check_delay: a switch can bounce as the tool settles)"""
        toolhead = self.printer.lookup_object('toolhead')
        toolhead.wait_moves()
        now = self.reactor.monotonic()
        self.reactor.pause(now + self.check_delay)
        end = now + self.check_delay + self.check_timeout
        while True:
            got = self.tool_state(number)
            if got == CONFLICT:
                got = IN_DOCK
            if got == want:
                return
            now = self.reactor.monotonic()
            if now >= end:
                break
            self.reactor.pause(min(now + .05, end))
        if got != want:
            raise self.gcode.error("T%d is %s, expected %s"
                                   % (number, got, want))

    def _run(self, steps):
        with self.dock_moves():
            self._run_steps(steps)

    def _run_plan(self, steps, target):
        """Run a change, and retry_steps' instead of giving up, at most
        change_retries times"""
        tries = 0
        # From the last ('phase', '', -1): the way back from the lane
        rest = steps[max((i for i, s in enumerate(steps)
                          if s == ('phase', '', -1)), default=0):]
        while True:
            try:
                return self._run(steps)
            except self.gcode.error as e:
                if tries >= self.change_retries or self.printer.is_shutdown():
                    raise
                tries += 1
                steps = self.retry_steps(target, e, rest)
                if steps is None:
                    raise
                self.gcode.respond_info("%s: %s: trying again (%d of %d)" % (
                    self.NAME, e, tries, self.change_retries))

    def _run_steps(self, steps):
        toolhead = self.printer.lookup_object('toolhead')
        gcode_move = self.printer.lookup_object('gcode_move')
        for step in steps:
            kind = step[0]
            if kind == 'phase':
                self.phase = step[1]
            elif kind == 'move':
                toolhead.manual_move(list(step[1:4]), step[4])
                gcode_move.reset_last_position()
            elif kind == 'check':
                self._check(step[1], step[2])
            elif kind == 'carriage':
                toolhead.wait_moves()
                if self.active() != step[1]:
                    raise self.gcode.error("carriage %d is active, expected"
                                           " %d" % (self.active(), step[1]))
            elif kind == 'sensor_note':
                self._note_sensor(step[1])
            elif kind == 'sensor_reset':
                self._reset_sensor(step[1])
            else:
                self.gcode.run_script_from_command(step[1])
                if kind == 'offset':
                    self.applied_z = step[2]

    def _change(self, gcmd, what, target, recovering=False, back=True,
                put=None):
        """recovering: TOOL_RECOVER's park (target -1), which runs for real
        with changes off or a dry run. put: see plan()"""
        self.last_error = ''
        # The tool already on the carriage: nothing moves, so no gate (a
        # print's own T<n> line comes with its hotend heated, which the
        # gate refuses for a change)
        if put is None and target >= 0 and self.tool_number() == target:
            gcmd.respond_info("%s: T%d already mounted" % (what, target))
            return
        if put is None and target < 0 and self.tool_number() in self.fixed:
            gcmd.respond_info("%s: T%d has no dock, it stays on its carriage"
                              % (what, self.tool_number()))
            return
        # Putting a tool back needs X and Y only (the recovery after a
        # restart: Z can't home with a tool on the carriage); picking one
        # up needs homed_axes
        axes = self.homed_axes
        if target < 0:
            axes = "".join(a for a in self.homed_axes if a in 'xy')
        why = self._gate(axes, recovering=recovering)
        current = self.tool_number()
        if why is None and target >= 0 and current != target:
            # (or waiting on its own carriage, another one than now)
            waits = (not self.on_active(target)
                     and self.tool_state(target) == CARRIAGE)
            if self.tool_state(target) != DOCKED and not waits:
                why = "T%d is not in its dock (%s)" % (
                    target, self.tool_state(target))
        if why is not None:
            self.last_error = "%s refused: %s" % (what, why)
            raise gcmd.error(self.last_error)
        if current == target and put is None:
            gcmd.respond_info("%s: %s" % (what, "T%d already mounted"
                                          % (target,) if target >= 0
                                          else "no tool mounted"))
            return
        steps = self.plan(current, target, back=back, put=put)
        self.last_plan = [self.describe(s) for s in steps]
        self.target_tool = target
        if self.dry_run and not recovering:
            text = "\n".join(self.last_plan)
            logging.info("%s: %s dry run:\n%s", self.NAME, what, text)
            gcmd.respond_info("%s (dry run, nothing moved):\n%s"
                              % (what, text))
            return
        logging.info("%s: %s from %d to %d", self.NAME, what, current, target)
        self.status = 'changing'
        try:
            self._run_plan(steps, target)
        except Exception as e:
            self.status, self.phase = 'error', ''
            self.last_error = "%s failed: %s" % (what, e)
            logging.exception("%s: %s", self.NAME, self.last_error)
            # Put back the G-code modes, without a move (as the IFS swap's
            # abort on the AD5X): nothing else moves after a failure
            try:
                self.printer.lookup_object('gcode_move').reset_last_position()
                self.gcode.run_script_from_command(
                    "RESTORE_GCODE_STATE NAME=%s MOVE=0" % (self.NAME,))
            except Exception:
                logging.exception("%s: restore failed", self.NAME)
            self.after_failure()
            # Every heater off: a tool may be hot, docked, on the carriage
            # or in between (in a print, virtual_sdcard's on_error_gcode
            # does the same)
            try:
                self.gcode.run_script_from_command("TURN_OFF_HEATERS")
            except Exception:
                logging.exception("%s: heaters off failed", self.NAME)
            raise gcmd.error(self.last_error)
        self.status, self.phase = 'ready', ''

    def _tool_param(self, gcmd):
        raw = gcmd.get('T', None)
        if raw is None:
            raw = gcmd.get('TOOL', None)
        if raw is None:
            raise gcmd.error("SELECT_TOOL: T=<0-%d> missing"
                             % (self.tools - 1,))
        text = raw.strip().strip('"').strip()
        if text.lower().startswith('tool '):
            text = text[5:].strip()
        if text[:1] in ('T', 't'):
            text = text[1:]
        try:
            n = int(text)
        except ValueError:
            raise gcmd.error("SELECT_TOOL: no tool %r" % (raw,))
        if not 0 <= n < self.tools:
            raise gcmd.error("SELECT_TOOL: no tool %r (0-%d)"
                             % (raw, self.tools - 1))
        return n

    cmd_SELECT_TOOL_help = "Change to head T=<n> (refused unless enable: True)"

    def cmd_SELECT_TOOL(self, gcmd):
        target = self._tool_param(gcmd)
        self._change_at(gcmd, "SELECT_TOOL T=%d" % (target,), target,
                        back=bool(gcmd.get_int('RETURN', 1)))

    cmd_UNSELECT_TOOL_help = ("Put the head in use back in its dock (T=<n>:"
                              " one that another carriage holds; refused"
                              " unless enable: True)")

    def cmd_UNSELECT_TOOL(self, gcmd):
        back = bool(gcmd.get_int('RETURN', 1))
        if len(self.carriages) > 1 and gcmd.get('T', None) is not None:
            n, what = self._tool_param(gcmd), "UNSELECT_TOOL"
            what = "%s T=%d" % (what, n)
            if n in self.fixed or self.tool_state(n) == DOCKED:
                gcmd.respond_info("%s: %s" % (
                    what, "T%d has no dock, it stays on its carriage" % (n,)
                    if n in self.fixed else "in its dock already"))
                return
            if not self.on_active(n):
                now = self.tool_number()
                if self.tool_state(n) != CARRIAGE or now == -2:
                    raise gcmd.error("%s refused: %s" % (what,
                                                         self.explain()))
                self._change_at(gcmd, what, now, back=back, put=n)
                return
        self._change_at(gcmd, "UNSELECT_TOOL", -1, back=back)

    def _change_at(self, gcmd, *args, **kw):
        """A change by command; a printer's module may read its own
        parameters first"""
        self._change(gcmd, *args, **kw)

    cmd_TOOLCHANGE_INFO_help = "Show the tool changer's switches and gates"

    def cmd_TOOLCHANGE_INFO(self, gcmd):
        # One head: no change, so nothing refuses one
        why = self._gate() if self.tools > 1 else None
        lines = ["tool on the carriage: %d" % (self.tool_number(),)]
        lines += ["T%d: %s" % (n, self.tool_state(n))
                  for n in range(self.tools)]
        if len(self.carriages) > 1:
            now = self.active()
            lines += ["carriage %d%s: %s" % (
                c, " (active)" if c == now else "", {
                    -1: "empty", -2: "more than one head"}.get(
                        self.held(c), "T%d" % (self.held(c),)))
                      for c in range(len(self.carriages))]
        lines.append("enable: %s, dry_run: %s, status: %s"
                     % (self.enable, self.dry_run, self.status))
        lines.append("a change now: " + ("allowed" if why is None
                                         else "refused: " + why))
        if self.last_error:
            lines.append("last error: " + self.last_error)
        gcmd.respond_info("\n".join(lines))


class OneHead(MultiheadChange):
    """[kiln_multihead_change] without a printer's module: one head on one
    carriage"""
    TOOLS = 1


def load_config(config):
    return OneHead(config)
