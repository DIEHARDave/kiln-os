#!/usr/bin/env python3
"""Which system the Adventurer 5M starts (buildroot/board/ad5m/kiln-start.c):

usage: test_ad5m_start.py          (needs a C compiler)

The real choose() is compiled with a folder instead of /kiln and a stand-in
for kiln-boot. A loader starts it as the printer's does: Kiln only when it
was armed, and armed for one start. "keep" is the real kiln-update.

- every sequence of starts that work, crash, hang or lose power, with a
  second system, without one, with one that didn't work, and with systems
  that can't arm: it always ends in Flashforge's system, never starts a
  system that didn't work, and one lost start never changes the system;
- before Flashforge's system comes, the toolhead board waits for it in its
  boot loader (one more short start, "restart" here);
- a power cut before every change on the disk;
- /sbin/init as a link, absolute or relative, is followed inside the
  system's folder, not from the root kiln-start runs in.
"""
import importlib.machinery
import importlib.util
import io
import itertools
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BOARD = os.path.join(ROOT, "buildroot/board/ad5m")
TOP = tempfile.mkdtemp(prefix="ad5m-start-")
BASE = TOP + "/kiln"
HARNESS = r"""
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <unistd.h>
static int left = -1;
static void cut(void) { if (left == 0) _exit(99); if (left > 0) left--; }
static int my_open(const char *p, int f, int m)
{ if (f & O_CREAT) cut(); return open(p, f, m); }
static int my_chroot(const char *p) { return setenv("SYSTEM", p, 1); }
#define OPEN3(p, f, m, ...) my_open(p, f, m)
#define open(...) OPEN3(__VA_ARGS__, 0, 0)
#define write(a, b, c) (cut(), write(a, b, c))
#define rename(a, b) (cut(), rename(a, b))
#define unlink(a) (cut(), unlink(a))
#define unlinkat(a, b, c) (cut(), unlinkat(a, b, c))
#define mkdir(a, b) (cut(), mkdir(a, b))
static int none(void) { return 0; }
#define mount(a, b, c, d, e) none()
#define umount2(a, b) none()
#define usleep(a) usleep(500)
#define chroot(a) my_chroot(a)
#define sleep(a) none()
#define sync()
#define reboot(a) _exit(98)
#define main kiln_main
#include "kiln-start.c"
#undef main
#undef write
int main(int argc, char **argv)
{
	char name[16];
	int kind;

	if (argc > 2)
		left = atoi(argv[2]);
	keep_failed();
	log_fd = open(KILN "/start.log", O_WRONLY | O_CREAT | O_TRUNC, 0644);
	kind = choose(name, sizeof(name));
	if (write_name(KILN "/running", name,
		       kind == 2 ? " back try" : kind ? " try" : ""))
		return 97;
	if (argv[1][0] == 'h') {
		say("%s hangs", name);
		restart();
	}
	return 0;
}
"""
count = 0
fails = []
loader = importlib.machinery.SourceFileLoader("kiln_update",
                                              BOARD + "/kiln-update")
ku = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("kiln_update", loader))
loader.exec_module(ku)
ku.BASE, ku.CMDLINE = BASE, TOP + "/cmdline"


def check(what, ok, more=""):
    global count
    count += 1
    if not ok:
        fails.append(what)
        if len(fails) < 20:
            print("FAIL: %s %s" % (what, more))


def write(name, text, mode=0o644):
    os.makedirs(os.path.dirname(name), exist_ok=True)
    with open(name, "w", encoding="ascii") as f:
        f.write(text)
    os.chmod(name, mode)


def printer(systems, slot="a", confirmed=True, **files):
    shutil.rmtree(BASE, ignore_errors=True)
    for name in systems:
        write(BASE + "/%s/sbin/init" % name, "x", 0o755)
        write(BASE + "/%s/%s" % (name, ku.START), "\x7fELF")
    write(BASE + "/slot", slot + "\n")
    if confirmed:
        write(BASE + "/confirmed", "")
    for name, text in files.items():
        write(BASE + "/" + name, text + "\n")
    write(TOP + "/armed", "")


def armed():
    return os.path.exists(TOP + "/armed")


def power_on(how, cut=-1):
    """One start; (system, "", "try" or "back try"), None for Flashforge's"""
    if not armed():
        return None
    os.unlink(TOP + "/armed")
    if os.path.exists(TOP + "/waits"):
        os.unlink(TOP + "/waits")
    before = ku.get("running")
    shutil.rmtree(BASE + "/last-start", ignore_errors=True)
    write(BASE + "/last-start/x", "x")
    r = subprocess.run([TOP + "/start", how, str(cut)], check=False,
                       env={"ARMED": TOP + "/armed",
                            "WAITS": TOP + "/waits",
                            "PATH": os.environ["PATH"]})
    if r.returncode in (99, 97):
        return "cut", ""
    words = ku.get("running")
    if r.returncode == 98 and how != "hang":
        return "restart", ""
    if r.returncode not in (0, 98) or not words:
        check("start runs", False, "%s %s" % (r.returncode, before))
        return "?", ""
    if how == "works":
        write(TOP + "/armed", "")               # kiln-boot confirm
        write(BASE + "/confirmed", "")
        out, sys.stdout = sys.stdout, io.StringIO()
        try:
            ku.keep()
        finally:
            sys.stdout = out
    return words[0], " ".join(words[1:])


def ends(what, most):
    """Every start fails from here on: Flashforge's system comes"""
    seen = []
    while len(seen) <= 8:
        got = power_on("crash")
        if got is None:
            break
        seen.append(got[0])
    check("%s: the toolhead board waits" % what, not seen or
          seen[-1] == "restart" and os.path.exists(TOP + "/waits"), seen)
    check("%s: ends in Flashforge's" % what, len(seen) <= most, seen)


def main():
    write(TOP + "/harness.c", HARNESS)
    write(TOP + "/python", '#!/bin/sh\n[ ! -e "$SYSTEM/broken" ] || exit 1\n'
          'case "$3" in arm) : > "$ARMED" ;; release) : > "$WAITS" ;; '
          '*) exit 1 ;; esac\n', 0o755)
    subprocess.run([os.environ.get("CC", "cc"), "-Wall", "-O1",
                    '-DKILN="%s"' % BASE, '-DPYTHON="%s/python"' % TOP,
                    "-I", BOARD, "-Wno-format-truncation", "-Wno-return-type",
                    "-o", TOP + "/start", TOP + "/harness.c"], check=True)
    write(ku.CMDLINE, "x init=/kiln/start\n")

    printer("ab")
    got = [power_on("crash") for _ in range(5)]
    check("crashes: again, then the other one, then Flashforge's", got ==
          [("a", ""), ("a", ""), ("b", "back try"), ("restart", ""),
           None], got)
    printer("ab")
    got = [power_on("hang"), power_on("works"), power_on("works")]
    check("a hang: the other one at once, and it stays", got ==
          [("a", ""), ("b", "back try"), ("b", "")], got)
    check("noted", ku.get("bad") == ["a", "stopped"] and ku.get("slot") ==
          ["b"] and not ku.get("starts") and
          os.path.exists(BASE + "/failed-update/last-start/x"))
    with open(BASE + "/failed-update/start.log", encoding="ascii") as f:
        check("with its log", "a hangs" in f.read())
    got = [power_on("crash") for _ in range(4)]
    check("the one that stopped isn't started again", got ==
          [("b", ""), ("b", ""), ("restart", ""), None], got)
    printer("a")
    got = [power_on("hang"), power_on("crash"), power_on("crash")]
    check("no other one", got == [("a", ""), ("restart", ""), None], got)
    printer("a")
    got = [power_on("crash") for _ in range(4)]
    check("no other one, crash", got == [("a", ""), ("a", ""),
                                         ("restart", ""), None], got)
    printer("ab", confirmed=False)
    for how in ("crash", "hang"):
        printer("ab", confirmed=False)
        got = [power_on(how), power_on("crash"), power_on("crash")]
        check("never worked: one start, " + how, got ==
              [("a", ""), ("restart", ""), None], got)
    printer("ab", confirmed=False)
    got = [power_on("works"), power_on("crash"), power_on("works")]
    check("its first one works: counted from there", got ==
          [("a", ""), ("a", ""), ("a", "")] and not ku.get("starts"), got)
    printer(("root", "a"), slot="root", **{"try": "a"})
    got = [power_on("hang"), power_on("crash"), power_on("crash"),
           power_on("crash"), power_on("crash")]
    check("an update that fails, then its old system too", got ==
          [("a", "try"), ("root", ""), ("root", ""), ("restart", ""),
           None], got)
    for text in ("", "zzz", "a", "root"):
        printer("ab", **{"try": text})
        got = [power_on("works"), power_on("works")]
        check("no such update: %r" % text, got == [("a", ""), ("a", "")] and
              not os.path.exists(BASE + "/try"), got)
    # busybox's applet links: absolute ones name files of the system itself
    links = {
        "absolute": ({"sbin/init": "/bin/busybox.nosuid"},
                     ["bin/busybox.nosuid"], True),
        "relative": ({"sbin/init": "../bin/busybox"}, ["bin/busybox"], True),
        "chain": ({"sbin/init": "/bin/busybox",
                   "bin/busybox": "busybox.nosuid"},
                  ["bin/busybox.nosuid"], True),
        "dangling": ({"sbin/init": "/bin/busybox.nosuid"}, [], False),
        # there outside the system (the host's /bin/sh), not inside it
        "outside only": ({"sbin/init": "/bin/sh"}, [], False),
        "loop": ({"sbin/init": "/sbin/init2", "sbin/init2": "init"}, [],
                 False),
    }
    for label, (made, files, starts) in links.items():
        printer("ab", **{"try": "b"})
        os.unlink(BASE + "/b/sbin/init")
        for name in files:
            write(BASE + "/b/" + name, "x", 0o755)
        for name, target in made.items():
            os.makedirs(os.path.dirname(BASE + "/b/" + name), exist_ok=True)
            os.symlink(target, BASE + "/b/" + name)
        got = power_on("works")
        want = ("b", "try") if starts else ("a", "")
        check("init link, %s" % label, got == want, got)
    printer("ab", starts="4")
    check("chosen by hand after all failed", power_on("works") == ("a", ""))
    for text in ("", "x", "9", "-1"):
        printer("ab", starts=text)
        ends("count %r" % text, 5)
    printer("ab")
    write(BASE + "/a/broken", "")
    got = [power_on("crash") for _ in range(5)]
    check("it can't arm: the other one does", got ==
          [("a", ""), ("a", ""), ("b", "back try"), ("restart", ""),
           None], got)
    write(BASE + "/b/broken", "")
    printer("ab")
    write(BASE + "/a/broken", "")
    write(BASE + "/b/broken", "")
    got = [power_on("crash"), power_on("crash")]
    check("none can arm", got == [("a", ""), None], got)
    printer("ab")
    os.mkdir(BASE + "/starts.new")              # can't be written
    got = [power_on("crash"), power_on("crash")]
    check("can't count: not armed", got == [("a", ""), None], got)

    setups = {"two": ("ab", {}), "one": ("a", {}),
              "bad": ("ab", {"bad": "b"}), "update": ("ab", {"try": "b"})}
    for label, (systems, files) in setups.items():
        for way in itertools.product(("works", "crash", "hang"), repeat=4):
            printer(systems, **files)
            for how in way:
                bad = (ku.get("bad") or [""])[0]
                slot = ku.get("slot")[0]
                got = power_on(how)
                if got is None:
                    write(TOP + "/armed", "")   # by hand: install.sh start
                    if os.path.exists(BASE + "/starts"):
                        os.unlink(BASE + "/starts")
                    continue
                check("%s %s: not a bad one" % (label, way),
                      got[0] != bad or got[0] == slot, got)
            ends("%s %s" % (label, way), 5)

    # The power goes in kiln-start, then everything works again
    total = 0
    for label, (systems, files) in setups.items():
        for before in ((), ("crash",), ("hang",), ("crash", "crash")):
            for cut in range(60):
                printer(systems, **files)
                for how in before:
                    power_on(how)
                if not armed():
                    break
                got = power_on("crash", cut)
                if got[0] != "cut":
                    break
                total += 1
                what = "%s %s cut %d" % (label, before, cut)
                then = power_on("works")
                check(what + ": Flashforge's or a system", then is None or
                      then[0] in ("a", "b", "restart"), then)
                if label == "two" and not before:
                    check(what + ": not the other one", then is None or
                          then == ("a", ""), then)
                if then and then[0] in "ab":
                    check(what + ": and it stays",
                          power_on("works") == (then[0], ""))
                ends(what, 5)
            else:
                check("%s %s: cuts end" % (label, before), False)
    print("%d power cuts" % total)
    shutil.rmtree(TOP)
    print("%d checks, %d failed" % (count, len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
