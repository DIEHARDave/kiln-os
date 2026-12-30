#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Adventurer 5M's install and update file, from the built system.

usage: make_package.py ROOTFS_TAR OUTDIR

Writes into OUTDIR:
  Adventurer5M-kiln-VERSION.tgz    install or update, from a USB stick or
                                   over SSH (docs/ad5m/README.md)
  kiln-os-VERSION-flashforge-ad5m-update.tar
                                   the same file (a hard link), for a
                                   running Kiln (kiln-update install)
  Adventurer5M-kiln-remove.tgz     takes Kiln away, from a USB stick
  Adventurer5MPro-kiln-...         both stick files again (hard links), under
                                   the name an Adventurer 5M Pro looks for
The stick files have the name Flashforge's start script looks for, but they
are plain tar files: its tar doesn't unpack gzip by itself. In them:
manifest.json (every file's type, mode, owner and sha256), rootfs.tar.gz,
install.sh (flashforge_init.sh is a link to it), what to do, the screens
and SHA256SUMS. The same system gives the same bytes.
"""
import gzip
import hashlib
import io
import json
import os
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEVICE = "ad5m"

def manifest(tar):
    """Every entry but /dev, which is the printer's"""
    files = {}
    size = 0
    for m in tar:
        name = os.path.normpath(m.name)
        if name == "." or name == "dev" or name.startswith("dev/"):
            continue
        if m.issym():
            files[name] = ["l", 0, 0, 0, m.linkname]
        elif m.isdir():
            files[name] = ["d", m.mode, m.uid, m.gid, ""]
        elif m.isfile() or m.islnk():
            data = tar.extractfile(m).read()
            files[name] = ["f", m.mode, m.uid, m.gid,
                           hashlib.sha256(data).hexdigest()]
        else:
            sys.exit("make_package: %s is a device or a pipe" % name)
        # blocks on the chip, hard links once
        size += 4096 if not m.isfile() else (m.size + 8191) // 4096 * 4096
    version = {}
    for line in tar.extractfile("./etc/kiln-version").read().decode()\
            .splitlines():
        key, _, value = line.partition("=")
        version[key] = value
    return {"format": 1, "device": DEVICE, "version": version["VERSION"],
            "id": tar.extractfile("./etc/kiln-content-id").read()
            .decode().strip(), "size": size, "files": files}


def packed(data):
    return gzip.compress(data, 9, mtime=0)


def package(path, parts, mtime):
    """parts: (name, data, mode); a str as data is a link"""
    sums = "".join("%s  %s\n" % (hashlib.sha256(d).hexdigest(), n)
                   for n, d, _ in parts if isinstance(d, bytes))
    with tarfile.open(path + ".new", "w", format=tarfile.USTAR_FORMAT) as out:
        for name, data, mode in parts + [("SHA256SUMS", sums.encode(),
                                          0o644)]:
            t = tarfile.TarInfo(name)
            t.mode, t.mtime = mode, mtime
            if isinstance(data, str):
                t.type, t.linkname = tarfile.SYMTYPE, data
                out.addfile(t)
            else:
                t.size = len(data)
                out.addfile(t, io.BytesIO(data))
    os.rename(path + ".new", path)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__.split("\n\n")[1])
    rootfs, out = sys.argv[1:]
    with open(rootfs, "rb") as f:
        data = f.read()
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        m = manifest(tar)
        mtime = tar.getmember("./etc/kiln-version").mtime
    with open(os.path.join(HERE, "install.sh"), "rb") as f:
        script = f.read()

    def shot(name):
        with open(os.path.join(HERE, "screens", name), "rb") as f:
            return f.read()

    def parts(action, name, *more):
        return list(more) + [
            ("install.sh", script, 0o755),
            ("flashforge_init.sh", "install.sh", 0o777),
            ("action", action.encode() + b"\n", 0o644),
            ("name", name.encode() + b"\n", 0o644)] + [
            ("screens/" + n, shot(n), 0o644)
            for n in (action + ".raw.gz", action + "-done.raw.gz",
                      "failed.raw.gz")]

    for old in os.listdir(out):
        if old.startswith(("Adventurer5M-kiln-", "Adventurer5MPro-kiln-",
                           "kiln-os-")):
            os.unlink(os.path.join(out, old))
    # the manifest first: an update looks at it before the rest
    full = os.path.join(out, "Adventurer5M-kiln-%s.tgz" % m["version"])
    package(full, parts(
        "install", m["version"],
        ("manifest.json", json.dumps(m, sort_keys=True).encode(), 0o644),
        ("rootfs.tar.gz", packed(data), 0o644)), mtime)
    os.link(full, os.path.join(
        out, "kiln-os-%s-flashforge-ad5m-update.tar" % m["version"]))
    package(os.path.join(out, "Adventurer5M-kiln-remove.tgz"),
            parts("remove", "remove"), mtime)
    for name in (m["version"], "remove"):
        os.link(os.path.join(out, "Adventurer5M-kiln-%s.tgz" % name),
                os.path.join(out, "Adventurer5MPro-kiln-%s.tgz" % name))
    print("make_package: Kiln OS %s, %d entries, %d MB on the printer, "
          "%d MB to download" % (m["version"], len(m["files"]),
                                 m["size"] >> 20,
                                 os.path.getsize(full) >> 20))


if __name__ == "__main__":
    main()
