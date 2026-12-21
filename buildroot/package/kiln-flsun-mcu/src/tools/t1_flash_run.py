#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run deltakit-klipper's t1_flash.py with Klipper already stopped.

t1_flash.py stops Klipper itself through systemctl, and refuses to run when
the service is not active. Kiln OS has no systemd, and kiln-flsun-mcu stops
Klipper before it calls this, so the serial work runs directly here.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)),
                                "..", "mcu"))
import t1_flash

t1_flash.run_guarded = t1_flash.run_serial
sys.exit(t1_flash.main())
