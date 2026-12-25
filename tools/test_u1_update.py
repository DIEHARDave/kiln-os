#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""u1-update and u1-slot (package/snapmakeru1-system) on made-up partitions:
what is written, what is refused with nothing written, and the power going
at every write (the running slot must still start, a half-written slot
never). Python 3 only; the file is built here, nothing of Snapmaker's."""
import hashlib
import http.server
import importlib.machinery
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/rootfs/usr/bin')
sys.dont_write_bytecode = True
U = importlib.machinery.SourceFileLoader('u1_update', BIN + '/u1-update').load_module()
ENCODE = bytes(U.DECODE.index(i) for i in range(256))
BOARDS = '20260101000000-0123456789'
SIZES = {'uboot': 64 << 10, 'boot': 256 << 10, 'system': 4 << 20}


def summed(raw, at):
    return (raw[:at] + struct.pack('>H', sum(raw) & 0xffff) + raw[at + 2:]).translate(ENCODE)


def fdt(tree):
    """a small flattened tree; dicts are nodes, bytes properties"""
    names, out = b'', b''

    def node(name, d):
        nonlocal names, out
        out += struct.pack('>I', 1) + (name.encode() + b'\0').ljust((len(name) + 4) & ~3, b'\0')
        for k, v in d.items():
            if isinstance(v, bytes):
                out += struct.pack('>III', 3, len(v), len(names)) + v + b'\0' * (-len(v) % 4)
                names += k.encode() + b'\0'
        for k, v in d.items():
            if isinstance(v, dict):
                node(k, v)
        out += struct.pack('>I', 2)
    node('', tree)
    out += struct.pack('>I', 9)
    head = struct.pack('>IIII', 0xd00dfeed, 56 + len(out) + len(names), 56, 56 + len(out))
    return head.ljust(56, b'\0') + out + names


def boot_img(description=b'made up'):
    def img(data, pos):
        return {'data-size': struct.pack('>I', len(data)), 'data-position': struct.pack('>I', pos),
                'hash': {'algo': b'sha256\0', 'value': hashlib.sha256(data).digest()}}
    d, k = b'D' * 3000, os.urandom(90000)
    tree = {'description': description + b'\0',
            'images': {'fdt': img(d, 4096), 'kernel': img(k, 8192)},
            'configurations': {'default': b'conf\0', 'conf': {'fdt': b'fdt\0', 'kernel': b'kernel\0'}}}
    return fdt(tree).ljust(4096, b'\0') + d.ljust(4096, b'\0') + k


def make_bin(uboot, boot, system, boards=BOARDS, skip=()):
    body, parts = b'', []
    for n, data in (('uboot', uboot), ('boot', boot), ('system', system)):
        pos = 2048 + len(body)
        body += data + b'\0' * (-len(data) % 2048)
        parts += [(n + s, pos, len(data)) for s in ('_a', '_b') if n + s not in skip]
    head = bytearray(2048)
    head[:4] = b'RKAF'
    struct.pack_into('<I', head, 0x88, len(parts))
    for i, (n, pos, size) in enumerate(parts):
        struct.pack_into(U.RK_PART, head, 0x8c + i * 112, n.encode(), b'x.img', 0, pos, 0, 0, size)
    img = bytes(head) + body + b'CRC!'
    rk = bytearray(0x66)
    rk[:4] = b'RKFW'
    struct.pack_into('<II', rk, 33, 0x66, len(img))
    rk = bytes(rk) + img
    rk += hashlib.md5(rk).hexdigest().encode()
    off, entries, data = struct.calcsize(U.UP_HEADER) + 4 * 32, b'', b''
    for typ, d in enumerate((rk, b'main', b'head', boards.encode() + b'\n')):
        entries += summed(struct.pack(U.UP_ENTRY, typ, 0, off, len(d), hashlib.md5(d).digest()), 2)
        data += d
        off += len(d)
    raw = struct.pack(U.UP_HEADER, b'SNMK', 2, 0, b'9.9.9', b'20260101000000', 4, 0, 0, bytes(8))
    return summed(raw, 6) + entries + data


def ab(a, b, last=1):
    raw = struct.pack('>4sBB2s4s4sB11s', b'\0AB0', 1, 0, b'\0\0', bytes(a + [0]), bytes(b + [0]),
                      last, bytes(11))
    return bytes(2048) + raw + struct.pack('>I', zlib.crc32(raw)) + bytes(4096)


class Moonraker(http.server.BaseHTTPRequestHandler):
    klippy, state = 'ready', 'standby'

    def do_GET(self):
        r = {'klippy_state': self.klippy} if 'info' in self.path else \
            {'status': {'print_stats': {'state': self.state}}}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({'result': r}).encode())

    def log_message(self, *_):
        pass


class Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        for n in ('parts', 'oem', 'run', 'sys/home/lava/firmware_MCU', 'sys/etc/init.d'):
            os.makedirs(os.path.join(self.d, n))
        self.put('sys/home/lava/firmware_MCU/VERSION', BOARDS.encode())
        self.put('sys/etc/init.d/S60klipper', b'systemUpgrade.sh check-restore\n')
        self.put('oem/.debug', b'')
        self.put('oem/.printer_data', b'')
        self.put('oem/keep', b'')
        self.put('cmdline', b'ro android_slotsufix=_b\n')
        for n, size in SIZES.items():
            for s in '_a', '_b':
                self.put('parts/' + n + s, (n + s).encode().ljust(size, b'\xaa'))
        self.put('parts/misc', ab([14, 0, 1], [15, 0, 1]))
        # the mount: a stand-in that puts the made-up system there
        self.tool('mount', 'for d; do :; done; cp -R "%s/sys/." "$d"' % self.d)
        self.tool('umount', 'rm -rf "$1"/*')
        self.new = {'uboot': os.urandom(SIZES['uboot']), 'boot': boot_img(),
                    'system': b'hsqs' + os.urandom((3 << 20) + 777)}
        self.web = http.server.HTTPServer(('127.0.0.1', 0), Moonraker)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        Moonraker.klippy, Moonraker.state = 'ready', 'standby'
        self.env = dict(os.environ, KILN_PARTS=self.d + '/parts', KILN_OEM=self.d + '/oem',
                        KILN_SLOT=BIN + '/u1-slot', KILN_MISC=self.d + '/parts/misc',
                        KILN_CMDLINE=self.d + '/cmdline', KILN_RUN=self.d + '/run',
                        KILN_MOUNT=self.d + '/mount', KILN_UMOUNT=self.d + '/umount',
                        KILN_MOONRAKER='http://127.0.0.1:%d' % self.web.server_port)

    def tearDown(self):
        self.web.shutdown()
        self.web.server_close()
        self.tmp.cleanup()

    def put(self, name, data):
        with open(os.path.join(self.d, name), 'wb') as f:
            f.write(data)

    def get(self, name):
        with open(os.path.join(self.d, name), 'rb') as f:
            return f.read()

    def tool(self, name, text):
        self.put(name, b'#!/bin/sh\n' + text.encode() + b'\n')
        os.chmod(os.path.join(self.d, name), 0o755)

    def all(self):
        return {n: self.get('parts/' + n) for n in os.listdir(self.d + '/parts')}

    def slots(self):
        raw = self.get('parts/misc')[2048:2080]
        self.assertEqual(struct.unpack('>I', raw[28:])[0], zlib.crc32(raw[:28]))
        return list(raw[8:11]), list(raw[12:15])

    def run_it(self, *args, **env):
        # -I, as on the printer, and the tool's own environment names
        r = subprocess.run([sys.executable, '-I', BIN + '/u1-update', *args],
                           env=dict(self.env, **env), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True)
        return r.returncode, r.stdout

    def bin(self, **kw):
        self.put('f.bin', make_bin(**dict(self.new, **kw)))
        return self.d + '/f.bin'

    def refused(self, why, f, *args, code=3):
        before = self.all()
        rc, out = self.run_it('install', f, *args)
        self.assertEqual((rc, why in out), (code, True), out)
        self.assertEqual(self.all(), before, 'something was written')
        self.assertTrue(os.path.exists(self.d + '/oem/.debug'))

    def test_install(self):
        before = self.all()
        rc, out = self.run_it('install', self.bin())
        self.assertEqual(rc, 0, out)
        for n, data in self.new.items():
            self.assertEqual(self.get('parts/%s_a' % n)[:len(data)], data)
            self.assertEqual(self.get('parts/%s_b' % n), before[n + '_b'])
        self.assertEqual(self.slots(), ([15, 7, 0], [14, 0, 1]))
        self.assertEqual(os.listdir(self.d + '/oem'), ['keep'])
        self.assertEqual([n for n in os.listdir(self.d + '/run')], ['u1-update.lock'])

    def test_other_direction(self):
        self.put('cmdline', b'android_slotsufix=_a')
        rc, out = self.run_it('install', self.bin())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.get('parts/system_b')[:4], b'hsqs')
        self.assertEqual(self.slots(), ([14, 0, 1], [15, 7, 0]))

    def test_check_writes_nothing(self):
        before = self.all()
        rc, out = self.run_it('check', self.bin())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.all(), before)

    def test_damage(self):
        good = make_bin(**self.new)
        for at in (0, 9, 70, 130, 200, 400, 5000, 80000, 300000, len(good) // 2, len(good) - 5):
            b = bytearray(good)
            b[at] ^= 1
            self.put('f.bin', b)
            with self.subTest(at=at):
                self.refused('refused', self.d + '/f.bin')
        for n in (0, 10, 100, 1000, len(good) // 2, len(good) - 1):
            self.put('f.bin', good[:n])
            with self.subTest(size=n):
                self.refused('refused', self.d + '/f.bin')

    def test_refusals(self):
        self.refused("Kiln OS's file", self.bin(boot=boot_img(b'Kiln OS 1.0')))
        bad = bytearray(self.new['boot'])
        bad[-1] ^= 1            # the .bin's sums are right, the kernel's hash isn't
        self.refused('would not start', self.bin(boot=bytes(bad)))
        self.refused('the partition holds', self.bin(system=b'hsqs' + bytes(5 << 20)))
        self.refused('not a squashfs', self.bin(system=bytes(9999)))
        self.refused('no boot for slot a', self.bin(skip=('boot_a',)))
        self.refused('is not the one', self.bin(boards='20270101000000-abcdefabcd'))
        self.put('sys/etc/init.d/S60klipper', b'nothing\n')
        self.refused('by itself', self.bin())
        self.refused('failed', self.d + '/none.bin', code=1)

    def test_print(self):
        f = self.bin()
        for s in 'printing', 'paused':
            Moonraker.state = s
            self.refused('a print is running', f)
        Moonraker.state = 'odd'
        self.refused('not known', f)
        self.env['KILN_MOONRAKER'] = 'http://127.0.0.1:9'
        self.refused('does not answer', f)
        self.assertEqual(self.run_it('install', f, '--no-print-check')[0], 0)

    def test_klipper_down(self):
        Moonraker.klippy = 'shutdown'
        self.assertEqual(self.run_it('install', self.bin())[0], 0)

    def test_trial(self):
        self.put('parts/misc', ab([14, 0, 1], [15, 5, 0]))
        self.refused('not finished starting', self.bin())

    def test_power_cut(self):
        """killed at each write: b still starts; a only once it is whole"""
        f, before = self.bin(), self.all()
        hook = ("import os,runpy,sys\nn=int(sys.argv.pop(1)); w=os.write\n"
                "def write(fd,b):\n global n\n n-=1\n"
                " if n<0:\n  w(fd,bytes(b)[:len(b)//2]); os._exit(77)\n return w(fd,b)\n"
                "os.write=write\nsys.argv=sys.argv[1:]\n"
                "runpy.run_path(sys.argv[0],run_name='__main__')\n")
        self.put('cut.py', hook.encode())
        cuts = 0
        while True:
            for n, data in before.items():
                self.put('parts/' + n, data)
            r = subprocess.run([sys.executable, self.d + '/cut.py', str(cuts), BIN + '/u1-update',
                                'install', f], env=self.env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
            if r.returncode == 0:
                break
            self.assertEqual(r.returncode, 77, r.stdout)
            self.assertEqual(self.slots(), ([0, 0, 0], [15, 0, 1]))
            cuts += 1
        self.assertGreaterEqual(cuts, 5)
        # and after a cut, the same command finishes the job
        self.assertEqual(self.slots(), ([15, 7, 0], [14, 0, 1]))

    def test_slot_tool(self):
        def slot(*a):
            return subprocess.run([sys.executable, '-I', BIN + '/u1-slot', *a], env=self.env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT).returncode
        self.assertEqual(slot('clear-other'), 0)
        self.assertEqual(self.slots(), ([0, 0, 0], [15, 0, 1]))
        self.assertNotEqual(slot('other'), 0)
        self.assertEqual(slot('failed'), 0)
        self.assertEqual(self.slots(), ([0, 0, 0], [15, 0, 1]))
        self.assertEqual(slot('written', '7'), 0)
        self.assertEqual(self.slots(), ([15, 7, 0], [14, 0, 1]))


if __name__ == '__main__':
    unittest.main()
