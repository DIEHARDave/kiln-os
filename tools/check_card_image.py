#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Does a printer's microSD card image carry this system image?

usage: tools/check_card_image.py CARD.img.xz ROOTFS

CARD.img.xz has a GPT whose partition "rootfs" is slot A. Exit 0 when that
partition starts with ROOTFS, byte for byte; 1 with the reason when not.
tools/release.sh --printer runs it on a printer whose update is ext4.xz.
"""
import lzma
import struct
import sys

SEC = 512
BLOCK = 1 << 20


def slot_a(head):
    """(first byte, size) of the partition "rootfs"."""
    if head[SEC:SEC + 8] != b"EFI PART":
        sys.exit("check_card_image: no GPT in the card image")
    lba, count, size = struct.unpack_from("<QII", head, SEC + 72)
    for i in range(count):
        e = head[lba * SEC + i * size:][:size]
        if e[56:128].decode("utf-16-le").rstrip("\0") == "rootfs":
            first, last = struct.unpack_from("<QQ", e, 32)
            return first * SEC, (last - first + 1) * SEC
    sys.exit("check_card_image: no partition named rootfs in the card image")


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    with lzma.open(argv[0]) as card, open(argv[1], "rb") as rootfs:
        start, size = slot_a(card.read(BLOCK))
        card.seek(start)
        done = 0
        while True:
            want = rootfs.read(BLOCK)
            if not want:
                break
            done += len(want)
            if done > size:
                sys.exit("check_card_image: the system is larger than slot A")
            if card.read(len(want)) != want:
                sys.exit("check_card_image: slot A isn't the system image "
                         f"(at byte {done - len(want)})")
    if not done:
        sys.exit(f"check_card_image: {argv[1]} is empty")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
