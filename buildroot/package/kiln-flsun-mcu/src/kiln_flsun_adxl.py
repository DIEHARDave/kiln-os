#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""kiln-flsun-adxl: the FLSUN V400's accelerometer board (ADXL345 on its own
USB Klipper board) and its Klipper firmware.

    kiln-flsun-adxl status [--json]  the board, its firmware, what boot does
    kiln-flsun-adxl boot             before Klipper starts: status, and the
                                     board's Klipper config when its firmware
                                     is the one Kiln OS ships, else none
    kiln-flsun-adxl flash [--yes]    Kiln OS's firmware onto the board, then
                                     its config (Klipper must restart)
    kiln-flsun-adxl rollback [--yes] FLSun's firmware back, from the backup
    kiln-flsun-adxl hotplug add|remove
                                     udev (66-kiln-adxl.rules): the board
                                     plugged in or out while Kiln runs

The board is a GD32-type STM32F103 clone (Cortex-M4, 128 KB flash, 32 KB
RAM) with read protection on and no bootloader: FLSun's Klipper v0.10 starts
at 0x08000000. Klipper needs the same version on every MCU, so Kiln OS's
Klipper can't use the board until it runs Kiln's firmware. The flash goes
over the board's own USB link with Klipper's debug_read/debug_write, while
FLSun's firmware runs (as on the regular T1, mcu/t1_flash.py):

1. Backup: the whole 128 KB to /data/kiln-mcu-backup/adxl-<UID>/ (30 s).
2. Kiln's image is written at 0x08007000 and read back (FLSun's ends below
   0x6000; it never reads past it).
3. Read protection write-locks the first 4 KB, so page 0 stays FLSun's. Its
   reset handler jumps straight to 0x08001538 (page 2, writable): a RAM
   flasher (mcu/adxl/ramflash.bin, in RAM FLSun's firmware doesn't use)
   erases page 2 and writes a 16-byte jump to 0x08007000 there, then resets.
   If the erase is refused it writes nothing, and FLSun's firmware starts.

A later Kiln OS with another Klipper: the new image is written at
0x08013800 while the old one runs, then the RAM flasher copies it over
0x08007000. Only a power cut in those 2 s needs an ST-Link afterwards.

The board's config goes in /run/kiln/adxl/adxl.cfg, included by the
printer's config ([include /run/kiln/adxl/*.cfg]): there only when the board
is plugged in and runs Kiln's firmware, so Klipper always starts. Not
written when printer.cfg or local.cfg has its own [adxl345].

Unplugged while Kiln runs, Klipper shuts down (it lost an MCU) and, with the
config still there, would wait for the board at every restart. hotplug
remove takes the config away and, when Klipper stopped over the board and no
print is paused, restarts its firmware connection. Plugged back in, hotplug
add writes the config again and asks for a RESTART in the console (not done
by itself: the heaters would go off).
"""
import glob
import hashlib
import json
import logging
import os
import struct
import subprocess
import sys
import time

logging.basicConfig(level=logging.ERROR)

KLIPPY = "/usr/lib/klipper/klippy"
HERE = os.path.dirname(os.path.realpath(__file__))
ADXL_DIR = os.path.join(HERE, "mcu", "adxl")
SHIPPED_BIN = os.path.join(ADXL_DIR, "klipper.bin")
SHIPPED_DICT = os.path.join(ADXL_DIR, "klipper.dict")
RAMFLASH_BIN = os.path.join(ADXL_DIR, "ramflash.bin")
SHIM_BIN = os.path.join(ADXL_DIR, "shim.bin")
BACKUP_ROOT = "/data/kiln-mcu-backup"
STATE_JSON = "/run/kiln/adxl.json"
CFG_DIR = "/run/kiln/adxl"
CFG_FILE = os.path.join(CFG_DIR, "adxl.cfg")
USER_CFGS = ("/home/klipper/printer_data/config/printer.cfg",
             "/home/klipper/printer_data/config/local.cfg")
# FLSun's board: Klipper on an "stm32f103xe" over USB (the mainboard is
# the CH341, usb-1a86_*)
DEVICE_GLOB = "/dev/serial/by-id/usb-Klipper_stm32f103*-if00"
STOCK_PREFIX = "v0.10.0-"

FLASH_BASE = 0x08000000
FLASH_SIZE = 0x20000
PAGE = 0x800
APP = 0x08007000
STAGE2 = 0x08013800             # a newer Kiln image while the old one runs
SHIM_ADDR = 0x08001538          # FLSun's reset_handler_stage_two
SHIM_PAGE = 0x08001000
STOCK_END = 0x6000
# FLSun's reset handler at 0x080000bc: cpsid i; sp = 0x20005000;
# bx 0x08001539
STOCK_RESET = bytes.fromhex("72b6024b024a9d461047704700500020"
                            "39150008")
RAM_VECTORS = 0x20005000        # above the firmware's RAM (0x5000)
RAMFLASH = 0x20005200
RAMFLASH_OPS = 0xD0             # `ops` in ramflash.bin
RAM_SOURCE = 0x20005800
RAM_TOP = 0x20008000
VECTOR_COUNT = 76
KEYR, SR, CR, AR = 0x40022004, 0x4002200C, 0x40022010, 0x40022014
SCB_VTOR = 0xE000ED08
UID_ADDR = 0x1FFFF7E8
OPTION_BYTES = 0x1FFFF800
DENSITY = 0x1FFFF7E0
BOOT_TIMEOUT = 20
CONF = "/data/ad5x/t1-mcu.conf"
BUSY = "/run/kiln/adxl.busy"            # flash or rollback running
AGENT_PID = "/run/kiln-adxl-flash.pid"  # device/adxl-flash running
MOONRAKER = "http://127.0.0.1:7125"
FEATURES = "/usr/lib/kiln/device/probe-features"

sys.path.insert(0, KLIPPY)


class Fail(Exception):
    pass


def say(msg):
    print(msg, flush=True)


# --- finding the board ------------------------------------------------------
def find_device():
    devs = sorted(glob.glob(DEVICE_GLOB))
    return devs[0] if devs else None


def held(dev):
    """The pid holding the board's tty open (Klipper), or None."""
    try:
        target = os.path.realpath(dev)
    except OSError:
        return None
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            for fd in os.listdir("/proc/%s/fd" % pid):
                if os.path.realpath("/proc/%s/fd/%s" % (pid, fd)) == target:
                    return int(pid)
        except OSError:
            continue
    return None


def shipped_version():
    try:
        with open(SHIPPED_DICT) as f:
            return json.load(f).get("version")
    except (OSError, ValueError):
        return None


# --- the link ---------------------------------------------------------------
class Link:
    def __init__(self, dev):
        import reactor
        import serialhdl
        self.dev = dev
        self.r = reactor.Reactor()
        self.ser = serialhdl.SerialReader(self.r)

    def run(self, fn):
        """Runs fn(self) connected; returns its result or raises."""
        box = {}

        def cb(eventtime):
            try:
                self.ser.connect_uart(self.dev, 250000)
                box["result"] = fn(self)
            except BaseException as e:  # noqa: B902 (re-raised below)
                box["error"] = e
            finally:
                self.r.end()
        self.r.register_callback(cb)
        self.r.run()
        try:
            self.ser.disconnect()
        except Exception:  # noqa: S110  # the link is going anyway
            pass
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def rd(self, a):
        return self.ser.send_with_response(
            "debug_read order=2 addr=%d" % a,
            "debug_result")["val"] & 0xffffffff

    def w32(self, a, v):
        self.ser.send("debug_write order=2 addr=%d val=%d" % (a, v))

    def w16(self, a, v):
        self.ser.send("debug_write order=1 addr=%d val=%d" % (a, v))

    def read(self, a, n):
        return b"".join(struct.pack("<I", self.rd(a + i))
                        for i in range(0, n, 4))

    def write_ram(self, a, data):
        data += b"\0" * (-len(data) % 4)
        for i in range(0, len(data), 4):
            self.w32(a + i, struct.unpack_from("<I", data, i)[0])

    def version(self):
        return self.ser.get_msgparser().get_version_info()[0]

    def commands(self):
        mp = self.ser.get_msgparser()
        return set(getattr(mp, "messages_by_name", {}).keys())

    # flash controller (STM32F1 sequence; the clone takes it)
    def unlock(self):
        self.w32(KEYR, 0x45670123)
        self.w32(KEYR, 0xCDEF89AB)
        if self.rd(CR) & 0x80:
            raise Fail("the flash controller did not unlock")
        self.w32(SR, 0x34)

    def lock(self):
        self.w32(CR, 0)
        self.w32(CR, 0x80)
        self.rd(CR)

    def wait(self):
        t = time.time()
        while self.rd(SR) & 1:
            if time.time() - t > 3:
                raise Fail("the flash stayed busy")
        s = self.rd(SR)
        if s & 0x14:
            raise Fail("flash error (SR 0x%08x)" % s)
        self.w32(SR, 0x34)

    def erase(self, a):
        self.w32(CR, 0x02)
        self.w32(AR, a)
        self.w32(CR, 0x42)
        self.wait()
        self.w32(CR, 0)
        if self.read(a, PAGE) != b"\xff" * PAGE:
            raise Fail("page 0x%08x is not blank after the erase" % a)

    def program(self, addr, data):
        """data at addr (pages already blank), then read back."""
        data += b"\xff" * (-len(data) % 4)
        self.w32(CR, 0x01)
        n = 0
        for off in range(0, len(data), 2):
            hw = data[off:off + 2]
            if hw != b"\xff\xff":
                self.w16(addr + off, struct.unpack("<H", hw)[0])
                n += 1
                if n % 64 == 0:
                    self.wait()
        self.wait()
        self.w32(CR, 0)
        if self.read(addr, len(data)) != data:
            raise Fail("read-back at 0x%08x does not match" % addr)

    def erase_range(self, start, length):
        end = start + length
        for a in range(start, end + (-end % PAGE), PAGE):
            if self.read(a, PAGE) != b"\xff" * PAGE:
                self.erase(a)


# --- reading the board ------------------------------------------------------
def probe(link):
    v = link.version()
    dens = link.rd(DENSITY)
    info = {
        "version": v,
        "uid": link.read(UID_ADDR, 12).hex(),
        "option_bytes": link.read(OPTION_BYTES, 16).hex(),
        "density": "%08x" % dens,
        "flash_kb": dens & 0xffff,
        "ram_kb": (dens >> 16) if (dens >> 16) != 0xffff else None,
        "debug_write": any(c.startswith("debug_write")
                           for c in link.commands()),
        "reset_stub": link.read(0x080000bc, len(STOCK_RESET)).hex(),
        "shim": link.read(SHIM_ADDR, 16).hex(),
    }
    return info


def classify(info, shipped):
    v = info.get("version")
    if v == shipped:
        return "current"
    if v and v.startswith(STOCK_PREFIX):
        return "stock"
    if info.get("shim") == shim_bytes().hex():
        return "old"
    return "unknown"


def shim_bytes():
    with open(SHIM_BIN, "rb") as f:
        return f.read()


def check_flashable(info):
    if not info["debug_write"]:
        raise Fail("the board's firmware has no debug_write")
    if info["flash_kb"] != 128 or (info["ram_kb"] or 0) < 32:
        raise Fail("not the board this was made for (%s KB flash, %s KB RAM)"
                   % (info["flash_kb"], info["ram_kb"]))


def backup_dir(uid):
    return os.path.join(BACKUP_ROOT, "adxl-%s" % uid[:8])


def make_backup(link, info):
    d = backup_dir(info["uid"])
    path = os.path.join(d, "adxl_flash_128k.bin")
    meta = os.path.join(d, "info.json")
    if os.path.exists(path) and os.path.exists(meta):
        with open(meta) as f:
            m = json.load(f)
        with open(path, "rb") as f:
            data = f.read()
        if m.get("uid") == info["uid"] and \
                hashlib.sha256(data).hexdigest() == m.get("sha256"):
            say("Backup: %s (from %s)" % (path, m.get("version")))
            return data
    if not info["version"].startswith(STOCK_PREFIX):
        # put there in place by another system (Kiln OS, DeltaKit): its
        # backup of FLSun's firmware is on that system
        say("No backup of FLSun's firmware for this board here (made by the "
            "system that flashed it first); going on without one")
        return None
    say("Backing up the board's flash (128 KB, about 30 s)")
    data = link.read(FLASH_BASE, FLASH_SIZE)
    os.makedirs(d, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.rename(path + ".tmp", path)
    m = dict(info, sha256=hashlib.sha256(data).hexdigest(),
             date=time.strftime("%Y-%m-%d %H:%M:%S"))
    with open(meta, "w") as f:
        json.dump(m, f, indent=1)
    say("Backup: %s" % path)
    return data


def run_ramflash(link, ops, source):
    with open(RAMFLASH_BIN, "rb") as f:
        code = bytearray(f.read())
    blob = b"".join(struct.pack("<IIII", *r) for r in list(ops) + [(0,) * 4])
    code[RAMFLASH_OPS:RAMFLASH_OPS + len(blob)] = blob
    if RAMFLASH + len(code) > RAM_SOURCE or \
            RAM_SOURCE + len(source) > RAM_TOP:
        raise Fail("the RAM flasher doesn't fit")
    code = bytes(code) + b"\0" * (-len(code) % 4)
    source = source + b"\0" * (-len(source) % 4)
    h = RAMFLASH + 1
    vec = struct.pack("<%dI" % VECTOR_COUNT, RAM_TOP,
                      *([h] * (VECTOR_COUNT - 1)))
    link.write_ram(RAMFLASH, code)
    if source:
        link.write_ram(RAM_SOURCE, source)
    link.write_ram(RAM_VECTORS, vec)
    if link.read(RAMFLASH, len(code)) != code or \
            (source and link.read(RAM_SOURCE, len(source)) != source) or \
            link.read(RAM_VECTORS, len(vec)) != vec:
        raise Fail("RAM read-back failed")
    # VTOR to the RAM table: the next interrupt runs the flasher, which
    # resets the board at the end (the USB link drops)
    link.w32(SCB_VTOR, RAM_VECTORS)
    time.sleep(0.5)


def wait_for_board(old_dev, timeout=30):
    t = time.time()
    time.sleep(2)
    while time.time() - t < timeout:
        dev = find_device()
        if dev:
            try:
                return dev, Link(dev).run(lambda link: link.version())
            except Exception:  # noqa: S110  # still starting: try again
                pass
        time.sleep(1)
    raise Fail("the board didn't come back on USB")


# --- config -----------------------------------------------------------------
def own_adxl_config():
    for path in USER_CFGS:
        try:
            with open(path) as f:
                for line in f:
                    if line.strip().lower().startswith("[adxl345"):
                        return path
        except OSError:
            pass
    return None


def write_config(dev):
    os.makedirs(CFG_DIR, exist_ok=True)
    text = ("# The accelerometer board (kiln-flsun-adxl boot): written at\n"
            "# start when it is plugged in and runs Kiln OS's firmware.\n"
            "[mcu adxl]\nserial: %s\n\n"
            "[adxl345]\ncs_pin: adxl:PA4\nspi_bus: spi1\n\n"
            "[resonance_tester]\naccel_chip: adxl345\n"
            "probe_points: 0, 0, 20\n" % dev)
    tmp = CFG_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.rename(tmp, CFG_FILE)


def remove_config():
    try:
        os.remove(CFG_FILE)
        return True
    except FileNotFoundError:
        return False


def save_state(state):
    os.makedirs(os.path.dirname(STATE_JSON), exist_ok=True)
    tmp = STATE_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.chmod(tmp, 0o644)
    os.rename(tmp, STATE_JSON)


def status():
    shipped = shipped_version()
    st = {"present": False, "shipped": shipped,
          "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    dev = find_device()
    if not dev:
        return st
    st.update(present=True, device=dev)
    pid = held(dev)
    if pid:
        # Klipper has it: only the config's own board, at its version
        st.update(held_by=pid, state="current" if os.path.exists(CFG_FILE)
                  else "unknown", version=shipped if
                  os.path.exists(CFG_FILE) else None)
        return st
    try:
        info = Link(dev).run(probe)
    except Exception as e:
        st.update(state="unknown", error=str(e))
        return st
    st.update(info)
    st["state"] = classify(info, shipped)
    return st


def cmd_status(args):
    st = status()
    if "--json" in args:
        print(json.dumps(st, indent=1))
        return 0
    if not st["present"]:
        say("No accelerometer board on USB.")
        return 0
    say("Board: %s" % st["device"])
    say("Firmware: %s (%s); Kiln OS ships %s"
        % (st.get("version"), st.get("state"), st["shipped"]))
    if st.get("held_by"):
        say("Klipper (pid %d) is connected to it." % st["held_by"])
    if st.get("error"):
        say("No answer: %s" % st["error"])
    say("Config: %s" % (CFG_FILE if os.path.exists(CFG_FILE) else "none"))
    return 0


def boot_status():
    """status() in a child with a time limit: a board that doesn't answer
    would hold Klipper's start for 90 s (Klipper's connect timeout)."""
    try:
        # udev runs hotplug with no PATH: sys.executable is empty then
        out = subprocess.run([sys.executable or "/usr/bin/python3",
                              os.path.realpath(__file__),
                              "status", "--json"], stdout=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, timeout=BOOT_TIMEOUT,
                             check=False)
        return json.loads(out.stdout.decode())
    except subprocess.TimeoutExpired:
        dev = find_device()
        return {"present": bool(dev), "device": dev, "state": "unknown",
                "shipped": shipped_version(),
                "error": "no answer in %d s" % BOOT_TIMEOUT}
    except (OSError, ValueError) as e:
        return {"present": bool(find_device()), "state": "unknown",
                "shipped": shipped_version(), "error": str(e)}


def cmd_boot(args):
    st = boot_status()
    save_state(st)
    own = own_adxl_config()
    if st.get("state") == "current" and st.get("device") and not own:
        write_config(st["device"])
        say("accelerometer board %s on %s: config written"
            % (st.get("version"), st["device"]))
    else:
        remove_config()
        if st["present"]:
            say("accelerometer board: %s (%s)%s"
                % (st.get("version"), st.get("state"),
                   "; %s has its own [adxl345]" % own if own else ""))
    return 0


def confirm(args, phrase):
    if "--yes" in args:
        return
    if input("Type %r to continue: " % phrase) != phrase:
        raise Fail("not confirmed")


def cmd_flash(args):
    shipped = shipped_version()
    with open(SHIPPED_BIN, "rb") as f:
        image = f.read()
    if APP + len(image) > STAGE2 or STAGE2 + len(image) > \
            FLASH_BASE + FLASH_SIZE:
        raise Fail("the image is too big for the board")
    dev = find_device()
    if not dev:
        raise Fail("no accelerometer board on USB")
    pid = held(dev)
    if pid:
        raise Fail("Klipper (pid %d) is connected to the board: it runs "
                   "Kiln OS's firmware already" % pid)

    def work(link):
        info = probe(link)
        state = classify(info, shipped)
        say("Board %s: firmware %s (%s), Kiln OS ships %s"
            % (dev, info["version"], state, shipped))
        if state == "current":
            return "current"
        if state == "unknown":
            raise Fail("unknown firmware on the board: not touched")
        check_flashable(info)
        backup = make_backup(link, info)
        if state == "stock":
            if info["reset_stub"] != STOCK_RESET.hex():
                raise Fail("FLSun's firmware isn't laid out as expected")
            if backup[STOCK_END:APP - FLASH_BASE].strip(b"\0\xff"):
                raise Fail("FLSun's firmware reaches past 0x%x"
                           % (FLASH_BASE + STOCK_END))
            if link.read(FLASH_BASE, STOCK_END) != backup[:STOCK_END]:
                raise Fail("the board's flash differs from its backup")
            confirm(args, "FLASH ADXL")
            say("Writing Kiln's firmware at 0x%08x (%d bytes)"
                % (APP, len(image)))
            link.unlock()
            try:
                link.erase_range(APP, len(image))
                link.program(APP, image)
            finally:
                link.lock()
            say("Written and read back. Switching the board over")
            shim = shim_bytes()
            run_ramflash(link, [(1, SHIM_PAGE, 1, 0),
                                (2, RAM_SOURCE, SHIM_ADDR, len(shim))], shim)
        else:   # "old": Kiln's earlier firmware
            if link.read(STAGE2 - PAGE, PAGE) != b"\xff" * PAGE:
                raise Fail("the running image reaches 0x%08x"
                           % (STAGE2 - PAGE))
            confirm(args, "FLASH ADXL")
            say("Writing Kiln's new firmware at 0x%08x (%d bytes)"
                % (STAGE2, len(image)))
            link.unlock()
            try:
                link.erase_range(STAGE2, FLASH_BASE + FLASH_SIZE - STAGE2)
                link.program(STAGE2, image)
            finally:
                link.lock()
            pages = (len(image) + PAGE - 1) // PAGE
            say("Written and read back. Copying it over the old one")
            run_ramflash(link, [(1, APP, pages, 0),
                                (2, STAGE2, APP, len(image))], b"")
        return "flashed"

    result = Link(dev).run(work)
    if result == "flashed":
        dev, v = wait_for_board(dev)
        say("The board runs %s" % v)
        if v != shipped:
            raise Fail("the board runs %s, not %s" % (v, shipped))
    cmd_boot([])
    return 0


def cmd_rollback(args):
    dev = find_device()
    if not dev:
        raise Fail("no accelerometer board on USB")
    if held(dev):
        raise Fail("Klipper is connected to the board: remove its config "
                   "and restart Klipper first")

    def work(link):
        info = probe(link)
        if info["version"].startswith(STOCK_PREFIX):
            raise Fail("the board runs FLSun's firmware already")
        path = os.path.join(backup_dir(info["uid"]), "adxl_flash_128k.bin")
        with open(path, "rb") as f:
            bk = f.read()
        with open(os.path.join(backup_dir(info["uid"]), "info.json")) as f:
            m = json.load(f)
        if hashlib.sha256(bk).hexdigest() != m.get("sha256") or \
                m.get("uid") != info["uid"]:
            raise Fail("the backup doesn't match this board")
        confirm(args, "ROLL BACK ADXL")
        # 0x1800-0x5fff hold no Kiln code (it runs from 0x7000): written
        # back while it runs; page 2 then from RAM
        link.unlock()
        try:
            for a in range(0x08001800, FLASH_BASE + STOCK_END, PAGE):
                link.erase(a)
            link.program(0x08001800, bk[0x1800:STOCK_END])
        finally:
            link.lock()
        say("FLSun's pages 0x08001800-0x%08x written back"
            % (FLASH_BASE + STOCK_END))
        run_ramflash(link, [(1, SHIM_PAGE, 1, 0),
                            (2, RAM_SOURCE, SHIM_PAGE, PAGE)],
                     bk[0x1000:0x1800])
    Link(dev).run(work)
    dev, v = wait_for_board(dev)
    say("The board runs %s" % v)
    cmd_boot([])
    return 0


# --- plugged in or out while Kiln runs (udev) -------------------------------
def pid_alive(path):
    try:
        with open(path) as f:
            os.kill(int(f.read().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def adxl_enabled():
    for path in (CONF, "/usr/share/kiln/t1-mcu.conf"):
        try:
            with open(path) as f:
                for line in f:
                    if line.startswith("ADXL="):
                        return line.strip() == "ADXL=yes"
        except OSError:
            pass
    return False


def moonraker(path, post=False):
    import urllib.request
    req = urllib.request.Request(MOONRAKER + path,
                                 data=b"" if post else None)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode()).get("result")


def klipper_state():
    """(Klipper's state, its message, print_stats state); None for what
    Moonraker can't tell."""
    try:
        info = moonraker("/printer/info") or {}
    except Exception:
        return None, None, None
    try:
        q = moonraker("/printer/objects/query?print_stats=state") or {}
        ps = q.get("status", {}).get("print_stats", {}).get("state")
    except Exception:
        ps = None
    return info.get("state"), info.get("state_message") or "", ps


def console(msg):
    import urllib.parse
    try:
        moonraker("/printer/gcode/script?script=" + urllib.parse.quote(
            "RESPOND MSG=\"%s\"" % msg.replace('"', "'")), post=True)
    except Exception:  # noqa: S110  # the console note is extra; log() has it
        pass


def log(msg):
    say(msg)
    try:
        subprocess.run(["logger", "-t", "kiln-flsun-adxl", msg],
                       stdin=subprocess.DEVNULL, timeout=5, check=False)
    except Exception:  # noqa: S110  # no syslog: stdout had it
        pass


def features():
    if os.access(FEATURES, os.X_OK):
        try:
            subprocess.run([FEATURES], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60,
                           check=False)
        except Exception:  # noqa: S110  # the next start redoes them
            pass


def hotplug_remove():
    time.sleep(1)
    if find_device() or not os.path.exists(CFG_FILE):
        return
    remove_config()
    save_state({"present": False, "shipped": shipped_version(),
                "time": time.strftime("%Y-%m-%d %H:%M:%S")})
    log("accelerometer board unplugged: config removed")
    features()
    # Klipper notices the lost MCU within a few seconds (shutdown), or was
    # waiting for it at a restart (startup)
    for _ in range(20):
        state, msg, ps = klipper_state()
        if state is not None and state != "ready":
            break
        time.sleep(1)
    else:
        return
    if ps in ("printing", "paused"):
        log("Klipper stopped while a print is %s: not restarted" % ps)
        return
    if state == "startup" or (state in ("shutdown", "error")
                              and "adxl" in msg.lower()):
        log("restarting Klipper without the accelerometer (%s, print %s)"
            % (state, ps))
        for path in ("/printer/firmware_restart", "/printer/restart"):
            try:
                moonraker(path, post=True)
                return
            except Exception as e:
                log("Moonraker %s: %s" % (path, e))
        log("no answer from Moonraker: restart Klipper by hand")


def hotplug_add():
    time.sleep(2)
    if os.path.exists(CFG_FILE) or not find_device():
        return
    cmd_boot([])
    features()
    st = {}
    try:
        with open(STATE_JSON) as f:
            st = json.load(f)
    except (OSError, ValueError):
        pass
    if os.path.exists(CFG_FILE):
        log("accelerometer board plugged in: config written")
        console("Accelerometer board plugged in: RESTART (or FIRMWARE_RESTART)"
                " to use it")
    elif st.get("state") in ("stock", "old"):
        console("Accelerometer board plugged in, with firmware %s: KILN_ADXL"
                " puts Kiln OS's on it" % st.get("version"))


def cmd_hotplug(args):
    action = args[0] if args else ""
    if action not in ("add", "remove"):
        raise Fail("hotplug add|remove")
    if not adxl_enabled() or pid_alive(BUSY) or pid_alive(AGENT_PID):
        return 0
    # udev waits for RUN programs: go on detached
    if os.fork():
        return 0
    os.setsid()
    if os.fork():
        os._exit(0)
    os.environ.setdefault("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
    fd = os.open(os.devnull, os.O_RDWR)
    for n in (0, 1, 2):
        os.dup2(fd, n)
    try:
        (hotplug_add if action == "add" else hotplug_remove)()
    except Exception as e:
        log("hotplug %s: %s" % (action, e))
    os._exit(0)


def busy(fn):
    """fn with the BUSY marker held: the board resets and comes back on
    USB during a flash, which hotplug leaves alone."""
    def run(args):
        os.makedirs(os.path.dirname(BUSY), exist_ok=True)
        with open(BUSY, "w") as f:
            f.write(str(os.getpid()))
        try:
            return fn(args)
        finally:
            try:
                os.remove(BUSY)
            except OSError:
                pass
    return run


def main(argv):
    cmds = {"status": cmd_status, "boot": cmd_boot,
            "flash": busy(cmd_flash), "rollback": busy(cmd_rollback),
            "hotplug": cmd_hotplug}
    if len(argv) < 2 or argv[1] not in cmds:
        sys.stderr.write(__doc__)
        return 2
    if os.geteuid() != 0 and argv[1] != "status":
        sys.stderr.write("kiln-flsun-adxl: run as root\n")
        return 2
    try:
        return cmds[argv[1]](argv[2:])
    except Fail as e:
        say("kiln-flsun-adxl: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
