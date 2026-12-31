#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The camera settings (POST /machine/kiln_os/camera) on a made-up printer:
S64ad5x-camera's "set", "plugged" and its record of the cameras, the root
agent's "camera" request in both modes, and kiln_os's checks. ustreamer,
start-stop-daemon and logger are stubs; the made-up cameras have no driver
to ask, so their picture sizes are empty (the built-in camera's are fixed)."""
import ast
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import typing
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INITD = os.path.join(ROOT, 'buildroot/package/kiln-system/init.d')
S64 = os.path.join(INITD, 'S64ad5x-camera')
S68 = os.path.join(INITD, 'S68ad5x-update-agent')

KILN_OS = os.path.join(ROOT, 'moonraker/components/kiln_os.py')
PLUGIN = ('# KILN_Camera settings, from CAMERA_ON and CAMERA_OFF (the hook '
          'rewrites them)\nCAMERA=on\nRESOLUTION=1280x720\n'
          '# KILN_Camera end\n')


class Printer(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.conf = self.d + '/data/ad5x/camera.conf'
        os.makedirs(self.d + '/data/ad5x')
        os.makedirs(self.d + '/run')
        # start-stop-daemon -S: noted; its "settle" (and the agent's) not run
        for n, t in (('usr/bin/ustreamer', ':'), ('bin/logger', 'cat >&2'),
                     ('bin/wget', 'exit 1'), ('bin/sleep', ':'),
                     ('bin/start-stop-daemon', 'echo "$*" >> $T/started')):
            self.put(n, '#!/bin/sh\n' + t + '\n', 0o755)
        self.usb(0)

    def put(self, p, data, mode=0o644):
        p = os.path.join(self.d, p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write(data)
        os.chmod(p, mode)

    def usb(self, n):
        v = 'sys/class/video4linux/video%d/' % n
        self.put(v + 'name', 'USB Camera %d\n' % n)
        self.put(v + 'index', '0\n')
        dev = self.d + '/sys/usb%d' % n
        os.makedirs(self.d + '/sys/drivers/uvcvideo', exist_ok=True)
        os.makedirs(dev + '/if', exist_ok=True)
        os.symlink(self.d + '/sys/drivers/uvcvideo', dev + '/if/driver')
        os.symlink(dev + '/if', self.d + '/' + v + 'device')

    def env(self, **more):
        return dict(os.environ, KILN_ROOT=self.d, T=self.d,
                    PATH=self.d + '/bin:' + os.environ['PATH'], **more)

    def s64(self, *args):
        p = subprocess.run(['sh', S64, *args], env=self.env(),
                           stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=60, check=False)
        return p.returncode, p.stdout + p.stderr

    def state(self, want=('on', 'off')):
        """the record, once a start's background job has written it"""
        for _ in range(100):
            try:
                with open(self.d + '/run/ad5x-camera/cameras.json') as f:
                    st = json.load(f)
                if st['state'] in want:
                    return st
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        self.fail('no record')

    def read(self, p):
        try:
            with open(p) as f:
                return f.read()
        except OSError:
            return ''

    def ustreamer(self):
        got = [li for li in self.read(self.d + '/started').splitlines()
               if 'ustreamer' in li]
        return re.findall(r'--resolution=(\S+) --desired-fps=(\d+)',
                          got[-1])[0] if got else None


class Script(Printer):
    def test_defaults(self):
        self.s64('start')
        st = self.state()
        self.assertEqual(self.ustreamer(), ('1280x720', '15'))
        self.assertEqual(st['default_resolution'], '1280x720')
        self.assertEqual([(c['slot'], c['name'], c['resolution'], c['fps'])
                          for c in st['cameras']],
                         [(1, 'USB Camera 0', '1280x720', 15)])

    def test_default_with_128_mb(self):
        self.put('run/ad5x-memory.conf', 'MEM_KB=117636\nLOW_MEM=1\n')
        self.s64('start')
        self.assertEqual(self.ustreamer(), ('640x480', '15'))
        self.assertEqual(self.state()['default_resolution'], '640x480')

    def test_default_with_256_mb(self):
        self.put('run/ad5x-memory.conf', 'MEM_KB=242676\nLOW_MEM=1\n')
        self.s64('start')
        self.assertEqual(self.ustreamer(), ('1280x720', '15'))

    def test_set_keeps_other_lines(self):
        self.put('data/ad5x/camera.conf',
                 '# mine\nFPS=10\nRESOLUTION_1=640x480\nRESOLUTION_2=800x600')
        rc, out = self.s64('set', 'RESOLUTION_1=1920x1080')
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read(self.conf), '# mine\nFPS=10\n'
                         'RESOLUTION_2=800x600\nRESOLUTION_1=1920x1080\n')
        self.assertEqual(self.ustreamer(), ('1920x1080', '10'))
        self.assertEqual(os.listdir(self.d + '/data/ad5x'), ['camera.conf'])

    def test_set_default(self):
        self.put('data/ad5x/camera.conf', 'RESOLUTION=640x480\nFPS_1=5\n')
        rc, out = self.s64('set', 'RESOLUTION_1=', 'RESOLUTION=')
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read(self.conf), 'FPS_1=5\n')
        self.assertEqual(self.ustreamer(), ('1280x720', '5'))

    def test_off_and_on(self):
        self.assertEqual(self.s64('set', 'CAMERA=off')[0], 0)
        self.assertEqual(self.state()['state'], 'off')
        self.assertIsNone(self.ustreamer())
        self.assertEqual(self.s64('set', 'CAMERA=on')[0], 0)
        self.assertEqual(self.state(('on',))['state'], 'on')
        self.assertIsNotNone(self.ustreamer())

    def test_bad_values(self):
        self.put('data/ad5x/camera.conf', 'FPS=10\n')
        for bad in ('RESOLUTION_1=big', 'FPS=0', 'FPS=61', 'CAMERA=yes',
                    'PATH=/x', 'RESOLUTION_3=640x480', 'FPS', 'HOTPLUG=1',
                    'RESOLUTION_1=640x480\nPATH=x'):
            rc, out = self.s64('set', bad)
            self.assertEqual(rc, 2, (bad, out))
            self.assertEqual(self.read(self.conf), 'FPS=10\n')
        self.assertEqual(self.read(self.d + '/started'), '')

    def test_plugin_block_is_left_alone(self):
        self.put('data/ad5x/camera.conf', PLUGIN)
        rc, out = self.s64('set', 'FPS=10')
        self.assertEqual(rc, 3)
        self.assertIn('KILN_Camera plugin', out)
        self.assertEqual(self.read(self.conf), PLUGIN)

    def test_file_others_can_write_is_refused(self):
        # its lines were never read: writing it new would make them count
        self.put('data/ad5x/camera.conf', 'CAMERA=off\n', 0o666)
        rc, out = self.s64('set', 'FPS=10')
        self.assertEqual(rc, 3)
        self.assertIn('writable by group or others', out)
        self.assertEqual(self.read(self.conf), 'CAMERA=off\n')

    def settle_started(self):
        return ' settle' in self.read(self.d + '/started')

    def test_plugged(self):
        self.s64('plugged')
        self.s64('start')
        self.state()
        self.s64('plugged')
        self.assertFalse(self.settle_started(), 'off by default')
        self.put('data/ad5x/camera.conf', 'HOTPLUG=on\n')
        os.rename(self.d + '/run/ad5x-camera', self.d + '/run/later')
        self.s64('plugged')
        self.assertFalse(self.settle_started(), 'before the start at boot')
        os.rename(self.d + '/run/later', self.d + '/run/ad5x-camera')
        self.s64('plugged')
        self.assertTrue(self.settle_started())

    def test_hotplug_off(self):
        self.s64('start')
        self.state()
        n = self.read(self.d + '/started').count('ustreamer')
        self.assertEqual(self.s64('set', 'HOTPLUG=off')[0], 0)
        self.s64('plugged')
        self.assertFalse(self.settle_started())
        # on again: looks at once, and the cameras weren't restarted
        self.assertEqual(self.s64('set', 'HOTPLUG=on')[0], 0)
        self.assertTrue(self.settle_started())
        self.assertEqual(self.read(self.d + '/started').count('ustreamer'), n)

    def test_settle(self):
        self.s64('start')
        self.state()
        n = self.read(self.d + '/started').count('ustreamer')
        self.s64('settle')
        self.assertEqual(self.read(self.d + '/started').count('ustreamer'), n,
                         'nothing changed')
        self.usb(2)
        self.s64('settle')
        self.assertEqual(len(self.state()['cameras']), 2)
        self.assertEqual(self.read(self.d + '/started').count('ustreamer'),
                         n + 2)


class Agent(Printer):
    def setUp(self):
        super().setUp()
        self.drop = self.d + '/data/ad5x/kiln-update'
        for p in (self.drop, self.d + '/data/ad5x/kiln-log',
                  self.d + '/initd'):
            os.makedirs(p)
        os.symlink(S64, self.d + '/initd/S64ad5x-camera')

    def ask(self, text, device, printing=False):
        with open(self.drop + '/camera', 'w') as f:
            f.write(text)
        # only the functions, with "busy" answering for Moonraker
        with open(S68) as f:
            src = f.read()
        funcs = src[src.index('\nlog() {'):src.index('\nif [ -n "$KILN_AGENT')]
        script = ('D=%s LOGD=%s/data/ad5x/kiln-log STAGE=%s/data/ad5x/stage\n'
                  'LOG=$LOGD/agent.log ANSWER=status\n' % (
                      self.drop, self.d, self.d) + funcs +
                  '\nbusy() { %s; }\nmoonraker_restart_request() { :; }\n'
                  'ifs_switching() { false; }\nIFS_STATUS=/nonexistent\n%s\n'
                  % ('say "refused: a print is running"' if printing
                     else 'false', device and 'device_once' or 'agent_once'))
        p = subprocess.run(['sh', '-c', script], capture_output=True,
                           env=self.env(AD5X_INITD=self.d + '/initd'),
                           text=True, timeout=60, check=False,
                           stdin=subprocess.DEVNULL)
        self.assertFalse(os.path.exists(self.drop + '/camera'), p.stderr)
        return self.read(self.drop + '/status').strip()

    def test_both_modes(self):
        for device in (False, True):
            with self.subTest(device=device):
                self.assertEqual(
                    self.ask('CAMERA=on\nRESOLUTION_1=640x480\n', device),
                    'done: camera settings saved')
                self.assertEqual(self.read(self.conf),
                                 'CAMERA=on\nRESOLUTION_1=640x480\n')

    def test_refusals(self):
        self.assertEqual(self.ask('FPS=10\n', True, printing=True),
                         'refused: a print is running')
        self.put('data/ad5x/camera.conf', PLUGIN)
        self.assertEqual(self.ask('FPS=10\n', True)[:44],
                         'refused: the KILN_Camera plugin sets the cam')
        self.assertEqual(self.read(self.conf), PLUGIN)

    def test_bad_requests(self):
        for bad in ('', 'FPS\n', 'FPS=1;reboot\n', 'A=$(id)\n', 'A=1=2\n',
                    'FPS=1\n' * 6):
            self.assertEqual(self.ask(bad, True), 'failed: bad request', bad)
        self.assertIn('failed: ', self.ask('FPS=99\n', True))
        self.assertEqual(self.read(self.conf), '')


class Moonraker(unittest.TestCase):
    """camera_lines, taken out of kiln_os.py (its imports need Moonraker)"""
    CAM = {'slot': 1, 'resolution': '1280x720', 'fps': 15, 'modes': [
        {'resolution': '1920x1080', 'fps': [30]},
        {'resolution': '1280x720', 'fps': [15, 30]}]}

    def setUp(self):
        class KilnError(Exception):
            def __init__(self, reason, message, code):
                super().__init__(message)
                self.reason = reason
        self.error = KilnError
        with open(KILN_OS) as f:
            tree = ast.parse(f.read())
        names = ('camera_lines', 'bad_parameter')
        tree.body = [n for n in tree.body
                     if isinstance(n, ast.FunctionDef) and n.name in names]
        ns = {'KilnError': KilnError, 'pathlib': pathlib, **vars(typing)}
        exec(compile(tree, KILN_OS, 'exec'), ns)
        self.lines = ns['camera_lines']
        self.st = {'enabled': True, 'cameras': [self.CAM],
                   'default_resolution': '1280x720'}

    def ask(self, enable=None, hotplug=None, restart=False, slot=None,
            resolution=None, fps=None):
        return self.lines(self.st, enable, hotplug, restart, slot,
                          resolution, fps)

    def test_lines(self):
        self.assertEqual(self.ask(enable=False), ['CAMERA=off'])
        self.assertEqual(self.ask(restart=True), ['CAMERA=on'])
        self.assertEqual(self.ask(hotplug=False), ['HOTPLUG=off'])
        self.assertEqual(self.ask(resolution='1920x1080', fps='30'),
                         ['RESOLUTION_1=1920x1080', 'FPS_1=30'])
        self.assertEqual(self.ask(resolution='default'),
                         ['RESOLUTION_1=', 'RESOLUTION='])

    def test_refused(self):
        for kw, reason in (({}, 'bad_parameter'),
                           ({'resolution': '800x600'}, 'bad_parameter'),
                           ({'fps': '15', 'resolution': '1920x1080'},
                            'bad_parameter'),
                           ({'fps': '15\nX=1'}, 'bad_parameter'),
                           ({'slot': 2, 'fps': '15'}, 'no_camera')):
            with self.assertRaises(self.error) as e:
                self.ask(**kw)
            self.assertEqual(e.exception.reason, reason, kw)


if __name__ == '__main__':
    unittest.main()
