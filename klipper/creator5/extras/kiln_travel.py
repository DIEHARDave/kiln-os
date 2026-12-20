# The printer's travel speed: one setting for the moves macros and modules
# make between places (to the purge spot, round the docks, back over the
# print), kept in [save_variables] so it survives restarts
#
# [kiln_travel]
#   #speed: 600        # mm/s, the default (also RESET=1), capped at
#                      # max_speed (a slower printer: its top speed)
#   #min_speed: 100    # mm/s, the lowest SET_TRAVEL_SPEED takes
#   #max_speed:        # mm/s, the highest; default [printer] max_velocity
#   #variable: travel_speed   # the save_variables name
#
# SET_TRAVEL_SPEED SPEED=<mm/s> (or RESET=1), SAVE=0 for this session only;
# without SPEED it reports the speed. Status: speed (mm/s), feedrate
# (mm/min, for G1 F), default, min_speed, max_speed.
#
# A G-code file's own moves keep the slicer's speeds: this is only the
# printer's own travel.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.


class KilnTravel:
    def __init__(self, config):
        self.printer = config.get_printer()
        speed = config.getfloat('speed', 600., above=0.)
        self.min_speed = config.getfloat('min_speed', 100., above=0.,
                                         maxval=speed)
        self.max_speed = config.getfloat('max_speed', None, above=0.)
        if self.max_speed is None:
            pconfig = config.getsection('printer')
            self.max_speed = pconfig.getfloat('max_velocity', speed)
        # A printer slower than speed (a lower max_velocity in printer.cfg)
        # travels at its top speed by default, as Klipper caps every move
        self.default = min(speed, self.max_speed)
        if self.min_speed > self.max_speed:
            raise config.error("kiln_travel: min_speed %g is above"
                               " max_speed (max_velocity) %g"
                               % (self.min_speed, self.max_speed))
        self.variable = config.get('variable', 'travel_speed')
        self.speed = self.default
        self.printer.load_object(config, 'save_variables')
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        gcode = self.printer.lookup_object('gcode')
        gcode.register_command('SET_TRAVEL_SPEED', self.cmd_SET_TRAVEL_SPEED,
                               desc=self.cmd_SET_TRAVEL_SPEED_help)

    def _saved(self):
        sv = self.printer.lookup_object('save_variables')
        v = sv.get_status(None).get('variables', {}).get(self.variable)
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _in_range(self, speed):
        return self.min_speed <= speed <= self.max_speed

    def _handle_connect(self):
        # A saved speed outside the range (an edited file, a changed
        # range) is not used: the default instead
        saved = self._saved()
        if saved is not None and self._in_range(saved):
            self.speed = saved

    def get_speed(self):
        """mm/s, for modules' own travel moves"""
        return self.speed

    cmd_SET_TRAVEL_SPEED_help = ("Travel speed: SPEED= mm/s, RESET=1 the"
                                 " default, SAVE=0 not kept")

    def cmd_SET_TRAVEL_SPEED(self, gcmd):
        if gcmd.get_int('RESET', 0):
            speed = self.default
        else:
            speed = gcmd.get_float('SPEED', None)
        if speed is None:
            gcmd.respond_info("Travel speed %g mm/s (default %g, %g to %g)"
                              % (self.speed, self.default, self.min_speed,
                                 self.max_speed))
            return
        speed = round(speed, 1)
        if not self._in_range(speed):
            raise gcmd.error("SET_TRAVEL_SPEED: SPEED must be %g to %g mm/s"
                             % (self.min_speed, self.max_speed))
        if gcmd.get_int('SAVE', 1) and speed != self._saved():
            self.printer.lookup_object('gcode').run_script_from_command(
                'SAVE_VARIABLE VARIABLE=%s VALUE=%r' % (self.variable, speed))
        self.speed = speed
        gcmd.respond_info("Travel speed %g mm/s" % (speed,))

    def get_status(self, eventtime):
        return {'speed': self.speed, 'feedrate': self.speed * 60.,
                'default': self.default, 'min_speed': self.min_speed,
                'max_speed': self.max_speed}


def load_config(config):
    return KilnTravel(config)
