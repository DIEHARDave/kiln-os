#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fit the Kiln image's GPT to the card it is written to.

usage: card-gpt.py <head.bin> <card-sectors> <backup.bin>

head.bin is the card's start: MBR, GPT header and its entries (from
sector 2; the FLSUN T1 image has 128, the V400 9), and whatever follows.
The data partition ('userdata'; 'data' on cards made before Kiln OS 1.3)
is grown to the end of the card (1 MiB aligned), and
the header updated for the card's size: head.bin is rewritten in place,
and backup.bin gets the 33 sectors to write at sector <card-sectors> - 33
(the backup entries, then the backup header on the last sector).
Prints the data partition's first and last sector, and how many sectors
at the start of head.bin changed (the MBR, header and entries).
"""
import binascii
import struct
import sys

SEC = 512


def crc32(b):
    return binascii.crc32(b) & 0xffffffff


def main():
    head_path, total, backup_path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    with open(head_path, 'rb') as f:
        head = bytearray(f.read())
    h = head[SEC:2 * SEC]
    if h[0:8] != b'EFI PART':
        sys.exit('card-gpt: no GPT in the image')
    hsize = struct.unpack('<I', h[12:16])[0]
    pe_lba, n, esize = struct.unpack('<QII', h[72:88])
    if pe_lba != 2 or esize != 128 or not 1 <= n <= 128:
        sys.exit('card-gpt: unexpected GPT shape')
    arr = bytearray(head[2 * SEC:2 * SEC + n * esize])

    data = None
    for i in range(n):
        raw = arr[i * esize + 56:(i + 1) * esize]
        name = raw.decode('utf-16le').rstrip('\0')
        if name in ('userdata', 'data'):
            data = i
    if data is None:
        sys.exit('card-gpt: no partition named "userdata" or "data"')

    dev_last = total - 1
    bak_pe = dev_last - 32
    last_usable = bak_pe - 1
    first = struct.unpack('<Q', arr[data * esize + 32:data * esize + 40])[0]
    last = (last_usable + 1) // 2048 * 2048 - 1
    for i in range(n):
        if i != data:
            e = i * esize
            if struct.unpack('<Q', arr[e + 40:e + 48])[0] > last_usable:
                sys.exit('card-gpt: the card is too small')
    if last - first < 2048 * 64:
        sys.exit('card-gpt: the card is too small for a data partition')
    struct.pack_into('<Q', arr, data * esize + 40, last)

    def header(mylba, altlba, entries):
        g = bytearray(h[0:hsize])
        struct.pack_into('<QQ', g, 24, mylba, altlba)
        struct.pack_into('<Q', g, 48, last_usable)
        struct.pack_into('<Q', g, 72, entries)
        struct.pack_into('<I', g, 88, crc32(bytes(arr)))
        g[16:20] = bytes(4)
        struct.pack_into('<I', g, 16, crc32(bytes(g)))
        return bytes(g) + bytes(SEC - hsize)

    arr_secs = (len(arr) + SEC - 1) // SEC
    arr_sec = bytes(arr) + bytes(arr_secs * SEC - len(arr))
    head[SEC:2 * SEC] = header(1, dev_last, 2)
    head[2 * SEC:2 * SEC + len(arr_sec)] = arr_sec
    struct.pack_into('<I', head, 0x1CA, min(dev_last, 0xffffffff))
    with open(head_path, 'wb') as f:
        f.write(head)
    with open(backup_path, 'wb') as f:
        f.write(arr_sec + bytes((32 - arr_secs) * SEC)
                + header(dev_last, 1, bak_pe))
    print(first, last, 2 + arr_secs)


if __name__ == '__main__':
    main()
