#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Make a U-Boot script image (legacy uImage, type script) for the T1's
Rockchip U-Boot.

usage: mkscript.py <name> <script.cmd> <out.scr>

Rockchip's U-Boot (next-dev) ends a script's list of part lengths with
0xffffffff (IMAGE_PARAM_INVAL), not 0 as upstream U-Boot and Buildroot's
mkimage do: its `source` reads past an upstream script's end and runs
nothing. This writes Rockchip's layout, the same bytes as Rockchip's own
tools/mkimage -A arm -O linux -T script -C none. The header time is
SOURCE_DATE_EPOCH (default 2026-01-01), so the same script gives the same
bytes.
"""
import os
import struct
import sys
import zlib
from pathlib import Path

MAGIC = 0x27051956
IH_OS_LINUX, IH_ARCH_ARM, IH_TYPE_SCRIPT, IH_COMP_NONE = 5, 2, 6, 0
PARAM_END = 0xFFFFFFFF


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__.strip().splitlines()[2])
    name, src, out = sys.argv[1], sys.argv[2], sys.argv[3]
    script = Path(src).read_bytes()
    if b'\r' in script:
        sys.exit('mkscript: %s has CR line ends' % src)
    data = struct.pack('>II', len(script), PARAM_END) + script
    when = int(os.environ.get('SOURCE_DATE_EPOCH', '1767225600'))
    nm = name.encode()[:31]
    nm += bytes(32 - len(nm))

    def header(hcrc):
        return struct.pack('>7I4B32s', MAGIC, hcrc, when, len(data), 0, 0,
                           zlib.crc32(data) & 0xFFFFFFFF, IH_OS_LINUX,
                           IH_ARCH_ARM, IH_TYPE_SCRIPT, IH_COMP_NONE, nm)

    h = header(zlib.crc32(header(0)) & 0xFFFFFFFF)
    with open(out, 'wb') as f:
        f.write(h + data)


if __name__ == '__main__':
    main()
