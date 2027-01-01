#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""kiln-flsun-mcu: the FLSun mainboard's Klipper firmware (T1 / T1 Pro, V400).

    kiln-flsun-mcu status         versions, backups, what boot would do
    kiln-flsun-mcu backup         read the whole mainboard flash (~12 min)
    kiln-flsun-mcu flash [--yes]  flash the firmware this system ships
    kiln-flsun-mcu flash-stock [--yes] [--backup DIR]
                               put FLSun's stock firmware back, from
                               this printer's own backup
    kiln-flsun-mcu boot           at start-up, before Klipper (Kiln OS)
    kiln-flsun-mcu install-emmc   copy this tool and the backups onto the
                               stock system on the eMMC (Kiln OS)
    kiln-flsun-mcu import-emmc    take the stock-firmware backups that
                               deltakit-klipper made on the eMMC (Kiln OS)
    kiln-flsun-mcu import FILE|FOLDER
                               take backups from the USB installer's
                               settings backup (flsun-settings-*.tar.gz:
                               DeltaKit's mcu_backup) or from a backup
                               folder (deltakit-klipper's, copied off)
    kiln-flsun-mcu restore-check  for kiln-flsun-factory: exit 0 FLSun's
                               firmware runs, 10 it can go back, 11 no
                               stock backup, 12 the board doesn't answer,
                               13 a mainboard this tool doesn't flash

The same file runs on Kiln OS (from the microSD) and, after install-emmc,
on the stock/DeltaKit system on the eMMC, so the stock firmware can go back
even when the card is out: there it is /usr/local/bin/kiln-t1-mcu. Kiln
OS called it kiln-t1-mcu before it served the V400 too; that name stays
as a link, and the eMMC copy keeps it.

The T1 Pro has FLSun's MKS Robin Nano bootloader (firmware at 0x08007000);
its bootloader installs Robin_nano35.bin from the mainboard's own microSD at
a full power cycle, so a flash is a file written to that card plus a power
cycle.

The regular T1 has no bootloader. A flash of it was never tested, so this
tool never writes to it: only a board known to have the bootloader is
flashed (by FLSun's firmware version, a backup of the board, or its first
28 KB read once). Any other keeps the firmware it has.

Every flash needs a backup of this printer's flash first: FLSun's firmware
is not shipped, so the backup is the only way back.

When the mainboard's card doesn't answer over SPI (some cards don't, and
the V400's slot has been unreliable), the converted Robin_nano35.bin is put
where Fluidd and Mainsail can download it (BY_HAND_DIR: config/
mainboard-firmware/): copied to the card on a computer, the bootloader
installs it at the next power cycle just the same.

The FLSUN V400 (Speeder Pad) has the T1 Pro's mainboard layout and the
same stock firmware, and runs this tool too: /data/ad5x/t1-mcu.conf names
its mainboard's port (DEVICE=) and EMMC=no. Its eMMC is never written, and
under Kiln OS mmcblk0 is the microSD card: the eMMC commands run only where
mmcblk0 is an eMMC (/sys/block/mmcblk0/device/type MMC).

Standard library only, Python 3.7 (the eMMC system's python3).
"""

import datetime
import glob
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.realpath(__file__))
TOOLS = os.path.join(HERE, "tools")
FIRMWARE_DIR = os.path.join(HERE, "mcu", "firmware")
DEVICE = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"
MOONRAKER = "http://127.0.0.1:7125"

FLASH_BASE = 0x08000000
FLASH_SIZE = 0x80000
APP_START = 0x7000
PAGE = 0x800
FULL = "mcu_flash_full_512k.bin"
# FLSun's MKS Robin Nano bootloader as found on the T1 Pro (deltakit-klipper)
STOCK_BOOTLOADER_SHA256 = \
    "3142e1847cf4bfa70cdd73af831b047f9f8056b28ac19ea337dccc27379d7f11"
# FLSun's stock firmware versions: T1 Pro (and S1) / regular T1 (and S1 Pro)
STOCK_PRO = "v0.10.0-439-gdfa5afdf"
STOCK_T1 = "v1.0.6.3"
STOCK_VERSIONS = (STOCK_PRO, STOCK_T1)
# What the board's kind takes to read: the bootloader and the first vectors
# of the firmware after it
BOARD_READ = APP_START + 0x100
CARD_NAME = "Robin_nano35.bin"

ON_KILN = os.path.exists("/etc/kiln-version")
# The name in messages: the eMMC copy keeps the earlier one
NAME = "kiln-flsun-mcu" if ON_KILN else "kiln-t1-mcu"
if ON_KILN:
    DATA = "/kiln"                       # the card's FAT partition
    BACKUP_ROOT = "/kiln/mcu-backup"
    STATE_FILE = "/data/ad5x/t1-mcu.json"
    CONF_FILE = "/data/ad5x/t1-mcu.conf"
    LOG_FILE = "/kiln/mcu.log"
else:
    DATA = HERE
    BACKUP_ROOT = os.path.join(HERE, "backups")
    STATE_FILE = os.path.join(HERE, "state.json")
    CONF_FILE = None
    LOG_FILE = os.path.join(HERE, "mcu.log")

# Kiln OS: the accelerometer's config only on firmware that speaks its
# protocol (flsunt1.cfg includes /run/kiln/t1-mcu.cfg)
FEATURES_LINK = "/run/kiln/t1-mcu.cfg"
FEATURES_DIR = "/usr/share/kiln/klipper/flsunt1"
# By hand: the converted firmware for a computer to put on the card
# (KILN_MCU_BY_HAND_DIR: elsewhere; kiln-flsun-factory puts it on the USB
# stick, as the eMMC with printer_data is about to be erased)
BY_HAND_DIR = (os.environ.get("KILN_MCU_BY_HAND_DIR")
               or ("/home/klipper/printer_data/config/mainboard-firmware"
                   if ON_KILN else os.path.join(HERE, "by-hand")))

EMMC_DEV = "/dev/mmcblk0p6"
EMMC_MNT = "/mnt/kiln-emmc"
EMMC_DIR = "/opt/kiln-t1-mcu"           # on the eMMC system
EMMC_BIN = "/usr/local/bin/kiln-t1-mcu"
EMMC_DELTAKIT_BACKUPS = "/home/pi/printer_data/config/mcu_backup"


class Stop(Exception):
    pass


# --- Output -----------------------------------------------------------------

def log(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def say(msg=""):
    print(msg, flush=True)
    if msg:
        log(msg)


def ask(question, yes):
    if yes:
        return True
    if not sys.stdin.isatty():
        raise Stop("%s: needs an answer; run it in a terminal or with --yes"
                   % question)
    try:
        answer = input("%s [y/N] " % question).strip().lower()
    except EOFError:
        answer = ""
    return answer in ("y", "yes")


# --- Settings and state -----------------------------------------------------

def setting(name, default):
    """KEY=word from /data/ad5x/t1-mcu.conf (Kiln OS only)."""
    if not CONF_FILE:
        return default
    try:
        with open(CONF_FILE) as f:
            for line in f:
                key, _, value = line.strip().partition("=")
                if key.strip() == name:
                    return value.strip().strip('"') or default
    except OSError:
        pass
    return default


# The mainboard's serial port; the V400 sets DEVICE in t1-mcu.conf (its
# CH341 has no serial number: by USB id, unique while it is the only one)
DEVICE = setting("DEVICE", DEVICE)


def emmc_available():
    """FLSun's eMMC system can be mounted: EMMC=no is not set, mmcblk0
    is an eMMC, not the microSD card Kiln OS runs from (V400), and its p6
    is still FLSun's "rootfs" (after kiln-emmc-install on the T1 it is
    Kiln's slot B, "rootfs_b", and FLSun's system is gone)."""
    if setting("EMMC", "yes") == "no":
        return False
    disk = os.path.basename(EMMC_DEV)[:7]
    part = os.path.basename(EMMC_DEV)
    try:
        with open("/sys/block/%s/device/type" % disk) as f:
            if f.read().strip() != "MMC":
                return False
        with open("/sys/class/block/%s/uevent" % part) as f:
            return "PARTNAME=rootfs\n" in f.read()
    except OSError:
        return False


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)    # Klipper ([kiln_flsun_mcu], user klipper) reads it
    os.rename(tmp, STATE_FILE)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --- Klipper: where it is, stop and start -----------------------------------

def klipper_env():
    """(klipper dir, python) for the serial tools."""
    if ON_KILN:
        return "/usr/lib/klipper", sys.executable
    # eMMC: our own copy of Kiln's Klipper tree (install-emmc), run by the
    # Python environment that is there (DeltaKit's, else FLSun's)
    own = os.path.join(HERE, "klipper")
    for py in ("/home/pi/klippy-env-upstream/bin/python",
               "/home/pi/klippy-env/bin/python"):
        if os.path.exists(py):
            return own, py
    raise Stop("No Klipper Python environment found on this system")


def moonraker(path, data=None, timeout=5):
    req = urllib.request.Request(MOONRAKER + path, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)["result"]


def print_state():
    try:
        q = moonraker("/printer/objects/query?print_stats=state")
        return q["status"]["print_stats"]["state"]
    except Exception:
        return None


def klipper_service(action):
    if os.path.exists("/etc/init.d/S61klipper"):
        cmd = ["/etc/init.d/S61klipper", action]
    else:
        cmd = ["systemctl", action, "klipper"]
    subprocess.call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def klipper_running():
    out = subprocess.run(["ps", "-eo", "args"] if not ON_KILN else ["ps"],
                         stdout=subprocess.PIPE, check=False,
                         universal_newlines=True).stdout
    return any("klippy.py" in line for line in out.splitlines())


class KlipperStopped:
    """Klipper holds the mainboard's port: stop it (never during a print)."""

    def __init__(self, restart=True):
        self.restart = restart
        self.was_running = False

    def __enter__(self):
        if print_state() in ("printing", "paused"):
            raise Stop("A print is running; wait until it has finished.")
        self.was_running = klipper_running()
        if self.was_running:
            klipper_service("stop")
            for _ in range(20):
                if not klipper_running():
                    break
                time.sleep(0.5)
            time.sleep(1)
        return self

    def __exit__(self, *exc):
        if self.was_running and self.restart:
            klipper_service("start")
        return False


def run_tool(args, timeout=None, capture=False, tee=False):
    """tee: shows the output as it comes and returns it too."""
    kdir, py = klipper_env()
    env = dict(os.environ, KLIPPER_DIR=kdir)
    if tee:
        env["PYTHONUNBUFFERED"] = "1"
        p = subprocess.Popen([py] + args, cwd=kdir, env=env,
                             stdout=subprocess.PIPE)
        timer = threading.Timer(timeout, p.kill) if timeout else None
        if timer:
            timer.start()
        out = bytearray()
        try:
            # byte by byte: the tool's "Connecting...." lines end late
            for b in iter(lambda: p.stdout.read(1), b""):
                out += b
                sys.stdout.buffer.write(b)
                sys.stdout.buffer.flush()
            p.wait()
        finally:
            if timer:
                timer.cancel()
        return p.returncode, out.decode("utf-8", "replace")
    p = subprocess.run([py] + args, cwd=kdir, env=env, timeout=timeout,
                       stdout=subprocess.PIPE if capture else None,
                       check=False, universal_newlines=True)
    return p.returncode, (p.stdout or "")


def link(*args, timeout=None, capture=False):
    kdir, _ = klipper_env()
    return run_tool([os.path.join(TOOLS, "mcu_link.py"),
                     os.path.join(kdir, "klippy"), DEVICE] + list(args),
                    timeout=timeout, capture=capture)


# --- The firmware on the board and the one shipped ---------------------------

def shipped():
    with open(os.path.join(FIRMWARE_DIR, "klipper.dict")) as f:
        version = json.load(f)["version"]
    sums = {}
    with open(os.path.join(FIRMWARE_DIR, "SHA256SUMS")) as f:
        for line in f:
            if line.strip():
                digest, name = line.split(None, 1)
                sums[name.strip().lstrip("*")] = digest
    for name in ("klipper.bin", "klipper.dict"):
        if sha256_file(os.path.join(FIRMWARE_DIR, name)) != sums.get(name):
            raise Stop("The shipped firmware's %s fails its checksum" % name)
    return version


def board_version():
    """The mainboard's firmware version: from Klipper while it runs, else by
    asking the board (Klipper must be stopped for that)."""
    try:
        q = moonraker("/printer/objects/query?mcu=mcu_version")
        v = q["status"]["mcu"]["mcu_version"]
        if v:
            return v
    # No Moonraker, or Klipper has no MCU yet: ask the MCU below
    except Exception:  # noqa: S110
        pass
    if klipper_running():
        return None
    # No port, nothing to ask: identify would wait out its 30 s for nothing
    if not os.path.exists(DEVICE):
        return None
    try:
        rc, out = link("identify", timeout=30, capture=True)
    except subprocess.TimeoutExpired:
        return None
    if rc != 0:
        return None
    try:
        return json.loads(out.strip().splitlines()[-1])["version"]
    except (ValueError, IndexError, KeyError):
        return None


def is_stock(version):
    return bool(version) and version.startswith(STOCK_VERSIONS)


def layout_of(dump):
    """pro (Robin Nano bootloader), t1 (no bootloader) or unknown, from a
    full dump or its first BOARD_READ bytes."""
    if len(dump) < BOARD_READ:
        return "unknown"
    boot = dump[:APP_START]
    if sha256_bytes(boot) == STOCK_BOOTLOADER_SHA256:
        return "pro"
    # regular T1, flashed by deltakit-klipper: a jump shim in page 0, then
    # erased up to the firmware at 0x08007000
    if boot[PAGE:] == b"\xff" * (APP_START - PAGE) and boot[:4] != b"\xff" * 4:
        return "t1"
    # regular T1, stock: FLSun's own firmware from 0x08000000, nothing above
    # 26 KB (0x08006800)
    if dump[0x6800:] == b"\xff" * (len(dump) - 0x6800):
        return "t1"
    # another build of the bootloader: code below 0x08007000 that starts
    # there, and firmware at 0x08007000 that starts after it
    if _starts_in(dump, 0, FLASH_BASE, FLASH_BASE + APP_START) and _starts_in(
            dump, APP_START, FLASH_BASE + APP_START, FLASH_BASE + FLASH_SIZE):
        return "pro"
    return "unknown"


def _starts_in(dump, offset, low, high):
    """A vector table at offset: stack in RAM, reset handler in low..high."""
    sp = int.from_bytes(dump[offset:offset + 4], "little")
    reset = int.from_bytes(dump[offset + 4:offset + 8], "little") & ~1
    return 0x20000000 < sp <= 0x20010000 and low <= reset < high


def board_kind(version, read=True):
    """pro, t1 or unknown: the mainboard, by FLSun's firmware version, by
    what an earlier start found, by a backup of it, or (read) by its first
    BOARD_READ bytes, read once (under a minute, Klipper stopped)."""
    if version and version.startswith(STOCK_PRO):
        return "pro"
    if version and version.startswith(STOCK_T1):
        return "t1"
    kind = load_state().get("board")
    if kind in ("pro", "t1"):
        return kind
    for d, _ in reversed(backups()):
        try:
            kind = layout_of(Path(os.path.join(d, FULL)).read_bytes())
        except OSError:
            continue
        if kind in ("pro", "t1"):
            return save_board(kind)
    if not read or not os.path.exists(DEVICE):
        return "unknown"
    say("Reading the start of the mainboard's flash, to know the board...")
    tmp = tempfile.mkdtemp(prefix="kiln-mcu-board-")
    try:
        path = os.path.join(tmp, "start.bin")
        with KlipperStopped():
            rc, _ = link("read", path, hex(FLASH_BASE), hex(BOARD_READ),
                         timeout=300)
        kind = layout_of(Path(path).read_bytes()) if rc == 0 else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        kind = "unknown"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return save_board(kind)


def save_board(kind):
    log("mainboard: %s" % kind)
    if kind in ("pro", "t1"):
        state = load_state()
        state["board"] = kind
        save_state(state)
    return kind


def require_bootloader(version):
    """Stop unless the mainboard has FLSun's bootloader (T1 Pro, V400)."""
    kind = board_kind(version)
    if kind == "t1":
        raise Stop("This is a regular T1's mainboard: it has no bootloader, "
                   "and Kiln OS doesn't flash it (never tested). Nothing was "
                   "changed; the board keeps its firmware.")
    if kind != "pro":
        raise Stop("This mainboard's bootloader wasn't recognised, so it is "
                   "not flashed. Nothing was changed.")


def set_features(version):
    """Link /run/kiln/t1-mcu.cfg for the firmware on the board (Kiln OS)."""
    if not ON_KILN or not version:
        return
    name = "t1-mcu-stock.cfg" if is_stock(version) else "t1-mcu-kiln.cfg"
    target = os.path.join(FEATURES_DIR, name)
    if not os.path.exists(target):
        return          # a printer without them (V400: no mainboard ADXL345)
    if os.path.realpath(FEATURES_LINK) == target:
        return
    os.makedirs(os.path.dirname(FEATURES_LINK), exist_ok=True)
    tmp = FEATURES_LINK + ".new"
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(target, tmp)
    os.rename(tmp, FEATURES_LINK)
    log("%s -> %s (mainboard on %s)" % (FEATURES_LINK, name, version))


# --- Backups -----------------------------------------------------------------

def backups():
    """[(dir, info)], oldest first."""
    found = []
    for d in sorted(glob.glob(os.path.join(BACKUP_ROOT, "*"))):
        try:
            with open(os.path.join(d, "info.json")) as f:
                found.append((d, json.load(f)))
        except (OSError, ValueError):
            continue
    return found


def check_backup(d):
    with open(os.path.join(d, "SHA256SUMS")) as f:
        for line in f:
            if not line.strip():
                continue
            digest, name = line.split(None, 1)
            name = name.strip().lstrip("*")
            if sha256_file(os.path.join(d, name)) != digest:
                raise Stop("Backup %s: %s fails its checksum" % (d, name))


def write_sums(d):
    names = sorted(n for n in os.listdir(d) if n != "SHA256SUMS")
    with open(os.path.join(d, "SHA256SUMS"), "w") as f:
        for n in names:
            f.write("%s  %s\n" % (sha256_file(os.path.join(d, n)), n))


def finish_backup(d, version, source):
    with open(os.path.join(d, FULL), "rb") as f:
        dump = f.read()
    if len(dump) != FLASH_SIZE:
        raise Stop("The flash dump is %d bytes, not %d"
                   % (len(dump), FLASH_SIZE))
    layout = layout_of(dump)
    app_name = None
    if layout == "pro":
        app_name = "mcu_app_%s.bin" % version
        made = glob.glob(os.path.join(d, "mcu_app_*.bin"))
        if made:
            # deltakit-klipper cut it already: keep its file
            app_name = os.path.basename(made[0])
            made = None
        app = dump[APP_START:].rstrip(b"\xff")
        app += b"\xff" * (-len(app) % 4)
        sp = int.from_bytes(app[0:4], "little")
        reset = int.from_bytes(app[4:8], "little") & ~1
        if not (0x20000000 < sp <= 0x20010000
                and FLASH_BASE + APP_START <= reset < FLASH_BASE + FLASH_SIZE):
            raise Stop("The firmware part of the dump doesn't look like "
                       "firmware; the backup is kept but can't be flashed")
        if made is not None:
            with open(os.path.join(d, app_name), "wb") as f:
                f.write(app)
        with open(os.path.join(d, "mcu_bootloader.bin"), "wb") as f:
            f.write(dump[:APP_START])
    info = {"version": version, "layout": layout, "source": source,
            "app": app_name,
            "taken": datetime.datetime.now().isoformat(timespec="seconds"),
            "stock": is_stock(version)}
    with open(os.path.join(d, "info.json"), "w") as f:
        json.dump(info, f, indent=1, sort_keys=True)
    write_sums(d)
    return info


def cmd_backup(args):
    with KlipperStopped():
        version = board_version()
        if not version:
            raise Stop("The mainboard doesn't answer on %s" % DEVICE)
        d = os.path.join(BACKUP_ROOT, time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(d)
        say("Reading the mainboard's flash (%s), about 12 minutes..." % version)
        parts = ((FULL, FLASH_BASE, FLASH_SIZE),
                 ("mcu_optionbytes.bin", 0x1FFFF800, 0x10),
                 ("mcu_id.bin", 0x1FFFF7E0, 0x14))
        for name, start, length in parts:
            rc, _ = link("read", os.path.join(d, name), hex(start), hex(length))
            if rc != 0:
                shutil.rmtree(d, ignore_errors=True)
                raise Stop("Reading %s failed; nothing was changed" % name)
    info = finish_backup(d, version, "kiln-t1-mcu")
    say("Backup %s: %s firmware %s" % (d, info["layout"], version))
    if ON_KILN and emmc_available():
        emmc_install(quiet=True)
    return d


def stock_backup(chosen=None):
    if chosen:
        d = os.path.abspath(chosen)
        with open(os.path.join(d, "info.json")) as f:
            info = json.load(f)
    else:
        found = [(d, i) for d, i in backups() if i.get("stock")]
        if not found:
            raise Stop("No backup of FLSun's stock firmware on this system "
                       "(%s). Without one the stock firmware can't go back." %
                       BACKUP_ROOT)
        d, info = found[-1]
    check_backup(d)
    return d, info


# --- Flashing ----------------------------------------------------------------

# spi_flash's messages when the mainboard can't use its card
CARD_ERRORS = ("Failed to Initialize SD Card", "FR_NOT_READY", "FR_DISK_ERR",
               "FR_NO_FILESYSTEM")


def card_write():
    """False with CARD_WRITE=no in t1-mcu.conf: the mainboard's card can't
    be written over its serial link (the FLSUN V400: its slot is wired for
    SDIO, which Klipper's spi_flash can't drive), so a flash only prepares
    the file for a computer to copy to the card."""
    return setting("CARD_WRITE", "yes") != "no"


def not_written():
    """Why the firmware is waiting to be copied by hand."""
    if card_write():
        return ("The mainboard's card didn't answer, so nothing was written "
                "to it")
    return ("Kiln OS can't write this printer's mainboard card, so the "
            "firmware is ready to copy to it")


def by_hand(work):
    """The converted firmware where a computer can fetch it; returns its
    path, or None when there is none."""
    conv = os.path.join(work, CARD_NAME)
    if not os.path.isfile(conv) or os.path.getsize(conv) == 0:
        return None
    os.makedirs(BY_HAND_DIR, exist_ok=True)
    dest = os.path.join(BY_HAND_DIR, CARD_NAME)
    shutil.copyfile(conv, dest + ".tmp")
    os.rename(dest + ".tmp", dest)
    with open(os.path.join(BY_HAND_DIR, "README.txt"), "w") as f:
        f.write("%s.\n\n" % not_written() +
                "1. Switch the printer off and take the card out of the "
                "MAINBOARD's slot.\n"
                "2. On a computer, copy %s to the card's top folder (FAT32, "
                "32 GB or less; a card that works in a computer).\n"
                "3. Put the card back in the mainboard and switch the printer "
                "on: the bootloader installs it and renames it %s.\n"
                "sha256: %s\n" % (CARD_NAME, CARD_NAME.upper()[:-4] + ".CUR",
                                   sha256_file(dest)))
    os.chmod(BY_HAND_DIR, 0o755)
    for name in os.listdir(BY_HAND_DIR):
        os.chmod(os.path.join(BY_HAND_DIR, name), 0o644)
    if ON_KILN:
        subprocess.call(["chown", "-R", "klipper:klipper", BY_HAND_DIR])
    return dest


def clear_by_hand():
    shutil.rmtree(BY_HAND_DIR, ignore_errors=True)


def card_flash(image, label, yes):
    """T1 Pro: image onto the mainboard's card as Robin_nano35.bin; the
    bootloader installs it at the next power-on. Returns None when written,
    or the by-hand file's path when the card didn't answer."""
    if card_write():
        question = ("Write %s to the mainboard's microSD card? It is "
                    "installed at the next power cycle." % label)
    else:
        question = ("Prepare %s for the mainboard's microSD card? You copy "
                    "it to the card on a computer." % label)
    if not ask(question, yes):
        raise Stop("Nothing was changed.")
    work = os.path.join(DATA, "mcu-work")
    os.makedirs(work, exist_ok=True)
    for old in glob.glob(os.path.join(work, "Robin_nano*.bin")):
        os.remove(old)
    work_bin = os.path.join(work, "klipper.bin")
    shutil.copyfile(image, work_bin)    # spi_flash writes the converted copy
    clear_by_hand()
    if not card_write():
        # Only the conversion spi_flash would do (the bootloader's format)
        rc, _ = run_tool([os.path.join("scripts", "update_mks_robin.py"),
                          work_bin, os.path.join(work, CARD_NAME)],
                         timeout=120)
        path = by_hand(work) if rc == 0 else None
        if not path:
            raise Stop("Converting the firmware failed (the board still runs "
                       "its old firmware)")
        log("card not writable here; by hand: %s" % path)
        return path
    with KlipperStopped():
        rc, out = run_tool([os.path.join(TOOLS, "t1_spi_flash.py"), DEVICE,
                            "flsun-t1-pro", work_bin], timeout=600,
                           tee=True)
    if rc == 0:
        return None
    if any(e in out for e in CARD_ERRORS):
        path = by_hand(work)
        if path:
            log("card didn't answer; by hand: %s" % path)
            return path
    raise Stop("Writing the card failed (the board still runs its old "
               "firmware)")


def adopt_stick_backups(version):
    """A backup of this very board on a USB stick (kiln-flsun-factory's
    kiln-factory/mcu-backup, then the USB installer's settings backups with
    DeltaKit's, newest first: those are large, so the search stops at the
    first match): taken in place of the 12-minute read when its chip ID
    (mcu_id.bin) is this board's and its firmware the one the board runs.
    Anything else is left where it is. Returns True when one was taken."""
    global BACKUP_ROOT
    sources = sorted(glob.glob("/mnt/usb/*/kiln-factory/mcu-backup"))
    sources += sorted(glob.glob(
        "/mnt/usb/*/kiln-usb-install/flsun-settings-*.tar.gz"),
        key=os.path.basename, reverse=True)
    if not sources:
        return False
    tmp = tempfile.mkdtemp(prefix="kiln-mcu-adopt-")
    try:
        with KlipperStopped():
            rc, _ = link("read", os.path.join(tmp, "board-id.bin"),
                         hex(0x1FFFF7E0), hex(0x14))
        if rc != 0:
            return False
        board_id = Path(os.path.join(tmp, "board-id.bin")).read_bytes()
        found = os.path.join(tmp, "found")
        os.makedirs(found)
        for src in sources:
            say("Looking for this mainboard's backup in %s..." % src)
            real, BACKUP_ROOT = BACKUP_ROOT, found
            try:
                import_from(src)
            except Stop as exc:
                log("adopt: %s skipped: %s" % (src, exc))
            finally:
                BACKUP_ROOT = real
            for d in sorted(glob.glob(os.path.join(found, "*"))):
                try:
                    same = (Path(os.path.join(d, "mcu_id.bin")).read_bytes()
                            == board_id)
                    with open(os.path.join(d, "info.json")) as f:
                        info = json.load(f)
                except (OSError, ValueError):
                    same = False
                dst = os.path.join(BACKUP_ROOT, os.path.basename(d))
                if (same and info.get("version") == version
                        and not os.path.exists(dst)):
                    os.makedirs(BACKUP_ROOT, exist_ok=True)
                    shutil.move(d, dst)
                    say("Backup of this mainboard found: %s (%s); no need to "
                        "read the mainboard" % (os.path.basename(dst), version))
                    return True
                shutil.rmtree(d, ignore_errors=True)
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_flash(args, target=None):
    yes = "--yes" in args
    version = shipped() if target is None else None
    if target is None:
        current = board_version()
        if current == version:
            say("The mainboard already runs %s." % version)
            return
        require_bootloader(current)
        if not backups() and current:
            adopt_stick_backups(current)
        if not backups():
            if not ask("There is no backup of the mainboard yet. Back it up "
                       "first (about 12 minutes)?", yes):
                raise Stop("Nothing was changed.")
            cmd_backup([])
        d, info = backups()[-1]
        if info["layout"] != "pro":
            raise Stop("The backup %s is not of a mainboard with FLSun's "
                       "bootloader; nothing was changed." % d)
        hand = card_flash(os.path.join(FIRMWARE_DIR, "klipper.bin"),
                          "firmware %s" % version, yes)
        state = load_state()
        state.update(pending=version, pending_since=time.time(),
                     by_hand=hand)
    else:
        d, info = stock_backup(target)
        if info["layout"] != "pro":
            raise Stop("The backup %s is of a regular T1's mainboard, which "
                       "Kiln OS doesn't flash; nothing was changed." % d)
        require_bootloader(board_version())
        hand = card_flash(os.path.join(d, info["app"]),
                          "FLSun's stock firmware %s (backup %s)" %
                          (info["version"], os.path.basename(d)), yes)
        state = load_state()
        state.update(pending=info["version"], pending_since=time.time(),
                     by_hand=hand)
    save_state(state)       # with "board", which board_kind may have added
    if state.get("by_hand") and os.environ.get("KILN_MCU_POWER_CYCLE_LATER"):
        say("%s: %s goes to the top folder of the mainboard's microSD card "
            "(on a computer) later." % (not_written(), state["by_hand"]))
        return
    if state.get("by_hand"):
        say("%s. Copy %s (Fluidd/Mainsail: Configuration, mainboard-firmware)"
            " to the top folder of the mainboard's microSD card on a "
            "computer, put the card back, then switch the printer OFF, wait "
            "10 seconds and switch it ON." % (not_written(), state["by_hand"]))
        return
    if os.environ.get("KILN_MCU_POWER_CYCLE_LATER"):
        # kiln-flsun-factory write: the eMMC is written first, and it says
        # when to switch off
        say("Done: the mainboard installs it at its next power-on.")
        return
    say("Done. Now switch the printer OFF, wait 10 seconds and switch it ON: "
        "the mainboard installs the new firmware while it starts.")


def cmd_flash_stock(args):
    chosen = None
    if "--backup" in args:
        chosen = args[args.index("--backup") + 1]
    cmd_flash(args, target=chosen or "")


# --- Status and boot ---------------------------------------------------------

def pending_check(state, current):
    want = state.get("pending")
    if not want:
        return None
    if current == want:
        say("The mainboard now runs %s." % want)
        state.pop("pending", None)
        state.pop("pending_since", None)
        if state.pop("by_hand", None):
            clear_by_hand()
        save_state(state)
        return None
    return want


def cmd_status(args):
    current = board_version()
    state = load_state()
    want = pending_check(state, current) if current else state.get("pending")
    say("System:      %s" % ("Kiln OS (microSD)" if ON_KILN
                             else "eMMC (stock/DeltaKit)"))
    say("Mainboard:   %s%s" % (current or "unknown (Klipper not ready; "
                               "it is asked directly when Klipper is stopped)",
                               " (FLSun stock)" if is_stock(current) else ""))
    try:
        say("Shipped:     %s" % shipped())
    except (OSError, Stop) as exc:
        say("Shipped:     none (%s)" % exc)
    if want and state.get("by_hand"):
        say("Pending:     %s by hand: copy %s to the mainboard's card, then "
            "power-cycle the printer" % (want, state["by_hand"]))
    elif want:
        say("Pending:     %s on the mainboard's card: power-cycle the printer"
            % want)
    if ON_KILN:
        say("Autoflash:   %s (%s: AUTOFLASH=yes|ask|no)" %
            (setting("AUTOFLASH", "ask"), CONF_FILE))
    found = backups()
    say("Backups:     %d in %s" % (len(found), BACKUP_ROOT))
    for d, info in found:
        say("  %s  %s  %s%s" % (os.path.basename(d), info.get("layout"),
                                info.get("version"),
                                "  (stock)" if info.get("stock") else ""))
    if board_kind(current, read=False) == "t1":
        say("Board:       a regular T1's, not supported: Kiln OS doesn't "
            "flash it")
    if ON_KILN:
        say("eMMC tool:   %s" % emmc_status())


def cmd_boot(args):
    """Before Klipper starts: links the accelerometer config for the
    firmware on the board. AUTOFLASH=yes then flashes a T1 Pro whose
    firmware differs (backing it up first if there is no backup, ~12 min);
    ask and no leave it ([kiln_flsun_mcu] in Klipper offers the flash on
    screen with ask)."""
    mode = setting("AUTOFLASH", "ask")
    state = load_state()
    # after a power cycle with new firmware on its card the bootloader is
    # still writing it when Linux gets here: give the board time to answer
    current = None
    for _ in range(8):
        current = board_version()
        if current:
            break
        time.sleep(5)
    if not current:
        if os.path.exists(DEVICE):
            log("boot: the mainboard didn't answer")
        else:
            log("boot: no %s (DEVICE= in %s)" % (DEVICE, CONF_FILE))
        return
    set_features(current)
    if mode == "no":
        return
    if pending_check(state, current):
        say(NAME + ": the new mainboard firmware waits on its card: "
            "power-cycle the printer")
        return
    version = shipped()
    if current == version:
        log("boot: mainboard on %s" % current)
        return
    kind = board_kind(current)
    if kind != "pro":
        # [kiln_flsun_mcu] offers nothing either (it reads the same state)
        log("boot: mainboard %s on %s: not flashed by Kiln OS"
            % (kind, current))
        return
    if mode != "yes":
        say("%s: the mainboard runs %s, this system ships %s; run "
            "'%s flash' (or set AUTOFLASH=yes)"
            % (NAME, current, version, NAME))
        return
    cmd_flash(["--yes"])


# --- The eMMC system ------------------------------------------------------

def emmc_mount(rw):
    if not emmc_available():
        raise Stop("No FLSun eMMC system to use on this printer")
    os.makedirs(EMMC_MNT, exist_ok=True)
    if os.path.ismount(EMMC_MNT):
        subprocess.call(["umount", EMMC_MNT])
    if subprocess.call(["mount", "-o", "rw" if rw else "ro", EMMC_DEV,
                        EMMC_MNT]) != 0:
        raise Stop("Can't mount the eMMC system (%s)" % EMMC_DEV)
    if not (os.path.exists(EMMC_MNT + "/etc/debian_version")
            and os.path.isdir(EMMC_MNT + "/home/pi")):
        subprocess.call(["umount", EMMC_MNT])
        raise Stop("%s doesn't look like FLSun's system" % EMMC_DEV)


def emmc_umount():
    subprocess.call(["sync"])
    subprocess.call(["umount", EMMC_MNT])


def emmc_status():
    try:
        emmc_mount(False)
    except Stop as exc:
        return str(exc)
    try:
        dst = EMMC_MNT + EMMC_DIR
        if not os.path.exists(dst + "/kiln_t1_mcu.py"):
            return "not installed (%s install-emmc)" % NAME
        n = len(glob.glob(dst + "/backups/*/info.json"))
        return "%s, %d backup(s)" % (EMMC_BIN, n)
    finally:
        emmc_umount()


def emmc_install(quiet=False):
    """This tool, its Klipper tree and every backup onto the eMMC system."""
    if not ON_KILN:
        raise Stop("install-emmc runs on Kiln OS")
    emmc_mount(True)
    try:
        dst = EMMC_MNT + EMMC_DIR
        tmp = dst + ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.so")
        shutil.copytree(HERE, tmp, ignore=ignore)
        # Kiln's Klipper tree; the eMMC's gcc builds chelper and fatfs there
        # (the .so files built for Kiln OS don't fit its older C library)
        kl = os.path.join(tmp, "klipper")
        for part in ("klippy", "scripts", "lib/fatfs"):
            src = os.path.join("/usr/lib/klipper", part)
            if not os.path.isdir(src):
                raise Stop("Kiln's Klipper has no %s; can't install" % src)
            shutil.copytree(src, os.path.join(kl, part), ignore=ignore)
        if os.path.isdir(BACKUP_ROOT):
            shutil.copytree(BACKUP_ROOT, os.path.join(tmp, "backups"))
        old = dst + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(dst):
            # keep its log and state
            for keep in ("mcu.log", "state.json"):
                if os.path.exists(os.path.join(dst, keep)):
                    shutil.copy2(os.path.join(dst, keep), tmp)
            os.rename(dst, old)
        os.rename(tmp, dst)
        shutil.rmtree(old, ignore_errors=True)
        subprocess.call(["chown", "-R", "0:0", dst])
        binpath = EMMC_MNT + EMMC_BIN
        os.makedirs(os.path.dirname(binpath), exist_ok=True)
        with open(binpath, "w") as f:
            f.write("#!/bin/sh\n# Kiln OS's T1 mainboard tool (kiln-t1-mcu "
                    "install-emmc)\nexec python3 %s/kiln_t1_mcu.py \"$@\"\n"
                    % EMMC_DIR)
        os.chmod(binpath, 0o755)
        n = len(glob.glob(dst + "/backups/*/info.json"))
    finally:
        emmc_umount()
    if not quiet:
        say("Installed on the eMMC system: %s (%d backup(s)). There, as root: "
            "kiln-t1-mcu flash-stock" % (EMMC_BIN, n))


def import_dirs(dirs, source, strip=""):
    """deltakit-klipper's backup folders (mcu_update.py: the full dump and
    the firmware part) into BACKUP_ROOT; returns how many were new."""
    def digest(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 16), b""):
                h.update(block)
        return h.hexdigest()

    # the same dump under another name (a Kiln OS backup saved to a stick
    # and read back, a settings backup taken twice) is not new
    have = set()
    for old in glob.glob(os.path.join(BACKUP_ROOT, "*", FULL)):
        try:
            have.add(digest(old))
        except OSError:
            pass
    added = 0
    for d in dirs:
        full = os.path.join(d, FULL)
        apps = glob.glob(os.path.join(d, "mcu_app_*.bin"))
        if not os.path.exists(full):
            continue
        sha = digest(full)
        if sha in have:
            continue
        version = (os.path.basename(apps[0])[8:-4] if apps
                   else "unknown")
        try:
            # a Kiln OS backup read back: its own record of the version
            with open(os.path.join(d, "info.json")) as f:
                version = json.load(f).get("version") or version
        except (OSError, ValueError):
            pass
        name = os.path.basename(d)
        if not name.startswith("deltakit-"):
            name = "deltakit-" + name
        dst = os.path.join(BACKUP_ROOT, name)
        if os.path.exists(dst):
            continue
        have.add(sha)
        os.makedirs(dst)
        for name in os.listdir(d):
            if name.endswith(".bin") or name.endswith(".json"):
                shutil.copy2(os.path.join(d, name), dst)
        try:
            info = finish_backup(dst, version,
                                 "%s %s" % (source, d[len(strip):]))
        except Stop:
            shutil.rmtree(dst, ignore_errors=True)
            raise
        say("Imported %s: %s %s" % (os.path.basename(dst), info["layout"],
                                    version))
        added += 1
    return added


def cmd_import_emmc(args):
    """deltakit-klipper's backups (mcu_update.py) from the eMMC."""
    emmc_mount(False)
    try:
        added = import_dirs(sorted(glob.glob(EMMC_MNT + EMMC_DELTAKIT_BACKUPS
                                             + "/*")),
                            "deltakit-klipper", strip=EMMC_MNT)
    finally:
        emmc_umount()
    if not added:
        say("No new deltakit-klipper backups on the eMMC.")
    else:
        emmc_install(quiet=True)


def import_from(path):
    """Backups from PATH: the USB installer's settings backup
    (flsun-settings-*.tar.gz: DeltaKit's printer_data/config/mcu_backup),
    one backup folder, or a folder of them. Returns how many were new."""
    path = os.path.abspath(path)
    if os.path.isfile(path):
        if not path.endswith(".tar.gz"):
            raise Stop("%s is not a settings backup (.tar.gz)" % path)
        want = EMMC_DELTAKIT_BACKUPS.lstrip("/") + "/"
        tmp = tempfile.mkdtemp(prefix="kiln-mcu-import-")
        try:
            # one pass through the archive (it is large), only the backups'
            # files out; Python's tarfile: Kiln OS's busybox tar has no -z
            found = 0
            try:
                with tarfile.open(path, "r:gz") as tar:
                    for m in tar:
                        n = m.name
                        if not (m.isfile() and n.startswith(want)
                                and n.endswith((".bin", ".json"))
                                and n.count("/") == want.count("/") + 1
                                and ".." not in n.split("/")):
                            continue
                        dst = os.path.join(tmp, n)
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        with tar.extractfile(m) as src, open(dst, "wb") as out:
                            shutil.copyfileobj(src, out)
                        found += 1
            except (OSError, tarfile.TarError, EOFError) as exc:
                raise Stop("%s can't be read: %s" % (path, exc)) from exc
            if not found:
                return 0
            return import_dirs(sorted(glob.glob(os.path.join(tmp, want, "*"))),
                               "settings backup " + os.path.basename(path),
                               strip=tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if not os.path.isdir(path):
        raise Stop("%s: no such file or folder" % path)
    if os.path.exists(os.path.join(path, FULL)):
        return import_dirs([path], "folder")
    return import_dirs(sorted(glob.glob(os.path.join(path, "*"))), "folder")


def cmd_restore_check(args):
    """For kiln-flsun-factory: can FLSun's firmware go back on the mainboard
    before FLSun's system does? Exit status: 0 the board runs FLSun's
    firmware already, 10 it doesn't and a stock backup is here (flash-stock
    puts it back), 11 it doesn't and there is no stock backup, 12 the board
    doesn't answer, 13 it doesn't and it is a mainboard this tool doesn't
    flash (a regular T1)."""
    current = board_version()
    if not current:
        say("Mainboard: no answer (Klipper not ready, or the board is off)")
        return 12
    if is_stock(current):
        say("Mainboard: FLSun's firmware %s" % current)
        return 0
    if board_kind(current) != "pro":
        say("Mainboard: %s, on a board without FLSun's bootloader (a regular "
            "T1), which Kiln OS doesn't flash" % current)
        return 13
    found = [(d, i) for d, i in backups() if i.get("stock")]
    if not found:
        say("Mainboard: %s; no backup of FLSun's firmware in %s"
            % (current, BACKUP_ROOT))
        return 11
    d, info = found[-1]
    say("Mainboard: %s; FLSun's firmware %s can go back (backup %s, %s)"
        % (current, info["version"], os.path.basename(d), info["layout"]))
    return 10


def cmd_import(args):
    if len(args) != 1:
        raise Stop("usage: %s import FILE|FOLDER" % NAME)
    n = import_from(args[0])
    say("%d new backup(s) imported into %s." % (n, BACKUP_ROOT) if n else
        "No new backups in %s." % args[0])
    if n and ON_KILN and emmc_available():
        emmc_install(quiet=True)


def main(argv):
    cmds = {"status": cmd_status, "backup": cmd_backup, "flash": cmd_flash,
            "flash-stock": cmd_flash_stock, "boot": cmd_boot,
            "install-emmc": lambda a: emmc_install(),
            "import-emmc": cmd_import_emmc, "import": cmd_import,
            "restore-check": cmd_restore_check}
    if not argv or argv[0] not in cmds:
        print(__doc__.split("\n\n")[0] + "\n\n" + __doc__.split("\n\n")[1])
        return 2
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)   # quiet under | head
    if os.geteuid() != 0:
        print("Run it as root.")
        return 1
    try:
        rc = cmds[argv[0]](argv[1:])
    except Stop as exc:
        say("%s: %s" % (NAME, exc))
        return 1
    # restore-check answers with its exit status
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
