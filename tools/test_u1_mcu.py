#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""u1-mcu (package/snapmakeru1-system) against five made-up boards: which are
flashed, which are left alone, and the power going in the middle. The boards
are this file, called as lava_io and dfu-util: a flash file each, the USB
device they show as a folder."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'buildroot/package/snapmakeru1-system/rootfs/usr/'
                    'bin/u1-mcu')
KILN, STOCK, OLD = ('20261216030643-0123456789', '20261207143731-107748fea9',
                    '20260901000000-aaaaaaaaaa')
ZERO = '00000000000000-0000000000'
# board: USB path, boot line, supply, id, chip. As on the printer: the heads'
# hub on the xHCI host, the main board on the EHCI host, at port 4 as well
HOSTS = {'1': 'fe500000.usb/xhci-hcd.0.auto/usb1',
         '3': 'fed00000.usb/usb3'}
B = {'main': ('3-1.4', 'MAIN_MCU_BOOT', 'MAIN_MCU_POWER', '606f',
              'stm32f103xe'),
     'head0': ('1-1.3', 'HEAD_MCU2_BOOT', 'HEAD_MCU_POWER', '614e',
               'stm32f105xc'),
     'head1': ('1-1.4', 'HEAD_MCU3_BOOT', 'HEAD_MCU_POWER', '614e',
               'stm32f105xc'),
     'head2': ('1-1.2', 'HEAD_MCU1_BOOT', 'HEAD_MCU_POWER', '614e',
               'stm32f105xc'),
     'head3': ('1-1.1', 'HEAD_MCU0_BOOT', 'HEAD_MCU_POWER', '614e',
               'stm32f105xc')}


class Boards:
    def __init__(self, d):
        self.d = d

    def load(self):
        with open(self.d + '/boards.json') as f:
            self.s = json.load(f)
        return self.s

    def save(self):
        with open(self.d + '/boards.json', 'w') as f:
            json.dump(self.s, f)

    def usb(self, board, ids, text):
        path = B[board][0]
        link = os.path.join(self.d, 'usb', path)
        p = os.path.join(self.d, 'devices', HOSTS[path[0]], path)
        shutil.rmtree(p, ignore_errors=True)
        if os.path.lexists(link):
            os.unlink(link)
        if ids:
            os.makedirs(p)
            os.makedirs(os.path.dirname(link), exist_ok=True)
            os.symlink(p, link)
            for n, v in zip(('idVendor', 'idProduct', 'product'),
                            ids + (text,)):
                with open(os.path.join(p, n), 'w') as f:
                    f.write(v + '\n')

    def power(self, board):
        """what the board shows now"""
        _, boot, supply, pid, chip = B[board]
        s = self.s
        fw = s['fw'][board]
        if s['pins'].get(supply, 1) == 0 or board in s['unplugged']:
            self.usb(board, None, '')
        elif board == 'main' and s.get('other_main'):
            self.usb(board, ('28e9', '0189'), 'gd32h757zg-' + OLD)
        elif s['pins'].get(boot, 1) == 0 and not s.get('no_loader'):
            self.usb(board, ('2e3c', 'df11'), 'AT32 Bootloader DFU')
        elif fw is None:                # a flash cut short
            self.usb(board, None, '')
        else:
            self.usb(board, ('1d50', pid),
                     fw if '-' in fw[:12] else chip + '-' + fw)

    def lava_io(self, args):
        s = self.load()
        s['log'].append(' '.join(args))
        for a in args[1:]:
            n, v = a.split('=')
            was, s['pins'][n] = s['pins'].get(n, 1), int(v)
            for b in B:
                if n == B[b][2] and was != int(v):
                    self.power(b)
        self.save()
        return 0

    def dfu_util(self, args):
        s = self.load()
        path = args[args.index('-p') + 1]
        with open(args[args.index('-D') + 1]) as f:
            img = f.read()
        b = [n for n in B if B[n][0] == path][0]
        assert args[args.index('-s') + 1] == '0x8000000:leave'
        with open(os.path.join(self.d, 'usb', path, 'idVendor')) as f:
            assert f.read().strip() == '2e3c'
        s['flashed'].append(b)
        s['fw'][b] = None
        if s['cut']:                    # the power goes: u1-mcu too
            self.save()
            os.kill(os.getppid(), 9)
            return 1
        if s['bad'].get(b, 0):
            s['bad'][b] -= 1
            self.save()
            print('dfu-util: Error during download get_status')
            return 74
        s['fw'][b] = img
        self.save()
        print('File downloaded successfully')
        return 74                       # leaving is an error to it


class Test(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.b = Boards(self.d)
        for n in ('bin', 'usb', 'fw', 'data', 'proc'):
            os.mkdir(os.path.join(self.d, n))
        for n in ('lava_io', 'dfu-util'):
            with open(os.path.join(self.d, 'bin', n), 'w') as f:
                f.write('#!/bin/sh\nexec "%s" "%s" --as %s "%s" "$@"\n'
                        % (sys.executable, os.path.abspath(__file__), n,
                           self.d))
            os.chmod(os.path.join(self.d, 'bin', n), 0o755)
        for n, v in (('VERSION', KILN),
                     ('COMPATIBLE', '# Snapmaker 2.2.0\n%s 2.2.0' % STOCK),
                     ('main.bin', KILN), ('head.bin', KILN)):
            with open(os.path.join(self.d, 'fw', n), 'w') as f:
                f.write(v)

    def start(self, unplugged=(), **fw):
        self.b.s = {'fw': {b: fw.get(b, KILN) for b in B}, 'pins': {},
                    'log': [], 'flashed': [],
                    'unplugged': list(unplugged), 'bad': {}, 'cut': False}
        self.b.save()
        self.powerup()

    def powerup(self):
        self.b.load()
        self.b.s['pins'] = {}
        self.b.save()
        for b in B:
            self.b.power(b)

    def set(self, **kw):
        self.b.load().update(kw)
        self.b.save()

    def run_tool(self, *args, off=()):
        r = subprocess.run([sys.executable, TOOL] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, check=False, env=dict(
                               os.environ,
                               PATH=self.d + '/bin:' + os.environ['PATH'],
                               KILN_USB_SYS=self.d + '/usb',
                               KILN_U1_FW=self.d + '/fw',
                               KILN_U1_DATA=self.d + '/data',
                               KILN_U1_MAIN_OFF=self.d + '/run/main-board-off',
                               KILN_U1_DEGRADED=self.d + '/run/data.degraded',
                               KILN_U1_PROC=self.d + '/proc',
                               KILN_U1_MCU_SPEED='0.05'))
        s = self.b.load()
        if r.returncode >= 0:           # never left off or in the loader
            self.assertEqual([p for p, v in s['pins'].items() if v != 1],
                             list(off), r.stdout)
        return r.returncode, r.stdout

    def flashed(self):
        return self.b.load()['flashed']

    def test_fit(self):
        self.start(head1=STOCK, main=STOCK)
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed(), self.b.s['log']), (0, [], []),
                         out)
        self.assertEqual(self.run_tool('show')[0], 0)

    def test_after_snapmakers_system(self):
        self.start(**{b: OLD for b in B})
        self.assertEqual(self.run_tool('show')[0], 1)
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (0, list(B)), out)
        self.assertEqual(set(self.b.s['fw'].values()), {KILN})
        self.assertEqual(self.run_tool('sync')[0], 0)
        self.assertEqual(self.flashed(), list(B))

    def test_one_head(self):
        for h in ('head0', 'head1', 'head2', 'head3'):
            self.start(**{h: OLD})
            rc, out = self.run_tool('sync')
            self.assertEqual((rc, self.flashed()), (0, [h]), out)

    def test_left_alone(self):
        self.start(unplugged=['head3'], head0=ZERO)
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (1, []), out)
        self.assertEqual(self.run_tool('flash', 'head3')[0], 1)
        self.assertEqual(self.flashed(), [])
        self.assertEqual(self.run_tool('flash', 'head0')[0], 0)
        self.assertEqual(self.flashed(), ['head0'])

    def test_other_main_board(self):
        off = self.d + '/run/main-board-off'
        for disabled in (False, True):
            self.start(main='gd32h757zg-' + OLD, head1=OLD)
            if disabled:
                open(self.d + '/data/board-firmware.disable', 'w').close()
            self.assertEqual(self.run_tool('flash', 'main')[0], 1)
            self.assertFalse(os.path.exists(off))
            rc, out = self.run_tool('sync', off=['MAIN_MCU_POWER'])
            self.assertEqual((rc, self.flashed()), (1, []), out)
            self.assertIn('stays off', out)
            with open(off) as f:
                self.assertIn('gd32h757', f.read())
            # the real lava_io, as Klipper calls it at every start
            for n in ('16', '21'):
                os.makedirs('%s/gpio/gpio%s' % (self.d, n), exist_ok=True)
                with open('%s/gpio/gpio%s/value' % (self.d, n), 'w') as f:
                    f.write('0')
            subprocess.check_call(['sh', os.path.join(os.path.dirname(TOOL),
                                                      'lava_io'), 'set',
                                   'MAIN_MCU_POWER=1', 'HEAD_MCU_POWER=1'],
                                  stderr=subprocess.DEVNULL,
                                  env=dict(os.environ,
                                           KILN_GPIO_SYS=self.d + '/gpio',
                                           KILN_U1_MAIN_OFF=off))
            now = []
            for n in ('16', '21'):
                with open('%s/gpio/gpio%s/value' % (self.d, n)) as f:
                    now.append(f.read().strip())
            self.assertEqual(now, ['0', '1'])
            os.unlink(off)

    def test_off(self):
        self.start(main=OLD)
        with open(self.d + '/data/board-firmware.disable', 'w'):
            pass
        self.assertEqual((self.run_tool('sync')[0], self.flashed()), (0, []))

    def test_no_boards(self):
        """nothing known at the main board's place: it stays off"""
        self.start(unplugged=list(B))
        rc, out = self.run_tool('sync', off=['MAIN_MCU_POWER'])
        self.assertEqual((rc, self.flashed()), (1, []))
        self.assertIn('nothing on USB: not a main board Kiln OS knows', out)

    def test_main_board_another_usb_id(self):
        for ids, text in ((('28e9', '0189'), 'gd32h757zg-' + OLD),
                          (('1d50', '6eee'), 'mcu')):
            self.start()
            self.b.usb('main', ids, text)
            rc, out = self.run_tool('sync', off=['MAIN_MCU_POWER'])
            self.assertEqual((rc, self.flashed()), (1, []), out)
            self.assertIn('stays off', out)
            os.unlink(self.d + '/run/main-board-off')

    def test_klipper_runs(self):
        self.start(main=OLD)
        p = os.path.join(self.d, 'proc', '321')
        os.mkdir(p)
        with open(os.path.join(p, 'cmdline'), 'w') as f:
            f.write('python3\0/usr/lib/klipper/klippy/klippy.py\0-l\0')
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (3, []), out)
        self.assertIn('Klipper is running', out)

    def test_main_board_after_a_cut(self):
        """its flash was cut short: nothing on USB, but it is in PENDING"""
        self.start(main=OLD)
        self.set(cut=True)
        self.run_tool('sync')
        self.set(cut=False)
        self.powerup()
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (0, ['main', 'main']), out)

    def test_other_main_board_after_a_cut(self):
        """main is in PENDING, but another board answers at its place: it is
        not written to, and it stays off"""
        for ids, text in ((('28e9', '0189'), 'gd32h757zg-' + OLD),
                          (('1d50', '6eee'), 'mcu'),
                          (('1d50', '606f'), 'gd32h757zg-' + OLD),
                          (('1d50', '6eee'), '')):
            self.start()
            with open(self.d + '/data/board-firmware.pending', 'w') as f:
                f.write('main\n')
            self.b.usb('main', ids, text)
            rc, out = self.run_tool('sync', off=['MAIN_MCU_POWER'])
            self.assertEqual((rc, self.flashed()), (1, []), out)
            self.assertIn('stays off', out)
            os.unlink(self.d + '/run/main-board-off')

    def test_main_board_flash_fails(self):
        """the main board stays on after a failed flash only with a firmware
        known here; the note stays, and the next start tries again"""
        off = self.d + '/run/main-board-off'
        self.start(main=OLD, head1=OLD)
        self.set(bad={'main': 3})
        rc, out = self.run_tool('sync', off=['MAIN_MCU_POWER'])
        self.assertEqual((rc, self.flashed()),
                         (1, ['main'] * 3 + ['head1']), out)
        self.assertTrue(os.path.exists(off))
        os.unlink(off)
        self.powerup()
        self.assertEqual((self.run_tool('sync')[0], self.flashed()[4:]),
                         (0, ['main']))
        self.assertFalse(os.path.exists(off))
        # swapped for another one while its loader is asked for
        self.start(main=OLD)
        self.set(other_main=True)
        rc, out = self.run_tool('sync', off=['MAIN_MCU_POWER'])
        self.assertEqual((rc, self.flashed()), (1, []), out)
        with open(off) as f:
            self.assertIn('gd32h757', f.read())
        os.unlink(off)
        # the old firmware is still on it: Snapmaker's, known, so it stays on
        self.start(main=OLD)
        self.set(no_loader=True)
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed(), os.path.exists(off)),
                         (1, [], False), out)

    def test_main_board_comes_up_late(self):
        """another device on its host doesn't end the wait for it"""
        self.start()
        self.b.usb('main', None, '')
        self.other_device('3-1.3', '1d50', '614e', 'somebody-else')
        late = threading.Timer(0.35, lambda: self.b.usb(
            'main', ('1d50', '606f'), 'stm32f103xe-' + KILN))
        late.start()
        rc, out = self.run_tool('sync')
        late.join()
        self.assertEqual((rc, self.flashed()), (0, []), out)

    def other_device(self, path, vendor, product, text):
        p = os.path.join(self.d, 'devices', HOSTS[path[0]], path)
        os.makedirs(p)
        os.symlink(p, os.path.join(self.d, 'usb', path))
        for n, v in (('idVendor', vendor), ('idProduct', product),
                     ('product', text)):
            with open(os.path.join(p, n), 'w') as f:
                f.write(v + '\n')

    def test_no_note_no_flash(self):
        """/data in RAM, or the note can't be written: nothing is flashed"""
        self.start(head2=OLD)
        os.makedirs(self.d + '/run', exist_ok=True)
        open(self.d + '/run/data.degraded', 'w').close()
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (1, []), out)
        self.assertIn('/data is in RAM', out)
        os.unlink(self.d + '/run/data.degraded')
        os.rmdir(self.d + '/data')
        open(self.d + '/data', 'w').close()       # not a folder: no note
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (1, []), out)
        self.assertIn('not flashed', out)

    def test_retry(self):
        self.start(head2=OLD)
        self.set(bad={'head2': 2})
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()), (0, ['head2'] * 3), out)

    def test_gives_up_then_next_start(self):
        self.start(head2=OLD, head3=OLD)
        self.set(bad={'head2': 3})
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()),
                         (1, ['head2'] * 3 + ['head3']), out)
        self.powerup()                  # head2 has nothing that runs now
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed()[4:]), (0, ['head2']), out)
        self.assertEqual(self.run_tool('show')[0], 0)

    def test_power_cut(self):
        for b in B:
            self.start(**{n: OLD for n in B})
            self.set(bad={}, cut=False)
            order = list(B)
            if b != order[0]:
                self.assertEqual(
                    self.run_tool('flash', *order[:order.index(b)])[0], 0)
            self.set(cut=True, flashed=[])
            self.assertEqual((self.run_tool('sync')[0], self.flashed()),
                             (-9, [b]))
            self.set(cut=False)
            self.powerup()
            rc, out = self.run_tool('sync')
            self.assertEqual((rc, self.flashed()),
                             (0, [b] + order[order.index(b):]), out)
            self.assertEqual(set(self.b.s['fw'].values()), {KILN})
            self.assertEqual(self.run_tool('show')[0], 0)

    def test_unplugged_after_a_cut(self):
        self.start(head2=OLD)
        self.set(cut=True)
        self.run_tool('sync')
        self.set(cut=False, unplugged=['head2'])
        self.powerup()
        rc, out = self.run_tool('sync')
        self.assertEqual((rc, self.flashed(), out.count('try ')),
                         (1, ['head2'], 1), out)
        self.set(unplugged=[])
        self.powerup()
        self.assertEqual(self.run_tool('sync')[0], 0)
        self.assertEqual(self.b.s['fw']['head2'], KILN)

    def test_usage(self):
        self.start()
        for a in ((), ('flash',), ('flash', 'head9'), ('sync', 'x')):
            self.assertEqual(self.run_tool(*a)[0], 2)
        os.unlink(self.d + '/fw/VERSION')
        self.assertEqual(self.run_tool('sync')[0], 1)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--as']:
        boards = Boards(sys.argv[3])
        sys.exit(boards.lava_io(sys.argv[4:]) if sys.argv[2] == 'lava_io'
                 else boards.dfu_util(sys.argv[4:]))
    unittest.main()
