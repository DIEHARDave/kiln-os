# The speed of a [controller_fan] (the main board's fan): a setting from
# min_speed to 100 %, kept in [save_variables] so it survives restarts.
# Klipper's controller_fan still decides when the fan runs (motors on, a
# heater with a target, idle_timeout after); this only sets how fast.
#
# [kiln_board_fan]
#   #fan: board_fan          # the [controller_fan] section's name
#   #min_speed: 50           # %, the lowest SET_BOARD_FAN takes
#   #default_speed:          # %, until one is set (default: the
#                            # controller_fan's fan_speed)
#   #variable: board_fan_speed  # the save_variables name (%)
#   #temperature_sensor:     # a [temperature_sensor]: with it the fan speeds
#                            # up by itself on a hot board, the setting its
#                            # least:
#   #ramp_temp: 54.5         #   C where the ramp starts,
#   #ramp_speed: 30          #   % there,
#   #full_temp: 65           #   C for 100 %
#
# [kiln_board_fan psu]       # another fan the same way: SET_PSU_FAN,
#   #fan: psu_fan            # printer["kiln_board_fan psu"]
#   #variable: psu_fan_speed
#   #label: Power supply fan # its name in the console
#   #load_heaters:           # with these it speeds up by itself with the
#                            # power supply's load, the setting its least:
#   #heater_watts: 45        #   W of each at full power
#   #load_steppers:          #   motors that count, together
#   #motor_watts: 30         #   W while one of them is on
#   #full_watts: 120         #   W for 100 %
#   #heating_min: 50         #   %, at least while one has a target
#   #runon_max: 80           #   %, at most in the controller_fan's
#                            #   idle_timeout, at the speed it had
#
# The load and temperature rules and their values are OpenCreator's (its
# c5_board_fans), the code our own (docs/borrowed.md).
#
# The default is default_speed or the controller_fan's own fan_speed
# (Klipper's 100 % when unset), also RESET=1. SET_BOARD_FAN SPEED=<%> (or
# RESET=1), SAVE=0 for this session only; without SPEED or TEST it reports
# the speed.
# SET_BOARD_FAN TEST=<s> (1-60) runs the fan at the setting for that long
# even when nothing keeps it on (TEST=0 stops a test early), to hear it or
# check it turns. Status: speed (%), default, min_speed, fan, testing; with
# a load or a temperature also running (%), watts, temperature.
#
# controller_fan has no command for its speed, so this sets its fan_speed
# and idle_speed attributes; its once-a-second callback applies them. A
# test sets idle_speed to the setting and holds the fan's idle countdown
# (last_on) at 0, so the callback keeps it running until the test ends and
# then counts down idle_timeout as usual.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.


class KilnBoardFan:
    def __init__(self, config):
        self.printer = config.get_printer()
        words = config.get_name().split()
        # "" for [kiln_board_fan], the name after it for another fan
        name = words[1] if len(words) > 1 else ''
        self.section = " ".join(words[:2])
        self.command = 'SET_%s_FAN' % (name.upper() or 'BOARD',)
        self.fan_name = config.get('fan', (name or 'board') + '_fan')
        self.label = config.get('label', (name.capitalize() or 'Board')
                                + ' fan')
        self.min_speed = config.getfloat('min_speed', 50., minval=0.,
                                         maxval=100.)
        self.set_default = config.getfloat('default_speed', None,
                                           minval=self.min_speed,
                                           maxval=100.)
        self.variable = config.get('variable',
                                   (name or 'board') + '_fan_speed')
        self._read_load(config)
        self.fan = None
        self.default = self.speed = 100.
        self.idle_ratio = 1.
        self.reactor = self.printer.get_reactor()
        self.test_end = None
        self.test_timer = None
        self.printer.load_object(config, 'save_variables')
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        gcode = self.printer.lookup_object('gcode')
        gcode.register_command(self.command, self.cmd_SET_BOARD_FAN,
                               desc=self.label + self.cmd_SET_BOARD_FAN_help)

    # The power supply's load
    def _read_load(self, config):
        def names(option):
            return [n.strip() for n in config.get(option, '').split(',')
                    if n.strip()]
        self.load_heaters = names('load_heaters')
        self.load_steppers = names('load_steppers')
        self.watts = self.load = self.last = self.before = 0.
        self.heaters = []
        self.sensor = None
        self.sensor_name = config.get('temperature_sensor', None)
        if self.sensor_name is not None:
            self.ramp_temp = config.getfloat('ramp_temp', 54.5)
            self.full_temp = config.getfloat('full_temp', 65.,
                                             above=self.ramp_temp)
            self.ramp_speed = config.getfloat('ramp_speed', 30., minval=0.,
                                              maxval=100.)
        if self.sensor_name is not None or self.load_heaters:
            self.printer.register_event_handler("klippy:ready",
                                                self._handle_ready)
        if not self.load_heaters:
            return
        self.heater_watts = config.getfloat('heater_watts', 45., minval=0.)
        self.motor_watts = config.getfloat('motor_watts', 30., minval=0.)
        self.full_watts = config.getfloat('full_watts', 120., above=0.)
        self.heating_min = config.getfloat('heating_min', 50., minval=0.,
                                           maxval=100.)
        self.runon_max = config.getfloat('runon_max', 80., minval=0.,
                                         maxval=100.)
        self.stepper_enable = self.printer.load_object(config,
                                                       'stepper_enable')

    def _handle_ready(self):
        if self.load_heaters:
            heaters = self.printer.lookup_object('heaters')
            self.heaters = [heaters.lookup_heater(n)
                            for n in self.load_heaters]
        self.reactor.register_timer(self._load_tick, self.reactor.NOW)

    def _temperature(self, eventtime):
        return self.sensor.get_status(eventtime)['temperature']

    def _ramp(self, temp):
        if temp < self.ramp_temp:
            return 0.
        part = (temp - self.ramp_temp) / (self.full_temp - self.ramp_temp)
        return min(self.ramp_speed + (100. - self.ramp_speed) * part, 100.)

    def _load_tick(self, eventtime):
        if self.load_heaters:
            self._read_watts(eventtime)
        else:
            self.load = 0.
        if self.sensor is not None:
            self.load = max(self.load,
                            self._ramp(self._temperature(eventtime)))
        self._apply(self.speed)
        return eventtime + 1.

    def _read_watts(self, eventtime):
        motors = any(self.stepper_enable.lookup_enable(n).is_motor_enabled()
                     for n in self.load_steppers)
        status = [h.get_status(eventtime) for h in self.heaters]
        self.watts = (self.motor_watts if motors else 0.) + sum(
            self.heater_watts * st.get('power', 0.) for st in status)
        self.before = self.running()
        self.load = min(100. * self.watts / self.full_watts, 100.)
        if any(st.get('target', 0.) for st in status):
            self.load = max(self.load, self.heating_min)

    def running(self):
        """How fast it runs while something keeps it on (%)"""
        return max(self.speed, self.load)

    def _saved(self):
        sv = self.printer.lookup_object('save_variables')
        v = sv.get_status(None).get('variables', {}).get(self.variable)
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _in_range(self, speed):
        return self.min_speed <= speed <= 100.

    def _handle_connect(self):
        fan = self.printer.lookup_object('controller_fan ' + self.fan_name,
                                         None)
        if fan is None:
            raise self.printer.config_error(
                "%s: no [controller_fan %s]" % (self.section, self.fan_name))
        self.fan = fan
        if self.sensor_name is not None:
            self.sensor = self.printer.lookup_object(
                'temperature_sensor ' + self.sensor_name, None)
            if self.sensor is None:
                raise self.printer.config_error(
                    "%s: no [temperature_sensor %s]"
                    % (self.section, self.sensor_name))
        # The config's speeds: fan_speed the default (clamped to the
        # range), idle_speed kept in the same proportion to it
        self.default = self.set_default
        if self.default is None:
            self.default = max(min(round(fan.fan_speed * 100., 1), 100.),
                               self.min_speed)
        if fan.fan_speed > 0.:
            self.idle_ratio = fan.idle_speed / fan.fan_speed
        if fan.idle_timeout < 1:
            raise self.printer.config_error(
                "%s: [controller_fan %s] needs an idle_timeout of"
                " 1 s or more (the fan test runs in it)"
                % (self.section, self.fan_name))
        saved = self._saved()
        # A saved speed outside the range is not used: the default instead
        self._apply(saved if saved is not None and self._in_range(saved)
                    else self.default)

    def _apply(self, speed):
        self.speed = speed
        self.fan.fan_speed = self.running() / 100.
        if self.test_end is not None:
            self.fan.idle_speed = speed / 100.
        elif self.load_heaters:
            # After the load is gone: on at the speed it had, also when
            # this sees it gone before the controller_fan does (before)
            if self.fan.last_on == 0:
                self.last = min(max(self.running(), self.before),
                                self.runon_max)
            self.fan.idle_speed = max(self.last, self.min_speed) / 100.
        else:
            self.fan.idle_speed = min(self.running() / 100.
                                      * self.idle_ratio, 1.)

    # The fan test
    def _test_tick(self, eventtime):
        if self.test_end is None or self.printer.is_shutdown():
            return self.reactor.NEVER
        if eventtime >= self.test_end:
            self._stop_test()
            return self.reactor.NEVER
        # controller_fan runs idle_speed while last_on < idle_timeout
        self.fan.last_on = 0
        return eventtime + .5

    def _start_test(self, seconds):
        self.test_end = self.reactor.monotonic() + seconds
        self._apply(self.speed)
        self.fan.last_on = 0
        if self.test_timer is None:
            self.test_timer = self.reactor.register_timer(self._test_tick)
        self.reactor.update_timer(self.test_timer, self.reactor.NOW)

    def _stop_test(self):
        self.test_end = None
        self._apply(self.speed)
        if self.test_timer is not None:
            self.reactor.update_timer(self.test_timer, self.reactor.NEVER)

    cmd_SET_BOARD_FAN_help = (": SPEED= %, RESET=1 the default, SAVE=0 not"
                              " kept, TEST=<s> run it")

    def cmd_SET_BOARD_FAN(self, gcmd):
        test = gcmd.get_float('TEST', None)
        if test is not None and not 0. <= test <= 60.:
            raise gcmd.error("%s: TEST must be 0 to 60 s" % (self.command,))
        if gcmd.get_int('RESET', 0):
            speed = self.default
        else:
            speed = gcmd.get_float('SPEED', None)
        if speed is None and test is not None:
            self._test(gcmd, test)
            return
        if speed is None:
            why = []
            if self.load_heaters:
                why.append("about %.0f W" % (self.watts,))
            if self.sensor is not None:
                why.append("%.1f C" % (
                    self._temperature(self.reactor.monotonic()),))
            gcmd.respond_info("%s %g %% when on (default %g, %g to 100)%s" % (
                self.label, self.speed, self.default, self.min_speed,
                "; now %.0f %% at %s" % (self.running(), ", ".join(why))
                if why else ""))
            return
        speed = round(speed, 1)
        if not self._in_range(speed):
            raise gcmd.error("%s: SPEED must be %g to 100 %%"
                             % (self.command, self.min_speed))
        if gcmd.get_int('SAVE', 1) and speed != self._saved():
            self.printer.lookup_object('gcode').run_script_from_command(
                'SAVE_VARIABLE VARIABLE=%s VALUE=%r' % (self.variable, speed))
        self._apply(speed)
        gcmd.respond_info("%s %g %% when on%s" % (
            self.label, speed, ", more with the load" if self.load_heaters
            else ", more on a hot board" if self.sensor is not None else ""))
        if test is not None:
            self._test(gcmd, test)

    def _test(self, gcmd, seconds):
        if seconds <= 0.:
            if self.test_end is not None:
                self._stop_test()
            gcmd.respond_info("%s test stopped" % (self.label,))
            return
        self._start_test(seconds)
        gcmd.respond_info("%s test: %g %% for %g s"
                          % (self.label, self.speed, seconds))

    def get_status(self, eventtime):
        status = {'speed': self.speed, 'default': self.default,
                  'min_speed': self.min_speed, 'fan': self.fan_name,
                  'testing': self.test_end is not None}
        if self.load_heaters or self.sensor is not None:
            status['running'] = round(self.running(), 1)
        if self.load_heaters:
            status['watts'] = round(self.watts, 1)
        if self.sensor is not None:
            status['temperature'] = round(self._temperature(eventtime), 1)
        return status


def load_config(config):
    return KilnBoardFan(config)


def load_config_prefix(config):
    return KilnBoardFan(config)
