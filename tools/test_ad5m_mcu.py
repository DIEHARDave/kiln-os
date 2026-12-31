#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests ad5m-mcu (board/ad5m/ad5m-mcu) with two pretend boards behind
pseudo-terminals: the main board with its chip's ROM boot loader, the
toolhead board with Flashforge's boot loader. Needs nothing but Python."""
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pty
import select
import shutil
import struct
import sys
import tempfile
import threading
import time
import tty
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(TOOLS, "../buildroot/board/ad5m/ad5m-mcu")
loader = importlib.machinery.SourceFileLoader("ad5m_mcu", PATH)
spec = importlib.util.spec_from_loader("ad5m_mcu", loader)
M = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
loader.exec_module(M)
import flash_iap  # noqa: E402
import flash_n32  # noqa: E402
import mainboard_isp  # noqa: E402
import mcu_version as V  # noqa: E402

STOCK = "?-20230317_182329-ubuntu20-virtual-machine"
ZMOD = "v0.14.0-45-g6c3ac6375"
OLD = "v0.13.0-700-g0ld"
WANT = "v0.13.0-807-gtest"
failed = 0


def check(name, got, want=True):
    global failed
    ok = got == want
    failed += not ok
    print("%s %s%s" % ("ok  " if ok else "FAIL", name,
                       "" if ok else ": got %r, want %r" % (got, want)))


def image(version, size):
    """A pretend firmware: its version is in it"""
    return (b"FW:" + version.encode() + b"\0").ljust(size, b"\x5a")


def version_in(data):
    return data[3:data.index(b"\0")].decode() \
        if data.startswith(b"FW:") else None


def ihex(data, base):
    def rec(addr, kind, body):
        r = bytes([len(body), addr >> 8, addr & 255, kind]) + body
        return ":%s%02X\n" % (r.hex().upper(), -sum(r) & 255)
    out = rec(0, 4, struct.pack(">H", base >> 16))
    for i in range(0, len(data), 16):
        out += rec((base + i) & 0xffff, 0, data[i:i + 16])
    return out + rec(0, 1, b"")


class Klipper:
    """Answers identify, as a board's Klipper does"""

    def __init__(self, version):
        self.dict = zlib.compress(json.dumps(
            {"version": version, "commands": {"reset": 7}}).encode())
        self.seq = 5
        self.buf = b""

    def feed(self, data):
        """(answer, asked for the boot loader, got "reset")"""
        self.buf += data
        out, request = b"", M.REQUEST in self.buf
        reset = False
        link = V.Link(-1)
        link.buf = bytearray(self.buf)
        self.buf = b""
        for blk in link.blocks(0):
            if blk[1] & 15 != self.seq:
                out += V.block(self.seq, b"")
                continue
            self.seq = (self.seq + 1) & 15
            if len(blk) == 5:
                out += V.block(self.seq, b"")
                continue
            msg, pos = V.decode_int(blk, 2)
            if msg == 7:
                reset = True
            if msg != V.MSG_ID_IDENTIFY:
                continue
            offset, pos = V.decode_int(blk, pos)
            count, pos = V.decode_int(blk, pos)
            part = self.dict[offset:offset + count]
            out += V.block(self.seq, V.encode_int(0) + V.encode_int(offset)
                           + bytes([len(part)]) + part)
        self.buf = bytes(link.buf) if not request else b""
        return out, request, reset


class Board:
    def __init__(self, version):
        self.fd, self.slave = pty.openpty()
        tty.setraw(self.fd)
        self.port = os.ttyname(self.slave)
        self.flash = image(version, 3000) if version else b""
        self.writes = 0
        self.log = []
        self.stop = False
        self.lock = threading.Lock()
        self.power_on()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stop:
            with self.lock:
                self.tick()
            if select.select([self.fd], [], [], .02)[0]:
                data = os.read(self.fd, 4096)
                with self.lock:
                    out = self.got(data)
                if out:
                    os.write(self.fd, out)

    def start_app(self):
        v = version_in(self.flash)
        self.mode = "app" if v else "dead"
        self.app = Klipper(v) if v else None

    def tick(self):
        pass

    def version(self):
        return version_in(self.flash)


class Main(Board):
    """N32G455 with BOOT0 and reset pins"""
    broken = False

    def power_on(self):
        self.boot0 = 0
        self.start_app()

    def pin(self, gpio, value):
        with self.lock:
            self.log.append((gpio, value))
            if gpio == 206:
                self.boot0 = value
            elif gpio == 205 and value:
                self.rom = b""
                if self.boot0:
                    self.mode = "rom"
                else:
                    self.start_app()

    def got(self, data):
        if self.mode == "app":
            return self.app.feed(data)[0]
        if self.mode != "rom":
            return b""
        self.rom += data
        out = b""
        while len(self.rom) >= 11:
            n = 11 + struct.unpack("<H", self.rom[4:6])[0]
            if len(self.rom) < n:
                break
            f, self.rom = self.rom[:n], self.rom[n:]
            cmd, par, body = f[2], struct.unpack("<I", f[6:10])[0], f[10:-1]
            ok, answer = 0xa0, b""
            if cmd == 0x10:
                answer = bytes(31)
            elif cmd == 0x30:
                self.flash = b""
                self.writes += 1
            elif cmd == 0x31:
                self.flash += body[16:-4]
            elif cmd == 0x32:
                size = struct.unpack("<I", body[20:24])[0]
                if flash_n32.stm32_crc(self.flash[:size]) != par or \
                        self.broken:
                    ok = 0xb0
            elif cmd == 0x50:
                self.start_app()
            r = b"\xaa\x55" + f[2:4] + struct.pack("<H", len(answer)) + \
                answer + bytes([ok, 0])
            x = 0
            for b in r:
                x ^= b
            out += r + bytes([x])
        return out


class Head(Board):
    """The toolhead board. Flashforge's firmware ends in the boot loader
    after "reset"; Kiln's and zMod's know the request."""
    deaf = False        # nothing brings the boot loader
    resets = 0
    cut = 0             # stops taking blocks after this many
    drop = None         # this block comes incomplete, once: no answer
    noise = None        # this block's answer is damaged
    lost = 0            # start commands it still misses after a write

    def power_on(self):
        self.mode, self.next, self.partial = "loader", 0, None

    def tick(self):
        if self.mode == "loader" and self.partial is None and \
                time.monotonic() > self.next:
            os.write(self.fd, b"Ready.\r\n")
            self.next = time.monotonic() + .3

    def got(self, data):
        if self.mode == "app":
            out, request, reset = self.app.feed(data)
            stock = version_in(self.flash).startswith("?")
            self.resets += reset
            if (reset and stock or request and not stock) and not self.deaf:
                self.power_on()
            return out
        if self.mode != "loader":
            return b""
        if self.partial is None:
            if data[:1] == b"A" and self.lost:
                self.lost -= 1
                return b""
            if data[:1] == b"A":
                self.start_app()
                return b"\x06"
            if data[:1] == b"C":
                self.partial, self.new = b"", b""
                self.flash = b""
                self.writes += 1
                return b"\x06"
            return b""
        self.partial += data
        out = b""
        while self.partial:
            if self.partial[:1] == b"\x01":
                if len(self.partial) < 1030:
                    break
                if self.cut and len(self.new) >= self.cut * 1024:
                    return out
                block, n = self.partial[:1030], len(self.new) // 1024
                self.partial = self.partial[1030:]
                if n == self.drop:
                    self.drop = None
                    continue
                # a block that comes twice is stored twice, as on the real one
                self.new += block[4:1028]
                out += b"\x86" if n == self.noise else b"\x06"
            elif self.partial[:1] == b"\x04":
                self.partial = self.partial[1:]
                self.flash = self.new
                # as the real one does: "Ready." again, and a start command
                # sent meanwhile is lost
                self.partial, self.next, self.lost = None, 0, 1
                return out + b"\x06Ready.\r\n"
            elif self.partial[:1] == b"A":
                self.start_app()
                return out + b"\x06"
            else:
                self.partial = self.partial[1:]
        return out


class Printer:
    """Both boards, the data partition and Flashforge's"""

    def __init__(self, main=STOCK, head=STOCK):
        self.dir = tempfile.mkdtemp()
        self.main, self.head = Main(main), Head(head)
        fw = self.dir + "/fw"
        os.mkdir(fw)
        files = {"mainboard.bin": image(WANT, 5000),
                 "eboard.hex": ihex(image(WANT, 4000), 0x08010000).encode()}
        for name, data in files.items():
            with open(fw + "/" + name, "wb") as f:
                f.write(data)
        with open(fw + "/SHA256SUMS", "w") as f:
            for name, data in files.items():
                f.write("%s  %s\n" % (hashlib.sha256(data).hexdigest(), name))
        with open(fw + "/VERSION", "w") as f:
            f.write(WANT + "\n")
        self.control = self.dir + "/stock/opt/PROGRAM/control/2.2.3"
        os.makedirs(self.control)
        with open(self.control + "/md5sum.list", "w") as sums:
            for name in ("Main.bin", "Eboard.hex", "run.sh", "NationsCommand",
                         "IAPCommand", "Update"):
                if name != "Update":
                    with open(self.control + "/" + name, "w") as f:
                        f.write(name)
                sums.write("%s  ./%s\n" % (hashlib.md5(
                    b"" if name == "Update" else name.encode()).hexdigest(),
                    name))
        self.pictures = []
        self.next = "stock"
        M.MAIN, M.EBOARD = self.main.port, self.head.port
        M.FIRMWARE, M.STATE = fw, self.dir + "/state"
        M.STOCK_MOUNT = self.dir + "/stock"
        M.show = self.pictures.append
        M.subprocess = self
        self.mounted = 0

    # in place of "subprocess"
    CalledProcessError = M.subprocess.CalledProcessError

    def run(self, cmd, **_):
        class Result:
            returncode, stdout = 0, "next start: %s\n" % self.next
        if cmd[0] == "mount":
            assert cmd[1:] == ["-t", "ext4", "/dev/mmcblk0p6", M.STOCK_MOUNT]
            self.mounted += 1
            if self.mounted == -1:
                raise self.CalledProcessError(32, cmd)
        elif cmd[0] == "umount":
            self.mounted -= 1
        return Result

    def start(self, power=False):
        """A start of Kiln: its code; S60 has reset the main board"""
        if power:
            for b in (self.main, self.head):
                with b.lock:
                    b.power_on()
        else:
            with self.main.lock:
                self.main.start_app()
        self.text = io.StringIO()
        with contextlib.redirect_stdout(self.text):
            try:
                return M.boot()
            except (M.Failed, OSError) as e:
                print(e)
                return 1

    def armed(self):
        return os.path.exists(self.control + "/Update")

    def result(self):
        return (self.main.version(), self.head.version())

    def writes(self):
        return (self.main.writes, self.head.writes)

    def end(self):
        self.main.stop = self.head.stop = True
        shutil.rmtree(self.dir)


def pins():
    """The GPIO writes go to the printer under test"""
    mainboard_isp.gpio_set_direction = lambda gpio, direction: None
    mainboard_isp.gpio_set_value = lambda gpio, value: \
        now.main.pin(int(gpio), value)
    mainboard_isp.time = flash_n32.time = Quick


class Quick:
    monotonic = staticmethod(time.monotonic)

    @staticmethod
    def sleep(s):
        time.sleep(min(s, .02))


pins()
flash_iap.FRAME_REPLY_S = 1.0
# a pseudo-terminal has no parity, and glibc says so
configure = flash_iap.SerialPort.configure
flash_iap.SerialPort.configure = \
    lambda self, baud, even_parity: configure(self, baud, even_parity=False)

now = p = Printer()
check("stock boards, power-on: ready", p.start(power=True), 0)
check("  both run Kiln's", p.result(), (WANT, WANT))
check("  the way back is there, unmounted", (p.armed(), p.mounted), (True, 0))
check("  BOOT0 high only for the entry",
      p.main.log[:4] + p.main.log[-1:],
      [(206, 1), (205, 0), (205, 1), (206, 0), (206, 0)])
check("  one reset sent", p.head.resets, 1)
check("  records", (M.record("mainboard"), M.record("eboard")), (WANT, WANT))
check("  the picture", set(p.pictures), {"boards"})
check("next start: ready, nothing written",
      (p.start(), p.writes(), p.start(power=True), p.writes()),
      (0, (1, 1), 0, (1, 1)))
check("Kiln is next: the toolhead board keeps running",
      (setattr(p, "next", "kiln"), M.release(), p.head.mode)[1:], (0, "app"))
p.next = "stock"
with contextlib.redirect_stdout(io.StringIO()):
    check("Flashforge's is next: it waits in its boot loader",
          (M.release(), p.head.mode), (0, "loader"))
# Flashforge's start script writes its own back, then Kiln comes again
for b in (p.main, p.head):
    with b.lock:
        b.flash = image(STOCK, 3000)
        b.power_on()
os.unlink(p.control + "/Update")
check("after a visit to Flashforge's: written again, armed again",
      (p.start(power=True), p.result(), p.writes(), p.armed()),
      (0, (WANT, WANT), (2, 2), True))
p.end()

now = p = Printer(ZMOD, ZMOD)
check("zMod's boards: ready, untouched, nothing armed",
      (p.start(power=True), p.result(), p.writes(), p.armed()),
      (0, (ZMOD, ZMOD), (0, 0), False))
check("  no release for them", (M.release(), p.head.mode), (0, "app"))
p.end()

now = p = Printer(OLD, OLD)
os.mkdir(M.STATE)
for b in ("mainboard", "eboard"):
    M.set_record(b, OLD)
check("Kiln's older firmware, warm restart: written, no power switch",
      (p.start(power=True), p.start(), p.result()), (0, 0, (WANT, WANT)))
p.end()

now = p = Printer(ZMOD, STOCK)
with p.head.lock:
    p.head.start_app()
p.head.deaf = True
check("no way into the boot loader: 3, not written",
      (p.start(), p.writes(), p.pictures[-1]), (3, (0, 0), "boards-off"))
check("  after the power switch: written", (p.start(power=True), p.result()),
      (0, (ZMOD, WANT)))
p.end()

now = p = Printer(WANT, STOCK)
p.head.cut = 2
check("toolhead write cut off: 3", (p.start(power=True), p.pictures[-1]),
      (3, "boards-off"))
p.head.cut = 0
check("  warm restart: 3 again, nothing sent into the half write",
      p.start(), 3)
check("  after the power switch: written", (p.start(power=True), p.result()),
      (0, (WANT, WANT)))
p.end()

now = p = Printer(WANT, STOCK)
p.head.drop = 1
check("a block that gets no answer is sent again",
      (p.start(power=True), p.result(), p.head.writes),
      (0, (WANT, WANT), 1))
check("  the toolhead has every block once",
      p.head.flash[:4000] == image(WANT, 4000), True)
p.end()

now = p = Printer(WANT, STOCK)
p.head.noise = 1
check("a block with a damaged answer isn't sent again: 3",
      (p.start(power=True), len(p.head.new)), (3, 2048))
p.head.noise = None
check("  after the power switch: written", (p.start(power=True), p.result()),
      (0, (WANT, WANT)))
p.end()

now = p = Printer(STOCK, WANT)
p.main.broken = True
check("main board can't be verified: 1 after two tries",
      (p.start(power=True), p.main.writes), (1, 2))
p.main.broken = False
check("  next start writes it", (p.start(), p.result()), (0, (WANT, WANT)))
p.end()

now = p = Printer(STOCK, STOCK)
with open(p.control + "/IAPCommand", "w") as f:
    f.write("changed")
check("no whole way back: 1, neither board written",
      (p.start(power=True), p.writes(), p.result()),
      (1, (0, 0), (STOCK, STOCK)))
p.mounted = -2
check("Flashforge's partition doesn't mount: the same",
      (p.start(power=True), p.writes()), (1, (0, 0)))
p.end()

now = p = Printer(STOCK, STOCK)
with open(M.FIRMWARE + "/eboard.hex", "a") as f:
    f.write("x")
check("damaged firmware in the image: nothing written",
      (p.start(power=True), p.writes(), p.armed()), (1, (0, 0), False))
p.end()

now = p = Printer(None, ZMOD)
check("a silent main board that never had Kiln's stays as it is",
      (p.start(power=True), p.writes()), (0, (0, 0)))
p.end()

sys.exit(1 if failed else 0)
