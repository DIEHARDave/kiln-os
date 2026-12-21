#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Make the V400's boot logo as a raw framebuffer image.

usage: bootlogo.py LOGO.jpg OUT.rgb.gz

The result is kept in the rootfs overlay
(rootfs-overlay/usr/share/kiln/bootlogo.rgb.gz), so the build needs no
Pillow: run this again by hand when logo.jpg changes.

LOGO.jpg is Kiln OS's lockup, 1024x600 (kiln-os tools/make_logo.py
--size 1024x600 --tagline "for the FLSUN V400 Speeder Pad"). OUT is what
S05kiln-display copies into /dev/fb0 at boot, gzipped: the Speeder Pad's
framebuffer is 1024x600, 24 bpp, bytes R, G, B (fbset rgba 8/0,8/8,8/16),
rows top-down, stride 3072.

Mainline U-Boot has no A133 display driver, so nothing shows a logo before
Linux (FLSun's U-Boot used to show bootlogo.bmp from the boot partition).
Needs Pillow.
"""
import gzip
import sys

from PIL import Image

W, H = 1024, 600


def main(src, out):
    img = Image.open(src).convert("RGB")
    if img.size != (W, H):
        img = img.resize((W, H), Image.LANCZOS)
    data = img.tobytes()
    assert len(data) == W * H * 3
    # mtime 0: the same logo gives the same file
    with open(out, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0,
                                             compresslevel=9) as gz:
        gz.write(data)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
