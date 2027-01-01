#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The FLSUN T1's eMMC partition table for Kiln OS (kiln-emmc-install).

usage: emmc-gpt.py plan  <head.bin> <sectors> <new-head.bin> <backup.bin>
       emmc-gpt.py flsun <head.bin> <sectors> <new-head.bin> <backup.bin>
       emmc-gpt.py check <head.bin> <sectors>

flsun: as plan, but the new table is FLSun's own (recovery, backup,
rootfs after p1-p3), for writing FLSun's factory image back
(kiln-flsun-factory).

head.bin is the eMMC's first 34 sectors (the protective MBR, the GPT
header and its 128 entries). <sectors> is the eMMC's size in sectors.

plan: head.bin must hold FLSun's table (uboot, misc, boot, recovery,
backup, rootfs) or Kiln's (below). new-head.bin gets sectors 1 to 33 (the
header and the entries; sector 0, the protective MBR, stays as it is) and
backup.bin the 33 sectors for the eMMC's end (the backup entries, then the
backup header on the last sector). Prints the new table.

check: exits 0 when head.bin holds Kiln's table for an eMMC of <sectors>.

Kiln's table is the microSD card's layout (board/flsunt1/image/
genimage.cfg) on the eMMC. p1-p3 (uboot, misc, boot) stay FLSun's entries
byte for byte, so the loader in sectors 34 to 16383, which is never
written, finds U-Boot where it always has:
  p1 uboot      16384   4 MiB   Kiln's U-Boot
  p2 misc       24576   4 MiB   the slot state 1 MiB in
  p3 boot       32768  32 MiB   the kernel FIT (U-Boot's fallback)
  p4 kilnlog    98304  64 MiB   FAT (KILNLOG): boot.scr, logs
  p5 rootfs    229376   1 GiB   slot A
  p6 rootfs_b 2326528   1 GiB   slot B
  p7 userdata 4423680   rest    ext4 (KILNDATA): /data
Kiln's own partitions have PARTUUIDs 4b494c45-000N-... ("KILE"); the
card's are 4b494c4e-000N-... ("KILN"), so a root= never matches both when
the card is in too.
"""
import binascii
import struct
import sys
import uuid

SEC = 512
LINUX = '0fc63daf-8483-4772-8e79-3d69d8477de4'
BASIC_DATA = 'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7'
FLSUN = [('uboot', 16384, 24575), ('misc', 24576, 32767),
         ('boot', 32768, 98303), ('recovery', 98304, 163839),
         ('backup', 163840, 229375), ('rootfs', 229376, None)]
KEEP = 3
SLOT = 2097152
KILN = [('kilnlog', BASIC_DATA, 98304, 229375),
        ('rootfs', LINUX, 229376, 229376 + SLOT - 1),
        ('rootfs_b', LINUX, 229376 + SLOT, 229376 + 2 * SLOT - 1),
        ('userdata', LINUX, 229376 + 2 * SLOT, None)]
# FLSun's p4 to p6 as Rockchip's tools write them (type, PARTUUID): the same
# on every T1, from FLSun's parameter.txt. rootfs ends at the last 64-sector
# boundary ("rootfs:grow"); FLSun's system grows its file system to it.
FLSUN_TAIL = [('recovery', '9c760000-0000-4d53-8000-5c4e0000221a',
               '127c0000-0000-4f3e-8000-687c000045c1', 98304, 163839),
              ('backup', '020f0000-0000-4a7e-8000-6b8200006767',
               'bb6c0000-0000-4a0e-8000-45cf00004588', 163840, 229375),
              ('rootfs', 'c87b0000-0000-4b17-8000-4b0f000018e2',
               '614e0000-0000-4b53-8000-1d28000054a9', 229376, None)]


def crc32(b):
    return binascii.crc32(b) & 0xffffffff


def kiln_uuid(n):
    return '4b494c45-%04x-4b49-8000-4b494c45%04x' % (n, n)


def read_table(head):
    """The header and the entries of head.bin, checked."""
    if len(head) < 34 * SEC:
        sys.exit('emmc-gpt: head.bin is shorter than 34 sectors')
    h = bytes(head[SEC:2 * SEC])
    if h[0:8] != b'EFI PART':
        sys.exit('emmc-gpt: no GPT on the eMMC')
    hsize = struct.unpack('<I', h[12:16])[0]
    if hsize != 92:
        sys.exit('emmc-gpt: unexpected GPT header size %d' % hsize)
    g = bytearray(h[0:hsize])
    want = struct.unpack('<I', g[16:20])[0]
    g[16:20] = bytes(4)
    if crc32(bytes(g)) != want:
        sys.exit('emmc-gpt: the GPT header is damaged (CRC)')
    pe_lba, n, esize = struct.unpack('<QII', h[72:88])
    if pe_lba != 2 or n != 128 or esize != 128:
        sys.exit('emmc-gpt: unexpected GPT shape')
    arr = bytes(head[2 * SEC:2 * SEC + n * esize])
    if crc32(arr) != struct.unpack('<I', h[88:92])[0]:
        sys.exit('emmc-gpt: the GPT entries are damaged (CRC)')
    return h, arr


def entries(arr):
    """(type, uuid, first, last, name) of each used entry, in order."""
    out = []
    for i in range(128):
        e = arr[i * 128:(i + 1) * 128]
        if e[0:16] == bytes(16):
            out.append(None)
            continue
        first, last = struct.unpack('<QQ', e[32:48])
        out.append((str(uuid.UUID(bytes_le=e[0:16])),
                    str(uuid.UUID(bytes_le=e[16:32])), first, last,
                    e[56:128].decode('utf-16le').rstrip('\0')))
    return out


def is_flsun(ents):
    used = [e for e in ents if e]
    if len(used) != len(FLSUN) or ents[:len(FLSUN)] != used:
        return False
    for (_t, _u, first, last, name), (n, f, l) in zip(used, FLSUN):
        if name != n or first != f or (l is not None and last != l):
            return False
    return True


def is_kiln(ents, total):
    used = [e for e in ents if e]
    if len(used) != KEEP + len(KILN) or ents[:len(used)] != used:
        return False
    for (_t, _u, first, last, name), (n, f, l) in zip(used[:KEEP],
                                                      FLSUN[:KEEP]):
        if name != n or first != f or last != l:
            return False
    for i, ((t, u, first, last, name), (n, typ, f, l)) in enumerate(
            zip(used[KEEP:], KILN)):
        if (name != n or t != typ or u != kiln_uuid(KEEP + 1 + i)
                or first != f):
            return False
        if l is not None and last != l:
            return False
    return used[-1][3] <= total - 34


def entry(typ, u, first, last, name):
    e = bytearray(128)
    e[0:16] = uuid.UUID(typ).bytes_le
    e[16:32] = uuid.UUID(u).bytes_le
    struct.pack_into('<QQ', e, 32, first, last)
    nm = name.encode('utf-16le')
    e[56:56 + len(nm)] = nm
    return bytes(e)


def plan(head_path, total, new_path, backup_path, to='kiln'):
    with open(head_path, 'rb') as f:
        head = f.read(34 * SEC)
    h, arr = read_table(head)
    alt = struct.unpack('<Q', h[32:40])[0]
    if alt != total - 1:
        sys.exit('emmc-gpt: the table is for %d sectors, the eMMC has %d'
                 % (alt + 1, total))
    ents = entries(arr)
    if not (is_flsun(ents) or is_kiln(ents, total)):
        sys.exit('emmc-gpt: neither FLSun\'s nor Kiln\'s table: '
                 'not touching it')
    last_usable = total - 34
    new = bytearray(128 * 128)
    new[0:KEEP * 128] = arr[0:KEEP * 128]
    if to == 'flsun':
        for i, (name, typ, u, first, last) in enumerate(FLSUN_TAIL):
            n = KEEP + 1 + i
            if last is None:
                last = (last_usable // 64) * 64 - 1
            new[(n - 1) * 128:n * 128] = entry(typ, u, first, last, name)
    else:
        data_last = (last_usable + 1) // 2048 * 2048 - 1
        if data_last - KILN[3][2] < 2048 * 256:
            sys.exit('emmc-gpt: the eMMC is too small')
        for i, (name, typ, first, last) in enumerate(KILN):
            n = KEEP + 1 + i
            end = data_last if last is None else last
            new[(n - 1) * 128:n * 128] = entry(typ, kiln_uuid(n), first,
                                               end, name)
    new = bytes(new)

    def header(mylba, altlba, pe):
        g = bytearray(h[0:92])
        struct.pack_into('<QQ', g, 24, mylba, altlba)
        struct.pack_into('<QQ', g, 40, 34, last_usable)
        struct.pack_into('<Q', g, 72, pe)
        struct.pack_into('<I', g, 88, crc32(new))
        g[16:20] = bytes(4)
        struct.pack_into('<I', g, 16, crc32(bytes(g)))
        return bytes(g) + bytes(SEC - 92)

    with open(new_path, 'wb') as f:
        f.write(header(1, total - 1, 2) + new)
    with open(backup_path, 'wb') as f:
        f.write(new + header(total - 1, 1, total - 33))
    primary = header(1, total - 1, 2) + new
    if to == 'flsun':
        if not is_flsun(entries(read_table(bytes(SEC) + primary)[1])):
            sys.exit('emmc-gpt: internal error: the new table does not check')
    else:
        check_tables(primary, total)
    for n, e in enumerate(entries(new), 1):
        if e:
            print('p%d %-9s %9d %9d %s' % (n, e[4], e[2], e[3], e[1]))


def check_tables(primary, total):
    """primary: sectors 1-33 as planned; must read back as Kiln's table."""
    if not is_kiln(entries(read_table(bytes(SEC) + primary)[1]), total):
        sys.exit('emmc-gpt: internal error: the new table does not check')


def check(head_path, total):
    with open(head_path, 'rb') as f:
        head = f.read(34 * SEC)
    h, arr = read_table(head)
    if struct.unpack('<Q', h[32:40])[0] != total - 1:
        sys.exit(1)
    sys.exit(0 if is_kiln(entries(arr), total) else 1)


def main():
    if len(sys.argv) == 6 and sys.argv[1] in ('plan', 'flsun'):
        plan(sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5],
             'flsun' if sys.argv[1] == 'flsun' else 'kiln')
    elif len(sys.argv) == 4 and sys.argv[1] == 'check':
        check(sys.argv[2], int(sys.argv[3]))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
