#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble the Kiln OS V400 SD image.

usage: mkimage.py <u-boot-sunxi-with-spl.bin> <boot.vfat> <rootfs.ext4>
                  <kilnlog.vfat> <out.img>

The image holds no FLSun files. The installer (installer/update.sh) writes
it to the card, grows the data partition to the end of the card, makes its
file system and copies the FLSun kernel, device tree and Wi-Fi firmware
from the pad's own eMMC into flsun/ on partition 1. A card written straight
from the image on a computer does the same on its first start: boot.cmd
copies the FLSun files, S00kiln-card fits the table (flag kiln-card-fit on
partition 1, from post-image.sh).

Layout:
  sector 0      protective MBR
  sector 1      GPT header, 9 entries at sector 2 (they end at sector 4)
  8 KiB         mainline SPL + TF-A + U-Boot (build-uboot.sh), where the
                A133 boot ROM looks; a standard 128-entry GPT would reach
                into it, so the table keeps 9 entries
  1 MiB         partitions, 1 MiB aligned, in this order on the card:
    p1 boot-resource  64 MiB FAT, label KILNBOOT: boot.scr, kiln-slot.txt,
                      flsun/ (from the installer)
    p2 env, p3 env-redund, p4 boot, p7 private: 1 MiB each, empty
    p9 UDISK          FAT, label KILNLOG (saved Wi-Fi, logs)
    p5 rootfs         rootfs slot A, 1 GiB
    p6 rootfs_b       rootfs slot B, 1 GiB (updates write the other slot)
    p8 data           ext4, label KILNDATA: /data and printer_data. 256 MiB
                      here; the installer grows it to the end of the card
The partition numbers keep the stock names where Kiln or the FLSun
kernel's command line use them (rootfs p5, UDISK p9).

The image file ends with slot A's rootfs: slot B and the data partition
are not in it (the installer makes them), nor is the backup GPT at the
card's end (the installer writes it for the card's real size).
Partition and disk GUIDs are fixed (derived from names), so two builds give
the same bytes before the rootfs, which net-flash.sh checks.
"""
import binascii
import os
import struct
import sys
import uuid

SEC = 512
MIB = 1 << 20
SPL_OFF = 8192
SLOT = 1024 * MIB
NAMES = ['boot-resource', 'env', 'env-redund', 'boot', 'rootfs',
         'rootfs_b', 'private', 'data', 'UDISK']
ORDER = [0, 1, 2, 3, 6, 8, 4, 5, 7]      # partition indices, card order
LINUX = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4')
BASIC = uuid.UUID('ebd0a0a2-b9e5-4433-87c0-68b6b72699c7')
NS = uuid.uuid5(uuid.NAMESPACE_URL, 'kiln-os/flsun-v400/sd')


def crc32(b):
    return binascii.crc32(b) & 0xffffffff


def size_of(path):
    n = os.path.getsize(path)
    if n % SEC:
        sys.exit('%s: size is not a whole number of sectors' % path)
    return n


def main():
    spl, boot, rootfs, kilnlog, out = sys.argv[1:6]
    if os.path.getsize(spl) > MIB - SPL_OFF:
        sys.exit('SPL image does not fit below 1 MiB')
    with open(spl, 'rb') as f:
        if f.read(12)[4:12] != b'eGON.BT0':
            sys.exit('%s is not a sunxi SPL image' % spl)
    if size_of(rootfs) > SLOT:
        sys.exit('rootfs is larger than a slot (%d MiB)' % (SLOT // MIB))

    data = {0: boot, 4: rootfs, 8: kilnlog}
    size = {0: size_of(boot), 4: SLOT, 5: SLOT, 7: 256 * MIB,
            8: size_of(kilnlog)}
    parts = [None] * len(NAMES)
    lba = MIB // SEC
    for i in ORDER:
        n = size.get(i, MIB) // SEC
        n = (n + 2047) // 2048 * 2048
        parts[i] = (NAMES[i], lba, lba + n - 1)
        lba += n

    arr = bytearray(len(NAMES) * 128)
    for i, (name, first, last) in enumerate(parts):
        e = memoryview(arr)[i * 128:(i + 1) * 128]
        e[0:16] = (LINUX if i in (4, 5, 7) else BASIC).bytes_le
        e[16:32] = uuid.uuid5(NS, name).bytes_le
        struct.pack_into('<QQQ', e, 32, first, last, 4 if i == 0 else 0)
        e[56:56 + 2 * len(name)] = name.encode('utf-16le')

    last_usable = lba - 1
    dev_last = lba + 32

    def header(mylba, altlba, pe_lba):
        h = bytearray(92)
        h[0:8] = b'EFI PART'
        struct.pack_into('<IIIIQQQQ', h, 8, 0x00010000, 92, 0, 0,
                         mylba, altlba, MIB // SEC, last_usable)
        h[56:72] = uuid.uuid5(NS, 'disk').bytes_le
        struct.pack_into('<QIII', h, 72, pe_lba, len(NAMES), 128,
                         crc32(bytes(arr)))
        struct.pack_into('<I', h, 16, crc32(bytes(h)))
        return bytes(h) + bytes(SEC - 92)

    arr_secs = (len(arr) + SEC - 1) // SEC
    arr_sec = bytes(arr) + bytes(arr_secs * SEC - len(arr))
    mbr = bytearray(SEC)
    mbr[0x1BF:0x1C2] = bytes([0x00, 0x02, 0x00])
    mbr[0x1C2] = 0xEE
    mbr[0x1C3:0x1C6] = bytes([0xFF, 0xFF, 0xFF])
    struct.pack_into('<II', mbr, 0x1C6, 1, min(dev_last, 0xffffffff))
    mbr[0x1FE:0x200] = b'\x55\xaa'

    with open(out, 'wb') as o:
        o.write(bytes(mbr))
        o.write(header(1, dev_last, 2))
        o.write(arr_sec)
        o.seek(SPL_OFF)
        with open(spl, 'rb') as f:
            o.write(f.read())
        for i, path in data.items():
            o.seek(parts[i][1] * SEC)
            with open(path, 'rb') as f:
                while True:
                    chunk = f.read(MIB)
                    if not chunk:
                        break
                    o.write(chunk)
        end = o.tell()

    for i in ORDER:
        name, first, last = parts[i]
        mib = (last - first + 1) * SEC / MIB
        print('p%d %-14s %9d %9d %8.1f MiB' % (i + 1, name, first, last, mib))
    print('image: %.1f MiB (ends with slot A\'s rootfs)' % (end / MIB))


if __name__ == '__main__':
    main()
