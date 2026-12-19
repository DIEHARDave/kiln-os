# The speed of a [controller_fan] (the main board's fan): a setting from
# min_speed to 100 %, kept in [save_variables] so it survives restarts.
# Klipper's controller_fan still decides when the fan runs (motors on, a
# heater with a target, idle_timeout after); this only sets how fast.
#
# [kiln_board_fan]
#   #fan: board_fan          # the [controller_fan] section's name
#   #min_speed: 50           # %, the lowest SET_BOARD_FAN takes
#   #variable: board_fan_speed  # the save_variables name (%)
#
# The default is the controller_fan's own fan_speed (Klipper's 100 % when
# unset), also RESET=1. SET_BOARD_FAN SPEED=<%> (or RESET=1), SAVE=0 for
# this session only; without SPEED or TEST it reports the speed.
# SET_BOARD_FAN TEST=<s> (1-60) runs the fan at the setting for that long
# even when nothing keeps it on (TEST=0 stops a test early), to hear it or
# check it turns. Status: speed (%), default, min_speed, fan, testing.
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
        self.fan_name = config.get('fan', 'board_fan')
        self.min_speed = config.getfloat('min_speed', 50., minval=0.,
                                         maxval=100.)
        self.variable = config.get('variable', 'board_fan_speed')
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
        gcode.register_command('SET_BOARD_FAN', self.cmd_SET_BOARD_FAN,
                               desc=self.cmd_SET_BOARD_FAN_help)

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
                "kiln_board_fan: no [controller_fan %s]" % (self.fan_name,))
        self.fan = fan
        # The config's speeds: fan_speed the default (clamped to the
        # range), idle_speed kept in the same proportion to it
        self.default = max(min(round(fan.fan_speed * 100., 1), 100.),
                           self.min_speed)
        if fan.fan_speed > 0.:
            self.idle_ratio = fan.idle_speed / fan.fan_speed
        if fan.idle_timeout < 1:
            raise self.printer.config_error(
                "kiln_board_fan: [controller_fan %s] needs an idle_timeout of"
                " 1 s or more (the fan test runs in it)" % (self.fan_name,))
        saved = self._saved()
        # A saved speed outside the range is not used: the default instead
        self._apply(saved if saved is not None and self._in_range(saved)
                    else self.default)

    def _apply(self, speed):
        self.speed = speed
        self.fan.fan_speed = speed / 100.
        if self.test_end is not None:
            self.fan.idle_speed = speed / 100.
        else:
            self.fan.idle_speed = min(speed / 100. * self.idle_ratio, 1.)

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

    cmd_SET_BOARD_FAN_help = ("Main board fan: SPEED= %, RESET=1 the"
                              " default, SAVE=0 not kept, TEST=<s> run it")

    def cmd_SET_BOARD_FAN(self, gcmd):
        test = gcmd.get_float('TEST', None)
        if test is not None and not 0. <= test <= 60.:
            raise gcmd.error("SET_BOARD_FAN: TEST must be 0 to 60 s")
        if gcmd.get_int('RESET', 0):
            speed = self.default
        else:
            speed = gcmd.get_float('SPEED', None)
        if speed is None and test is not None:
            self._test(gcmd, test)
            return
        if speed is None:
            gcmd.respond_info("Board fan %g %% when on (default %g, %g to"
                              " 100)" % (self.speed, self.default,
                                         self.min_speed))
            return
        speed = round(speed, 1)
        if not self._in_range(speed):
            raise gcmd.error("SET_BOARD_FAN: SPEED must be %g to 100 %%"
                             % (self.min_speed,))
        if gcmd.get_int('SAVE', 1) and speed != self._saved():
            self.printer.lookup_object('gcode').run_script_from_command(
                'SAVE_VARIABLE VARIABLE=%s VALUE=%r' % (self.variable, speed))
        self._apply(speed)
        gcmd.respond_info("Board fan %g %% when on" % (speed,))
        if test is not None:
            self._test(gcmd, test)

    def _test(self, gcmd, seconds):
        if seconds <= 0.:
            if self.test_end is not None:
                self._stop_test()
            gcmd.respond_info("Board fan test stopped")
            return
        self._start_test(seconds)
        gcmd.respond_info("Board fan test: %g %% for %g s"
                          % (self.speed, seconds))

    def get_status(self, eventtime):
        return {'speed': self.speed, 'default': self.default,
                'min_speed': self.min_speed, 'fan': self.fan_name,
                'testing': self.test_end is not None}


def load_config(config):
    return KilnBoardFan(config)
