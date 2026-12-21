#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy the FLSun parts Kiln OS still needs out of the Speeder Pad's eMMC.

usage: flsun-extract.py <emmc-device> <out-dir>

  Image               the 4.9 kernel, from the 'boot' partition (an Android
                      boot image: 'ANDROID!' header, kernel at one page in)
  sun50iw10p1.dtb     the device tree, the 'dtb' item of the boot package
                      (toc1, 'sunxi-package') at 12 MiB of the eMMC

Only reads the eMMC. Nothing is changed. Python 3.5+ (the stock system's).
"""
import glob
import os
import struct
import sys

TOC1_OFF = 0xc00000
TOC1_LEN = 0x404000
STAMP = 0x5F0A6C39


def die(msg):
    sys.exit('flsun-extract: ' + msg)


def boot_partition(dev):
    base = os.path.basename(dev)
    for d in sorted(glob.glob('/sys/class/block/%sp*' % base)):
        with open(os.path.join(d, 'uevent')) as f:
            if 'PARTNAME=boot\n' in f.read():
                return '/dev/' + os.path.basename(d)
    die('no partition named "boot" on %s' % dev)


def kernel(dev):
    with open(boot_partition(dev), 'rb') as f:
        h = f.read(2048)
        if h[:8] != b'ANDROID!':
            die('boot partition is not an Android boot image')
        ksize = struct.unpack('<I', h[8:12])[0]
        page = struct.unpack('<I', h[36:40])[0]
        if not 0 < ksize < 64 << 20 or page not in (2048, 4096):
            die('boot image header looks wrong (kernel %d, page %d)'
                % (ksize, page))
        f.seek(page)
        img = f.read(ksize)
    if len(img) != ksize or img[0x38:0x3c] != b'ARM\x64':
        die('kernel is not an arm64 Image')
    return img


def dtb(dev):
    with open(dev, 'rb') as f:
        f.seek(TOC1_OFF)
        pk = f.read(TOC1_LEN)
    if pk[:13] != b'sunxi-package':
        die('no boot package at 12 MiB of %s' % dev)
    nr, vlen = struct.unpack('<II', pk[0x20:0x28])
    b = bytearray(pk[:vlen])
    b[0x14:0x18] = struct.pack('<I', STAMP)
    if sum(struct.unpack('<%dI' % (vlen // 4), bytes(b))) & 0xffffffff != \
            struct.unpack('<I', pk[0x14:0x18])[0]:
        die('boot package checksum is wrong')
    for i in range(nr):
        e = pk[0x40 + i * 0x170:0x40 + (i + 1) * 0x170]
        if e[:64].rstrip(b'\0') == b'dtb':
            off, ln = struct.unpack('<II', e[64:72])
            d = pk[off:off + ln]
            if d[:4] != b'\xd0\x0d\xfe\xed':
                die('dtb item is not a device tree')
            total = struct.unpack('>I', d[4:8])[0]
            if total > ln:
                die('device tree is larger than its item')
            return d[:total]
    die('boot package has no dtb item')


def main():
    if len(sys.argv) != 3:
        die('usage: flsun-extract.py <emmc-device> <out-dir>')
    dev, out = sys.argv[1:3]
    files = {'Image': kernel(dev), 'sun50iw10p1.dtb': dtb(dev)}
    for name, data in files.items():
        with open(os.path.join(out, name), 'wb') as f:
            f.write(data)
        print('%-16s %8d bytes' % (name, len(data)))


if __name__ == '__main__':
    main()
