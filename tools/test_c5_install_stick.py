#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Creator 5's install stick (tools/install/creator5/runFirmwareExe.sh with
c5-install.sh) on the made-up printers of test_c5_install.py.

Checked: stock in slot A (a new owner): stock saved, Kiln OS in slot B, the
recovery OS left for the first start, the flag last, a restart; stock in slot B
with Kiln's recovery OS in slot A (after Return to Flashforge firmware): the
update handed to the recovery OS, the flag on it, no slot written; damaged
files; another printer's recovery OS; an earlier install that didn't start,
with and without ad5x-install-retry; the right screen at the end of each.

usage: python3 tools/test_c5_install_stick.py     not as root; needs hexdump
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_c5_install as t
import test_install_lib as tl

INST = os.path.join(t.ROOT, "tools/install")
RECOVERY = t.kiln_root(recovery=True)
AD5X_RECOVERY = t.kiln_root(osr=b'VERSION_CODENAME="AD5X"\n', recovery=True)
SWU = b"070702" + b"made-up update" * 500
AFTER = dict(flag=b"ota:kernel2\n", cmdline="root=/dev/mmcblk0p4 rootwait\n", r1=RECOVERY)


class Stick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.T = tempfile.mkdtemp(prefix="c5stick")
        s = cls.stubs = tl.make_stubs(os.path.join(cls.T, "stubs"), names=("umount", "id", "df", "sync"))
        for n, b in ((".mount-image", tl.MOUNT), ("mount", t.MOUNT), ("dd", t.DD), (".dd-blockdev", t.DD_BLOCKDEV)):
            tl.write_exec(os.path.join(s, n), b)
        for n in ("cmd_jpeg_display", "reboot"):
            tl.write_exec(os.path.join(s, n), '#!/bin/sh\necho "%s ${1##*/}" >> "$SHOWN"\n' % n)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.T)

    def printer(self, **c):
        p = t.Printer(os.path.join(self.T, "printer"), **c)
        b = p.j("bundle")
        for n, d in (("recovery.squashfs", RECOVERY), ("main.swu", SWU), ("VERSION", b"v9\n")):
            with open(os.path.join(b, n), "wb") as f:
                f.write(d)
        for n in ("creator5/c5-install.sh", "creator5/c5-emmc-inspect.sh", "install-lib.sh"):
            shutil.copy(os.path.join(INST, n), b)
        os.makedirs(os.path.join(b, "screens"))
        for n in ["step%d%s" % (i, x) for i in range(1, 7) for x in ("", "-1")] + ["done", "powercycle", "failed", "refused", "retry"]:
            open(os.path.join(b, "screens", n + ".jpg"), "w").close()
        subprocess.run("find . -type f ! -name SHA256SUMS | sed 's|^./||' | xargs sha256sum > SHA256SUMS", shell=True, cwd=b, check=True)
        os.makedirs(p.j("stick"))
        shutil.copytree(b, p.j("stick/kiln-install"))
        shutil.copy(os.path.join(INST, "creator5/runFirmwareExe.sh"), p.j("stick"))
        self.p = p
        return p

    def stick(self):
        """One start of stock with the stick in; its last screen"""
        p = self.p
        before = t.protected(p.disk)
        if os.path.exists(p.j("shown")):
            os.remove(p.j("shown"))
        env = p.env(self.stubs, None, SHOWN=p.j("shown"), C5_DISK=p.disk, C5_NAP="0", C5_SYSRQ=p.j("none"),
                    C5_KILN_RELEASE=p.j("none"))
        rc = subprocess.run(["sh", p.j("stick/runFirmwareExe.sh"), "Creator5Pro", "0029"], env=env, check=False).returncode
        with open(p.j("stick/ad5x-install.log")) as f:
            self.log = f.read()
        self.assertEqual(rc, 0, self.log)
        self.assertEqual(t.protected(p.disk), before, "first MiB, p1, p2, the flag's rest")
        with open(p.j("shown")) as f:
            self.shown = f.read().split("\n")[:-1]
        self.restarted = "reboot -f" in self.shown
        return [x.split()[1] for x in self.shown if x.startswith("cmd")][-1]

    def flag(self):
        return t.rd(self.p.disk, t.OTA, 11)

    def data(self, n):
        p = self.p.j("data/ad5x", n)
        if not os.path.exists(p):
            return None
        with open(p, "rb") as f:
            return f.read()

    def test_new_owner(self):
        p = self.printer()
        self.assertEqual(self.stick(), "powercycle.jpg", self.log)
        self.assertTrue(self.restarted)
        self.assertIn("cmd_jpeg_display done.jpg", self.shown)
        self.assertEqual(self.flag(), b"ota:kernel2")
        self.assertEqual(t.rd(p.disk, t.P4, len(t.IMG)), t.IMG)
        self.assertEqual(t.rd(p.disk, t.P3, len(t.K1)), t.K1)
        self.assertEqual(self.data("install/recovery.squashfs"), RECOVERY)
        self.assertEqual(self.data("install/recovery.sha256").split()[0].decode(), t.h(RECOVERY))
        self.assertEqual(self.data("stock/rootfs.squashfs"), t.STOCK)
        self.assertEqual(t.state(p)["state"], "flag-set")

    def test_after_a_return(self):
        p = self.printer(**AFTER)
        os.makedirs(p.j("data/ad5x/update"))
        with open(p.j("data/ad5x/update/old.swu"), "w") as f:
            f.write("an older one")
        slots = t.rd(p.disk, 0, t.OTA)
        self.assertEqual(self.stick(), "powercycle.jpg", self.log)
        self.assertTrue(self.restarted)
        self.assertEqual(self.flag(), b"ota:kernel\n")
        self.assertEqual(t.rd(p.disk, 0, t.OTA), slots, "no slot written")
        self.assertEqual(self.data("update/kiln-install.swu"), SWU)
        self.assertEqual(sorted(os.listdir(p.j("data/ad5x/update"))), ["kiln-install.swu", "old.swu.stale"])
        self.assertEqual(t.state(p)["state"], "via-recovery")

    def test_after_a_return_check(self):
        p = self.printer(**AFTER)
        rc, out = t.Runner("sh", self.stubs, None, self.T).run(p, "--check", script=p.j("bundle/c5-install.sh"))
        self.assertEqual(rc, 0, out)
        self.assertIn("CHECK OK", out)
        self.assertEqual(os.listdir(p.j("data")), [])
        self.assertEqual(self.flag(), b"ota:kernel2")

    def refused(self, screen):
        disk = t.rd(self.p.disk, 0, t.IMAGE_BYTES)
        self.assertEqual(self.stick(), screen, self.log)
        self.assertFalse(self.restarted)
        self.assertEqual(t.rd(self.p.disk, 0, t.IMAGE_BYTES), disk)

    def test_damaged(self):
        for n in ("rootfs.squashfs", "recovery.squashfs", "main.swu", "c5-install.sh"):
            with self.subTest(file=n):
                p = self.printer()
                with open(p.j("stick/kiln-install", n), "ab") as f:
                    f.write(b"x")
                self.refused("failed.jpg")

    def test_other_recovery(self):
        for r1 in (AD5X_RECOVERY, t.STOCK):
            self.printer(**{**AFTER, "r1": r1})
            self.refused("refused.jpg")
            self.assertIn("stock runs from slot B", self.log)

    def test_not_a_creator5(self):
        self.printer(app="MACHINE=AD5X\n")
        self.refused("refused.jpg")

    def test_did_not_start(self):
        p = self.printer()
        self.stick()
        # Kiln OS didn't come up: the flag is back on stock
        with open(p.disk, "r+b") as f:
            f.seek(t.OTA)
            f.write(b"ota:kernel\n\n")
        self.refused("retry.jpg")
        open(p.j("stick/ad5x-install-retry"), "w").close()
        self.assertEqual(self.stick(), "powercycle.jpg", self.log)
        self.assertEqual(self.flag(), b"ota:kernel2")
        self.assertFalse(os.path.exists(p.j("stick/ad5x-install-retry")))


if __name__ == "__main__":
    unittest.main()
