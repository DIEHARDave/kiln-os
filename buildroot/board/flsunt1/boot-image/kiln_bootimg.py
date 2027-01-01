#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Helpers for the T1 Kiln boot partition image (Rockchip FIT + RSCE).

  kiln_bootimg.py resource OUT.img NAME=FILE [NAME=FILE ...]
      Pack a Rockchip resource image (RSCE), same layout as the stock one:
      512-byte header, one 512-byte index entry per file, each file at a
      512-byte block, SHA1 per entry.

  kiln_bootimg.py finalize FIT.img
      Add the root "totalsize" and "version" properties the stock FIT has
      (Rockchip's mkimage writes them; upstream mkimage does not), pad the
      file to a 4 KiB multiple and set totalsize to the file size. The FIT
      header must stay inside its 0x800-byte slot (mkimage -p 0x800).

  kiln_bootimg.py verify FIT.img [STOCK_FIT.img]
      Check every FIT image hash, the RSCE layout and entry hashes, that
      the FIT fdt and every resource DTB are the same blob, and print the
      structure next to the stock one.

Only the Python standard library is used, plus the dtc/fdtput binaries
for finalize.
"""
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

BLK = 512
FIT_HDR_SLOT = 0x800


def fail(msg):
    sys.exit("kiln_bootimg: " + msg)


# ---------------------------------------------------------------- FDT parse

def fdt_props(buf):
    """{node path: {prop: (value offset, length)}} of a flattened tree."""
    magic, _tot, off_struct, off_strings = struct.unpack_from(">IIII", buf, 0)
    if magic != 0xD00DFEED:
        fail("not an FDT")
    out, stack, p = {}, [], off_struct
    out[""] = {}
    while True:
        tok = struct.unpack_from(">I", buf, p)[0]
        p += 4
        if tok == 1:
            end = buf.index(b"\0", p)
            stack.append(buf[p:end].decode())
            out.setdefault("/".join(stack), {})
            p = (end + 4) & ~3
        elif tok == 2:
            stack.pop()
        elif tok == 3:
            ln, noff = struct.unpack_from(">II", buf, p)
            p += 8
            start = off_strings + noff
            name = buf[start:buf.index(b"\0", start)].decode()
            out.setdefault("/".join(stack), {})[name] = (p, ln)
            p = (p + ln + 3) & ~3
        elif tok == 4:
            pass
        elif tok == 9:
            return out
        else:
            fail("bad FDT token %d" % tok)


def prop(buf, props, node, name):
    off, ln = props[node][name]
    return bytes(buf[off:off + ln])


def u32(buf, props, node, name):
    return struct.unpack(">I", prop(buf, props, node, name))[0]


def pstr(buf, props, node, name):
    return prop(buf, props, node, name).rstrip(b"\0").decode(errors="replace")


# ---------------------------------------------------------------- RSCE

def pack_resource(out, entries):
    count = len(entries)
    hdr = bytearray(BLK)
    # magic, partition version, index table version, header blocks,
    # table offset (blocks), entry size (blocks), pad, entry count
    struct.pack_into("<4sHHBBBBI", hdr, 0, b"RSCE", 0, 0, 1, 1, 1, 0, count)
    table = bytearray(BLK * count)
    data = bytearray()
    blk = 1 + count
    for i, (name, path) in enumerate(entries):
        blob = Path(path).read_bytes()
        nb = name.encode()
        if len(nb) >= 220:
            fail("resource name too long: " + name)
        e = i * BLK
        table[e:e + 4] = b"ENTR"
        table[e + 4:e + 4 + len(nb)] = nb
        h = hashlib.sha1(blob).digest()
        table[e + 224:e + 224 + 20] = h
        struct.pack_into("<III", table, e + 256, 20, blk, len(blob))
        pad = (-len(blob)) % BLK
        data += blob + b"\0" * pad
        blk += (len(blob) + pad) // BLK
    with open(out, "wb") as f:
        f.write(hdr + table + data)
    print("resource: %s, %d entries, %d bytes"
          % (out, count, len(hdr) + len(table) + len(data)))


def parse_resource(r):
    if r[:4] != b"RSCE":
        fail("resource is not RSCE")
    tbl, ent = r[9], r[10]
    count = struct.unpack_from("<I", r, 12)[0]
    items = []
    for i in range(count):
        e = (tbl + i * ent) * BLK
        if r[e:e + 4] != b"ENTR":
            fail("bad RSCE entry %d" % i)
        name = r[e + 4:e + 224].split(b"\0")[0].decode()
        hsize, blk, size = struct.unpack_from("<III", r, e + 256)
        blob = r[blk * BLK:blk * BLK + size]
        algo = {20: hashlib.sha1, 32: hashlib.sha256}.get(hsize)
        ok = (algo is not None
              and algo(blob).digest() == r[e + 224:e + 224 + hsize])
        items.append((name, blk, size, hsize, ok, blob))
    return items


# ---------------------------------------------------------------- FIT

def fit_images(buf):
    props = fdt_props(buf)
    imgs = {}
    for node in props:
        parts = node.split("/")
        if len(parts) == 3 and parts[1] == "images":
            name = parts[2]
            pos = u32(buf, props, node, "data-position")
            size = u32(buf, props, node, "data-size")
            hnode = node + "/hash"
            algo = pstr(buf, props, hnode, "algo") if hnode in props else None
            value = None
            if hnode in props and "value" in props[hnode]:
                value = prop(buf, props, hnode, "value")
            imgs[name] = dict(pos=pos, size=size, algo=algo, value=value,
                              node=node)
    return props, imgs


def finalize(path):
    buf = bytearray(Path(path).read_bytes())
    hdr_len = struct.unpack_from(">I", buf, 4)[0]
    if hdr_len > FIT_HDR_SLOT:
        fail("FIT header is %d bytes, more than the 0x800 slot" % hdr_len)
    _, imgs = fit_images(buf)
    first = min(i["pos"] for i in imgs.values())
    if first < FIT_HDR_SLOT:
        fail("first image at 0x%x: build with mkimage -E -p 0x800" % first)
    end = max(i["pos"] + i["size"] for i in imgs.values())
    total = (max(end, len(buf)) + 0xFFF) & ~0xFFF
    with tempfile.TemporaryDirectory() as td:
        h = os.path.join(td, "hdr.dtb")
        Path(h).write_bytes(buf[:hdr_len])
        subprocess.check_call(["fdtput", "-t", "x", h, "/", "totalsize",
                               "%x" % total])
        subprocess.check_call(["fdtput", "-t", "x", h, "/", "version", "0"])
        newhdr = Path(h).read_bytes()
    if len(newhdr) > first:
        fail("new FIT header (%d bytes) runs into the image data" % len(newhdr))
    buf[:first] = newhdr + b"\0" * (first - len(newhdr))
    buf += b"\0" * (total - len(buf))
    Path(path).write_bytes(buf)
    print("finalize: %s totalsize=0x%x header=%d bytes"
          % (path, total, len(newhdr)))


def describe(buf, label):
    props, imgs = fit_images(buf)
    hdr_len = struct.unpack_from(">I", buf, 4)[0]
    lines = ["[%s] size %d (0x%x), FIT header %d bytes"
             % (label, len(buf), len(buf), hdr_len)]
    root = props[""]
    for k in ("description", "totalsize", "version", "timestamp"):
        if k in root:
            if k == "description":
                v = pstr(buf, props, "", k)
            else:
                v = "0x%x" % u32(buf, props, "", k)
            lines.append("  /%s = %s" % (k, v))
    for name, i in sorted(imgs.items(), key=lambda kv: kv[1]["pos"]):
        n = props[i["node"]]
        attrs = []
        for k in ("type", "arch", "os", "compression"):
            if k in n:
                attrs.append("%s=%s" % (k, pstr(buf, props, i["node"], k)))
        for k in ("load", "entry"):
            if k in n:
                attrs.append("%s=0x%08x" % (k, u32(buf, props, i["node"], k)))
        lines.append("  image %-9s pos=0x%07x size=%8d %s hash=%s"
                     % (name, i["pos"], i["size"], " ".join(attrs),
                        i["algo"]))
    for node in props:
        if node.startswith("configurations"):
            for k in props[node]:
                if k in ("value", "hashed-strings", "hashed-nodes"):
                    continue
                raw = prop(buf, props, node, k)
                if raw and raw[-1:] == b"\0":
                    txt = raw.rstrip(b"\0").replace(b"\0", b",").decode(
                        errors="replace")
                else:
                    txt = raw.hex()
                lines.append("  /%s %s = %s" % (node, k, txt))
    return "\n".join(lines)


def verify(path, stock=None):
    buf = Path(path).read_bytes()
    props, imgs = fit_images(buf)
    errors = []
    for name, i in imgs.items():
        data = buf[i["pos"]:i["pos"] + i["size"]]
        if len(data) != i["size"]:
            errors.append("%s: data past end of file" % name)
            continue
        if i["algo"] != "sha256" or i["value"] is None:
            errors.append("%s: no sha256 hash" % name)
        elif hashlib.sha256(data).digest() != i["value"]:
            errors.append("%s: sha256 MISMATCH" % name)
        else:
            print("ok   FIT %-9s sha256 %s" % (name, i["value"].hex()[:16]))
    for need in ("fdt", "kernel", "resource"):
        if need not in imgs:
            errors.append("FIT has no %s image" % need)
    if "totalsize" in props[""]:
        ts = u32(buf, props, "", "totalsize")
        end = max(i["pos"] + i["size"] for i in imgs.values())
        if ts < end:
            errors.append("totalsize 0x%x < data end 0x%x" % (ts, end))
        else:
            print("ok   totalsize 0x%x >= data end 0x%x" % (ts, end))
    fdt = None
    if "fdt" in imgs:
        fdt = buf[imgs["fdt"]["pos"]:imgs["fdt"]["pos"] + imgs["fdt"]["size"]]
    if "kernel" in imgs:
        k = buf[imgs["kernel"]["pos"]:imgs["kernel"]["pos"] + 0x40]
        if struct.unpack_from("<I", k, 0x24)[0] == 0x016F2818:
            print("ok   kernel is an ARM zImage (magic 0x016f2818)")
        else:
            errors.append("kernel is not an ARM zImage")
    if "resource" in imgs:
        res = imgs["resource"]
        r = buf[res["pos"]:res["pos"] + res["size"]]
        for name, blk, size, hsize, ok, blob in parse_resource(r):
            print("%s RSCE %-40s blk=%-5d size=%-7d sha%s"
                  % ("ok  " if ok else "BAD ", name, blk, size,
                     "1" if hsize == 20 else "256"))
            if not ok:
                errors.append("RSCE %s hash mismatch" % name)
            if name.endswith(".dtb"):
                if blob[:4] != b"\xd0\x0d\xfe\xed":
                    errors.append("RSCE %s is not a DTB" % name)
                elif fdt is not None and blob != fdt:
                    errors.append("RSCE %s differs from the FIT fdt" % name)
            if name.endswith(".bmp") and blob[:2] != b"BM":
                errors.append("RSCE %s is not a BMP" % name)
    print()
    print(describe(buf, os.path.basename(path)))
    if stock:
        sbuf = Path(stock).read_bytes()
        print(describe(sbuf, "stock " + os.path.basename(stock)))
        _, simgs = fit_images(sbuf)
        sr = simgs.get("resource")
        if sr:
            sres = sbuf[sr["pos"]:sr["pos"] + sr["size"]]
            names = [n for n, *_ in parse_resource(sres)]
            print("  stock RSCE entries: " + ", ".join(names))
    if errors:
        print("\nERRORS:\n  " + "\n  ".join(errors))
        sys.exit(1)
    print("\nverify: all checks passed")


def main():
    if len(sys.argv) < 3:
        fail(__doc__.strip().split("\n\n")[1])
    cmd = sys.argv[1]
    if cmd == "resource":
        entries = []
        for a in sys.argv[3:]:
            name, _, path = a.rpartition("=")
            entries.append((name, path))
        pack_resource(sys.argv[2], entries)
    elif cmd == "finalize":
        finalize(sys.argv[2])
    elif cmd == "verify":
        verify(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        fail("unknown command " + cmd)


if __name__ == "__main__":
    main()
