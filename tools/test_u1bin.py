#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/u1bin.py on a made-up Snapmaker U1 firmware file: nothing of
Snapmaker's, only the format. It packs back byte for byte, build replaces
the files asked for and nothing else, and u1-update reads what it builds."""
import ast
import contextlib
import hashlib
import importlib.machinery
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'tools/u1bin.py')
B = importlib.machinery.SourceFileLoader('u1bin', TOOL).load_module()
U = importlib.machinery.SourceFileLoader(
    'u1_update',
    os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/rootfs'
                       '/usr/bin/u1-update')).load_module()

DESC = '20261207143731-107748fea9'
NONE = 0xffffffff


def mcu(chip, version=DESC):
    """an MCU image with its USB product string, as the boards' firmware has"""
    return (os.urandom(3000) + ('%s-%s' % (chip, version)).encode('utf-16le')
            + os.urandom(500))


def stock(gd32=True, version='2.2.0.262', desc=DESC):
    files = {'parameter.txt':
             b'FIRMWARE_VER: 1.0\nCMDLINE: mtdparts=made-up\n',
             'uboot.img': os.urandom(5000), 'boot.img': os.urandom(9000),
             'rootfs.img': os.urandom(20000), 'misc.img': bytes(4096),
             'oem.img': os.urandom(3000), 'userdata.img': os.urandom(2500)}
    parts = [['parameter', 'parameter.txt', NONE, NONE],
             ['bootloader', 'MiniLoaderAll.bin', 0, NONE],
             ['uboot_a', 'uboot.img', 8192, 0x4000],
             ['uboot_b', 'uboot.img', 8192, 0x6000],
             ['misc', 'misc.img', 8192, 0x8000],
             ['boot_a', 'boot.img', 64, 0xa000],
             ['boot_b', 'boot.img', 64, 0x2a000],
             ['system_a', 'rootfs.img', NONE, 0x4a000],
             ['system_b', 'rootfs.img', NONE, 0x14a000],
             ['oem', 'oem.img', NONE, 0x24a000],
             ['userdata', 'userdata.img', NONE, 0x34a000],
             ['backup', 'SELF', 0, 0]]
    loader = os.urandom(4000)
    files['MiniLoaderAll.bin'] = loader
    rkfw = bytearray(0x66)
    rkfw[:4] = b'RKFW'
    struct.pack_into('<H', rkfw, 4, 0x66)
    rkaf = bytearray(2048)
    rkaf[:4] = b'RKAF'
    fw = {'header': bytes(rkfw).hex(), 'loader': loader,
          'rkaf': {'header': bytes(rkaf).hex(), 'parts': parts, 'files': files}}
    u = {'magic_ver': 2, 'version': version, 'build_date': '20261207143731',
         'reserved': bytes(8).hex(),
         'files': [('update.img', 0, b''),
                   ('at32f403a.bin', 1, mcu('at32f403a', desc)),
                   ('at32f415.bin', 2, mcu('at32f415', desc)),
                   ('MCU_DESC', 3, (desc + '\n').encode())],
         'ext': (1, 4, 'gd32h757.bin', mcu('gd32h757', desc)) if gd32 else None}
    return B.build_bin(u, fw)


class U1Bin(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.stock = self.put('stock.bin', stock())

    def put(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def run_it(self, *args, ok=True):
        r = subprocess.run([sys.executable, TOOL] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, check=False)
        self.assertEqual(r.returncode == 0, ok, r.stdout)
        return r.stdout

    def kiln(self, *extra, ok=True):
        self.boot = os.urandom(12000)
        self.system = os.urandom(30000)
        out = os.path.join(self.d, 'kiln.bin')
        return out, self.run_it(
            'build', '--stock', self.stock, '-o', out, '--version', '1.3.1-u1',
            '--set', 'boot.img=' + self.put('kiln-boot.img', self.boot),
            '--set', 'rootfs.img=' + self.put('kiln-system.img', self.system),
            *extra, ok=ok)

    def test_packs_back_byte_for_byte(self):
        self.assertIn('packs back byte for byte',
                      self.run_it('check', self.stock))
        d = os.path.join(self.d, 'out')
        self.run_it('unpack', self.stock, d)
        with open(os.path.join(d, 'manifest.json')) as f:
            self.assertEqual(json.load(f)['version'], '2.2.0.262')
        again = os.path.join(self.d, 'again.bin')
        self.run_it('pack', d, again)
        with open(self.stock, 'rb') as a, open(again, 'rb') as b:
            self.assertEqual(a.read(), b.read())

    def test_info(self):
        out = self.run_it('info', self.stock)
        self.assertIn('version 2.2.0.262', out)
        self.assertIn('gd32h757.bin', out)
        self.assertIn('system_b', out)

    def test_build_replaces_only_what_it_is_told(self):
        _b, su, sfw = B.parse(self.stock)
        out, log = self.kiln()
        self.assertIn('version 1.3.1-u1 (from stock 2.2.0.262)', log)
        _b, u, fw = B.parse(out)
        files = fw['rkaf']['files']
        self.assertEqual(files['boot.img'], self.boot)
        self.assertEqual(files['rootfs.img'], self.system)
        for fn in ('uboot.img', 'misc.img', 'oem.img', 'userdata.img',
                   'parameter.txt'):
            self.assertEqual(files[fn], sfw['rkaf']['files'][fn], fn)
        self.assertEqual(fw['loader'], sfw['loader'])
        self.assertEqual(u['files'][1:], su['files'][1:])
        self.assertEqual(u['ext'], su['ext'])
        self.assertEqual(u['build_date'], su['build_date'])
        self.assertIn('packs back byte for byte', self.run_it('check', out))

    def test_u1_update_reads_it(self):
        out, _ = self.kiln('--no-gd32')
        b = U.Bin(out)
        self.assertEqual(b.version, '1.3.1-u1')
        self.assertEqual(b.boards, DESC)
        self.assertNotIn('gd32h757.bin', [m[0] for m in b.md5s])
        for s in ('_a', '_b'):
            self.assertEqual(b.parts['boot' + s].size, len(self.boot))
            self.assertEqual(b.parts['system' + s].size, len(self.system))
        b.verify([b.parts['boot_a'], b.parts['system_a']])
        self.assertEqual(b.parts['system_a'].sha256,
                         hashlib.sha256(self.system).hexdigest())
        self.assertEqual(b.parts['boot_a'].sha256,
                         hashlib.sha256(self.boot).hexdigest())

    def test_no_gd32(self):
        out, log = self.kiln('--no-gd32')
        self.assertIn('gd32h757.bin left out', log)
        self.assertIsNone(B.parse(out)[1]['ext'])

    def test_too_big_for_its_partition(self):
        big = self.put('big.img', bytes(64 * 512 + 1))
        out = self.run_it('build', '--stock', self.stock,
                          '-o', os.path.join(self.d, 'x.bin'),
                          '--version', '1', '--set', 'boot.img=' + big,
                          ok=False)
        self.assertIn('partition boot_a holds 32768', out)

    def test_board_firmware_must_match_mcu_desc(self):
        other = self.put('main.bin', mcu('at32f403a', '20250101000000-0000000'))
        args = ['build', '--stock', self.stock,
                '-o', os.path.join(self.d, 'x.bin'), '--version', '1',
                '--set', 'at32f403a.bin=' + other]
        out = self.run_it(*args, ok=False)
        self.assertIn('MCU_DESC says %s, but at32f403a.bin has '
                      '20250101000000-0000000' % DESC, out)
        self.run_it(*args + ['--skip-mcu-check'])

    def test_refusals(self):
        x = os.path.join(self.d, 'x.bin')
        self.assertIn('the version holds 24 bytes',
                      self.run_it('build', '--stock', self.stock, '-o', x,
                                  '--version', 'v' * 25, ok=False))
        self.assertIn('YYYYMMDDhhmmss',
                      self.run_it('build', '--stock', self.stock, '-o', x,
                                  '--version', '1', '--date', '2026',
                                  ok=False))
        self.assertIn('no file kernel.img',
                      self.run_it('build', '--stock', self.stock, '-o', x,
                                  '--version', '1',
                                  '--set', 'kernel.img=' + self.stock,
                                  ok=False))
        self.assertFalse(os.path.exists(x))

    def test_other_stock_versions(self):
        """refused in plain words, nothing written; --any-stock goes on"""
        out = os.path.join(self.d, 'kiln.bin')
        for kw, why in (
                ({'version': '2.1.2.100'},
                 'is firmware 2.1.2.100. Kiln OS is made for 2.2.0.262 only'),
                ({'desc': '20250101000000-0123456789'},
                 "its boards' firmware is 20250101000000-0123456789")):
            self.stock = self.put('other.bin', stock(**kw))
            _out, log = self.kiln(ok=False)
            self.assertIn(why, log)
            self.assertIn('Nothing was written', log)
            self.assertNotIn('Traceback', log)
            self.assertFalse(os.path.exists(out))
            _out, log = self.kiln('--any-stock')
            self.assertIn('WARNING', log)
            self.assertIn(why, log)
            os.unlink(out)

    def test_stock_sha256(self):
        """compared when one is recorded, said when none is"""
        with open(self.stock, 'rb') as f:
            b = f.read()
        u, sha = B.upfile_parse(b), hashlib.sha256(b).hexdigest()

        def check(recorded, any_stock=False):
            said = io.StringIO()
            with mock.patch.dict(B.STOCK['2.2.0.262'], sha256=recorded), \
                    contextlib.redirect_stdout(said):
                B.check_stock('S.bin', b, u, any_stock)
            return said.getvalue()
        self.assertIn('no SHA-256 is recorded', check(None))
        said = check(sha)
        self.assertIn('as recorded', said)
        self.assertNotIn('no SHA-256', said)
        with self.assertRaisesRegex(SystemExit, 'Download it again'):
            check('0' * 64)
        self.assertIn('WARNING', check('0' * 64, True))

    def test_stock_boards_are_the_ones_kiln_os_leaves_alone(self):
        with open(os.path.join(ROOT, 'buildroot/package/snapmakeru1-system'
                                     '/mcu-compatible')) as f:
            fits = [line.split() for line in f
                    if line.strip() and line[0] != '#']
        for version, known in B.STOCK.items():
            self.assertIn([known['boards'], version], fits)
            self.assertRegex(known['sha256'] or '0' * 64, '^[0-9a-f]{64}$')

    def test_standard_library_only(self):
        """no package to install, and nothing Windows or macOS lacks"""
        with open(TOOL) as f:
            names = {n.split('.')[0] for node in ast.walk(ast.parse(f.read()))
                     for n in ([a.name for a in node.names]
                               if isinstance(node, ast.Import) else
                               [node.module]
                               if isinstance(node, ast.ImportFrom) else [])}
        self.assertEqual(names, {'argparse', 'hashlib', 'json', 'os', 're',
                                 'struct', 'sys'})

    def test_damaged(self):
        with open(self.stock, 'rb') as f:
            b = bytearray(f.read())
        b[-100] ^= 1
        self.assertIn("MD5 doesn't match",
                      self.run_it('check', self.put('bad.bin', bytes(b)),
                                  ok=False))
        self.assertIn('not a Snapmaker firmware file',
                      self.run_it('info',
                                  self.put('none.bin', os.urandom(4096)),
                                  ok=False))
        self.assertEqual('u1bin: none here.bin: No such file or directory\n',
                         self.run_it('info', 'none here.bin', ok=False))
        self.assertIn('not a Snapmaker firmware file (0 bytes)',
                      self.run_it('info', self.put('empty.bin', b''),
                                  ok=False))


if __name__ == '__main__':
    unittest.main()
