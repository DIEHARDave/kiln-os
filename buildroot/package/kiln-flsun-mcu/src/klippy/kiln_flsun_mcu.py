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
# Only a mainboard with FLSun's bootloader (T1 Pro, V400) is offered a
# flash. The regular T1's has none and is not supported: no prompt, and
# KILN_MCU_FLASH refuses. kiln-flsun-mcu refuses it too.
#
# Before that prompt it shows, once, an update that didn't start: U-Boot
# tried the new slot twice and went back to the previous system
# (S99kiln-slot writes NOTICE_FILE; Close removes it).
#
# The FLSUN V400's accelerometer (ADXL345) is on its own USB board, also
# with FLSun's Klipper v0.10, which this Klipper can't use (it needs the
# same version on every MCU). kiln-flsun-adxl checks the board before
# Klipper starts (S60kiln-flsun-mcu, ADXL=yes in t1-mcu.conf): on Kiln
# OS's firmware its config is included, on FLSun's a prompt offers Kiln's
# (Flash or Keep). The flash goes over USB in about 2 minutes, with no
# power cycle, and restarts Klipper.
#
# The questions at start come one at a time, in this order: an update that
# didn't start, an interrupted print ([kiln_resume]; the config's
# _KILN_PLR_PROMPT macro asks it, Resume or Discard), the mainboard's
# firmware, the accelerometer board's. Answering one brings the next.
# They wait until Moonraker is
# connected to Klipper: after a power cut that can be a few seconds after
# Klipper is ready, and a prompt sent before then reaches no screen.
# They then wait SCREEN_DELAY s more: HelixScreen can connect to Moonraker
# after Klipper does (1.2 s on a T1), and doesn't read back what it missed.
# Mainsail opened later does, from Moonraker. A Moonraker that connects again
# (restarted) gets the open question again.
#
# Commands: KILN_MCU (show it again), KILN_MCU_FLASH,
# KILN_MCU_CONTINUE, KILN_SLOT_NOTICE_CLOSE; KILN_ADXL (the accelerometer
# board's, again), KILN_ADXL_FLASH, KILN_ADXL_CONTINUE.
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
# "Keep" at the prompt: the shipped version it was kept against; the
# prompt doesn't come at start again until a Kiln OS update ships another
# firmware (Klipper's own folder: Klipper runs as klipper)
KEEP_FILE = "/home/klipper/printer_data/.kiln-mcu-keep"
# Klipper runs as klipper and the tool needs root: KILN_MCU_FLASH asks
# the root agent (S68ad5x-update-agent, "t1-mcu-flash"), which runs
# "kiln-t1-mcu flash --yes" (kiln-flsun-mcu's earlier name, a link)
# with its output in FLASH_LOG and its pid in
# FLASH_PID
AGENT_DIR = "/data/ad5x/kiln-update"
FLASH_REQUEST = "t1-mcu-flash"
FLASH_PID = "/run/kiln-t1-mcu-flash.pid"
# FLSun's stock firmware: T1 Pro (and S1) / regular T1 (and S1 Pro)
STOCK_PRO = "v0.10.0-439-gdfa5afdf"
STOCK_T1 = "v1.0.6.3"
STOCK_VERSIONS = (STOCK_PRO, STOCK_T1)
# Kept short: the prompt has to fit the T1's 480x272 screen with its buttons.
# STOCK_LACKS= in CONF_FILE replaces it (the V400's ADXL345 is on its own
# USB board, not the mainboard).
UNAVAILABLE = ("the accelerometer (SHAPER_CALIBRATE); saved input shaper "
               "settings still work")
# The questions at start: when Klipper doesn't say who reads its output
# (webhooks internals changed), SHOW_DELAY s after ready, as before; with
# no Moonraker connected yet, PROMPT_WAIT s after ready anyway (the console
# keeps them)
SHOW_DELAY = 15.
PROMPT_WAIT = 120.
# From a Moonraker that connects to the question: the time for HelixScreen
# to connect to it too
SCREEN_DELAY = 10.
# Asks about the interrupted print (flsun.cfg)
PLR_PROMPT = "_KILN_PLR_PROMPT"
# An update that didn't start (S99kiln-slot, name=value lines: failed,
# new, slot, version, date)
NOTICE_FILE = "/home/klipper/printer_data/.kiln-slot-notice"
# The accelerometer board (kiln-flsun-adxl): its state at start (root
# writes it before Klipper starts), the firmware Kiln OS ships for it, Keep
# (as KEEP_FILE), and the root agent's request ("adxl-flash": the device's
# /usr/lib/kiln/device/adxl-flash), its PID file and log
ADXL_STATE = "/run/kiln/adxl.json"
ADXL_DICT = "/usr/lib/kiln-flsun-mcu/mcu/adxl/klipper.dict"
ADXL_KEEP = "/home/klipper/printer_data/.kiln-adxl-keep"
ADXL_REQUEST = "adxl-flash"
ADXL_PID = "/run/kiln-adxl-flash.pid"
ADXL_LOG = "/kiln/adxl-flash.out"


def read_notice():
    notice = {}
    try:
        with open(NOTICE_FILE) as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep:
                    notice[key] = value
    except OSError:
        return None
    return notice


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def flash_running(pid_file=FLASH_PID):
    try:
        with open(pid_file) as f:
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


def card_write():
    """False with CARD_WRITE=no (the FLSUN V400): a flash only prepares
    the file for a computer to copy to the mainboard's card."""
    return setting("CARD_WRITE", "yes") != "no"


def autoflash():
    return setting("AUTOFLASH", "ask")


def adxl_board():
    """True on a printer whose accelerometer is on its own USB board
    (ADXL=yes in CONF_FILE: the FLSUN V400)."""
    return setting("ADXL", "no") == "yes"


def has_bootloader(current):
    """The mainboard is known to have FLSun's bootloader: by FLSun's own
    firmware, else as kiln-flsun-mcu found it before Klipper started."""
    if current and current.startswith(STOCK_PRO):
        return True
    if not current or current.startswith(STOCK_T1):
        return False
    return read_json(STATE_FILE).get("board") == "pro"


NOT_FLASHED = ("Kiln OS doesn't flash this mainboard: only the T1 Pro's and "
               "the V400's, which have FLSun's bootloader. It keeps %s.")


class KilnFlsunMcu:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object("gcode")
        self.printer.register_event_handler("klippy:ready", self._ready)
        # [gcode_macro KILN_MCU] in the printer's config runs it, so the
        # screens' macro lists show it
        self.gcode.register_command("_KILN_MCU_SHOW", self.cmd_KILN_MCU,
                                    desc="The mainboard's firmware")
        self.offered = False
        self.gcode.register_command("KILN_MCU_FLASH",
                                    self.cmd_KILN_MCU_FLASH,
                                    desc="Flash Kiln OS's mainboard firmware")
        self.gcode.register_command("KILN_MCU_CONTINUE",
                                    self.cmd_KILN_MCU_CONTINUE,
                                    desc="Keep the mainboard's firmware")
        self.gcode.register_command("KILN_SLOT_NOTICE_CLOSE",
                                    self.cmd_KILN_SLOT_NOTICE_CLOSE,
                                    desc="Close the failed-update notice")
        # the accelerometer board ([gcode_macro KILN_ADXL] runs the first)
        self.adxl_offered = False
        self.gcode.register_command("_KILN_ADXL_SHOW", self.cmd_KILN_ADXL,
                                    desc="The accelerometer board's firmware")
        self.gcode.register_command(
            "KILN_ADXL_FLASH", self.cmd_KILN_ADXL_FLASH,
            desc="Flash Kiln OS's firmware onto the accelerometer board")
        self.gcode.register_command(
            "KILN_ADXL_CONTINUE", self.cmd_KILN_ADXL_CONTINUE,
            desc="Keep the accelerometer board's firmware")
        # The questions at start: when Klipper was ready, whether one was
        # shown yet, which one is open ("notice", "resume", "mcu"), and the
        # output readers (Moonraker) already asked
        self.ready_time = None
        self.started = False
        self.shown = None
        self.prompted = set()
        self.ask_at = None

    def _versions(self):
        mcu = self.printer.lookup_object("mcu")
        current = mcu.get_status(self.reactor.monotonic()).get("mcu_version")
        shipped = read_json(SHIPPED_DICT).get("version")
        return current, shipped

    # --- the questions at start ---------------------------------------------
    def _ready(self):
        self.ready_time = self.reactor.monotonic()
        self.reactor.register_timer(self._startup_timer, self.reactor.NOW)

    def _startup_timer(self, eventtime):
        try:
            return self._startup_step(eventtime)
        except Exception:
            logging.exception("kiln_flsun_mcu: prompt failed")
            return self.reactor.NEVER

    def _startup_step(self, eventtime):
        if self._printing(eventtime):
            # a print started (or resumed): no more questions this start
            return self.reactor.NEVER
        waited = eventtime - self.ready_time
        subscribers = self._subscribers()
        if subscribers is None:
            show = not self.started and waited >= SHOW_DELAY
        else:
            if subscribers - self.prompted:
                self.ask_at = eventtime + SCREEN_DELAY
            self.prompted |= subscribers
            if self.ask_at is not None:
                show = eventtime >= self.ask_at
            else:
                show = not self.started and waited >= PROMPT_WAIT
        if self.shown == "resume" and not self._resume_due(eventtime):
            # Resume or Discard was answered: the next question
            show = True
        if not show:
            return eventtime + 1.
        self.started = True
        self.ask_at = None
        if self._startup_prompt(eventtime) is None:
            return self.reactor.NEVER
        return eventtime + 1.

    def _startup_prompt(self, eventtime):
        """Shows the first question still open; returns which, or None."""
        self.shown = None
        if self._show_notice():
            self.shown = "notice"
        elif self._resume_due(eventtime):
            try:
                self.gcode.run_script(PLR_PROMPT)
            except Exception:
                logging.exception("kiln_flsun_mcu: %s", PLR_PROMPT)
            self.shown = "resume"
        elif self._show(startup=True):
            self.shown = "mcu"
        elif self._show_adxl(startup=True):
            self.shown = "adxl"
        return self.shown

    def _subscribers(self):
        """Who reads Klipper's G-code output (Moonraker), as a set, or None
        when this Klipper doesn't say (webhooks.GCodeHelper's clients)."""
        webhooks = self.printer.lookup_object("webhooks", None)
        endpoints = getattr(webhooks, "_endpoints", None)
        if not isinstance(endpoints, dict):
            return None
        handler = endpoints.get("gcode/subscribe_output")
        clients = getattr(getattr(handler, "__self__", None), "clients", None)
        if not isinstance(clients, dict):
            return None
        return set(getattr(c, "uid", id(c)) for c in clients
                   if not (hasattr(c, "is_closed") and c.is_closed()))

    def _printing(self, eventtime):
        print_stats = self.printer.lookup_object("print_stats", None)
        return print_stats is not None and print_stats.get_status(
            eventtime)["state"] in ("printing", "paused")

    def _resume_due(self, eventtime):
        resume = self.printer.lookup_object("kiln_resume", None)
        if resume is None or self.printer.lookup_object(
                "gcode_macro " + PLR_PROMPT, None) is None:
            return False
        return bool(resume.get_status(eventtime).get("available"))

    def _show_notice(self):
        notice = read_notice()
        if notice is None:
            return False
        new = notice.get("new") or "the new version"
        old = notice.get("version") or "the previous version"
        lines = ["The update to %s didn't start, so the printer went back "
                 "to %s." % (new, old),
                 "Your settings and files are unchanged. Try the update "
                 "again; if it fails again, report it."]
        # the console keeps it for Fluidd/Mainsail opened later
        self.gcode.respond_info("Update failed: " + " ".join(lines))
        self._prompt("Update didn't start", lines,
                     ["Close|KILN_SLOT_NOTICE_CLOSE|primary"])
        return True

    def cmd_KILN_SLOT_NOTICE_CLOSE(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")
        try:
            os.remove(NOTICE_FILE)
        except FileNotFoundError:
            pass
        except OSError:
            logging.exception("kiln_flsun_mcu: can't remove the notice")
        # then the next question at start, if one is open
        if not self._printing(self.reactor.monotonic()):
            self._startup_prompt(self.reactor.monotonic())

    def _prompt(self, title, lines, buttons):
        out = ["action:prompt_end", "action:prompt_begin %s" % title]
        out += ["action:prompt_text %s" % line for line in lines]
        out += ["action:prompt_footer_button %s" % b for b in buttons]
        out.append("action:prompt_show")
        for line in out:
            self.gcode.respond_raw("// " + line)

    def _show(self, startup=False):
        """The mainboard prompt; True when it was shown."""
        current, shipped = self._versions()
        state = read_json(STATE_FILE)
        pending = state.get("pending")
        if pending and pending != current and state.get("by_hand"):
            if card_write():
                first = ("The mainboard's card didn't answer, so %s was not "
                         "written to it." % pending)
            else:
                first = ("%s is ready to copy to the mainboard's card."
                         % pending)
            self._prompt("Mainboard firmware", [
                first,
                "Download mainboard-firmware/%s (Configuration in Fluidd or "
                "Mainsail), copy it to the card on a computer, put the card "
                "back in the mainboard, then switch the printer off and on."
                % os.path.basename(state["by_hand"])],
                ["Close|KILN_MCU_CONTINUE"])
            return True
        if pending and pending != current:
            self._prompt("Mainboard firmware", [
                "%s is ready on the mainboard's card." % pending,
                "Switch the printer off, wait 10 s, switch it on."],
                ["Close|KILN_MCU_CONTINUE"])
            return True
        if not current or current == shipped:
            if not startup:
                self.gcode.respond_info(
                    "The mainboard runs %s, the firmware Kiln OS ships."
                    % current)
            return False
        if not has_bootloader(current):
            if not startup:
                self.gcode.respond_info(NOT_FLASHED % current)
            return False
        stock = current.startswith(STOCK_VERSIONS)
        if startup and stock and autoflash() == "no":
            return False
        if startup and read_text(KEEP_FILE) == shipped:
            return False
        if stock:
            lines = ["The mainboard runs FLSun's firmware. Kiln OS works "
                     "with it, except %s."
                     % setting("STOCK_LACKS", UNAVAILABLE)]
        else:
            lines = ["The mainboard runs %s; Kiln OS ships %s."
                     % (current, shipped)]
        if card_write():
            lines.append("Flash Kiln's firmware? About 5 min (17 the first "
                         "time), then a power cycle.")
            lines.append("To flash later, run the KILN_MCU macro.")
            flash = "Flash"
        else:
            lines.append("Kiln OS can't write this printer's mainboard card: "
                         "it prepares the file (12 min the first time, for a "
                         "backup) and you copy it to the card on a computer.")
            lines.append("To do it later, run the KILN_MCU macro.")
            flash = "Prepare file"
        self.offered = True
        self._prompt("Mainboard firmware", lines, [
            "%s|KILN_MCU_CONTINUE" % ("Keep stock" if stock else "Keep"),
            "%s|KILN_MCU_FLASH|primary" % flash])
        return True

    def cmd_KILN_MCU(self, gcmd):
        self._show()

    def cmd_KILN_MCU_CONTINUE(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")
        self._next_after_mcu()
        if not self.offered:
            return
        self.offered = False
        _, shipped = self._versions()
        try:
            with open(KEEP_FILE, "w") as f:
                f.write("%s\n" % shipped)
        except OSError:
            logging.exception("kiln_flsun_mcu: can't save the choice")
        gcmd.respond_info("The mainboard keeps its firmware. To flash Kiln "
                          "OS's later, run the KILN_MCU macro.")

    def _next_after_mcu(self):
        """The mainboard's question at start answered (Keep, or Close on
        its card notice): the accelerometer board's, if it is open."""
        if self.shown != "mcu":
            return
        self.shown = None
        if not self._printing(self.reactor.monotonic()) and \
                self._show_adxl(startup=True):
            self.shown = "adxl"

    def cmd_KILN_MCU_FLASH(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")
        self.offered = False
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
        if not has_bootloader(current):
            raise gcmd.error(NOT_FLASHED % current)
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


    # --- the accelerometer board (kiln-flsun-adxl) ---------------------------
    def _show_adxl(self, startup=False):
        """The accelerometer board's prompt; True when it was shown."""
        if not adxl_board():
            if not startup:
                self.gcode.respond_info(
                    "This printer's accelerometer is not on its own board.")
            return False
        state = read_json(ADXL_STATE)
        shipped = read_json(ADXL_DICT).get("version")
        if self.printer.lookup_object("adxl345", None) is not None:
            if not startup:
                self.gcode.respond_info(
                    "The accelerometer is set up (ACCELEROMETER_QUERY, "
                    "SHAPER_CALIBRATE).")
            return False
        current = state.get("state")
        if not state.get("present") or current in (None, "current",
                                                   "unknown"):
            if startup:
                return False
            if not state.get("present"):
                first = ("No accelerometer board was found when the printer "
                         "started.")
            elif current == "current":
                first = ("The accelerometer board runs Kiln OS's firmware "
                         "but isn't set up yet.")
            else:
                first = ("The accelerometer board didn't answer as expected"
                         " (%s)." % (state.get("version") or "no version"))
            self.adxl_offered = False
            self._prompt("Accelerometer", [
                first,
                "Plug its USB cable into the pad, then Check: it puts Kiln "
                "OS's firmware on the board if it needs it, then restarts "
                "Klipper."],
                ["Close|KILN_ADXL_CONTINUE", "Check|KILN_ADXL_FLASH|primary"])
            return True
        if startup and read_text(ADXL_KEEP) == shipped:
            return False
        if current == "stock":
            first = ("The accelerometer's USB board runs FLSun's firmware, "
                     "which Kiln OS's Klipper can't use: no "
                     "ACCELEROMETER_QUERY or SHAPER_CALIBRATE.")
        else:
            first = ("The accelerometer's USB board runs %s; Kiln OS's "
                     "Klipper needs %s." % (state.get("version"), shipped))
        self.adxl_offered = True
        self._prompt("Accelerometer firmware", [
            first,
            "Flash Kiln's firmware onto it? About 2 minutes over USB, no "
            "power cycle; Klipper restarts after. Don't unplug it meanwhile.",
            "To flash later, run the KILN_ADXL macro."],
            ["%s|KILN_ADXL_CONTINUE" % ("Keep stock" if current == "stock"
                                        else "Keep"),
             "Flash|KILN_ADXL_FLASH|primary"])
        return True

    def cmd_KILN_ADXL(self, gcmd):
        self._show_adxl()

    def cmd_KILN_ADXL_CONTINUE(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")
        if not self.adxl_offered:
            return
        self.adxl_offered = False
        try:
            with open(ADXL_KEEP, "w") as f:
                f.write("%s\n" % read_json(ADXL_DICT).get("version"))
        except OSError:
            logging.exception("kiln_flsun_mcu: can't save the choice")
        gcmd.respond_info("The accelerometer board keeps its firmware. To "
                          "flash Kiln OS's later, run the KILN_ADXL macro.")

    def cmd_KILN_ADXL_FLASH(self, gcmd):
        self.gcode.respond_raw("// action:prompt_end")
        self.adxl_offered = False
        if not adxl_board():
            raise gcmd.error("This printer has no accelerometer board.")
        if self._printing(self.reactor.monotonic()):
            raise gcmd.error("A print is running; flash after it.")
        if flash_running(ADXL_PID) or os.path.exists(
                os.path.join(AGENT_DIR, ADXL_REQUEST)):
            raise gcmd.error("The accelerometer flash is already running.")
        gcmd.respond_info(
            "Accelerometer board: checking it and flashing Kiln OS's firmware"
            " if it needs it (progress on the screen and in %s). Klipper"
            " restarts when it is done." % ADXL_LOG)
        tmp = os.path.join(AGENT_DIR, ".%s.tmp" % ADXL_REQUEST)
        try:
            with open(tmp, "w") as f:
                f.write("flash\n")
            os.rename(tmp, os.path.join(AGENT_DIR, ADXL_REQUEST))
        except OSError as e:
            raise gcmd.error(
                "Can't ask the root agent to flash: %s" % e) from e


def load_config(config):
    return KilnFlsunMcu(config)
