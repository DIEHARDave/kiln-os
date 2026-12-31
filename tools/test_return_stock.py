#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Return to Flashforge firmware (ad5x-return-stock, recovery OS) on a made-up
eMMC: files stand in for the partitions, a folder for usershare.

The Creator 5: the whole return, a stop after each of its steps, stock's
board update missing or damaged, stock files of another printer on a stick.
The AD5X: only that its board step still arms Update and UpdateM with the IFS
step off; with a git revision as the argument (default: none) also the same
output and the same disk as that revision's script.

usage: test_return_stock.py [REVISION]     needs mksquashfs and unsquashfs
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(REPO, "buildroot/package")
SCRIPT = os.path.join(PKG, "flashforge-x2600-recovery/bin/ad5x-return-stock")
RECLIB = os.path.join(PKG, "flashforge-x2600-recovery/lib/recovery.sh")
LIB = os.path.join(PKG, "flashforge-x2600/lib")
REV = None
PARTS = {"kernel": (1, 2048, 16384), "rootfs": (2, 18432, 204800),
         "kernel2": (3, 223232, 16384), "rootfs2": (4, 239616, 204800),
         "ota": (5, 444416, 2048), "usershare": (6, 446464, 2097152),
         "userdata": (7, 2543616, 0)}
USERDATA = {"creator5": 11935744, "ad5x": 12238848}
C5 = ("run.sh", "IAPCommand", "ISPCommand", "heaterBoard.hex", "eBoard.hex", "levelBoard.hex", "mainBoardGD.hex")

STUB = r"""#!/bin/sh
me=${0##*/}
case $me in
id) echo 0 ;;
sync|ad5x-bootlog) ;;
ad5x-usb) ;;
umount) for d; do :; done; [ ! -L "$d" ] || { rm "$d"; mkdir "$d"; } ;;
mount)
	for d; do :; done
	case "$*" in *remount,rw*|*"-t ext4 $FAKE"*) [ ! -e "$FAKE/us-ro" ] || exit 32 ;; esac
	case "$*" in *remount*) exit 0 ;; esac
	case "$*" in *mmcblk0p6*) rmdir "$d" && ln -s "$FAKE/us" "$d" ;; *) exit 32 ;; esac ;;
esac
"""


def sha(b):
    return hashlib.sha256(b).hexdigest()


def uimage(name, body):
    h = struct.pack(">7I4B32s", 0x27051956, 0, 0, len(body), 0x80f00000, 0x80f00000,
                    zlib.crc32(body), 5, 5, 2, 0, name.encode())
    return h[:4] + struct.pack(">I", zlib.crc32(h)) + h[8:] + body


def squash(top, files):
    d = tempfile.mkdtemp()
    for n, t in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, n)), exist_ok=True)
        with open(os.path.join(d, n), "w") as f:
            f.write(t)
    out = os.path.join(top, "root.sq")
    subprocess.run(["mksquashfs", d, out, "-noappend", "-quiet", "-no-progress"], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(out, "rb") as f:
        b = f.read()
    os.remove(out)
    shutil.rmtree(d)
    return b


class Printer:
    def __init__(self, kind="creator5"):
        self.kind = kind
        self.d = tempfile.mkdtemp(prefix="rstock")
        j = self.j
        for p in ("bin", "dev", "lib", "rlib", "run", "data/ad5x/stock", "data/ad5x/mcu", "us/PROGRAM/control"):
            os.makedirs(j(p))
        for n in ("id", "sync", "mount", "umount", "ad5x-usb", "ad5x-bootlog"):
            self.put("bin/" + n, STUB)
            os.chmod(j("bin", n), 0o755)
        for n, (num, start, size) in PARTS.items():
            size = size or USERDATA[kind]
            s = j("sys/devices/mmcblk0/mmcblk0p%d" % num)
            os.makedirs(s)
            for f, t in (("uevent", "DEVNAME=mmcblk0p%d\nPARTNAME=%s\n" % (num, n)), ("start", start), ("size", size), ("ro", 0)):
                self.put(os.path.join(s, f), "%s" % t)
            os.makedirs(j("sys/class/block"), exist_ok=True)
            os.symlink(s, j("sys/class/block/mmcblk0p%d" % num))
        self.kernel = uimage("Linux-5.10.186+", b"stock kernel " * 3000)
        self.root = squash(self.d, {"etc/ota_bin/ota_local_method.sh": "stock " + kind, "linuxrc": "x"})
        kiln = squash(self.d, {"etc/ad5x-release": "Kiln"})
        self.put("dev/mmcblk0", b"INGE".ljust(512, b"\0") + b"EFI PART".ljust(0x4400 - 512, b"\0")
                 + b"U-Boot SPL 2013.07-00437 (Nov 11 2025)".ljust(1048576 - 0x4400, b"\0"))
        for n, b in (("kernel", self.kernel), ("rootfs", kiln), ("kernel2", uimage("Linux-6.6-ad5x", b"ours" * 99)),
                     ("rootfs2", kiln), ("ota", b"ota:kernel\n"), ("usershare", b"")):
            self.put("dev/mmcblk0p%d" % PARTS[n][0], b)
            if n != "usershare":
                os.truncate(j("dev/mmcblk0p%d" % PARTS[n][0]), PARTS[n][2] * 512)
        self.copy(j("data/ad5x/stock"), self.root)
        for n in ("eheaterboard", "eboard", "levelboard"):
            self.put("data/ad5x/mcu/" + n, "v1")
        c = self.control = j("us/PROGRAM/control/1.2.10")
        os.makedirs(c)
        os.makedirs(j("us/PROGRAM/control/1.2.9"))
        for n in C5 if kind == "creator5" else ("run.sh", "AD5X.bin", "IFSCommand"):
            self.put(os.path.join(c, n), "stock's " + n)
        subprocess.run("md5sum ./* > ../l && mv ../l md5sum.list", shell=True, cwd=c, check=True)
        self.put("cmdline", "console=ttyS0 root=/dev/mmcblk0p2 ro")
        self.put("mounts", "/dev/mmcblk0p7 %s ext4 rw 0 0\n" % j("data"))
        self.put("run/auto.done", "")
        self.install()

    def j(self, *p):
        return os.path.join(self.d, *p)

    def put(self, p, b):
        with open(self.j(p), "wb") as f:
            f.write(b if isinstance(b, bytes) else b.encode())

    def copy(self, d, root):
        os.makedirs(d, exist_ok=True)
        for n, b in (("kernel.img", self.kernel), ("rootfs.squashfs", root)):
            self.put(os.path.join(d, n), b)
        self.put(os.path.join(d, "SHA256SUMS"), "%s  kernel.img\n%s  rootfs.squashfs\n" % (sha(self.kernel), sha(root)))

    def install(self):
        for n in os.listdir(LIB):
            if n.endswith(".sh"):
                shutil.copy(os.path.join(LIB, n), self.j("lib"))
        with open(RECLIB) as f:
            s = f.read()
        if self.kind == "creator5":     # as board/creator5-recovery/post-build.sh
            assert "userdata:2543616:12238848" in s
            s = s.replace("userdata:2543616:12238848", "userdata:2543616:11935744")
            # stock-files.txt has the hash of the squashfs's own bytes (bytes_used)
            self.put("rlib/stock-known", sha(self.root[:struct.unpack_from("<Q", self.root, 40)[0]]) + "\n")
        self.put("rlib/recovery.sh", s)

    def run(self, *args, script=SCRIPT):
        j = self.j
        env = dict(os.environ, PATH=j("bin") + ":" + os.environ["PATH"], AD5X_TEST="1", FAKE=self.d,
                   AD5X_SYS=j("sys"), AD5X_DEV=j("dev"), AD5X_DATA=j("data"), AD5X_RUN=j("run"),
                   AD5X_CMDLINE=j("cmdline"), AD5X_MOUNTS=j("mounts"), AD5X_ROOT=j("os"),
                   AD5X_LIB=j("lib"), AD5X_RECOVERY_LIB=j("rlib"), LC_ALL="C")
        os.makedirs(j("os/etc"), exist_ok=True)
        self.put("os/etc/ad5x-recovery", "")
        r = subprocess.run(["sh", script, *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.out = r.stdout
        return r.returncode

    def head(self, part, n):
        with open(self.j("dev/mmcblk0p%d" % PARTS[part][0]), "rb") as f:
            return f.read(n)

    def state(self):
        """Everything a return may write, but its own log and record"""
        out = {}
        for top in ("dev", "us", "data"):
            for r, _, fs in os.walk(self.j(top)):
                for n in fs:
                    p = os.path.join(r, n)
                    if "/return-stock/" not in p:
                        with open(p, "rb") as f:
                            out[os.path.relpath(p, self.d)] = sha(f.read())
        return out

    def close(self):
        shutil.rmtree(self.d)


class Base(unittest.TestCase):
    def printer(self, *a):
        p = Printer(*a)
        self.addCleanup(p.close)
        return p


class Creator5(Base):
    def returned(self, p):
        self.assertEqual(p.head("rootfs2", len(p.root)), p.root)
        self.assertEqual(p.head("kernel2", len(p.kernel)), p.kernel)
        self.assertEqual(p.head("ota", 11), b"ota:kernel2")
        self.assertTrue(os.path.exists(os.path.join(p.control, "Update")))
        self.assertFalse(os.path.exists(os.path.join(p.control, "UpdateM")))
        self.assertEqual(os.listdir(p.j("data/ad5x/mcu")), [], "Kiln's records of its board writes are gone")

    def test_check_writes_nothing(self):
        p = self.printer()
        a = p.state()
        self.assertEqual(p.run("--check"), 2, p.out)
        self.assertIn("control 1.2.10, whole", p.out)
        self.assertIn("target_kind: flashforge\n", p.out)
        self.assertEqual(p.state(), a)

    def test_return(self):
        p = self.printer()
        first = p.head("kernel", 1 << 20), p.head("rootfs", 1 << 20)
        self.assertEqual(p.run("--yes"), 0, p.out)
        self.returned(p)
        self.assertEqual(first, (p.head("kernel", 1 << 20), p.head("rootfs", 1 << 20)), "the recovery OS stays")
        self.assertEqual(p.run("--yes"), 0)
        self.assertIn("result: done", p.out)

    def test_stock_update_cut_short(self):
        """Stock's flasher removes Update after its first board; the power went
        then. Back in the recovery OS a new return prepares it again"""
        p = self.printer()
        self.assertEqual(p.run("--yes"), 0, p.out)
        os.remove(os.path.join(p.control, "Update"))
        with open(p.j("dev/mmcblk0p5"), "r+b") as f:
            f.write(b"ota:kernel\n\0")
        self.assertEqual(p.run("--check"), 2, p.out)
        self.assertEqual(p.run("--yes"), 0, p.out)
        self.returned(p)

    def test_second_return(self):
        """Kiln OS installed again after a return, and another return: its new
        records of the board flashes go too"""
        p = self.printer()
        self.assertEqual(p.run("--yes"), 0, p.out)
        # Kiln OS again: its root, its records, stock's update armed by creator5-mcu
        kiln = squash(p.d, {"etc/ad5x-release": "Kiln again"})
        with open(p.j("dev/mmcblk0p4"), "r+b") as f:
            f.write(kiln)
        with open(p.j("dev/mmcblk0p5"), "r+b") as f:
            f.write(b"ota:kernel\n\0")
        os.makedirs(p.j("data/ad5x/install"))
        p.put("data/ad5x/install/state", "state=done\n")
        for n in ("eheaterboard", "eboard", "levelboard"):
            p.put("data/ad5x/mcu/" + n, "v2")
        self.assertEqual(p.run("--yes"), 0, p.out)
        self.returned(p)
        with open(p.j("data/ad5x/install/state")) as f:
            self.assertEqual(f.read(), "state=returned\n")

    def test_stops(self):
        """Stopped after each step: the recovery OS starts, a later run finishes"""
        seen = 0
        for n in range(1, 8):
            p = self.printer()
            if p.run("--yes", "--stop-after", str(n)) == 0:
                continue    # a step this printer doesn't have
            seen += 1
            with self.subTest(step=n):
                self.assertEqual(p.head("ota", 11), b"ota:kernel\n")
                self.assertEqual(p.run("--check"), 2, p.out)
                self.assertIn("ready to go on", p.out)
                self.assertEqual(p.run("--yes"), 0, p.out)
                self.returned(p)
        self.assertGreaterEqual(seen, 3)

    def refused(self, p, why):
        a = p.state()
        self.assertEqual(p.run("--yes"), 1, p.out)
        self.assertIn(why, p.out)
        self.assertEqual(p.state(), a)

    def test_boards_damaged(self):
        for n in C5:
            p = self.printer()
            p.put(os.path.join(p.control, n), "cut")
            with self.subTest(file=n):
                self.refused(p, "isn't whole: " + n)
        p = self.printer()
        os.remove(os.path.join(p.control, "eBoard.hex"))
        self.refused(p, "eBoard.hex(missing)")
        p = self.printer()
        shutil.rmtree(p.j("us/PROGRAM"))
        self.refused(p, "no board update of stock's")

    def test_boards_not_armed(self):
        """usershare can't be written: stock isn't started without its board update"""
        p = self.printer()
        p.put("us-ro", "")
        self.assertEqual(p.run("--yes"), 3, p.out)
        self.assertEqual(p.head("ota", 11), b"ota:kernel\n")
        os.remove(p.j("us-ro"))
        self.assertEqual(p.run("--yes"), 0, p.out)
        self.returned(p)

    def test_stick(self):
        """No copy of its own: a stick's only with a root known to be this printer's"""
        for foreign in (True, False):
            p = self.printer()
            shutil.rmtree(p.j("data/ad5x/stock"))
            u = p.j("run/usb/sda1")
            root = squash(p.d, {"etc/ota_bin/ota_local_method.sh": "an AD5X's"}) if foreign else p.root
            p.copy(u + "/kiln-stock-backup", root)
            p.put(u + "/AD5X-3.1.7.tgz", b"Salted__" + bytes(64))
            with open(p.j("mounts"), "a") as f:
                f.write("/dev/sda1 %s vfat rw 0 0\n" % u)
            if foreign:
                self.refused(p, "not known to be this printer's stock system")
                self.assertIn("source_none: copy", p.out)
                self.assertNotIn("AD5X-3.1.7", p.out)
            else:
                self.assertEqual(p.run("--yes"), 0, p.out)
                self.returned(p)

    def test_package_refused(self):
        p = self.printer()
        p.put("Creator5Pro-1.9.7.tgz", b"Salted__" + bytes(64))
        self.assertEqual(p.run("--check", "--source", p.j("Creator5Pro-1.9.7.tgz")), 1)
        self.assertIn("aren't supported on this printer yet", p.out)


class AD5X(Base):
    def test_boards(self):
        p = self.printer("ad5x")
        self.assertEqual(p.run("--yes"), 0, p.out)
        got = set(os.listdir(p.control))
        self.assertLessEqual({"Update", "UpdateM", "IFSCommand.kiln-skip"}, got)
        self.assertNotIn("IFSCommand", got)

    def test_as_before(self):
        if not REV:
            self.skipTest("no revision given")
        old = tempfile.NamedTemporaryFile("w", suffix=".sh")
        old.write(subprocess.run(["git", "show", REV + ":buildroot/board/ad5x-recovery/rootfs-overlay/usr/bin/ad5x-return-stock"],
                                 cwd=REPO, check=True, stdout=subprocess.PIPE, text=True).stdout)
        old.flush()

        def said(p):
            t = p.out.replace(p.d, "TOP")
            return re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "DATE", t)
        for case in ("plain", "no files", "no boards", "ifs"):
            for args in (["--check"], ["--yes"], ["--yes", "--stop-after", "4"]):
                res = []
                for script in (old.name, SCRIPT):
                    p = self.printer("ad5x")
                    if case == "no files":
                        shutil.rmtree(p.j("data/ad5x/stock"))
                    if case == "no boards":
                        os.remove(os.path.join(p.control, "AD5X.bin"))
                    if case == "ifs":
                        p.put("data/ad5x/ifs-klipper.enable", "")
                    # each printer has its own, so that both write the same
                    rc = p.run(*args, script=script)
                    st = {k: v for k, v in p.state().items() if not k.startswith("data/ad5x/mcu/")}
                    st = {k: v for k, v in st.items() if "squashfs" not in k and "SHA256SUMS" not in k
                          and k not in ("dev/mmcblk0p2", "dev/mmcblk0p4")}   # mksquashfs dates its images
                    res.append((rc, re.sub(r"\b[0-9a-f]{64}\b", "SHA", said(p)), st))
                with self.subTest(case=case, args=args):
                    self.assertEqual(res[0], res[1])


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-") and not hasattr(sys.modules[__name__], sys.argv[1].split(".")[0]):
        REV = sys.argv.pop(1)
    unittest.main()
