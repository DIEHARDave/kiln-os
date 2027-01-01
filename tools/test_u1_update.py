#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""u1-update, u1-slot, u1-os and the boot picker's choice (u1-boot.sh, all in
package/snapmakeru1-system) on made-up partitions: what is written, what is
refused with nothing written, what starts after good and bad starts, and the
power going at every write (something whole must always start). Python 3, a
POSIX shell, hexdump; the files are built here, nothing of Snapmaker's."""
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
LIB = os.path.join(BIN, '../lib/kiln/u1-boot.sh')
sys.dont_write_bytecode = True
U = importlib.machinery.SourceFileLoader('u1_update',
                                         BIN + '/u1-update').load_module()
ENCODE = bytes(U.DECODE.index(i) for i in range(256))
BOARDS = '20260101000000-0123456789'
SIZES = {'uboot': 64 << 10, 'boot': 256 << 10, 'system': 4 << 20}


def summed(raw, at):
    return (raw[:at] + struct.pack('>H', sum(raw) & 0xffff)
            + raw[at + 2:]).translate(ENCODE)


def fdt(tree):
    """a small flattened tree; dicts are nodes, bytes properties"""
    names, out = b'', b''

    def node(name, d):
        nonlocal names, out
        out += struct.pack('>I', 1) + (name.encode() + b'\0').ljust(
            (len(name) + 4) & ~3, b'\0')
        for k, v in d.items():
            if isinstance(v, bytes):
                out += (struct.pack('>III', 3, len(v), len(names)) + v
                        + b'\0' * (-len(v) % 4))
                names += k.encode() + b'\0'
        for k, v in d.items():
            if isinstance(v, dict):
                node(k, v)
        out += struct.pack('>I', 2)
    node('', tree)
    out += struct.pack('>I', 9)
    head = struct.pack('>IIII', 0xd00dfeed, 56 + len(out) + len(names), 56,
                       56 + len(out))
    return head.ljust(56, b'\0') + out + names


def boot_img(description=b'made up'):
    def img(data, pos):
        return {'data-size': struct.pack('>I', len(data)),
                'data-position': struct.pack('>I', pos),
                'hash': {'algo': b'sha256\0',
                         'value': hashlib.sha256(data).digest()}}
    d, k = b'D' * 3000, os.urandom(90000)
    tree = {'description': description + b'\0',
            'images': {'fdt': img(d, 4096), 'kernel': img(k, 8192)},
            'configurations': {'default': b'conf\0',
                               'conf': {'fdt': b'fdt\0',
                                        'kernel': b'kernel\0'}}}
    return fdt(tree).ljust(4096, b'\0') + d.ljust(4096, b'\0') + k


def make_bin(uboot, boot, system, boards=BOARDS, skip=()):
    body, parts = b'', []
    for n, data in (('uboot', uboot), ('boot', boot), ('system', system)):
        pos = 2048 + len(body)
        body += data + b'\0' * (-len(data) % 2048)
        parts += [(n + s, pos, len(data)) for s in ('_a', '_b')
                  if n + s not in skip]
    head = bytearray(2048)
    head[:4] = b'RKAF'
    struct.pack_into('<I', head, 0x88, len(parts))
    for i, (n, pos, size) in enumerate(parts):
        struct.pack_into(U.RK_PART, head, 0x8c + i * 112, n.encode(), b'x.img',
                         0, pos, 0, 0, size)
    img = bytes(head) + body + b'CRC!'
    rk = bytearray(0x66)
    rk[:4] = b'RKFW'
    struct.pack_into('<II', rk, 33, 0x66, len(img))
    rk = bytes(rk) + img
    rk += hashlib.md5(rk).hexdigest().encode()
    off, entries, data = struct.calcsize(U.UP_HEADER) + 4 * 32, b'', b''
    for typ, d in enumerate((rk, b'main', b'head', boards.encode() + b'\n')):
        entries += summed(struct.pack(U.UP_ENTRY, typ, 0, off, len(d),
                                      hashlib.md5(d).digest()), 2)
        data += d
        off += len(d)
    raw = struct.pack(U.UP_HEADER, b'SNMK', 2, 0, b'9.9.9', b'20260101000000',
                      4, 0, 0, bytes(8))
    return summed(raw, 6) + entries + data


def ab(a, b, last=1):
    raw = struct.pack('>4sBB2s4s4sB11s', b'\0AB0', 1, 0, b'\0\0',
                      bytes(a + [0]), bytes(b + [0]), last, bytes(11))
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
        for n in ('parts', 'oem', 'run', 'sys/home/lava/firmware_MCU',
                  'sys/etc/init.d'):
            os.makedirs(os.path.join(self.d, n))
        self.put('sys/home/lava/firmware_MCU/VERSION', BOARDS.encode())
        self.put('sys/etc/init.d/S60klipper',
                 b'systemUpgrade.sh check-restore\n')
        self.put('oem/.debug', b'')
        self.put('oem/.printer_data', b'')
        self.put('oem/keep', b'')
        self.put('cmdline', b'ro android_slotsufix=_b\n')
        for n, size in SIZES.items():
            for s in '_a', '_b':
                self.put('parts/' + n + s,
                         (n + s).encode().ljust(size, b'\xaa'))
        self.put('parts/misc', ab([14, 0, 1], [15, 0, 1]))
        # the mount: a stand-in that puts the made-up system there
        self.tool('mount', 'for d; do :; done; cp -R "%s/sys/." "$d"' % self.d)
        self.tool('umount', 'rm -rf "$1"/*')
        self.new = {'uboot': os.urandom(SIZES['uboot']), 'boot': boot_img(),
                    'system': b'hsqs' + os.urandom((3 << 20) + 777)}
        self.web = http.server.HTTPServer(('127.0.0.1', 0), Moonraker)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        Moonraker.klippy, Moonraker.state = 'ready', 'standby'
        self.tool('crc32', 'exec "%s" -c "import sys, zlib; '
                  'print(\'%%08x\' %% '
                  'zlib.crc32(sys.stdin.buffer.read()))"' % sys.executable)
        self.put('device.json', b'{"id": "snapmakeru1"}')
        os.makedirs(self.d + '/os')
        self.env = dict(os.environ, KILN_PARTS=self.d + '/parts',
                        KILN_OEM=self.d + '/oem',
                        PATH=self.d + ':' + os.environ['PATH'],
                        KILN_OS=BIN + '/u1-os',
                        KILN_OS_DIR=self.d + '/os', KILN_BOOT_LIB=LIB,
                        KILN_RUNNING='r',
                        KILN_BOOT=self.d + '/parts/boot_b',
                        KILN_DEVICE_JSON=self.d + '/device.json',
                        KILN_SLOT=BIN + '/u1-slot',
                        KILN_MISC=self.d + '/parts/misc',
                        KILN_CMDLINE=self.d + '/cmdline',
                        KILN_RUN=self.d + '/run',
                        KILN_MOUNT=self.d + '/mount',
                        KILN_UMOUNT=self.d + '/umount',
                        KILN_MOONRAKER=('http://127.0.0.1:%d'
                                        % self.web.server_port))

        self.assertEqual(self.sh_tool('u1-os', 'confirm')[0], 0)

    def sh_tool(self, name, *args, **env):
        r = subprocess.run([BIN + '/' + name, *args], env=dict(self.env, **env),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False)
        return r.returncode, r.stdout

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
        return {n: self.get('parts/' + n)
                for n in os.listdir(self.d + '/parts')}

    def slots(self):
        raw = self.get('parts/misc')[2048:2080]
        self.assertEqual(struct.unpack('>I', raw[28:])[0], zlib.crc32(raw[:28]))
        return list(raw[8:11]), list(raw[12:15])

    def run_it(self, *args, **env):
        # -I, as on the printer, and the tool's own environment names
        r = subprocess.run([sys.executable, '-I', BIN + '/u1-update', *args],
                           env=dict(self.env, **env), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, check=False)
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
        self.assertEqual([n for n in os.listdir(self.d + '/run')],
                         ['u1-update.lock'])

    def test_other_direction(self):
        self.put('cmdline', b'android_slotsufix=_a')
        self.env['KILN_BOOT'] = self.d + '/parts/boot_a'
        self.sh_tool('u1-os', 'confirm')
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
        for at in (0, 9, 70, 130, 200, 400, 5000, 80000, 300000, len(good) // 2,
                   len(good) - 5):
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
        self.refused('for another printer',
                     self.bin(boot=boot_img(b'Kiln OS 1.0')))
        bad = bytearray(self.new['boot'])
        # the .bin's sums are right, the kernel's hash isn't
        bad[-1] ^= 1
        self.refused('would not start', self.bin(boot=bytes(bad)))
        self.refused('the partition holds',
                     self.bin(system=b'hsqs' + bytes(5 << 20)))
        self.refused('not a squashfs', self.bin(system=bytes(9999)))
        self.refused('no boot for slot a', self.bin(skip=('boot_a',)))
        self.refused('is not the one',
                     self.bin(boards='20270101000000-abcdefabcd'))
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
        self.refused('not finished yet', self.bin())

    def test_power_cut(self):
        """killed at each write: b still starts; a only once it is whole"""
        f, before = self.bin(), self.all()
        hook = ("import os,runpy,sys\nn=int(sys.argv.pop(1)); w=os.write\n"
                "def write(fd,b):\n global n\n n-=1\n"
                " if n<0:\n  w(fd,bytes(b)[:len(b)//2]); os._exit(77)\n"
                " return w(fd,b)\n"
                "os.write=write\nsys.argv=sys.argv[1:]\n"
                "runpy.run_path(sys.argv[0],run_name='__main__')\n")
        self.put('cut.py', hook.encode())
        cuts = 0
        while True:
            for n, data in before.items():
                self.put('parts/' + n, data)
            r = subprocess.run([sys.executable, self.d + '/cut.py', str(cuts),
                                BIN + '/u1-update', 'install', f], env=self.env,
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, check=False)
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
            return subprocess.run([sys.executable, '-I', BIN + '/u1-slot', *a],
                                  env=self.env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT,
                                  check=False).returncode
        self.assertEqual(slot('clear-other'), 0)
        self.assertEqual(self.slots(), ([0, 0, 0], [15, 0, 1]))
        self.assertNotEqual(slot('other'), 0)
        self.assertEqual(slot('failed'), 0)
        self.assertEqual(self.slots(), ([0, 0, 0], [15, 0, 1]))
        self.assertEqual(slot('written', '7'), 0)
        self.assertEqual(self.slots(), ([15, 7, 0], [14, 0, 1]))

    def test_other_keeps_changes(self):
        def other(*a):
            return subprocess.run([sys.executable, '-I', BIN + '/u1-slot',
                                   'other', *a],
                                  env=dict(self.env,
                                           KILN_OEM_DIR=self.d + '/oem2'),
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT,
                                  check=False).returncode
        os.makedirs(self.d + '/oem2')
        before = self.slots()
        # nothing was changed there
        self.assertNotEqual(other('--keep-changes'), 0)
        self.assertEqual((self.slots(), os.listdir(self.d + '/oem2')),
                         (before, []))
        os.makedirs(self.d + '/oem2/overlay/upper')
        self.assertEqual(other(), 0)
        self.assertEqual(os.listdir(self.d + '/oem2'), ['overlay'])
        self.assertEqual(other('--keep-changes', '5'), 0)
        self.assertEqual(sorted(os.listdir(self.d + '/oem2')),
                         ['.debug', '.printer_data', 'overlay'])
        self.assertEqual(self.slots(), ([15, 5, 0], [14, 0, 1]))

    def test_return_stock(self):
        """HelixScreen's Return to Snapmaker firmware: the hook the agent
        runs"""
        def hook(**env):
            r = subprocess.run([LIB.replace('u1-boot.sh',
                                            'device/return-stock'),
                                '--no-reboot'],
                               env=dict(self.env,
                                        PATH=self.d + ':' + BIN + ':'
                                             + self.env['PATH'],
                                        KILN_OTHER_MNT=self.d + '/other',
                                        KILN_OTHER_DEV='x',
                                        KILN_OEM_DIR=self.d + '/oem2', **env),
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, check=False)
            return r.returncode, r.stdout
        start = self.get('parts/misc')
        os.makedirs(self.d + '/oem2/overlay/upper')
        # Snapmaker's: as after its own update
        rc, out = hook()
        self.assertEqual((rc, self.slots()), (0, ([15, 3, 0], [14, 0, 1])), out)
        self.assertEqual(os.listdir(self.d + '/oem2'), ['overlay'])
        # one that keeps its changes in an overlay: with them
        self.put('parts/misc', start)
        self.put('sys/etc/init.d/S01aoverlayfs', b'')
        rc, out = hook()
        self.assertEqual((rc, self.slots()), (0, ([15, 3, 0], [14, 0, 1])), out)
        self.assertEqual(sorted(os.listdir(self.d + '/oem2')),
                         ['.debug', '.printer_data', 'overlay'])
        # its changes can't be kept now (/oem busy, or not writable): nothing
        # set
        self.put('parts/misc', start)
        os.unlink(self.d + '/oem2/.debug')
        os.mkdir(self.d + '/oem2/.debug')
        rc, out = hook()
        self.assertEqual((rc, "can't be kept now" in out), (3, True), out)
        self.assertEqual(self.get('parts/misc'), start)
        os.rmdir(self.d + '/oem2/.debug')
        # refused, nothing set: another Kiln OS there, damaged, empty, start
        # not confirmed
        os.makedirs(self.d + '/sys/etc/kiln')
        for misc, why in ((start, 'holds Kiln OS too'), (start, 'is damaged'),
                          (ab([0, 0, 0], [15, 0, 1]),
                           'no firmware in the other slot'),
                          (ab([14, 0, 1], [15, 2, 0]), 'has not finished')):
            if 'damaged' in why:
                self.tool('mount', 'exit 32')
            self.put('parts/misc', misc)
            rc, out = hook()
            self.assertEqual((rc, why in out), (3, True), out)
            self.assertEqual(self.get('parts/misc'), misc)

    # ------------------------------------------------ Kiln OS's own systems

    def kiln_bin(self, kernel=None):
        os.makedirs(self.d + '/sys/etc/kiln', exist_ok=True)
        os.makedirs(self.d + '/sys/usr/lib/kiln', exist_ok=True)
        self.put('sys/etc/kiln/device.json', b'{"id": "snapmakeru1"}')
        self.put('sys/usr/lib/kiln/u1-boot.sh', b'x')
        self.kernel = kernel or boot_img(b'Kiln OS')
        return self.bin(boot=self.kernel)

    def state(self):
        rc, out = self.sh_tool('u1-os', 'show')
        self.assertEqual(rc, 0, out)
        return dict(l.split('=') for l in out.splitlines())

    def pick(self, good, data='ok'):
        """one run of the picker; good: the systems that mount. data: the data
        partition is ok, bad (it can't be used) or crash (the check never
        returns: the printer restarts). The data partition's use is the last
        word: 'r -' a start without it"""
        up = {'ok': 'return 0', 'bad': 'return 1',
              'crash': 'echo crash >&2; exit 0'}[data]
        text = ('. "%s"\nu1_boot_init || exit 9\n'
                'usable() { case "%s" in *$1*) return 0 ;; esac; return 1; }\n'
                'data_up() { touch "$KILN_RUN/data-tried"; %s; }\n'
                'pick >/dev/null; echo $what; '
                '[ $what != other ] || avb_other || echo stuck\n'
                % (LIB, good, up))
        tried = self.d + '/run/data-tried'
        if os.path.exists(tried):
            os.unlink(tried)
        r = subprocess.run(['sh', '-c', text], env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        out = r.stdout.strip()
        self.used_data = os.path.exists(tried)
        return out

    def disk(self, name, kind, parts):
        """a disk in fake-sys as the kernel lays it out: KIND in device/type
        (MMC: the eMMC), its partitions linked in class/block"""
        base = self.d + '/fake-sys'
        os.makedirs(base + '/devices/%s/device' % name, exist_ok=True)
        os.makedirs(base + '/class/block', exist_ok=True)
        with open(base + '/devices/%s/device/type' % name, 'w') as f:
            f.write(kind + '\n')
        for n, p in parts:
            os.makedirs(base + '/devices/%s/%s%s' % (name, name, n))
            with open(base + '/devices/%s/%s%s/uevent' % (name, name, n),
                      'w') as f:
                f.write('DEVNAME=%s%s\nPARTNAME=%s\n' % (name, n, p))
            os.symlink('../../devices/%s/%s%s' % (name, name, n),
                       base + '/class/block/%s%s' % (name, n))

    def rescue_start(self):
        """the boot picker's order with a rescue stick plugged in: rescue,
        else pick"""
        text = ('. "%s"\nu1_boot_init || exit 9\n'
                'rescue() { return 0; }\n'
                'data_up() { echo crash >&2; exit 0; }\n'
                'if rescue; then what=u; else pick >/dev/null; fi; '
                'echo $what\n' % LIB)
        r = subprocess.run(['sh', '-c', text], env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False)
        return r.stdout.strip()

    def good_images(self):
        good = 'r'
        for n in '12':
            try:
                img, want = (self.get('os/%s.img' % n),
                             self.get('os/%s.sha256' % n))
            except FileNotFoundError:
                continue
            if hashlib.sha256(img).hexdigest().encode() == want.strip():
                good += n
        return good

    def uboot(self, kernels):
        """what U-Boot does until a kernel starts: the slot"""
        for _ in range(20):
            s = [list(x) for x in self.slots()]
            can = [i for i in (0, 1) if s[i][0] and (s[i][2] or s[i][1])]
            self.assertTrue(can, 'no slot starts')
            i = max(can, key=lambda i: (s[i][0], -i))
            if not s[i][2]:
                s[i][1] -= 1
                raw = ab(s[0], s[1],
                         self.get('parts/misc')[2048 + 16])[2048:2080]
                misc = bytearray(self.get('parts/misc'))
                misc[2048:2080] = raw
                self.put('parts/misc', misc)
            img = self.get('parts/boot_' + 'ab'[i])
            if any(img.startswith(k) for k in kernels):
                return 'ab'[i]
        self.fail('U-Boot never gets a kernel')

    def test_kiln_install(self):
        before = self.all()
        rc, out = self.run_it('install', self.kiln_bin())
        self.assertEqual(rc, 0, out)
        after = self.all()
        self.assertEqual({n for n in after if after[n] != before[n]},
                         {'misc', 'boot_b'})
        self.assertEqual(after['boot_b'][:len(self.kernel)], self.kernel)
        self.assertEqual(self.get('os/1.img'), self.new['system'])
        self.assertEqual(self.slots(), ([14, 0, 1], [15, 7, 0]))
        self.assertTrue(os.path.exists(self.d + '/oem/.debug'))
        self.assertEqual(self.uboot([self.kernel]), 'b')
        self.assertEqual(self.pick('r1'), '1')
        self.assertEqual(self.sh_tool('u1-os', 'confirm',
                                      KILN_RUNNING='1')[0], 0)
        self.sh_tool('u1-slot', 'confirm')
        self.assertEqual(self.state()['ORDER'], '1r')
        # the next one: the other image, the same kernel, no slot on trial
        self.env['KILN_RUNNING'] = '1'
        self.new['system'] = b'hsqs' + os.urandom(70000)
        rc, out = self.run_it('install', self.kiln_bin(self.kernel))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.state()['ORDER'], '21r')
        self.assertEqual(self.slots()[1], [15, 0, 1])
        self.assertEqual(self.pick('r12'), '2')
        # it doesn't work: the health check says so
        self.assertEqual(self.sh_tool('u1-os', 'failed',
                                      KILN_RUNNING='2')[0], 0)
        self.assertEqual(self.pick('r12'), '1')
        self.assertEqual(self.state()['CONFIRMED'], '1')
        self.assertNotEqual(self.sh_tool('u1-os', 'failed')[0], 0)

    def test_kiln_refusals(self):
        self.put('parts/misc', self.get('parts/misc').replace(
            ab([14, 0, 1], [15, 0, 1])[2048:2080],
            ab([0, 0, 0], [15, 0, 1])[2048:2080]))
        self.refused('no working system', self.kiln_bin())
        self.assertEqual(os.listdir(self.d + '/os'), [])
        self.put('sys/etc/kiln/device.json', b'{"id": "ad5x"}')
        self.refused('for another printer', self.d + '/f.bin')

    def squash(self, kernel=None):
        self.kiln_bin(kernel)
        os.makedirs(self.d + '/sys/boot', exist_ok=True)
        self.put('sys/boot/kiln-boot.img', self.kernel)
        self.put('sys/etc/kiln-version', b'VERSION=9.9.9\n')
        self.put('u.squashfs', self.new['system'])
        return (self.d + '/u.squashfs',
                '--sha256=' + hashlib.sha256(self.new['system']).hexdigest())

    def test_update_file(self):
        """the published update, through the agent's os-update"""
        before = self.all()
        f, s = self.squash()
        r = subprocess.run(['sh',
                            ROOT + '/buildroot/board/snapmakeru1/os-update',
                            'install', f, s[9:]],
                           env=dict(self.env,
                                    KILN_U1_UPDATE=BIN + '/u1-update'),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('Kiln OS 9.9.9 is system 1', r.stdout)
        after = self.all()
        self.assertEqual({n for n in after if after[n] != before[n]},
                         {'misc', 'boot_b'})
        self.assertEqual(after['boot_b'][:len(self.kernel)], self.kernel)
        self.assertEqual(self.get('os/1.img'), self.new['system'])
        self.assertEqual(self.uboot([self.kernel]), 'b')
        self.assertEqual(self.pick('r1'), '1')
        # on trial: not another one now
        r = subprocess.run(['sh',
                            ROOT + '/buildroot/board/snapmakeru1/os-update',
                            'install', f, s[9:]],
                           env=dict(self.env, KILN_RUNNING='1',
                                    KILN_U1_UPDATE=BIN + '/u1-update'),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1][:42]),
                         (3, 'os-update: start-up has not finished yet: '),
                         r.stdout)

    def test_from_a_usb_stick(self):
        """the rescue start: it never touches the systems' state by itself, and
        installs also when the one on the eMMC is still on trial"""
        f, s = self.squash()
        self.assertEqual(self.run_it('install', f, s)[0], 0)
        self.assertEqual(self.pick('r1'), '1')
        before = self.all()
        u = dict(KILN_RUNNING='u')
        self.sh_tool('u1-os', 'failed', **u)
        self.assertEqual(self.run_it('recovery', **u)[0], 3)
        self.assertEqual(self.all(), before)
        self.sh_tool('u1-slot', 'confirm')
        f, s = self.squash(self.kernel)
        rc, out = self.run_it('install', f, s, **u)
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.state()['ORDER'], self.state()['CONFIRMED']),
                         ('1r', '0'))
        self.assertEqual(self.pick('r1'), '1')

    def test_update_file_refusals(self):
        f, s = self.squash()
        self.refused('needs --sha256', f)
        self.refused('not the published file', f, '--sha256=' + '0' * 64)
        self.refused('', f, '--sha256=12', code=2)
        Moonraker.state = 'printing'
        self.refused('a print is running', f, s)
        Moonraker.state = 'standby'
        bad = bytearray(self.kernel)
        bad[-5000] ^= 1
        for k, why in ((bytes(bad), 'would not start'),
                       (boot_img(), 'not Kiln OS')):
            self.squash(k)
            self.refused(why, f, s)
        os.unlink(self.d + '/sys/boot/kiln-boot.img')
        self.refused('no kernel in it', f, s)
        self.put('sys/etc/kiln/device.json', b'{"id": "ad5x"}')
        self.refused('for another printer', f, s)
        self.assertEqual(os.listdir(self.d + '/os'), [])
        self.assertEqual(os.listdir(self.d + '/run'), ['u1-update.lock'])

    def test_recovery(self):
        """written from the running, confirmed system; a cut at any write leaves
        no recovery that starts half written"""
        self.assertEqual(self.run_it('recovery')[0], 0)
        f, s = self.squash()
        self.assertEqual(self.run_it('install', f, s)[0], 0)
        run = dict(KILN_RUNNING='1')
        self.assertEqual(self.pick('r1'), '1')
        before = self.all()
        self.assertEqual(self.run_it('recovery', **run)[0], 3)      # on trial
        self.assertEqual(self.all(), before)
        self.sh_tool('u1-slot', 'confirm')
        self.sh_tool('u1-os', 'confirm', **run)
        before, new = self.all(), self.new['system']
        Moonraker.state = 'printing'
        self.assertEqual(self.run_it('recovery', **run)[0], 3)
        self.assertEqual(self.all(), before)
        Moonraker.state = 'standby'
        self.put('cut.py', (
            "import os,runpy,sys\nn=int(sys.argv.pop(1)); w=os.write\n"
            "def write(fd,b):\n global n\n n-=1\n"
            " if n<0:\n"
            "  len(b)>512 and w(fd,bytes(b)[:len(b)//2]); os._exit(77)\n"
            " return w(fd,b)\n"
            "os.write=write\nsys.argv=sys.argv[1:]\n"
            "runpy.run_path(sys.argv[0],run_name='__main__')\n").encode())
        cuts = 0
        while True:
            self.put('parts/system_b', before['system_b'])
            r = subprocess.run([sys.executable, self.d + '/cut.py', str(cuts),
                                BIN + '/u1-update', 'recovery'],
                               env=dict(self.env, **run),
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, check=False)
            got = self.get('parts/system_b')
            if r.returncode == 0:
                break
            self.assertEqual(r.returncode, 77, r.stdout)
            self.assertFalse(os.path.exists(self.d + '/os/r.sha256'))
            if got[:4] == b'hsqs' and got[:len(new)] != new:
                self.fail('half written, and it would mount')
            cuts += 1
        self.assertGreater(cuts, 3)
        self.assertEqual(got[:len(new)], new)
        after = self.all()
        self.assertEqual({n for n in after if after[n] != before[n]},
                         {'system_b'})
        self.assertEqual(self.get('os/r.sha256'), self.get('os/1.sha256'))
        self.assertEqual(self.run_it('recovery', **run)[0], 0)
        self.assertEqual(self.get('parts/system_b')[:len(new)], new)
        # a firmware file from Snapmaker's system rewrote the partition, and
        # the note still names system 1: the partition decides
        self.put('parts/system_b', before['system_b'])
        self.assertEqual(self.run_it('recovery', **run)[0], 0)
        self.assertEqual(self.get('parts/system_b')[:len(new)], new)
        # it runs: note dropped
        self.assertEqual(self.run_it('recovery')[0], 0)
        self.assertFalse(os.path.exists(self.d + '/os/r.sha256'))

    def test_picker(self):
        slot = self.sh_tool
        self.put('os/1.img', b'1')
        self.put('os/2.img', b'2')
        slot('u1-os', 'use', '1')
        slot('u1-os', 'use', '2', KILN_RUNNING='1')
        self.assertEqual(self.state()['ORDER'], '21r')
        # starts that never finish: 3 of the new one, 5 of each before it
        self.assertEqual([self.pick('12r') for _ in range(14)],
                         ['2'] * 3 + ['1'] * 5 + ['r'] * 5 + ['other'])
        self.assertEqual(self.slots(), ([14, 0, 1], [0, 0, 0]))

    def test_picker_quick_power_cycles(self):
        self.put('os/1.img', b'1')
        self.sh_tool('u1-os', 'use', '1')
        self.pick('1r')
        self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        for _ in range(10):
            self.assertEqual([self.pick('1r') for _ in range(4)], ['1'] * 4)
            self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')

    def test_picker_data_needs_repair(self):
        """the data partition can't be used: the recovery steps in, and the
        order stays for the next start"""
        self.put('os/1.img', b'1')
        self.sh_tool('u1-os', 'use', '1')
        self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        self.assertEqual(self.pick('1r', data='bad'), 'r')
        self.sh_tool('u1-os', 'confirm')
        self.assertEqual(self.state()['ORDER'], '1r')
        self.assertEqual(self.pick('1r'), '1')
        # for good: it ends, in Snapmaker's slot when nothing works
        got = [self.pick('1r', data='bad') for _ in range(12)]
        self.assertEqual(got[0], 'r')
        self.assertIn('other', got)

    def test_picker_data_crashes(self):
        """the check or the mount of the data partition never returns: each
        start counts all the same, and the recovery starts without it"""
        self.put('os/1.img', b'1')
        self.put('os/2.img', b'2')
        self.sh_tool('u1-os', 'use', '1')
        self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        self.sh_tool('u1-os', 'use', '2', KILN_RUNNING='1')
        got = [self.pick('12r', data='crash') for _ in range(9)]
        # 2 on trial: 3 starts, 1 confirmed: 5, and then not the recovery's
        self.assertEqual(got, ['crash'] * 8 + ['r'])
        self.assertFalse(self.used_data)
        for _ in range(6):
            self.sh_tool('u1-os', 'confirm')
            self.assertEqual(self.pick('12r', data='crash'), 'r')
            self.assertFalse(self.used_data)
        # the stick comes first, and the picker counts nothing for it
        before = self.state()
        self.assertEqual(self.rescue_start(), 'u')
        self.assertEqual(self.state(), before)

    def test_picker_recovery_interrupted(self):
        """the recovery's start ends before S99, by the power: the next ones
        use the data partition all the same. Only a check that says no, or
        never comes back three times in a row, leaves it out"""
        self.assertEqual(self.state()['ORDER'], 'r')
        for _ in range(4):
            self.assertEqual(self.pick('r'), 'r')
            self.assertTrue(self.used_data)
        self.sh_tool('u1-os', 'confirm')
        # the power goes in the check itself: twice is not three times
        for _ in range(3):
            self.assertEqual([self.pick('r', data=d)
                              for d in ('crash', 'crash', 'ok')],
                             ['crash', 'crash', 'r'])
            self.assertTrue(self.used_data)
            self.sh_tool('u1-os', 'confirm')
        self.assertEqual([self.pick('r', data='crash') for _ in range(4)],
                         ['crash'] * 3 + ['r'])
        self.assertFalse(self.used_data)
        # no other slot to give it to: not back into the crash
        self.put('parts/misc', self.get('parts/misc').replace(
            ab([14, 0, 1], [15, 0, 1])[2048:2080],
            ab([0, 0, 0], [15, 0, 1])[2048:2080]))
        self.assertEqual(self.pick('r', data='crash'), 'r')
        self.assertEqual(self.pick('r', data='crash').split(),
                         ['other', 'stuck'])
        self.assertFalse(self.used_data)

    def test_state_without_nodata(self):
        """the state's NODATA is there only when it isn't 0"""
        def words():
            return (self.get('parts/misc')[2 << 20:(2 << 20) + 512]
                    .rstrip(b'\0').split())
        self.assertEqual(len(words()), 7)
        self.pick('r', data='bad')
        self.assertEqual((len(words()), self.state()['NODATA']), (8, '3'))
        misc = bytearray(self.get('parts/misc'))
        misc[(2 << 20) + 20] ^= 1       # a damaged one is none
        self.put('parts/misc', misc)
        self.assertEqual(self.state()['NODATA'], '0')

    def slot_script(self, *args, **env):
        """S99kiln-slot, with printer-health a stand-in that notes its mode"""
        with open(BIN + '/../../etc/init.d/S99kiln-slot') as f:
            text = f.read()
        for a, b in (('/usr/libexec/kiln/printer-health', self.d + '/health'),
                     ('/etc/kiln/health.conf', self.d + '/health.conf'),
                     ('/run/kiln-booted', self.d + '/run/booted'),
                     ('/data/', self.d + '/data/'),
                     ('setsid ', ''), ('/dev/kmsg', '/dev/null'),
                     ('sleep 120', 'false')):
            text = text.replace(a, b)
        self.tool('health', 'echo "$1" >> "%s/modes"' % self.d)
        for n in 'u1-os', 'u1-slot':
            self.tool(n, 'exec "%s/%s" "$@"' % (BIN, n))
        self.put('health.conf', b'CONFIRM=printer-stack\n')
        self.put('modes', b'')
        self.put('S99', text.replace('&\n', '\n').encode())
        r = subprocess.run(['sh', self.d + '/S99', *args],
                           env=dict(self.env, **env),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        return self.get('modes').decode().split()

    def test_data_error_in_a_trial(self):
        """the data partition can't be used at the first start of an update:
        the recovery stepping in is no verdict on the new system"""
        self.put('os/1.img', b'1')
        self.put('os/2.img', b'2')
        self.sh_tool('u1-os', 'use', '1')
        self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        for kernel in False, True:
            self.sh_tool('u1-os', 'use', '2', KILN_RUNNING='1')
            # with a new kernel: the slot is on trial
            if kernel:
                self.put('parts/misc', self.get('parts/misc').replace(
                    ab([14, 0, 1], [15, 0, 1])[2048:2080],
                    ab([14, 0, 1], [15, 6, 0])[2048:2080]))
                self.sh_tool('u1-os', 'kernel',
                             self.sh_tool('u1-os', 'show')[1] and '0')
            self.assertEqual(self.pick('12r', data='bad'), 'r')
            self.assertEqual(self.slot_script('start'), ['watch'])
            self.assertEqual(self.slots(), ([14, 0, 1], [15, 0, 1]))
            st = self.state()
            self.assertEqual((st['ORDER'], st['CONFIRMED'], st['STARTS']),
                             ('21r', '0', '0'))
            # a failed check from here doesn't cost the slot either
            self.slot_script('failed', 'x')
            self.assertEqual((self.slots()[1], self.state()['ORDER']),
                             ([15, 0, 1], '21r'))
            # the partition works again: 2, still on trial; it fails: 1
            self.assertEqual(self.pick('12r'), '2')
            self.assertEqual(self.slot_script('start', KILN_RUNNING='2'),
                             ['try'])
            self.slot_script('failed', 'x', KILN_RUNNING='2')
            self.assertEqual((self.state()['ORDER'], self.pick('12r')),
                             ('1r', '1'))
            self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        # a fresh firmware file with a data partition that can't be used
        # does go back to the other slot
        self.put('parts/misc', self.get('parts/misc').replace(
            ab([14, 0, 1], [15, 0, 1])[2048:2080],
            ab([14, 0, 1], [15, 6, 0])[2048:2080]))
        self.assertEqual(self.pick('12r', data='bad'), 'r')
        self.assertEqual(self.slot_script('start'), ['try'])
        self.slot_script('failed', 'x')
        self.assertEqual(self.slots(), ([14, 0, 1], [0, 0, 0]))

    def test_data_check(self):
        """u1-os data and repair: the next start uses the data partition again;
        with errors nothing changes"""
        self.disk('mmcblk0', 'MMC', (('p9', 'userdata'),))
        self.pick('r', data='bad')
        self.sh_tool('u1-os', 'confirm')
        self.assertEqual(self.pick('r'), 'r')
        self.assertFalse(self.used_data)
        self.sh_tool('u1-os', 'confirm')
        self.assertEqual(self.state()['NODATA'], '3')
        self.tool('e2fsck', 'echo "e2fsck $*" >> "%s/fsck"; '
                  'exit $(cat "%s/fsck-rc")'
                  % (self.d, self.d))
        env = dict(KILN_SYS=self.d + '/fake-sys')
        self.put('fsck-rc', b'4')
        rc, out = self.sh_tool('u1-os', 'data', **env)
        self.assertEqual((rc, 'has errors' in out, self.state()['NODATA']),
                         (1, True, '3'), out)
        rc, out = self.sh_tool('u1-os', 'repair', **env)
        self.assertEqual((rc, '--yes' in out), (1, True), out)
        self.assertNotIn('-fy', self.get('fsck').decode())
        self.put('fsck-rc', b'0')
        rc, out = self.sh_tool('u1-os', 'repair', '--yes', **env)
        self.assertEqual((rc, self.state()['NODATA']), (0, '0'), out)
        self.assertEqual(self.get('fsck').decode().split('\n')[-3:],
                         ['e2fsck -fy /dev/mmcblk0p9',
                          'e2fsck -n /dev/mmcblk0p9', ''])
        self.assertEqual(self.pick('r'), 'r')
        self.assertTrue(self.used_data)

    def test_part_only_on_the_emmc(self):
        """an SD card and a USB disk with partitions of the same names"""
        self.disk('mmcblk0', 'SD', (('p1', 'misc'), ('p2', 'userdata')))
        self.disk('sda', '', (('1', 'misc'),))
        self.disk('mmcblk2', 'MMC', (('p1', 'misc'), ('p9', 'userdata')))
        r = subprocess.run(['sh', '-c', '. "%s"; part misc; part userdata; '
                            'part oem || echo none' % LIB],
                           env=dict(self.env, KILN_SYS=self.d + '/fake-sys'),
                           stdout=subprocess.PIPE, text=True, check=False)
        self.assertEqual(r.stdout.split(),
                         ['/dev/mmcblk2p1', '/dev/mmcblk2p9', 'none'])

    def test_picker_missing(self):
        self.put('os/1.img', b'1')
        self.sh_tool('u1-os', 'use', '1')
        self.assertEqual(self.pick('r'), 'r')
        # no state at all, and a damaged one: the recovery
        for data in (bytes(512), b'KILN1 1r 0 1 0 00000000 00000000\n',
                     os.urandom(512)):
            misc = bytearray(self.get('parts/misc').ljust(4 << 20, b'\0'))
            misc[2 << 20:(2 << 20) + 512] = data.ljust(512, b'\0')
            self.put('parts/misc', misc)
            self.assertEqual(self.pick('1r'), 'r')

    def test_picker_no_other_slot(self):
        self.put('parts/misc', self.get('parts/misc').replace(
            ab([14, 0, 1], [15, 0, 1])[2048:2080],
            ab([0, 0, 0], [15, 0, 1])[2048:2080]))
        self.assertEqual(self.pick('').split(), ['other', 'stuck'])
        self.assertEqual(self.slots(), ([0, 0, 0], [15, 0, 1]))

    def test_failed_kernel_then_installed_from_outside(self):
        """Kiln OS's new kernel never starts, U-Boot gives up on the slot and
        Snapmaker's system runs; from there Kiln OS's firmware file is installed
        again, with the same kernel: that system starts, not the update's"""
        rc, out = self.run_it('install', self.kiln_bin())
        self.assertEqual((rc, self.state()['TRIAL']), (0, '1'), out)
        self.assertEqual(self.uboot([self.get('parts/boot_a')]), 'a')
        self.put('cmdline_a', b'ro android_slotsufix=_a\n')
        self.sh_tool('u1-slot', 'confirm', KILN_CMDLINE=self.d + '/cmdline_a')
        misc = bytearray(self.get('parts/misc'))
        misc[2048:2080] = ab([14, 0, 1], [15, 7, 0], last=0)[2048:2080]
        self.put('parts/misc', misc)
        self.assertEqual(self.uboot([self.kernel]), 'b')
        self.assertEqual(self.pick('r1'), 'r')
        self.assertEqual((self.state()['ORDER'], self.state()['TRIAL']),
                         ('r', '0'))

    def test_firmware_file_installed_from_outside(self):
        """Snapmaker's updater put Kiln OS's file in the slot again: that one
        starts, not an older system on the data partition"""
        self.put('os/1.img', b'1')
        self.sh_tool('u1-os', 'use', '1')
        self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        misc = bytearray(self.get('parts/misc'))
        misc[2048:2080] = ab([14, 0, 1], [15, 6, 0])[2048:2080]
        self.put('parts/misc', misc)
        self.assertEqual(self.pick('1r'), 'r')
        self.assertEqual(self.state()['ORDER'], 'r')
        self.sh_tool('u1-os', 'use', '1')
        self.sh_tool('u1-os', 'confirm', KILN_RUNNING='1')
        self.sh_tool('u1-slot', 'confirm')
        self.assertEqual(self.pick('1r'), '1')
        self.put('parts/boot_b', boot_img(b'Kiln OS, another'))
        self.assertEqual(self.pick('1r'), 'r')

    def test_kiln_power_cut(self):
        """killed at each write and before each tool runs: U-Boot always gets
        a whole kernel, the picker a whole system"""
        old = boot_img(b'Kiln OS old').ljust(SIZES['boot'], b'\xaa')
        self.put('parts/boot_b', old)
        self.sh_tool('u1-os', 'confirm')
        f, before = self.kiln_bin(), self.all()
        self.put('cut.py', (
            "import os,runpy,subprocess,sys\n"
            "n=int(sys.argv.pop(1)); w=os.write; run=subprocess.run\n"
            "def step():\n global n\n n-=1\n return n<0\n"
            "def write(fd,b):\n"
            " if step():\n  w(fd,bytes(b)[:len(b)//2]); os._exit(77)\n"
            " return w(fd,b)\n"
            "def srun(*a,**k):\n if step(): os._exit(77)\n return run(*a,**k)\n"
            "os.write=write; subprocess.run=srun\nsys.argv=sys.argv[1:]\n"
            "runpy.run_path(sys.argv[0],run_name='__main__')\n").encode())
        cuts, seen = 0, set()
        while True:
            for n, data in before.items():
                self.put('parts/' + n, data)
            for n in os.listdir(self.d + '/os'):
                os.unlink(self.d + '/os/' + n)
            r = subprocess.run([sys.executable, self.d + '/cut.py', str(cuts),
                                BIN + '/u1-update', 'install', f], env=self.env,
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, check=False)
            stock = before['boot_a']
            got = self.uboot([old, self.kernel, stock])
            if got == 'b':
                what = self.pick(self.good_images())
                self.assertIn(what, ('r', '1'))
                self.assertIn(what, self.good_images())
                got += what
            seen.add(got)
            if r.returncode == 0:
                break
            self.assertEqual(r.returncode, 77, r.stdout)
            cuts += 1
        self.assertEqual(got, 'b1')
        # only the cut inside the kernel itself ends in Snapmaker's slot
        self.assertEqual(seen, {'a', 'br', 'b1'})
        self.assertGreater(cuts, 10)


if __name__ == '__main__':
    unittest.main()
