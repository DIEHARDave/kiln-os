#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""S64ad5x-camera (package/kiln-system) on a made-up printer: the built-in
camera behind the image processor goes through the video encoder (WebRTC)
when the image has v4l2-mpp and the printer has the encoder, in full HD
unless camera.conf says otherwise; ustreamer otherwise, and always for a USB
camera. start-stop-daemon, chown, sleep, wget and python3 are stubs."""
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'buildroot/package/kiln-system/init.d/S64ad5x-camera')
MPP = ('capture-v4l2-raw-mpp', 'stream-webrtc', 'stream-http.py')


class CameraEncoder(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        for n, t in (('start-stop-daemon', 'echo "$*" >> $T/started'),
                     ('wget', 'echo "$*" >> $T/wget'),
                     ('chown', ':'), ('sleep', ':')):
            self.exe('bin/' + n, t)
        for n in ('ustreamer', 'python3') + MPP:
            self.exe('usr/bin/' + n, ':')
        self.put('dev/mpp_service', '')
        self.put('sys/class/video4linux/video11/name', 'rkisp_mainpath\n')

    def put(self, p, data):
        p = os.path.join(self.d, p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write(data)

    def exe(self, p, body):
        self.put(p, '#!/bin/sh\n' + body + '\n')
        os.chmod(os.path.join(self.d, p), 0o755)

    def text(self, p):
        try:
            with open(os.path.join(self.d, p)) as f:
                return f.read()
        except FileNotFoundError:
            return ''

    def conf(self, text):
        self.put('data/ad5x/camera.conf', text)
        os.chmod(os.path.join(self.d, 'data/ad5x/camera.conf'), 0o644)

    def usb_camera(self):
        dev = os.path.join(self.d, 'sys/devices/usb1/1-1/1-1:1.0')
        drv = os.path.join(self.d, 'sys/bus/usb/drivers/uvcvideo')
        os.makedirs(dev)
        os.makedirs(drv)
        os.symlink(drv, dev + '/driver')
        self.put('sys/devices/usb1/1-1/idVendor', '046d\n')
        self.put('sys/devices/usb1/1-1/idProduct', '0825\n')
        self.put('sys/class/video4linux/video0/index', '0\n')
        os.symlink(dev, os.path.join(self.d,
                                     'sys/class/video4linux/video0/device'))

    def env(self):
        return dict(os.environ, KILN_ROOT=self.d, T=self.d,
                    PATH=self.d + '/bin:' + os.environ['PATH'])

    def start(self):
        r = subprocess.run(['sh', TOOL, 'start'], env=self.env(),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        return r.stdout

    def started(self):
        return self.text('started').splitlines()

    def test_encoder_full_hd_as_www_data(self):
        out = self.start()
        s = self.started()
        self.assertEqual(len(s), 3, s)
        for line, prog in zip(s, MPP):
            self.assertIn('-c www-data:video', line)
            self.assertRegex(line, r'-x /bin/sh -- \S+ supervise mpp1/\w+ '
                             + re.escape(self.d + '/usr/bin/' + prog) + ' ')
        self.assertIn('--device /dev/video11', s[0])
        self.assertIn('--width 1920 --height 1080 --fps 25', s[0])
        self.assertIn('--port 8090', s[2])
        self.assertIn('/run/ad5x-camera/mpp1/cam-h264.sock', s[1])
        self.assertIn('1920x1080@25 on /webcam/, H.264 over WebRTC', out)
        self.assertIn('service=webrtc-camerastreamer&stream_url=/webcam/webrtc&',
                      self.text('wget'))

    def test_resolution_from_camera_conf(self):
        self.conf('RESOLUTION=1280x720\n')
        self.start()
        self.assertIn('--width 1280 --height 720 --fps 25', self.started()[0])

    def test_fps_of_camera_1_from_camera_conf(self):
        self.conf('FPS_1=15\n')
        self.start()
        self.assertIn('--width 1920 --height 1080 --fps 15', self.started()[0])

    def test_encoder_cpu_is_ustreamer(self):
        self.conf('ENCODER=cpu\n')
        out = self.start()
        s = self.started()
        self.assertEqual(len(s), 1, s)
        self.assertIn('/usr/bin/ustreamer', s[0])
        self.assertIn('--format=UYVY --encoder=CPU', s[0])
        self.assertIn('--resolution=1280x720', s[0])
        self.assertNotIn('ignored', out)
        self.assertIn('service=mjpegstreamer-adaptive&stream_url=/webcam/stream&',
                      self.text('wget'))

    def test_no_encoder_device_is_ustreamer(self):
        os.remove(os.path.join(self.d, 'dev/mpp_service'))
        self.start()
        s = self.started()
        self.assertEqual(len(s), 1, s)
        self.assertIn('/usr/bin/ustreamer', s[0])

    def test_no_v4l2_mpp_is_ustreamer(self):
        os.remove(os.path.join(self.d, 'usr/bin/stream-webrtc'))
        self.start()
        self.assertIn('/usr/bin/ustreamer', self.started()[0])

    def test_usb_camera_stays_ustreamer(self):
        shutil.rmtree(os.path.join(self.d, 'sys/class/video4linux/video11'))
        self.usb_camera()
        self.start()
        s = self.started()
        self.assertEqual(len(s), 1, s)
        self.assertIn('/usr/bin/ustreamer', s[0])
        self.assertIn('--device=/dev/video0', s[0])
        self.assertIn('--format=MJPEG --encoder=HW', s[0])
        self.assertIn('service=mjpegstreamer-adaptive&stream_url=/webcam/stream&',
                      self.text('wget'))

    def test_built_in_and_usb_camera(self):
        self.usb_camera()
        self.start()
        s = self.started()
        self.assertEqual(len(s), 4, s)
        self.assertIn('--device /dev/video11', s[0])
        self.assertIn('--device=/dev/video0', s[3])
        self.assertIn('--port=8091', s[3])
        w = self.text('wget')
        self.assertIn('stream_url=/webcam/webrtc&', w)
        self.assertIn('stream_url=/webcam2/stream&', w)

    def wait_for(self, what, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if what():
                return
            time.sleep(0.05)
        self.fail('not within %d s' % seconds)

    def test_second_start_keeps_the_sockets(self):
        self.start()
        sock = 'run/ad5x-camera/mpp1/cam-h264.sock'
        self.put(sock, 'in use')
        self.start()
        self.assertEqual(self.text(sock), 'in use')

    def test_program_that_ends_starts_again(self):
        self.exe('bin/logger', 'echo "$*" >> $T/log')
        self.exe('bin/sleep', 'exec /bin/sleep 0.05')
        # "tail -n 3": uutils' tail (new Ubuntu) opens its pipe a second time
        # and waits for ever once the writer is gone; BusyBox's doesn't
        self.exe('bin/tail', 'shift 2\n'
                 'exec sed -e :a -e "\\$q;N;4,\\$D;ba" "$@"')
        self.exe('usr/bin/capture-v4l2-raw-mpp',
                 'echo run >> $T/runs\n'
                 '[ $(wc -l < $T/runs) -lt 3 ] || exec /bin/sleep 30\n'
                 'echo "Timeout waiting for frame" >&2; exit 1')
        os.makedirs(self.d + '/run/ad5x-camera/mpp1')
        with subprocess.Popen(
                ['sh', TOOL, 'supervise', 'mpp1/capture',
                 self.d + '/usr/bin/capture-v4l2-raw-mpp'],
                env=self.env()) as p:
            try:
                self.wait_for(lambda: self.text('runs').count('run') == 3)
            finally:
                p.send_signal(signal.SIGTERM)
                self.assertEqual(p.wait(10), 0)
        self.assertEqual(self.text('log').splitlines(), [
            '-t ad5x-camera camera 1/capture: capture-v4l2-raw-mpp ended '
            '(status 1): Timeout waiting for frame '] * 2)

    def test_stop_waits_for_the_capture_program(self):
        self.exe('bin/start-stop-daemon', 'kill $(cat $3)')
        self.exe('bin/sleep', 'exec /bin/sleep "$@"')
        with subprocess.Popen(
                ['sh', '-c', 'trap "/bin/sleep 0.5; exit 0" TERM; '
                 'echo ready; while :; do /bin/sleep 0.05; done'],
                stdout=subprocess.PIPE) as p:
            p.stdout.readline()
            self.put('run/ad5x-camera/1-capture.pid', '%d\n' % p.pid)
            with subprocess.Popen(['sh', TOOL, 'stop'],
                                  env=self.env()) as stop:
                time.sleep(0.25)
                self.assertIsNone(stop.poll())
                p.wait(10)          # reaped: gone for stop's kill -0
                self.assertEqual(stop.wait(10), 0)
        self.assertEqual(os.listdir(self.d + '/run/ad5x-camera'), [])


if __name__ == '__main__':
    unittest.main()
