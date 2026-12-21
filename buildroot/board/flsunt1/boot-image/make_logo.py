#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the Kiln boot logo for the T1's 480x272 panel.

usage: make_logo.py OUT.bmp [LOGO.jpg | FONT.ttf]

With LOGO.jpg (build.sh passes logo.jpg: Kiln OS's lockup from kiln-os
tools/make_logo.py --size 480x272 --tagline "for the FLSUN T1 & T1 Pro"),
that image, scaled to the panel if it is another size. Without it, the
fallback below.

Writes a 24-bit uncompressed, top-down BMP (negative height), the same
format as the stock logo.bmp that FLSun's U-Boot shows. Our own artwork:
plain text on a dark background. Needs Pillow.
"""
import struct
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 480, 272
BG = (24, 24, 28)
FG = (255, 122, 26)
SUB = (200, 200, 200)


def font(path, size):
    for p in ([path] if path else []) + [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def centered(draw, y, text, f, fill):
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=f)
    draw.text(((W - (x1 - x0)) // 2 - x0, y - y0), text, font=f, fill=fill)


def main():
    out = sys.argv[1]
    arg = sys.argv[2] if len(sys.argv) > 2 else None
    if arg and arg.lower().endswith((".jpg", ".jpeg", ".png")):
        img = Image.open(arg).convert("RGB")
        if img.size != (W, H):
            img = img.resize((W, H), Image.LANCZOS)
    else:
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        centered(d, 82, "KILN", font(arg, 72), FG)
        centered(d, 182, "FLSUN T1  -  booting", font(arg, 20), SUB)

    # 24 bpp, rows top-down (negative height), BGR, rows padded to 4 bytes
    row = W * 3
    pad = (-row) % 4
    pixels = bytearray()
    for y in range(H):
        for x in range(W):
            r, g, b = img.getpixel((x, y))
            pixels += bytes((b, g, r))
        pixels += b"\0" * pad
    hdr = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
    dib = struct.pack("<IiiHHIIiiII", 40, W, -H, 1, 24, 0, len(pixels),
                      2835, 2835, 0, 0)
    with open(out, "wb") as f:
        f.write(hdr + dib + pixels)
    print("logo: %s (%dx%d, 24 bpp, %d bytes)" % (out, W, H, 54 + len(pixels)))


if __name__ == "__main__":
    main()
