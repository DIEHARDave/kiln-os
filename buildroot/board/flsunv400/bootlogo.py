#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Make the V400's boot logos.

usage: bootlogo.py LOGO.jpg OUT.rgb.gz [24|32]
       bootlogo.py --kernel LOGO.jpg OUT.ppm

The framebuffer logos are kept in the rootfs overlay
(rootfs-overlay/usr/share/kiln/bootlogo.rgb.gz for 24 bpp,
bootlogo-32.rgb.gz for 32 bpp), so the build needs no Pillow: run this again
by hand when logo.jpg changes.

LOGO.jpg is Kiln OS's lockup, 1024x600 (kiln-os tools/make_logo.py
--size 1024x600 --tagline "for the FLSUN V400 Speeder Pad"). OUT is what
S05kiln-display copies into /dev/fb0 at boot, gzipped, rows top-down:
- 24 (default): FLSun's 4.9 kernel's framebuffer, 1024x600, 24 bpp, bytes
  R, G, B (fbset rgba 8/0,8/8,8/16), stride 3072;
- 32: the mainline kernel's framebuffer (sun4i-drm's fbdev, XRGB8888 little
  endian), 1024x600, bytes B, G, R, 0, stride 4096.

--kernel writes the mainline kernel's boot logo (fbcon draws it before any
init script, in place of the penguins): a plain PPM (P3) of at most 224
colours, for the kernel tree's drivers/video/logo/logo_linux_clut224.ppm.
It is the logo's middle 1024x576 band: with fbcon=logo-pos:center it lands
exactly where S05kiln-display's full-screen logo later goes (fbcon fills
the 12 rows above and below with black; 576 rows are 36 lines of the
8x16 font, so the logo fits fbcon's 37-line screen).

Mainline U-Boot has no A133 display driver, so nothing shows a logo before
Linux (FLSun's U-Boot used to show bootlogo.bmp from the boot partition).
Needs Pillow.
"""
import gzip
import sys

from PIL import Image

W, H = 1024, 600
KERNEL_H = 576


def load(src):
    img = Image.open(src).convert("RGB")
    if img.size != (W, H):
        img = img.resize((W, H), Image.LANCZOS)
    return img


def framebuffer(src, out, bpp=24):
    img = load(src)
    data = img.tobytes()
    assert len(data) == W * H * 3
    if bpp == 32:
        px = bytearray(W * H * 4)
        px[0::4] = data[2::3]   # B
        px[1::4] = data[1::3]   # G
        px[2::4] = data[0::3]   # R
        data = bytes(px)
    elif bpp != 24:
        sys.exit("bpp: 24 or 32")
    # mtime 0: the same logo gives the same file
    with open(out, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0,
                                             compresslevel=9) as gz:
        gz.write(data)


def kernel(src, out):
    img = load(src)
    top = (H - KERNEL_H) // 2
    band = img.crop((0, top, W, top + KERNEL_H))
    # 224 colours at most (pnmtologo's clut224); the background stays exact
    # because it is by far the most common colour
    band = band.quantize(colors=224, method=Image.Quantize.MEDIANCUT,
                         dither=Image.Dither.NONE).convert("RGB")
    assert len(band.getcolors(1 << 16)) <= 224
    px = band.load()
    with open(out, "w") as f:
        f.write("P3\n# Kiln OS for the FLSUN V400 Speeder Pad"
                " (bootlogo.py --kernel)\n")
        f.write("%d %d\n255\n" % (W, KERNEL_H))
        for y in range(KERNEL_H):
            row = []
            for x in range(W):
                row.extend(px[x, y])
            # short lines: pnmtologo reads any whitespace
            for i in range(0, len(row), 24):
                f.write(" ".join(str(v) for v in row[i:i + 24]) + "\n")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "--kernel":
        kernel(a[1], a[2])
    elif len(a) in (2, 3) and not a[0].startswith("-"):
        framebuffer(a[0], a[1], int(a[2]) if len(a) == 3 else 24)
    else:
        sys.exit(__doc__)
