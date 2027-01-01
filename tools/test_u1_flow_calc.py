#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""S60u1-flow-calc (package/snapmakeru1-system) on a made-up printer: the
flow calculator comes from the other slot once, only with a known hash, runs
as klipper, and the start goes on without it. mount, umount, killall and
start-stop-daemon are stubs; mount shows a folder instead of the squashfs."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/'
                    'rootfs/etc/init.d/S60u1-flow-calc')
LIB = os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/'
                   'rootfs/usr/lib/kiln/u1-vendor.sh')
PATH = '/usr/bin/flow_calc_server'


class FlowCalc(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.put('proc/cmdline', 'root=/dev/x android_slotsufix=_a quiet\n')
        self.disk('mmcblk0', 'MMC', (('p6', 'system_a'), ('p7', 'system_b')))
        # a USB disk
        self.disk('sda', '', (('1', 'system_a'), ('2', 'system_b')))
        self.put('usr/share/kiln/vendor-files.txt',
                 '# list\n/usr/bin/rkaiq_3A_server %s camera\n'
                 '%s %s,%s why\n' % ('1' * 64, PATH, '0' * 64,
                                     hashlib.sha256(b'calc').hexdigest()))
        self.put('stock' + PATH, b'calc')
        for n, t in (('mount', 'echo "$*" >> $T/mounts; '
                               '[ -d $T/stock ] || exit 1\n'
                               'for m; do :; done; rmdir "$m"; '
                               'ln -s $T/stock "$m"'),
                     ('umount', 'rm "$1"; mkdir "$1"; '
                                'echo umount >> $T/mounts'),
                     ('logger', ':'), ('sync', ':'), ('sleep', ':'),
                     ('killall',
                      'echo "$*" >> $T/killed; [ -e $T/stray ]'),
                     ('start-stop-daemon', 'echo "$*" >> $T/ssd\n'
                      'case "$*" in *" -t "*) [ -e $T/running ];; esac')):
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

    def run_tool(self, cmd='start'):
        env = dict(os.environ, KILN_ROOT=self.d, T=self.d,
                   PATH=self.d + '/bin:' + os.environ['PATH'])
        r = subprocess.run(['sh', TOOL, cmd], env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True,
                           check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        return r.stdout

    def started(self):
        return [l for l in self.text('ssd').splitlines() if l.startswith('-S ')]

    def test_copies_once_and_runs_as_klipper(self):
        self.assertIn('flow calculator started', self.run_tool())
        with open(self.d + '/data/kiln/vendor' + PATH, 'rb') as f:
            self.assertEqual(f.read(), b'calc')
        self.assertTrue(os.access(self.d + '/data/kiln/vendor' + PATH, os.X_OK))
        self.assertIn('/dev/mmcblk0p7 ', self.text('mounts'))
        self.assertIn('ro,', self.text('mounts'))
        self.assertIn('umount', self.text('mounts'))
        self.assertFalse(os.path.exists(
            self.d + '/data/kiln/vendor/usr/bin/rkaiq_3A_server'))
        start = self.started()
        self.assertEqual(len(start), 1)
        self.assertIn('-c klipper', start[0])
        self.assertIn(self.d + '/data/kiln/vendor' + PATH
                      + ' --log-dir /home/klipper/printer_data/logs',
                      start[0])
        shutil.rmtree(self.d + '/stock')
        self.run_tool()
        self.assertEqual(self.text('mounts').count('mmcblk0p7'), 1)

    def test_running_is_not_started_twice(self):
        self.put('running', '')
        self.run_tool()
        self.assertEqual(self.started(), [])

    def test_stray_server_goes_first(self):
        self.put('stray', '')
        self.put('tmp/flow_calculator.pid', '123')
        self.run_tool()
        self.assertIn('-KILL flow_calc_server', self.text('killed'))
        self.assertFalse(os.path.exists(self.d + '/tmp/flow_calculator.pid'))
        self.assertEqual(len(self.started()), 1)

    def test_unknown_version_is_not_used(self):
        self.put('stock' + PATH, 'another version')
        out = self.run_tool()
        self.assertIn("doesn't know", out)
        self.assertIn('flow calibration is skipped', out)
        self.assertFalse(os.path.exists(self.d + '/data/kiln/vendor' + PATH))
        self.assertEqual(self.started(), [])

    def test_no_stock_system(self):
        shutil.rmtree(self.d + '/stock')
        self.assertIn('holds no system', self.run_tool())
        self.assertEqual(self.started(), [])

    def test_stop(self):
        self.put('run/u1-flow-calc.pid', '5')
        self.put('stray', '')
        self.run_tool('stop')
        self.assertIn('-K -q -p', self.text('ssd'))
        self.assertFalse(os.path.exists(self.d + '/run/u1-flow-calc.pid'))
        self.assertIn('-KILL flow_calc_server', self.text('killed'))


if __name__ == '__main__':
    unittest.main()
