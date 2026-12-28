# A STARTING POINT for the Snapmaker U1's head change on Kiln's shared code
# (README.md here). NEVER RUN ON A U1: written from its published Klipper
# config and source (github.com/Snapmaker/u1-klipper, ec74215: the numbers
# and the order of the moves; no code). Try it with dry_run first.
#
# The U1 has four heads with an extruder each, docked side by side along X
# at the back (Y 332.2). The carriage goes in along Y and slides sideways
# along X to latch a head; there is no lock motor.
#
#   [u1_toolchange]
#   enable: False            # until the dry run looks right
#   dry_run: True
#   dock_x: 35.0, 102.7, 170.2, 237.7      # xy_park_position
#   dock_y: 332.2
#   slide: 1, -1, -1, -1     # which way latches (extruder_grab_dir)
#   #lane_y: 250             # y_idle_position: clear of every dock
#   #slide_dist: 10          # horizontal_move_x
#   #slide_back: 1.5         # retract_x_dist, after latching
#   #slide_speed: 10         # grab_speed
#   #slow_dist: 5            # insertion_buffer_dist
#   #slow_speed: 60          # slow_move_speed
#   #dock_speed: 100         # to and from the slow part (its own: 400)
#   #seated_buttons: seated_t0, ...   # grab_valid_pin
#   #change_retries: 0       # its own: retry_switch_limit 3
#
# Switches, as [gcode_button]s with the pins and analog ranges of its
# [park_detector]s: dock_t<n> = pin (parked), grip_t<n> = active_pin (the
# head's contacts reach the carriage), seated_t<n> = grab_valid_pin.
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
from . import kiln_multihead_change
from .kiln_multihead_change import AWAY, CARRIAGE, DOCKED

APPROACH = .5   # mm: the last bit along X always comes from the same side


class U1Toolchange(kiln_multihead_change.MultiheadChange):
    NAME = "u1_toolchange"
    RETRIES = True

    def __init__(self, config):
        kiln_multihead_change.MultiheadChange.__init__(self, config)
        self.dock_x = self._floats(config, 'dock_x', self.tools)
        self.dock_y = config.getfloat('dock_y', None)
        self.slide = self._floats(config, 'slide', self.tools)
        if self.slide is not None and any(abs(v) != 1. for v in self.slide):
            raise config.error("u1_toolchange: slide: 1 or -1 per head")
        self.lane_y = config.getfloat('lane_y', 250., above=0.)
        self.slide_dist = config.getfloat('slide_dist', 10., above=0.)
        self.slide_back = config.getfloat('slide_back', 1.5, minval=0.)
        self.slide_speed = config.getfloat('slide_speed', 10., above=0.)
        self.slow_dist = config.getfloat('slow_dist', 5., minval=0.)
        self.slow_speed = config.getfloat('slow_speed', 60., above=0.)
        self.seated_buttons = self._names(config, 'seated_buttons', None)

    # Where things are
    def docks(self):
        if self.dock_x is None or self.dock_y is None or self.slide is None:
            return None
        return self.dock_x, self.dock_y

    def check_docks(self):
        if self.docks() is None:
            return "dock_x, dock_y and slide are not all set"
        if self.lane_y > self.dock_y - self.slow_dist:
            return "lane_y is not in front of the docks"
        return None

    def in_lane(self, pos):
        return pos[1] <= self.lane_y

    def lane_return(self, pos):
        return pos[0], min(pos[1], self.lane_y)

    # The moves
    def _enter(self, x, side, lane):
        """In front of a dock at X x, then in along Y. side: the X
        direction the last bit along X goes (backlash)"""
        travel = self._travel()
        steps = [] if lane else [('move', None, self.lane_y, None, travel)]
        return steps + [
            ('move', x - side * APPROACH, self.lane_y, None, travel),
            ('move', x, None, None, travel),
            ('move', None, self.dock_y - self.slow_dist, None,
             self.dock_speed),
            ('move', None, self.dock_y, None, self.slow_speed)]

    def _leave(self):
        return ('move', None, self.lane_y, None, self.dock_speed)

    def drop_steps(self, docks, n, lane=False):
        x, side = self.dock_x[n], self.slide[n]
        held = x + side * (self.slide_dist - self.slide_back)
        return ([('phase', 'dropping', n)] + self.sensor_off(n)
                + self._enter(held, side, lane)
                + [('move', x, None, None, self.slow_speed), self._leave(),
                   ('check', n, DOCKED)])

    def pick_steps(self, docks, n, released=False, lane=False):
        x, side = self.dock_x[n], self.slide[n]
        latched = x + side * self.slide_dist
        return ([('phase', 'picking', n)] + self._enter(x, side, lane)
                + [('move', latched, None, None, self.slide_speed),
                   ('move', latched - side * self.slide_back, None, None,
                    self.slide_speed),
                   self._leave(), ('check', n, CARRIAGE)]
                + self.activate_steps(n) + self.sensor_on(n))

    def _seated(self, n):
        if not self.seated_buttons:
            return False
        button = self.printer.lookup_object(
            'gcode_button ' + self.seated_buttons[n], None)
        return button is not None and button.get_status(
            self.reactor.monotonic()).get('state') == 'PRESSED'

    def retry_steps(self, target, error, rest):
        # The one failure the U1's own code tries again: the head is
        # latched, but its contacts don't reach the carriage. Every other
        # head must be in its dock
        others = [self.tool_state(n) for n in range(self.tools)
                  if n != target]
        if (target < 0 or self.tool_state(target) != AWAY
                or not self._seated(target)
                or any(s != DOCKED for s in others)):
            return None
        return (self.drop_steps(self.docks(), target)
                + self.pick_steps(self.docks(), target, lane=True) + rest)


def load_config(config):
    return U1Toolchange(config)
