#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""creator5-mcu (the Creator 5's automatic board update) on simulated boards.

Stand-ins for the serial flashers, the waker and the version question keep the
four boards' state in one file: what each holds (stock, an older Kiln build,
this one, a half-written image) and whether its boot stage waits.
kiln-boards-flash is the real one, on a stand-in for ad5x-flash-iap. A power
cut at any step ends everything there; then the printer is switched on again,
the boards are woken as S60kiln-boards-wake does, and the script has to finish
the job. Never may half a program be started, nor a write begin before the
start is marked good. No port is touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "buildroot/board/creator5/boards-update/creator5-mcu")
FLASHER = os.path.join(REPO, "buildroot/board/creator5/boards-flash/kiln-boards-flash")
WAKER = os.path.join(REPO, "buildroot/board/creator5/kiln-boards-wake/kiln-boards-wake")
WANT, MAIN = "v1-822-gaaa", "v1-823-gbbb"
SMALL = ("eheaterboard", "eboard", "levelboard")
PORTS = {"/dev/ttyS4": "eheaterboard", "/dev/ttyS5": "eboard", "/dev/ttyS7": "levelboard"}

FAKE = r'''#!%(py)s
import fcntl, json, os, signal, sys
S = %(state)r
# kiln-boards-flash detect asks the boards all at once
L = open(S + ".lock", "w"); fcntl.flock(L, fcntl.LOCK_EX)
st = json.load(open(S))
me, a = os.path.basename(sys.argv[0]), sys.argv[1:]
def save(): json.dump(st, open(S, "w"))
def step(what):
    # a power cut at this step?
    st["steps"] += 1
    st["log"].append(what)
    save()
    if st["cut"] == st["steps"]:
        os.killpg(st["pid"], signal.SIGKILL)
        sys.exit(9)
def board(n): return st["boards"][n]
def begin(n):
    if not st["flag"]: st["wrong"].append("written before the start was marked good: " + n)
def answers(b): return b["fw"] if b["runs"] and b["fw"] != "half" else ""
if me == "kiln-mcu-version":
    step("ask main")
    print(answers(board("main")))
elif me == "kiln-flash-gd32":
    b = board("main")
    if st.get("main_dead"): print("no boot loader"); sys.exit(1)
    if "protected" in st:
        # write protection: only the application can tell
        sys.exit(3)
    if not answers(b) and "--no-app-check" not in a: sys.exit(5)
    begin("main")
    step("main erase"); b["fw"], b["runs"] = "half", False; save()
    step("main write"); b["fw"], b["runs"] = %(main)r, True; save()
elif me == "ad5x-flash-iap":
    n = a[a.index("--board") + 1]; b = board(n)
    assert a[:2] == ["--printer", "creator5"], a
    if "--check-image" in a: sys.exit(0)
    if "--detect" in a:
        step("detect " + n)
        print("%%s /dev/x %%s (x)" %% (n, "boot-stage" if b["waits"] else "quiet"))
        sys.exit(0 if b["waits"] else 2)
    assert "--write" in a, a
    if not b["waits"]: sys.exit(2)
    if n in st.get("bad", ()): sys.exit(1)
    begin(n)
    step(n + " first block"); b["fw"] = "half"; save()
    step(n + " written"); b["fw"] = %(want)r; save()
    step(n + " started"); b["waits"], b["runs"] = False, True; save()
elif me == "kiln-boards-wake":
    d = a[a.index("--state") + 1]
    os.makedirs(d, exist_ok=True)
    marks = os.environ.get("KILN_BOARDS_MARKS", %(marks)r)
    for n in [a[a.index("--board") + 1]] if "--board" in a else [x for x in st["boards"] if x != "main"]:
        b = board(n)
        step("wake " + n)
        if marks and os.path.lexists(os.path.join(marks, n + ".writing")):   # as the real one's unfinished()
            status = "unfinished"
        else:
            if b["waits"]:
                if b["fw"] == "half": st["wrong"].append("half a program started: " + n)
                b["waits"] = False; b["runs"] = b["fw"] != "half"
            status = "running" if answers(b) else "no-app"
        save()
        open(os.path.join(d, n), "w").write("status=%%s\n" %% status + ("version=%%s\n" %% answers(b) if status == "running" else ""))
elif me == "python3":
    n = {"ttyS4": "eheaterboard", "ttyS5": "eboard", "ttyS7": "levelboard"}[os.path.basename(a[2])]
    assert a[3] == ("460800" if n == "eboard" else "230400"), a
    # Klipper's own request (klippy/mcu.py, src/generic/serial_irq.c)
    assert r'b"\x7e \x1c Request Serial Bootloader!! ~"' in a[1], a
    step("request " + n)
    b = board(n)
    if b["runs"] and b["fw"].startswith("v"): b["runs"], b["waits"] = False, True
    save()
elif me == "ps": print("  1 root init" + ("\n 9 klippy/klippy.py" if st.get("klippy") else ""))
elif me == "early": step("early"); st["flag"] = True; save()
elif me == "sync": pass   # the real one waits for the whole PC's disk
'''


class Printer:
    def __init__(self, fw, power="cold"):
        self.d = tempfile.mkdtemp(prefix="c5mcu")
        j = lambda *p: os.path.join(self.d, *p)
        for p in ("bin", "data/ad5x", "run", "fw", "lib", "us/PROGRAM/control/1.2.9", "us/PROGRAM/control/1.2.10"):
            os.makedirs(j(p))
        self.state = j("state.json")
        src = FAKE % dict(py=sys.executable, state=self.state, want=WANT, main=MAIN, marks=j("data/ad5x/mcu"))
        os.symlink(FLASHER, j("bin/kiln-boards-flash"))
        for n in ("kiln-mcu-version", "kiln-flash-gd32", "ad5x-flash-iap",
                  "kiln-boards-wake", "python3", "ps", "early", "sync"):
            with open(j("bin", n), "w") as f:
                f.write(src)
            os.chmod(j("bin", n), 0o755)
        with open(j("lib/printer.sh"), "w") as f:
            f.write("kiln_creator5() { true; }\n")
        shutil.copy(os.path.join(REPO, "buildroot/package/flashforge-x2600/lib/stock-boards.sh"), j("lib"))
        for n, t in (("VERSION", WANT), ("MAINBOARD_VERSION", MAIN), ("mainboard-stageb.bin", "x"),
                     ("heaterboard.hex", "h"), ("eboard.hex", "e"), ("levelboard.hex", "l")):
            with open(j("fw", n), "w") as f:
                f.write(t + "\n")
        subprocess.run("sha256sum mainboard-stageb.bin *.hex > SHA256SUMS", shell=True, cwd=j("fw"), check=True)
        c = j("us/PROGRAM/control/1.2.10")
        for n in ("run.sh", "IAPCommand", "ISPCommand", "heaterBoard.hex", "eBoard.hex", "levelBoard.hex", "mainBoardGD.hex"):
            with open(os.path.join(c, n), "w") as f:
                f.write(n)
        subprocess.run("md5sum ./* > /tmp/l.$$ && mv /tmp/l.$$ md5sum.list", shell=True, cwd=c, check=True)
        self.armed = os.path.join(c, "Update")
        self.st = dict(steps=0, cut=0, pid=0, log=[], wrong=[], flag=False, boards={
            n: dict(fw=fw if isinstance(fw, str) else fw[n], runs=power == "warm", waits=False)
            for n in ("main",) + SMALL})
        if power == "cold":
            self.power_on()
        self.save()

    def save(self):
        with open(self.state, "w") as f:
            json.dump(self.st, f)

    def load(self):
        with open(self.state) as f:
            self.st = json.load(f)

    def power_on(self):
        self.st["flag"] = False
        for n, b in self.st["boards"].items():
            b["waits"] = n != "main"
            b["runs"] = n == "main" and b["fw"] != "half"

    def run(self, *args, cut=0):
        self.st.update(steps=0, cut=cut, log=[])
        self.save()
        j = lambda *p: os.path.join(self.d, *p)
        env = dict(os.environ, PATH=j("bin") + ":" + os.environ["PATH"], AD5X_DATA=j("data"),
                   AD5X_RUN=j("run/ad5x"), KILN_RUN=j("run/kiln"), KILN_BOARDS_FW=j("fw"),
                   AD5X_LIB=j("lib"), AD5X_BOOTED=j("bin/early"), AD5X_USERSHARE=j("us"),
                   AD5X_DEV="/nowhere", AD5X_SYS="/nowhere", KILN_MB_LOCK=j("mb.lock"))
        # its pid first, so that a stand-in can end it
        p = subprocess.Popen(["sh", "-c", 'read x; exec sh "$0" "$@"', SCRIPT, *(args or ("boot",))], env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             start_new_session=True)
        self.st["pid"] = p.pid
        self.save()
        self.out = p.communicate("go\n")[0]
        self.load()
        return p.returncode

    def start(self, cut=0):
        """S60kiln-boards-wake's part of a start: the update, then every board
        woken, whatever came of it"""
        rc = self.run(cut=cut)
        if not cut or self.st["steps"] < cut:
            self.st["cut"] = 0
            self.save()
            subprocess.run([os.path.join(self.d, "bin/kiln-boards-wake"), "--state", os.path.join(self.d, "woken")], check=True)
            self.load()
        return rc

    def ok(self):
        b = self.st["boards"]
        return b["main"]["fw"] == MAIN and all(b[n]["fw"] == WANT for n in SMALL)

    def file(self, *p):
        p = os.path.join(self.d, *p)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return f.read().strip()

    def close(self):
        shutil.rmtree(self.d)


class Test(unittest.TestCase):
    def printer(self, *a, **k):
        p = Printer(*a, **k)
        self.addCleanup(p.close)
        return p

    def finished(self, p):
        self.assertTrue(p.ok(), p.st)
        self.assertIsNotNone(p.file("data/ad5x/klipper.enable"))
        self.assertIsNone(p.file("run/ad5x/mcu-state"))
        self.assertEqual(p.st["wrong"], [])
        self.assertEqual([n for n in SMALL if p.file("data/ad5x/mcu/%s.writing" % n) is not None], [])

    def test_install_from_stock(self):
        """Kiln's first start: Flashforge's system ran before, so the small
        boards run its firmware and the printer has to be switched off once"""
        p = self.printer("stock", "warm")
        self.assertEqual(p.run(), 1)
        self.assertEqual(p.file("run/ad5x/mcu-state"), "power-cycle")
        self.assertIsNone(p.file("data/ad5x/klipper.enable"))
        self.assertIn("early", p.st["log"])
        self.assertTrue(os.path.exists(p.armed), "the newest control folder is armed")
        self.assertEqual(p.st["boards"]["main"]["fw"], MAIN)
        p.power_on()
        self.assertEqual(p.run(), 0, p.out)
        self.finished(p)

    def test_already_there(self):
        p = self.printer({"main": MAIN, **{n: WANT for n in SMALL}})
        self.assertEqual(p.run(), 0, p.out)
        self.finished(p)
        # From then on only the main board is asked, and nothing is armed
        p.power_on()
        self.assertEqual(p.run(), 0)
        self.assertEqual(p.st["log"], ["ask main"])

    def test_warm_update(self):
        """An update of Kiln OS restarts without a power-off"""
        p = self.printer("v1-815-gold", "warm")
        self.assertEqual(p.run(), 0, p.out)
        self.finished(p)
        self.assertEqual(p.st["log"].count("early"), 1)

    def test_only_what_differs(self):
        p = self.printer({"main": MAIN, "eheaterboard": WANT, "eboard": "v1-815-gold", "levelboard": WANT}, "warm")
        self.assertEqual(p.run(), 0, p.out)
        self.finished(p)
        self.assertFalse([x for x in p.st["log"] if "written" in x and "eboard" not in x], p.st["log"])
        self.assertNotIn("main erase", p.st["log"])

    def test_power_cuts(self):
        """The power goes at every step, from every beginning"""
        for fw, power in (("stock", "warm"), ("stock", "cold"), ("v1-815-gold", "warm"), ("half", "cold")):
            cut = 0
            while True:
                cut += 1
                p = self.printer(fw, power)
                p.start(cut)
                if p.st["steps"] < cut:
                    break
                if any(x.startswith("main erase") or "first block" in x for x in p.st["log"]):
                    self.assertTrue(os.path.exists(p.armed), (fw, power, cut))
                for _ in range(3):
                    p.power_on()
                    if p.start() == 0:
                        break
                with self.subTest(fw=fw, power=power, cut=cut):
                    self.assertEqual(p.st["wrong"], [])
                    self.finished(p)
            self.assertGreater(cut, 6)

    def test_asks_only_so_often(self):
        """A board whose boot stage never comes: the screen stops asking"""
        p = self.printer({"main": MAIN, "eheaterboard": "stock", "eboard": WANT, "levelboard": WANT}, "warm")
        seen = []
        for _ in range(5):
            self.assertEqual(p.run(), 1)
            seen.append(p.file("run/ad5x/mcu-state"))
        self.assertEqual(seen, ["power-cycle"] * 3 + ["failed"] * 2)

    def test_one_fails(self):
        """One board can't be written: the others are, Klipper stays off"""
        p = self.printer("stock")
        p.st["bad"] = ["eboard"]
        self.assertEqual(p.run(), 1)
        self.assertEqual(p.file("run/ad5x/mcu-state"), "failed")
        self.assertIsNone(p.file("data/ad5x/klipper.enable"))
        self.assertEqual(p.st["boards"]["levelboard"]["fw"], WANT)
        self.assertIn("early", p.st["log"], "the screen asks to switch off: this start counts first")
        p.st["bad"] = []
        p.power_on()
        self.assertEqual(p.run(), 0)
        self.finished(p)

    def test_main_board_dead(self):
        p = self.printer("stock")
        p.st["main_dead"] = True
        self.assertEqual(p.run(), 1)
        self.assertEqual(p.file("run/ad5x/mcu-state"), "failed")

    def test_main_board_protected(self):
        """No answer to the first question, but the flasher reads the chip's
        settings and refuses: that stands"""
        p = self.printer("half")
        p.st["protected"] = True
        self.assertEqual(p.run(), 1)
        self.assertNotIn("main erase", p.st["log"])
        self.assertIn("not written (exit 3", p.out)

    def test_failed_write_stays_off(self):
        """An update (Klipper on already) whose heater board write stops half
        way without a power cut: this start doesn't wake that board"""
        p = self.printer({"main": MAIN, **{n: WANT for n in SMALL}})
        p.run()
        for n in SMALL:
            p.st["boards"][n]["fw"] = "v1-815-gold"
            os.remove(os.path.join(p.d, "data/ad5x/mcu", n))
        p.power_on()
        with open(os.path.join(p.d, "bin/ad5x-flash-iap")) as f:
            good = f.read()
        with open(os.path.join(p.d, "bin/ad5x-flash-iap"), "w") as f:
            f.write(good.replace('step(n + " written")', 'n == "eheaterboard" and sys.exit(1); step(n + " written")'))
        self.assertEqual(p.start(), 1)
        self.assertEqual(p.st["wrong"], [])
        self.assertEqual(p.st["boards"]["eheaterboard"], dict(fw="half", runs=False, waits=True))
        self.assertIn("eheaterboard_unfinished=1", (p.run("status"), p.out)[1])
        with open(os.path.join(p.d, "bin/ad5x-flash-iap"), "w") as f:
            f.write(good)
        p.power_on()
        self.assertEqual(p.start(), 0, p.out)
        self.finished(p)

    def test_waker_leaves_it(self):
        """The real kiln-boards-wake: a marked board's port isn't opened"""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        def wake(marks):
            subprocess.run([sys.executable, WAKER, "--board", "heater", "--port", os.path.join(d, "no-port"), "--state", d],
                           env=dict(os.environ, KILN_BOARDS_MARKS=marks), stdout=subprocess.DEVNULL)
            with open(os.path.join(d, "eheaterboard")) as f:
                return f.read().strip()
        self.assertEqual(wake(d), "status=error")
        open(os.path.join(d, "eheaterboard.writing"), "w").close()
        self.assertEqual(wake(d), "status=unfinished")
        self.assertEqual(wake(""), "status=error")

    def test_off(self):
        p = self.printer("stock")
        open(os.path.join(p.d, "data/ad5x/mcu.disable"), "w").close()
        self.assertEqual(p.run(), 0)
        self.assertEqual(p.st["log"], [])

    def test_no_or_broken_firmware(self):
        p = self.printer("stock")
        with open(os.path.join(p.d, "fw/mainboard-stageb.bin"), "w") as f:
            f.write("other")
        self.assertEqual(p.run(), 1)
        self.assertEqual(p.st["log"], [])
        shutil.rmtree(os.path.join(p.d, "fw"))
        self.assertEqual(p.run(), 0)
        self.assertEqual(p.st["log"], [])

    def test_no_stock_folder(self):
        """Without Flashforge's files the boards are updated all the same"""
        p = self.printer("stock")
        shutil.rmtree(os.path.join(p.d, "us/PROGRAM"))
        self.assertEqual(p.run(), 0, p.out)
        self.finished(p)

    def test_stock_files_changed(self):
        p = self.printer("stock")
        with open(os.path.join(os.path.dirname(p.armed), "eBoard.hex"), "w") as f:
            f.write("not it")
        self.assertEqual(p.run(), 0, p.out)
        self.assertIn("don't match its list: eBoard.hex", p.out)

    def test_record_and_board_differ(self):
        """Written by hand since: the waker's answer counts, not the record"""
        p = self.printer({"main": MAIN, **{n: WANT for n in SMALL}})
        p.run()
        d = os.path.join(p.d, "woken")
        os.mkdir(d)
        for n in SMALL:
            with open(os.path.join(d, n), "w") as f:
                f.write("version=%s\n" % (WANT if n != "eboard" else "v1-815-gold"))
        self.assertEqual(p.run("verify", d), 1)
        self.assertIsNone(p.file("data/ad5x/mcu/eboard"))
        self.assertEqual(p.run("verify", d), 0)
        p.st["boards"]["eboard"]["fw"] = "v1-815-gold"
        self.assertEqual(p.run(), 0, p.out)
        self.finished(p)

    def test_record_and_no_answer(self):
        """A write by something else was cut off: the record is right, the
        board doesn't start. The next power-on repairs it"""
        for status in ("no-app", "no-ack", "silent"):
            with self.subTest(status=status):
                p = self.printer({"main": MAIN, **{n: WANT for n in SMALL}})
                p.run()
                p.st["boards"]["eboard"].update(fw="half", runs=False)
                self.assertEqual(p.run(), 0)
                d = os.path.join(p.d, "woken")
                os.mkdir(d)
                for n in SMALL:
                    with open(os.path.join(d, n), "w") as f:
                        f.write("status=%s\n" % status if n == "eboard" else "status=running\nversion=%s\n" % WANT)
                self.assertEqual(p.run("verify", d), 1)
                self.assertEqual(p.file("data/ad5x/mcu/eboard.writing") is not None, status == "no-app")
                self.assertEqual(p.run(), 1)
                self.assertEqual(p.file("run/ad5x/mcu-state"), "power-cycle")
                p.power_on()
                self.assertEqual(p.run(), 0, p.out)
                self.finished(p)

    def test_port_in_use(self):
        """No answer because the port couldn't be asked says nothing"""
        p = self.printer({"main": MAIN, **{n: WANT for n in SMALL}})
        p.run()
        d = os.path.join(p.d, "woken")
        os.mkdir(d)
        for n, s in zip(SMALL, ("busy", "error")):   # the level board: no file
            with open(os.path.join(d, n), "w") as f:
                f.write("status=%s\n" % s)
        self.assertEqual(p.run("verify", d), 0)
        self.assertEqual(p.file("data/ad5x/mcu/eboard"), WANT)

    def test_klipper_runs(self):
        p = self.printer("stock")
        p.st["klippy"] = True
        self.assertEqual(p.run(), 1)
        self.assertEqual(p.st["log"], [])
        self.assertEqual(p.run("status"), 0)
        self.assertIn("in use by Klipper", p.out)


if __name__ == "__main__":
    unittest.main()
