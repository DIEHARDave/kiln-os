#!/usr/bin/env python3
"""The Adventurer 5M's updates (buildroot/board/ad5m/kiln-update), on folders:

usage: test_ad5m_update.py

- a first install, an update that works, one that doesn't, the next one, and
  the change from a system without a list ("root"), each with what
  kiln-start.c does with the files;
- a power cut before every single change on the disk, in place, install and
  keep: what starts next is always a whole system, the old or the new one,
  and the same work done again then succeeds;
- damaged, foreign, cut and extra files are refused, and nothing changes.
"""
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TOOL = os.path.join(ROOT, "buildroot/board/ad5m/kiln-update")
TOP = tempfile.mkdtemp(prefix="ad5m-update-")
os.umask(0o022)
loader = importlib.machinery.SourceFileLoader("kiln_update", TOOL)
ku = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("kiln_update", loader))
loader.exec_module(ku)
BASE = TOP + "/kiln"
ku.BASE, ku.CMDLINE, ku.DONE = BASE, TOP + "/cmdline", TOP + "/done"
ku.MOUNTS = TOP + "/mounts"
ku.SPARE = 0
ku.NAME = "kiln-update"
ku.KILN_BOOT = TOP + "/kiln-boot"
count = 0
fails = []


class PowerCut(BaseException):
    pass


def check(what, ok, more=""):
    global count
    count += 1
    if not ok:
        fails.append(what)
        print("FAIL: %s %s" % (what, more))


def write(name, data, mode=0o644):
    os.makedirs(os.path.dirname(name), exist_ok=True)
    with open(name, "wb") as f:
        f.write(data)
    os.chmod(name, mode)


def system(version):
    """A small system's files, as a rootfs.tar"""
    out = io.BytesIO()
    files = {"sbin/init": (b"init " + version, 0o755),
             ku.START: (b"\x7fELF start " + version, 0o755),
             "etc/kiln-version": (b"VERSION=" + version + b"\n", 0o644),
             "usr/lib/data": (b"x" * 70000 + version, 0o600)}
    with tarfile.open(fileobj=out, mode="w") as tar:
        for d in ("sbin", "etc", "dev", "data", "usr", "usr/lib",
                  "usr/lib/kiln", "usr/lib/kiln/device"):
            t = tarfile.TarInfo("./" + d)
            t.type, t.mode = tarfile.DIRTYPE, 0o755
            t.uid, t.gid = os.getuid(), os.getgid()
            tar.addfile(t)
        for name, (data, mode) in files.items():
            t = tarfile.TarInfo("./" + name)
            t.size, t.mode = len(data), mode
            t.uid, t.gid = os.getuid(), os.getgid()
            tar.addfile(t, io.BytesIO(data))
        t = tarfile.TarInfo("./usr/lib/link")
        t.type, t.linkname = tarfile.SYMTYPE, "data"
        tar.addfile(t)
        t = tarfile.TarInfo("./usr/lib/hard")
        t.type, t.linkname = tarfile.LNKTYPE, "./usr/lib/data"
        t.mode = 0o600
        tar.addfile(t)
    return out.getvalue()


def listing(data, version, **more):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar:
            n = os.path.normpath(m.name)
            if n == "dev":
                continue
            if m.issym():
                files[n] = ["l", 0, 0, 0, m.linkname]
            elif m.isdir():
                files[n] = ["d", m.mode, m.uid, m.gid, ""]
            else:
                files[n] = ["f", 0o600 if n == "usr/lib/hard" else m.mode,
                            os.getuid(), os.getgid(), hashlib.sha256(
                                tar.extractfile(m).read()).hexdigest()]
    return json.dumps(dict({"format": 1, "device": "ad5m", "size": 80000,
                            "version": version.decode(), "id": "x",
                            "files": files}, **more)).encode()


SYSTEMS = {v: system(v) for v in (b"v1", b"v2", b"v3")}


def unpacked(version, **more):
    """What install.sh leaves for place"""
    new = BASE + "/.new"
    shutil.rmtree(new, ignore_errors=True)
    os.makedirs(new + "/root")
    with tarfile.open(fileobj=io.BytesIO(SYSTEMS[version])) as tar:
        tar.extractall(new + "/root", filter="fully_trusted")
    write(new + "/manifest.json", listing(SYSTEMS[version], version, **more))
    return new


def package(version, cut=0, **more):
    """An update file (only its first CUT bytes); its path and sha256"""
    inner = io.BytesIO()
    with tarfile.open(fileobj=inner, mode="w:gz") as t:
        with tarfile.open(fileobj=io.BytesIO(SYSTEMS[version])) as src:
            for m in src:
                t.addfile(m, src.extractfile(m) if m.isreg() else None)
    name = TOP + "/update.tar"
    with tarfile.open(name, "w") as t:
        for n, d in (("manifest.json",
                      listing(SYSTEMS[version], version, **more)),
                     ("rootfs.tar.gz", inner.getvalue())):
            i = tarfile.TarInfo(n)
            i.size = len(d)
            t.addfile(i, io.BytesIO(d))
    if cut:
        with open(name, "r+b") as f:
            f.truncate(cut)
    with open(name, "rb") as f:
        return name, hashlib.sha256(f.read()).hexdigest()


def words(name):
    return ku.get(name)


def boot():
    """What kiln-start.c does with the files; the system's name"""
    name = (words("slot") or ["root"])[0]
    trying = words("try")
    if not trying and os.path.exists(BASE + "/tried"):
        os.makedirs(BASE + "/failed-update", exist_ok=True)
        os.replace(BASE + "/tried", BASE + "/bad")
    more = ""
    if trying:
        if trying[0] != name and \
                os.path.exists(BASE + "/%s/sbin/init" % trying[0]):
            write(BASE + "/tried", trying[0].encode() + b"\n")
            name, more = trying[0], " try"
        os.unlink(BASE + "/try")
    write(BASE + "/running", (name + more + "\n").encode())
    write(ku.CMDLINE, b"console=x init=/kiln/start panic=10\n")
    write(ku.DONE, b"")
    return name


def stock():
    write(ku.CMDLINE, b"console=x init=/init\n")


def installed(first=True):
    """A printer whose Kiln v1 works, seen from Flashforge's system"""
    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE)
    stock()
    run("place", unpacked(b"v1"))
    if first:
        boot()
        write(BASE + "/confirmed", b"")
        run("keep")
        stock()


def run(*args):
    out, sys.stdout = sys.stdout, io.StringIO()
    try:
        r = ku.main(list(args))
        run.said = sys.stdout.getvalue()
    finally:
        sys.stdout = out
    return r


def start():
    with open(BASE + "/start", "rb") as f:
        return f.read()


def whole(name):
    """The version of a system, None when any of it is wrong"""
    try:
        with open(BASE + "/%s/etc/kiln-version" % name, "rb") as f:
            v = f.read()[8:-1]
        files = json.loads(listing(SYSTEMS[v], v))["files"]
        return None if ku.differences(BASE + "/" + name, files) else v
    except (OSError, KeyError):
        return None


CHANGES = ("rename", "unlink", "mkdir", "rmdir", "write", "symlink", "link")


def cut_after(n):
    """The power goes before change n + 1 on the disk"""
    left = [n]
    real = {}

    def hook(name):
        def f(*a, **k):
            if left[0] == 0:
                raise PowerCut
            left[0] -= 1
            return real[name](*a, **k)
        return f

    for name in CHANGES:
        if hasattr(ku.os, name):
            real[name] = getattr(ku.os, name)
            setattr(ku.os, name, hook(name))
    real_open = open

    def opened(name, mode="r", **k):
        if "w" in mode:
            if left[0] == 0:
                raise PowerCut
            left[0] -= 1
        return real_open(name, mode, **k)

    ku.open = opened

    def back():
        for name, f in real.items():
            setattr(ku.os, name, f)
        del ku.open
        return left[0]
    return back


def cuts(what, prepare, args, ok, step=1):
    """The power goes at every change. ok(system that starts, version)"""
    n = 0
    while True:
        prepare()
        a = args()
        back = cut_after(n)
        try:
            r = run(*a)
            done = True
        except PowerCut:
            done = False
        finally:
            back()
        if done:
            check("%s: works uncut" % what, r == 0, run.said)
            break
        name = boot()
        v = whole(name)
        check("%s: cut %d starts a whole system" % (what, n), ok(name, v),
              "%s %s" % (name, v))
        n += step
        if n > 400:
            check("%s: ends" % what, False)
            break
    print("%s: %d cuts" % (what, n))


def next_start(what):
    write(ku.KILN_BOOT, b"#!/bin/sh\necho next start: %s\n" % what, 0o755)


def busybox_tar():
    """Kiln's tar has no -z, the builder's has"""
    write(TOP + "/bin/tar", b"""#!/bin/sh
case $1 in *z*) echo "tar: invalid option -- 'z'" >&2; exit 1 ;; esac
exec %s "$@"
""" % shutil.which("tar").encode(), 0o755)
    os.environ["PATH"] = TOP + "/bin:" + os.environ["PATH"]


def main():
    next_start(b"kiln")
    busybox_tar()
    lists = []
    for name, var in (("buildroot/board/common/kiln_device.py", "PACKAGES"),
                      ("moonraker/components/kiln_os.py",
                       "DEVICE_PACKAGES")):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            lists += re.findall(r"^%s = (.*)$" % var, f.read(), re.M)
    check("Moonraker takes the same update formats", len(lists) == 2 and
          lists[0] == lists[1] and '"tar"' in lists[0], lists)
    write(ku.MOUNTS, b"/dev/x / ext4 rw 0 0\n")
    # A first install
    os.makedirs(BASE)
    stock()
    check("install", run("place", unpacked(b"v1")) == 0, run.said)
    check("it is the system to start", words("slot") == ["a"] and
          not words("try"))
    check("start is its own", start() ==
          b"\x7fELF start v1" and os.access(BASE + "/start", os.X_OK))
    check("the first start", boot() == "a" and whole("a") == b"v1")
    check("same system again", run("same", BASE + "/a.json") == 0)
    # reinstall before it ever worked: no way back to a system that never ran
    stock()
    check("again, never worked", run("place", unpacked(b"v2")) == 0 and
          not words("try") and boot() == "a" and whole("a") == b"v2")
    write(BASE + "/confirmed", b"")
    check("keep", run("keep") == 0 and words("slot") == ["a"])
    check("verify", run("verify") == 0, run.said)
    # Updates on a running Kiln
    installed()
    boot()
    os.unlink(ku.DONE)
    f = package(b"v2")
    check("not before the start is over", run("install", *f) == 3)
    boot()
    check("update", run("install", *f) == 0, run.said)
    check("tried next", words("try") == ["b"] and words("slot") == ["a"])
    check("start is still the old one", b"v1" in
          start())
    check("no second one before the restart", run("install", *f) == 3)
    check("nothing left", not os.path.exists(BASE + "/.new"))
    check("the update starts", boot() == "b" and whole("b") == b"v2")
    check("no other one before it is kept", run("install",
                                                *package(b"v3")) == 3)
    # it doesn't work: no keep
    check("then the old one", boot() == "a" and whole("a") == b"v1")
    check("it is noted", os.path.isdir(BASE + "/failed-update"))
    check("and shown", run("status") == 0 and
          "b: v2, didn't work" in run.said and
          "the last update didn't work" in run.said and
          "a: v1, running, starts normally" in run.said, run.said)
    check("keep changes nothing then", run("keep") == 0 and
          words("slot") == ["a"])
    check("the next update", run("install", *package(b"v3")) == 0 and
          boot() == "b" and whole("b") == b"v3", run.said)
    check("the note is gone", not os.path.exists(BASE + "/failed-update"))
    check("it works", run("keep") == 0 and words("slot") == ["b"])
    check("its start program too", b"v3" in
          start())
    check("and stays", boot() == "b" and not os.path.exists(BASE + "/tried"))
    check("back into a", run("install", *package(b"v2")) == 0 and
          boot() == "a" and whole("b") == b"v3", run.said)
    # The system in slot stops working: kiln-start gives b its turn
    def other():
        installed()
        boot()
        run("install", *package(b"v2"))
        boot()
        run("keep")                     # b is kept, a is the other one
        write(BASE + "/starts", b"3\n")
        write(BASE + "/running", b"a back try\n")
        os.makedirs(BASE + "/failed-update")

    # b's turn failed too, Flashforge's system came, Kiln was chosen again
    other()
    os.unlink(BASE + "/starts")
    write(BASE + "/running", b"b\n")
    check("both failed: no update is blamed", run("status") == 0 and
          "an earlier start didn't work" in run.said and
          "last update" not in run.said and
          "b: v2, running, starts normally" in run.said, run.said)
    other()
    check("not before the other one is kept", run(
        "install", *package(b"v3")) == 3)
    check("the other one is kept", run("keep") == 0 and
          words("slot") == ["a"] and words("bad") == ["b", "stopped"] and
          not words("starts") and os.path.isdir(BASE + "/failed-update"),
          run.said)
    check("and shown", run("status") == 0 and
          "b didn't start any more" in run.said and
          "b: v2, didn't work" in run.said and
          "a: v1, running, starts normally" in run.said, run.said)
    check("the next update goes over the bad one", run(
        "install", *package(b"v3")) == 0 and words("try") == ["b"] and
        not words("bad"), run.said)
    boot()
    check("and is kept", run("keep") == 0 and words("slot") == ["b"])
    write(BASE + "/starts", b"1\n")
    write(BASE + "/running", b"b\n")
    check("no update when this start wasn't confirmed", run(
        "install", *package(b"v1")) == 3 and "problem" in run.said, run.said)
    check("confirmed by hand", run("keep") == 0 and
          run("install", *package(b"v1")) == 0, run.said)
    # From "root", a system without a list
    shutil.rmtree(BASE)
    os.makedirs(BASE)
    stock()
    os.rename(unpacked(b"v1") + "/root", BASE + "/root")
    write(BASE + "/start", b"\x7fELF old", 0o755)
    write(BASE + "/confirmed", b"")
    check("from root", run("place", unpacked(b"v2")) == 0 and
          words("try") == ["a"] and whole("root") == b"v1", run.said)
    check("a start program that knows two", b"v2" in
          start())
    check("back to root", boot() == "a" and boot() == "root")
    # What is refused, with nothing changed
    installed()
    boot()

    def state():
        out = []
        for d, ds, fs in os.walk(BASE):
            for n in sorted(ds + fs):
                p = os.path.join(d, n)
                out.append((p, os.lstat(p).st_size
                            if not os.path.isdir(p) else 0))
        return sorted(out)

    shutil.rmtree(BASE + "/.new")       # install.sh deletes it
    before = state()
    next_start(b"stock")
    check("not when Kiln isn't next", run("install", *package(b"v2")) == 3
          and "next start" in run.said, run.said)
    next_start(b"kiln")
    v = b"v2"
    name, sha = package(v)
    check("a wrong sha256", run("install", name, "0" * 64) == 1)
    check("no file", run("install", TOP + "/none", sha) == 1)
    check("cut short", run("install", *package(v, cut=2200)) != 0)
    check("for another printer", run("install", *package(
        v, device="ad5x")) == 3 and "for ad5x" in run.said, run.said)
    check("a newer form", run("install", *package(v, format=2)) == 3)
    check("no room", run("install", *package(v, size=1 << 60)) == 3 and
          "not enough room" in run.said, run.said)
    write(TOP + "/junk", b"junk")
    check("no update at all", run("install", TOP + "/junk", hashlib.sha256(
        b"junk").hexdigest()) == 3)
    for what, change in (
            ("a damaged file", lambda t: write(t + "/usr/lib/data", b"y",
                                               0o600)),
            ("a wrong mode", lambda t: os.chmod(t + "/sbin/init", 0o644)),
            ("a missing file", lambda t: os.unlink(t + "/sbin/init")),
            ("an extra file", lambda t: write(t + "/etc/extra", b"")),
            ("a wrong link", lambda t: (os.unlink(t + "/usr/lib/link"),
                                        os.symlink("x", t + "/usr/lib/link"))),
    ):
        new = unpacked(v)
        change(new + "/root")
        check(what, run("place", new) == 1 and "not right" in run.said)
        shutil.rmtree(new)
    check("nothing changed", state() == before,
          set(state()) ^ set(before))
    write(ku.MOUNTS, b"/dev/x %s/.old/data ext4 rw 0 0\n" % BASE.encode())
    os.mkdir(BASE + "/.old")
    check("never deletes what is mounted", run("install", *package(v)) == 1
          and os.path.isdir(BASE + "/.old") and boot() == "a", run.said)
    os.rmdir(BASE + "/.old")
    write(ku.MOUNTS, b"/dev/x / ext4 rw 0 0\n")

    # Power cuts
    def nothing(name, v):       # before anything worked: nothing or v2
        return v == b"v2" or not words("slot")

    def empty():
        shutil.rmtree(BASE, ignore_errors=True)
        os.makedirs(BASE)
        stock()

    cuts("first install", empty, lambda: ("place", unpacked(b"v2")), nothing)
    cuts("update from Flashforge's system", installed,
         lambda: ("place", unpacked(b"v2")),
         lambda name, v: v in (b"v1", b"v2"))
    cuts("update", lambda: (installed(), boot()),
         lambda: ("install",) + package(b"v2"),
         lambda name, v: v in (b"v1", b"v2"))

    def tried():
        installed()
        boot()
        run("install", *package(b"v2"))
        boot()

    cuts("keep", tried, lambda: ("keep",),
         lambda name, v: v in (b"v1", b"v2"))
    cuts("the other system kept", other, lambda: ("keep",),
         lambda name, v: v in (b"v1", b"v2"))
    # a cut update is done again
    for n in (0, 3, 9, 20):
        installed()
        boot()
        f = package(b"v2")
        back = cut_after(n)
        try:
            run("install", *f)
        except PowerCut:
            pass
        finally:
            back()
        boot()
        if whole((words("running"))[0]) == b"v1":
            check("again after cut %d" % n, run("install", *f) == 0 and
                  boot() and whole(words("running")[0]) == b"v2", run.said)
    shutil.rmtree(TOP)
    print("%d checks, %d failed" % (count, len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
