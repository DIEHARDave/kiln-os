#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""S63u1-camera (package/snapmakeru1-system) on a made-up printer: the
camera's files come from the other slot once, only with a known hash, and
the start goes on without them. mount, umount and start-stop-daemon are
stubs; mount shows a folder instead of the squashfs."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/'
                    'rootfs/etc/init.d/S63u1-camera')
PROBE = os.path.join(ROOT, 'buildroot/board/snapmakeru1/'
                     'probe-features/probe-features')
LIB = os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/'
                   'rootfs/usr/lib/kiln/u1-vendor.sh')
FILES = {'/usr/bin/rkaiq_3A_server': b'server',
         '/usr/lib/librkaiq.so': b'library',
         '/etc/iqfiles/gc2053_default_JX8006.json': b'{}'}


class Camera(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.put('proc/cmdline', 'root=/dev/x android_slotsufix=_b quiet\n')
        self.disk('mmcblk0', 'MMC', (('p6', 'system_a'), ('p7', 'system_b')))
        # a USB disk
        self.disk('sda', '', (('1', 'system_a'), ('2', 'system_b')))
        self.put('sys/class/video4linux/video11/name', 'rkisp_mainpath\n')
        self.put('usr/share/kiln/vendor-files.txt', '# list\n' + ''.join(
            '%s %s,%s why it is\n'
            % (p, '0' * 64, hashlib.sha256(b).hexdigest())
            for p, b in FILES.items())
            + '/usr/bin/flow_calc_server %s another user\n'
            % hashlib.sha256(b'calc').hexdigest())
        for p, b in FILES.items():
            self.put('stock' + p, b)
        for n, t in (('mount', 'echo "$*" >> $T/mounts; '
                               '[ -d $T/stock ] || exit 1\n'
                               'for m; do :; done; rmdir "$m"; '
                               'ln -s $T/stock "$m"'),
                     ('umount', 'rm "$1"; mkdir "$1"; '
                                'echo umount >> $T/mounts'),
                     ('logger', ':'), ('sync', ':'),
                     ('start-stop-daemon',
                      'echo "$LD_LIBRARY_PATH $*" >> $T/started')):
            self.put('bin/' + n, '#!/bin/sh\n' + t + '\n')
            os.chmod(self.d + '/bin/' + n, 0o755)
        self.put('run/x', '')
        os.makedirs(self.d + '/usr/lib/kiln')
        shutil.copy(LIB, self.d + '/usr/lib/kiln/u1-vendor.sh')

    def disk(self, name, kind, parts):
        """a disk as sysfs has it: KIND in device/type (MMC: the eMMC, SD), its
        partitions linked in class/block"""
        self.put('sys/devices/%s/device/type' % name, kind + '\n')
        os.makedirs(self.d + '/sys/class/block', exist_ok=True)
        for n, p in parts:
            self.put('sys/devices/%s/%s%s/uevent' % (name, name, n),
                     'DEVNAME=%s%s\nPARTNAME=%s\n' % (name, n, p))
            os.symlink('../../devices/%s/%s%s' % (name, name, n),
                       '%s/sys/class/block/%s%s' % (self.d, name, n))

    def put(self, p, data):
        p = os.path.join(self.d, p.lstrip('/'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f:
            f.write(data if isinstance(data, bytes) else data.encode())

    def text(self, p):
        try:
            with open(os.path.join(self.d, p)) as f:
                return f.read()
        except FileNotFoundError:
            return ''

    def start(self):
        env = dict(os.environ, KILN_ROOT=self.d, T=self.d,
                   PATH=self.d + '/bin:' + os.environ['PATH'])
        r = subprocess.run(['sh', TOOL, 'start'], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        return r.stdout

    def test_first_start_copies_then_never_again(self):
        self.start()
        for p, b in FILES.items():
            with open(self.d + '/data/kiln/vendor' + p, 'rb') as f:
                self.assertEqual(f.read(), b)
        self.assertTrue(os.access(
            self.d + '/data/kiln/vendor/usr/bin/rkaiq_3A_server', os.X_OK))
        self.assertIn('/dev/mmcblk0p6 ', self.text('mounts'))
        self.assertIn('ro,', self.text('mounts'))
        self.assertIn('/data/kiln/vendor/usr/lib ', self.text('started'))
        shutil.rmtree(self.d + '/stock')
        self.start()
        self.assertEqual(self.text('mounts').count('mmcblk0p6'), 1)
        self.assertEqual(self.text('started').count('\n'), 2)
        self.assertFalse(os.path.exists(
            self.d + '/data/kiln/vendor/usr/bin/flow_calc_server'))

    def test_from_slot_a_the_other_is_b(self):
        self.put('proc/cmdline', 'android_slotsufix=_a\n')
        self.start()
        self.assertIn('/dev/mmcblk0p7 ', self.text('mounts'))

    def test_only_the_emmc(self):
        """an SD card first, with a partition of the same name: not that one"""
        shutil.rmtree(self.d + '/sys/class/block')
        shutil.rmtree(self.d + '/sys/devices')
        self.disk('mmcblk0', 'SD', (('p1', 'system_a'),))
        self.disk('mmcblk2', 'MMC', (('p6', 'system_a'), ('p7', 'system_b')))
        self.start()
        self.assertIn('/dev/mmcblk2p6 ', self.text('mounts'))
        self.assertNotIn('mmcblk0p1', self.text('mounts'))

    def test_unknown_version_is_not_used(self):
        self.put('stock/usr/lib/librkaiq.so', 'another version')
        self.assertIn("doesn't know", self.start())
        self.assertFalse(os.path.exists(
            self.d + '/data/kiln/vendor/usr/lib/librkaiq.so'))
        self.assertEqual(self.text('started'), '')
        self.assertIn('umount', self.text('mounts'))

    def test_damaged_copy_is_replaced(self):
        self.put('data/kiln/vendor/usr/bin/rkaiq_3A_server', 'half')
        self.start()
        with open(self.d + '/data/kiln/vendor/usr/bin/rkaiq_3A_server',
                  'rb') as f:
            self.assertEqual(f.read(), b'server')

    def test_no_stock_system(self):
        shutil.rmtree(self.d + '/stock')
        self.assertIn('holds no system', self.start())
        self.assertEqual(self.text('started'), '')

    def test_no_camera(self):
        self.put('sys/class/video4linux/video11/name', 'something else\n')
        self.assertEqual(self.start(), '')
        self.assertEqual(self.text('mounts'), '')

    def test_feature(self):
        env = dict(os.environ, KILN_PROBE_ROOT=self.d)
        for name, want in (('rkisp_mainpath', 'true'), ('other', 'false')):
            self.put('sys/class/video4linux/video11/name', name + '\n')
            subprocess.check_call(['sh', PROBE], env=env)
            self.assertIn(want, self.text('run/kiln/device-features.json'))


if __name__ == '__main__':
    unittest.main()
