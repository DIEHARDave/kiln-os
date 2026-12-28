# A STARTING POINT for measuring the Snapmaker U1's nozzles on Kiln's shared
# code (README.md here). NEVER RUN ON A U1: the place, the sizes and the
# way it touches are from its published Klipper source and config
# (github.com/Snapmaker/u1-klipper, ec74215; no code).
#
# Every U1 head has its own coil that senses a touch, so contact() depends
# on the head. It touches a round feature near X 13, Y 233 with the build
# plate off, moving sideways only along Y. There is no probe besides the
# nozzles: T0's own height is what homing makes it.
#
#   [u1_tool_align]
#   enable: False
#   contact_pins: ...  # four endstop pins, one per head: TO DO, its coil
#                      # (inductance_coil.py there) needs a driver first;
#                      # creator5_rise_trigger does the same for a frequency
#                      # counter
#   #center_x: 13
#   #center_y: 233
#
# TO DO on the printer: rim_radius, safe_z, z_search and wall_z are guesses;
# find them by hand with the head well above the feature first. Its own
# code checks that the plate is off by probing a hole (X 13 Y 233) against
# solid bed (X 13 Y 220): that belongs in before_touches().
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import math

from . import kiln_multihead_align


class U1ToolAlign(kiln_multihead_align.MultiheadAlign):
    NAME = "u1_tool_align"
    DEFAULTS = {'rim_radius': 6., 'search_radius': 8., 'safe_z': 6.,
                'z_search': 8., 'wall_z': .6, 'points': 6, 'speed': 2.}
    FEATURE = "ring"

    def setup(self, config):
        self.center = (config.getfloat('center_x', 13.),
                       config.getfloat('center_y', 233.))
        self.endstops = []
        if self.enable:
            names = [p.strip() for p in config.get('contact_pins').split(',')]
            if len(names) != self.TOOLS:
                raise config.error("u1_tool_align: contact_pins: one per"
                                   " head")
            ppins = self.printer.lookup_object('pins')
            self.endstops = [ppins.setup_pin('endstop', p) for p in names]

    def nominal(self, target):
        return self.center

    def contacts(self):
        return self.endstops

    def contact(self):
        return self.endstops[int(self.target[1:])]

    def side_touches(self, cx, cy, reach, n):
        # Along Y only, half of the touches each way, from the center's Y
        # at X places across the ring
        out = []
        half = self.points // 2
        for i in range(half):
            dx = self.rim_radius * .77 * (2. * i / (half - 1) - 1.)
            dy = math.sqrt(reach ** 2 - dx ** 2)
            out += [((cx + dx, cy), (cx + dx, cy + way * dy))
                    for way in (1., -1.)]
        return out

    def t0_height(self, off, store):
        return 0.


def load_config(config):
    return U1ToolAlign(config)
