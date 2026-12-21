# SPDX-License-Identifier: GPL-3.0-or-later
# [kiln_t1_mcu]: the earlier name of [kiln_flsun_mcu] (kiln_flsun_mcu.py),
# kept so a config that still names it works the same.
from . import kiln_flsun_mcu


def load_config(config):
    return kiln_flsun_mcu.load_config(config)
