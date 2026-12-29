# [kiln_multihead_offsets]: each head's one offset (X, Y from T0, Z its
# nozzle's height) on a printer with several (docs/multihead.md), kept in
# [save_variables] as tool_offset_t<n>: [x, y, z]. kiln_multihead_align
# saves them, kiln_multihead_change applies them after a change. The
# Creator 5 keeps the same values with its nozzle floor
# (creator5_nozzle_floor) and doesn't use this section.
#
#   [kiln_multihead_offsets]
#   #tools: 4
#   #min_height: -5      # a height outside these is refused (mm)
#   #max_height: 5
#   #max_xy: 2           # an X or Y offset beyond +-this is refused (mm)
#
# Copyright (C) 2026  Kiln OS contributors
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import math


class MultiheadOffsets:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.tools = config.getint('tools', 4, minval=1, maxval=16)
        self.min_drop = config.getfloat('min_height', -5.)
        self.max_drop = config.getfloat('max_height', 5.,
                                        above=self.min_drop)
        self.xy_offset_max = config.getfloat('max_xy', 2., above=0.)

    @staticmethod
    def offset_name(n):
        return 'tool_offset_t%d' % (n,)

    def drop_ok(self, z):
        return self.min_drop <= z <= self.max_drop

    def xy_offset_ok(self, x, y):
        return abs(x) <= self.xy_offset_max and abs(y) <= self.xy_offset_max

    def tool_offset(self, n):
        """(x, y, z), or None: never measured, or not usable"""
        sv = self.printer.lookup_object('save_variables', None)
        if sv is None:
            return None
        saved = (sv.get_status(None).get('variables') or {}).get(
            self.offset_name(n))
        try:
            x, y, z = (float(v) for v in saved)
        except (TypeError, ValueError):
            return None
        if (not all(math.isfinite(v) for v in (x, y, z))
                or not self.drop_ok(z) or not self.xy_offset_ok(x, y)):
            return None
        return x, y, z

    def set_tool_offset(self, n, x=None, y=None, z=None, what=None):
        """Save head n's offset with the parts given, the others as they
        are; it applies from the next change to that head"""
        what = what or "kiln_multihead_offsets"
        error = self.printer.command_error
        if self.printer.lookup_object('save_variables', None) is None:
            raise error("%s: needs [save_variables]" % (what,))
        old = self.tool_offset(n) or (0., 0., None)
        new = [o if v is None else v for o, v in zip(old, (x, y, z))]
        if new[2] is None:
            raise error("%s: T%d has no height yet" % (what, n))
        if not self.drop_ok(new[2]) or not self.xy_offset_ok(new[0], new[1]):
            raise error("%s: T%d X %+.3f Y %+.3f Z %.3f is out of range, not"
                        " saved" % ((what, n) + tuple(new)))
        self.printer.lookup_object('gcode').run_script_from_command(
            "SAVE_VARIABLE VARIABLE=%s VALUE=[%.4f,%.4f,%.4f]"
            % ((self.offset_name(n),) + tuple(new)))
        return old, new

    def get_status(self, eventtime):
        return {'offsets': [self.tool_offset(n) for n in range(self.tools)]}


def load_config(config):
    return MultiheadOffsets(config)
