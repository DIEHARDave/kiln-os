# SPDX-License-Identifier: GPL-3.0-or-later
# Talks to the T1 mainboard over Klipper's serial protocol, with Klipper
# itself stopped (it holds the port):
#
#   python mcu_link.py <klippy dir> <device> identify
#       prints the firmware's identify data as JSON (version, MCU, ...)
#   python mcu_link.py <klippy dir> <device> read <out> <start> <length>
#       reads flash or system memory with debug_read, 4 bytes at a time
#       (the whole 512 KB flash takes about 12 minutes)
#
# Runs with the Python environment that runs Klipper (it needs klippy's
# reactor, serialhdl and chelper). Based on deltakit-klipper's
# tools/mcu_read_flash.py.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import json
import logging
import struct
import sys
import time

# A stopped Klipper leaves the MCU configured, so it keeps sending sensor
# reports; serialhdl logs each unhandled one as a warning.
logging.basicConfig(level=logging.ERROR)

BAUD = 250000

klippy_dir, device, command = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, klippy_dir)
import reactor  # noqa: E402
import serialhdl  # noqa: E402

r = reactor.Reactor()
ser = serialhdl.SerialReader(r)
result = []


def identify():
    parser = ser.get_msgparser()
    version, build = parser.get_version_info()
    consts = parser.get_constants()
    print(json.dumps({"version": version, "build_versions": build,
                      "mcu": consts.get("MCU"),
                      "clock_freq": consts.get("CLOCK_FREQ"),
                      "serial_baud": consts.get("SERIAL_BAUD")}))


def read(out, start, length):
    t0 = time.time()
    with open(out, 'wb') as f:
        for addr in range(start, start + length, 4):
            p = ser.send_with_response(
                'debug_read order=2 addr=%d' % addr, 'debug_result')
            f.write(struct.pack('<I', p['val'] & 0xffffffff))
    sys.stderr.write('Read %d bytes in %.0f s\n' % (length, time.time() - t0))


def run(eventtime):
    try:
        ser.connect_uart(device, BAUD)
        if command == 'identify':
            identify()
        elif command == 'read':
            read(sys.argv[4], int(sys.argv[5], 0), int(sys.argv[6], 0))
        else:
            raise ValueError("unknown command %r" % command)
        result.append(True)
    except Exception as e:
        sys.stderr.write('ERROR: %r\n' % (e,))
    finally:
        ser.disconnect()
        r.end()


r.register_callback(run)
r.run()
sys.exit(0 if result else 1)
