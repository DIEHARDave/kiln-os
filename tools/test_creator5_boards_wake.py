#!/usr/bin/env python3
"""S60kiln-boards-wake: which Klipper files it includes for what the toolhead
and level boards answered, with a stand-in for the waker."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "buildroot/board/creator5/kiln-boards-wake"
                            "/S60kiln-boards-wake")
C5 = os.path.join(ROOT, "klipper", "creator5")
bad = 0


def check(name, ok):
    global bad
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    bad += not ok


def boot(eboard, level, before=()):
    """The includes the script leaves, by file"""
    with tempfile.TemporaryDirectory() as d:
        run, bins = os.path.join(d, "run"), os.path.join(d, "bin")
        os.makedirs(os.path.join(run, "klipper"))
        os.makedirs(bins)
        for name in before:
            open(os.path.join(run, "klipper", name), "w").close()
        waker = os.path.join(bins, "kiln-boards-wake")
        with open(waker, "w") as f:
            f.write("#!/bin/sh\nmkdir -p \"$3\"\n")
            for name, fw in (("eboard", eboard), ("levelboard", level)):
                if fw:
                    f.write("echo firmware=%s > \"$3/%s\"\n" % (fw, name))
        os.chmod(waker, 0o755)
        with open(SCRIPT) as f:
            text = f.read()
        enable = os.path.join(d, "klipper.enable")
        open(enable, "w").close()
        text = text.replace("/run/kiln", run).replace(
            "/data/ad5x/klipper.enable", enable)
        subprocess.run(["sh", "-c", text, "S60", "start"], check=True,
                       stdout=subprocess.DEVNULL, env=dict(
                           os.environ, KILN_C5_KLIPPER_DIR=C5,
                           PATH=bins + ":" + os.environ["PATH"]))
        out = {}
        for name in os.listdir(os.path.join(run, "klipper")):
            with open(os.path.join(run, "klipper", name)) as f:
                out[name] = os.path.basename(f.read().strip().rstrip("]"))
        return out


check("both boards on Kiln's firmware: the pin and the bowl",
      boot("kiln", "kiln") == {"probe.cfg": "probe-kiln.cfg",
                               "level-board.cfg": "level-board.cfg"})
check("the level board on stock's firmware: no bowl, Klipper without it",
      boot("kiln", "flashforge") == {"probe.cfg": "probe-kiln.cfg"})
check("the level board silent: no bowl, and none left from an earlier start",
      boot("kiln", None, before=("level-board.cfg",))
      == {"probe.cfg": "probe-kiln.cfg"})
check("nothing answers: no probe, no bowl",
      boot(None, None) == {"probe.cfg": "z-no-probe.cfg"})
print("%d failed" % bad if bad else "all passed")
sys.exit(1 if bad else 0)
