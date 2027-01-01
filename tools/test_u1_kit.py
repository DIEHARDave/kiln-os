#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/make_snapmakeru1_install.sh on a made-up system image: what is in the
kit, what it refuses, and the unpacked kit making a .bin from a made-up
Snapmaker file as its README says. Also that tools/export_public.sh has the
U1's install files. Needs zip, mksquashfs and unsquashfs."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.dont_write_bytecode = True
import test_u1bin as T  # noqa: E402

V = 'v9.8.7-rc1'
NAME = 'kiln-os-%s-snapmaker-snapmakeru1-install' % V
FILES = ['README.txt', 'SHA256SUMS', 'VERSION', 'kiln-boot.img',
         'rootfs.squashfs', 'u1bin.py']


class Kit(unittest.TestCase):
    def setUp(self):
        for t in ('zip', 'mksquashfs', 'unsquashfs'):
            if not shutil.which(t):
                self.skipTest('no ' + t)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.boot = os.urandom(12000)
        self.system = self.image('system')
        self.put('boot.img', self.boot)

    def path(self, *names):
        return os.path.join(self.d, *names)

    def put(self, name, data):
        os.makedirs(os.path.dirname(self.path(name)), exist_ok=True)
        with open(self.path(name), 'wb') as f:
            f.write(data)
        return self.path(name)

    def get(self, *names):
        with open(self.path(*names), 'rb') as f:
            return f.read()

    def image(self, name, version=V, device='snapmakeru1', boot=True):
        root = name + '.root/'
        self.put(root + 'etc/kiln-version', b'VERSION=%s\n' % version.encode())
        self.put(root + 'etc/kiln/device.json',
                 json.dumps({'id': device}).encode())
        if boot:
            self.put(root + 'boot/kiln-boot.img', self.boot)
        out = self.path(name + '.squashfs')
        subprocess.run(['mksquashfs', self.path(root), out, '-quiet',
                        '-no-progress'], check=True,
                       stdout=subprocess.DEVNULL)
        return out

    def make(self, system, *extra, ok=True, out='kit.zip'):
        r = subprocess.run(
            [os.path.join(ROOT, 'tools/make_snapmakeru1_install.sh'),
             '-r', system,
             '-V', V, '-o', self.path(out), *extra],
            env=dict(os.environ, SOURCE_DATE_EPOCH='1700000000'),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            check=False)
        self.assertEqual(r.returncode == 0, ok, r.stdout)
        return r.stdout

    def unpacked(self):
        self.make(self.system, '-b', self.path('boot.img'))
        with zipfile.ZipFile(self.path('kit.zip')) as z:
            z.extractall(self.d)
        return self.path(NAME)

    def u1bin(self, kit, *args, ok=True):
        r = subprocess.run([sys.executable, '-I',
                            os.path.join(kit, 'u1bin.py'), 'kit', *args],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, check=False, cwd=self.d)
        self.assertEqual(r.returncode == 0, ok, r.stdout)
        self.assertNotIn('Traceback', r.stdout)
        return r.stdout

    def test_contents(self):
        kit = self.unpacked()
        self.assertEqual(sorted(os.listdir(kit)), FILES)
        self.assertEqual(self.get(NAME, 'kiln-boot.img'), self.boot)
        self.assertEqual(self.get(NAME, 'rootfs.squashfs'),
                         self.get('system.squashfs'))
        sums = dict(reversed(line.split()) for line in
                    self.get(NAME, 'SHA256SUMS').decode().splitlines())
        self.assertEqual(sorted(sums), [f for f in FILES if f != 'SHA256SUMS'])
        for name, want in sums.items():
            self.assertEqual(hashlib.sha256(self.get(NAME, name)).hexdigest(),
                             want, name)
        readme = self.get(NAME, 'README.txt').decode()
        self.assertIn('blob/%s/docs/snapmakeru1/install.md' % V, readme)
        for version in T.B.STOCK:
            self.assertIn(version, readme)

    def test_same_bytes_twice(self):
        self.make(self.system)
        self.make(self.system, out='again.zip')
        self.assertEqual(self.get('kit.zip'), self.get('again.zip'))

    def test_makes_the_bin(self):
        kit = self.unpacked()
        stock = self.put('SM file.bin', T.stock())
        log = self.u1bin(kit, '--stock', stock)
        self.assertIn('gd32h757.bin left out', log)
        _b, u, fw = T.B.parse(os.path.join(kit, 'kiln-os-u1.bin'))
        self.assertEqual(u['version'], '9.8.7-rc1-u1')
        self.assertIsNone(u['ext'])
        self.assertEqual(fw['rkaf']['files']['boot.img'], self.boot)
        self.assertEqual(fw['rkaf']['files']['rootfs.img'],
                         self.get('system.squashfs'))

    def test_kit_refusals(self):
        kit = self.unpacked()
        old = self.put('old.bin', T.stock(version='2.1.2.1'))
        self.assertIn('Kiln OS is made for 2.2.0.262 only',
                      self.u1bin(kit, '--stock', old, ok=False))
        self.put(NAME + '/kiln-boot.img', self.boot[:-1])
        stock = self.put('stock.bin', T.stock())
        self.assertIn('kiln-boot.img is damaged',
                      self.u1bin(kit, '--stock', stock, ok=False))
        os.unlink(self.path(NAME, 'kiln-boot.img'))
        self.assertIn('unpack the whole install kit',
                      self.u1bin(kit, '--stock', stock, ok=False))
        self.assertNotIn('kiln-os-u1.bin', os.listdir(kit))

    def test_wrong_images(self):
        for system, extra, why in (
                (self.image('old', version='v1.0.0'), (),
                 'is v1.0.0, not ' + V),
                (self.image('other', device='neptune4max'), (),
                 'is for neptune4max'),
                (self.image('bare', boot=False), (), 'has no boot/'),
                (self.system, ('-b', self.put('b', b'another')),
                 'from another build')):
            self.assertIn(why, self.make(system, *extra, ok=False))
            self.assertFalse(os.path.exists(self.path('kit.zip')))

    def test_exported(self):
        """the public repository gets what the kit's README and the docs name"""
        script = os.path.join(ROOT, 'tools/export_public.sh')
        if not os.path.exists(script):
            self.skipTest('no tools/export_public.sh (the public copy)')
        with open(script, encoding='utf-8') as f:
            allow = set(re.findall(r'^\t([\w./-]+)(?=\s|$)', f.read(), re.M))
        need = ['docs/snapmakeru1/', 'tools/u1bin.py', 'tools/test_u1bin.py',
                'tools/make_snapmakeru1_install.sh', 'tools/test_u1_kit.py']
        self.assertEqual([n for n in need if n not in allow], [],
                         'add to ALLOW in tools/export_public.sh')


if __name__ == '__main__':
    unittest.main()
