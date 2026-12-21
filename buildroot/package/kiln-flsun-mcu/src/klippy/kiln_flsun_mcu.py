# SPDX-License-Identifier: GPL-3.0-or-later
# The FLSun mainboard's firmware on screen (kiln-flsun-mcu; T1 / T1 Pro,
# V400). [kiln_t1_mcu], the earlier name, loads this too (kiln_t1_mcu.py).
#
# Kiln OS also runs with FLSun's stock firmware on the mainboard, without
# the accelerometer. At every start on that firmware this shows a prompt
# (HelixScreen, Fluidd, Mainsail): what is unavailable, then "Flash Kiln
# firmware" or "Continue with stock". After a flash to the mainboard's card
# it says to power-cycle the printer. /data/ad5x/t1-mcu.conf AUTOFLASH=no
# turns the stock prompt off.
#
# Commands: KILN_MCU (show it again), KILN_MCU_FLASH,
# KILN_MCU_CONTINUE.
# (No T1 in the names: Klipper reads a letter and digits inside a command
# name as a G-code word, so KILN_T1_MCU would run as KILN_T1.)
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import json
import logging
import os

SHIPPED_DICT = "/usr/lib/kiln-flsun-mcu/mcu/firmware/klipper.dict"
STATE_FILE = "/data/ad5x/t1-mcu.json"
CONF_FILE = "/data/ad5x/t1-mcu.conf"
FLASH_LOG = "/kiln/mcu-flash.out"
# Klipper runs as klipper and the tool needs root: KILN_MCU_FLASH asks
# the root agent (S68ad5x-update-agent, "t1-mcu-flash"), which runs
# "kiln-t1-mcu flash --yes" (kiln-flsun-mcu's earlier name, a link)
# with its output in FLASH_LOG and its pid in
# FLASH_PID
AGENT_DIR = "/data/ad5x/kiln-update"
FLASH_REQUEST = "t1-mcu-flash"
FLASH_PID = "/run/kiln-t1-mcu-flash.pid"
# FLSun's stock firmware: T1 Pro (and S1) / regular T1 (and S1 Pro)
STOCK_VERSIONS = ("v0.10.0-439-gdfa5afdf", "v1.0.6.3")
# Kept short: the prompt has to fit the T1's 480x272 screen with its buttons.
# STOCK_LACKS= in CONF_FILE replaces it (the V400's ADXL345 is on its own
# USB board, not the mainboard).
UNAVAILABLE = ("the accelerometer (SHAPER_CALIBRATE); saved input shaper "
               "settings still work")
SHOW_DELAY = 15.


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def flash_running():
    try:
        with open(FLASH_PID) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return False
    return os.path.exists("/proc/%d" % pid)


def setting(name, default):
    try:
        with open(CONF_FILE) as f:
            for line in f:
                key, _, value = line.strip().partition("=")
                if key.strip() == name:
                    return value.strip().strip('"') or default
    except OSError:
        pass
    return default


def autoflash():
    return setting("AUTOFLASH", "ask")


class KilnFlsunMcu:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object("gcode")
        self.printer.register_event_handler("klippy:ready", self._ready)
        self.gcode.register_command("KILN_MCU", self.cmd_KILN_MCU,
                                    desc="The mainboard's firmware")
        self.gcode.register_command("KILN_MCU_FLASH",
                                    self.cmd_KILN_MCU_FLASH,
                                    desc="Flash Kiln OS's mainboard firmware")
        self.gcode.register_command("KILN_MCU_CONTINUE",
                                    self.cmd_KILN_MCU_CONTINUE,
                                    desc="Keep the mainboard's firmware")

    def _versions(self):
        mcu = self.printer.lookup_object("mcu")
        current = mcu.get_status(self.reactor.monotonic()).get("mcu_version")
        shipped = read_json(SHIPPED_DICT).get("version")
        return current, shipped

    def _ready(self):
        self.reactor.register_timer(self._show_timer,
                                    self.reactor.monotonic() + SHOW_DELAY)

    def _show_timer(self, eventtime):
        try:
            self._show(startup=True)
        except Exception:
            logging.exception("kiln_flsun_mcu: prompt failed")
        return self.reactor.NEVER

    def _prompt(self, title, lines, buttons):
        out = ["action:prompt_end", "action:prompt_begin %s" % title]
        out += ["action:prompt_text %s" % line for line in lines]
        out += ["action:prompt_footer_button %s" % b for b in buttons]
        out.append("action:prompt_show")
        for line in out:
            self.gcode.respond_raw("// " + line)

    def _show(self, startup=False):
        current, shipped = self._versions()
        state = read_json(STATE_FILE)
        pending = state.get("pending")
        if pending and pending != current and state.get("by_hand"):
            self._prompt("Mainboard firmware", [
                "The mainboard's card didn't answer, so %s was not written "
                "to it." % pending,
                "Download mainboard-firmware/%s (Configuration in Fluidd or "
                "Mainsail), copy it to the card on a computer, put the card "
                "back in the mainboard, then switch the printer off and on."
                % os.path.basename(state["by_hand"])],
                ["Close|KILN_MCU_CONTINUE"])
            return
        if pending and pending != current:
            self._prompt("Mainboard firmware", [
                "%s is ready on the mainboard's card." % pending,
                "Switch the printer off, wait 10 s, switch it on."],
                ["Close|KILN_MCU_CONTINUE"])
            return
        if not current or current == shipped:
            if not startup:
                self.gcode.respond_info(
                    "The mainboard runs %s, the firmware Kiln OS ships."
                    % current)
            return
        stock = current.startswith(STOCK_VERSIONS)
        if startup and stock and autoflash() == "no":
            return
        if stock:
            lines = ["The mainboard runs FLSun's firmware. Kiln OS works "
                     "with it, except %s."
                     % setting("STOCK_LACKS", UNAVAILABLE)]
        else:
            lines = ["The mainboard runs %s; Kiln OS ships %s."
                     % (current, shipped)]
        lines.append("Flash Kiln's firmware? About 5 min (17 the first "
                     "time), then a power cycle.")
        self._prompt("Mainboard firmware", lines, [
            "%s|KILN_MCU_CONTINUE" % ("Keep stock" if stock else "Keep"),
            "Flash|KILN_MCU_FLASH|primary"])

    def cmd_KILN_MCU(self, gcmd):
        self._show()

    def cmd_KILN_MCU_CONTINUE(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")

    def cmd_KILN_MCU_FLASH(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")
        eventtime = self.reactor.monotonic()
        state = self.printer.lookup_object("print_stats").get_status(
            eventtime)["state"]
        if state in ("printing", "paused"):
            raise gcmd.error("A print is running; flash after it.")
        if flash_running() or os.path.exists(
                os.path.join(AGENT_DIR, FLASH_REQUEST)):
            raise gcmd.error("The flash is already running.")
        current, shipped = self._versions()
        if current == shipped:
            raise gcmd.error("The mainboard already runs %s." % shipped)
        gcmd.respond_info(
            "Flashing %s: Klipper stops now and comes back when the firmware"
            " is on the mainboard's card (progress in %s). Then switch the"
            " printer off and on." % (shipped, FLASH_LOG))
        # renamed into place, so the agent never reads half a request
        tmp = os.path.join(AGENT_DIR, ".%s.tmp" % FLASH_REQUEST)
        try:
            with open(tmp, "w") as f:
                f.write("flash\n")
            os.rename(tmp, os.path.join(AGENT_DIR, FLASH_REQUEST))
        except OSError as e:
            raise gcmd.error(
                "Can't ask the root agent to flash: %s" % e) from e


def load_config(config):
    return KilnFlsunMcu(config)
