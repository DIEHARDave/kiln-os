#!/usr/bin/env python3
"""Boot logo for Kiln OS: 800x480 baseline JPEG (the panel size).

usage: make_logo.py [--recovery] [-o logo.jpg] [--rgb565 preview.png]
                    [--wordmark-font TTF] [--tagline TEXT]
                    [--tagline-size N] [--size WxH]
The brand lockup (docs/brand/logo/kiln-lockup-single-dark.svg) on the
brand ground: the mark (ring with four gaps and the K, drawn from the SVG's
own geometry, no font), "KILN OS" in Fira Sans Compressed ExtraBold (the
lockup's font, SIL OFL; Arch: ttf-fira-sans) and the tagline in Noto Sans
(SIL OFL, as HelixScreen uses). Flat colours, no gradient: the 7.3 kernel's
framebuffer is 16 bpp (RGB565) and gradients band there.
Shown at boot by S07ad5x-board until HelixScreen takes the screen.
--recovery: the recovery OS's logo
(board/common/recovery/rootfs-overlay/usr/share/ad5x/recovery-logo.jpg):
the same mark and scale, "RECOVERY" in the warning colour in place of
"KILN OS" (a word, not only a colour) and its own tagline.
--tagline: the main logo's line under the wordmark: "for the " and the
printer's name as in its device.toml (default "for the Flashforge AD5X";
the Creator 5 and 5 Pro share "for the Flashforge Creator 5",
board/creator5/rootfs-overlay). docs/brand/README.md has the rule and
the width limit.
--tagline-size: a smaller tagline (default 22, in the lockup's units), when
its text would be over that limit: the Adventurer 5M's is 18.5.
--size: another panel (e.g. 480x272 or 1024x600); the lockup scales with
the panel, by the smaller of the two ratios to 800x480.
--raw JPEG [--size WxH] / --raw-turned JPEG OUT [--size WxH]: framebuffer
frames (below), for a WxH panel (default 800x480).
--rgb565: also write a PNG of what a 16 bpp panel shows (ad5x-fb-show's
packing). The fonts are needed only to make the JPEGs, not on the printer.
"""
import os
import math
import argparse
from PIL import Image, ImageDraw, ImageFont

W, H = 800, 480
# Noto Sans: Arch's path, then Debian's (fonts-noto-core, the builder)
FONTS = next((d for d in ("/usr/share/fonts/noto", "/usr/share/fonts/truetype/noto")
              if os.path.isfile(d + "/NotoSans-Regular.ttf")), "/usr/share/fonts/noto")
# Brand colours (docs/brand/README.md; HelixScreen's Nord theme tokens in
# brackets), contrast on GROUND. Also used by make_install_screens.py and,
# as C_* in recovery-ui/src/ui.c, by the recovery touch UI.
GROUND = (0x2E, 0x34, 0x40)       # [screen_bg]
TEXT = (0xEC, 0xEF, 0xF4)         # [text] wordmark, 10.8:1
TAGLINE = (0xD8, 0xDE, 0xE9)      # [text_muted] tagline, as the lockup, 9.2:1
MARK = (0x88, 0xC0, 0xD0)         # [primary] the mark, 6.2:1
WARNING = (0xEB, 0xCB, 0x8B)      # [warning] recovery's wordmark, 8.0:1
SUCCESS = (0xA3, 0xBE, 0x8C)      # [success] 6.1:1
DANGER = (0xBF, 0x61, 0x6A)       # [danger] 3.05:1: fills, large text only
TRACK = (0x4C, 0x56, 0x6A)        # [elevated_bg] empty progress, decoration

FIRA = ("/usr/share/fonts/TTF/FiraSansCompressed-ExtraBold.ttf",
        "/usr/share/fonts/OTF/FiraSansCompressed-ExtraBold.otf",
        "/usr/share/fonts/truetype/fira/FiraSansCompressed-ExtraBold.ttf",
        os.path.expanduser("~/.local/share/fonts/FiraSansCompressed-ExtraBold.ttf"))
SS = 4                            # supersampling for smooth edges

# The lockup, in its own 480x140 units: mark at translate(8 10) scale(0.9)
# of the 120x120 mark; ring centre (60,60) r 46, stroke 8, four gaps whose
# ends sit 2.4 off the axes; the K as two polygons.
MARK_X, MARK_Y, MARK_S = 8, 10, 0.9
RING_C, RING_R, RING_W, GAP = 60, 46, 8, 2.4
K_STEM = [(53.40229885057471, 88.0), (37.47126436781609, 88.0),
          (37.47126436781609, 32.0), (53.40229885057471, 32.0)]
K_ARMS = [(69.41379310344827, 56.94252873563218), (82.5287356321839, 88.0),
          (65.39080459770115, 88.0), (53.80459770114942, 58.14942528735632),
          (65.95402298850574, 32.0), (81.32183908045977, 32.0)]
WORD_X, WORD_Y, WORD_SIZE = 150, 84, 64      # baseline
TAG_X, TAG_Y, TAG_SIZE = 154, 116, 22        # baseline
SCALE = 1.6                       # lockup units -> panel pixels


def font(name, size):
    return ImageFont.truetype("%s/NotoSans-%s.ttf" % (FONTS, name), size)


def wordmark_font(path, size):
    for p in ([path] if path else FIRA):
        if p and os.path.isfile(p):
            return ImageFont.truetype(p, size)
    raise SystemExit("make_logo.py: Fira Sans Compressed ExtraBold (SIL OFL) not "
                     "found; install ttf-fira-sans (Arch) or pass --wordmark-font")


def mark_polygons(x0=MARK_X, y0=MARK_Y, k=MARK_S):
    """The mark as polygons: four ring segments with butt ends (radial, as
    SVG strokes), then the K. The 120x120 mark at (x0, y0), k units per
    mark unit; by default in lockup units."""
    def to_lockup(x, y):
        return x0 + k * x, y0 + k * y
    polys = []
    half = math.degrees(math.asin(GAP / RING_R))
    r0, r1 = RING_R - RING_W / 2, RING_R + RING_W / 2
    for q in range(4):            # PIL/SVG angles: 0 = 3 o'clock, clockwise
        a0, a1 = -90 + 90 * q + half, -90 + 90 * (q + 1) - half
        steps = [a0 + (a1 - a0) * i / 96 for i in range(97)]
        outer = [(RING_C + r1 * math.cos(math.radians(a)),
                  RING_C + r1 * math.sin(math.radians(a))) for a in steps]
        inner = [(RING_C + r0 * math.cos(math.radians(a)),
                  RING_C + r0 * math.sin(math.radians(a))) for a in reversed(steps)]
        polys.append([to_lockup(*p) for p in outer + inner])
    polys.append([to_lockup(*p) for p in K_STEM])
    polys.append([to_lockup(*p) for p in K_ARMS])
    return polys


def rgb565_view(img):
    """What a 16 bpp panel shows: ad5x-fb-show keeps the top 5/6/5 bits."""
    r, g, b = img.split()
    return Image.merge("RGB", (r.point(lambda v: (v & 0xf8) | (v >> 5)),
                               g.point(lambda v: (v & 0xfc) | (v >> 6)),
                               b.point(lambda v: (v & 0xf8) | (v >> 5))))


def render(recovery, wordmark_path=None, tagline=None, size=(W, H),
           tag_size=TAG_SIZE):
    w, h = size
    # The lockup keeps its share of the panel: SCALE at 800x480, scaled by
    # the smaller of the two ratios on another panel
    s = SCALE * min(w / W, h / H) * SS
    word_f = wordmark_font(wordmark_path, round(WORD_SIZE * s))
    tag_f = font("Regular", round(tag_size * s))
    tagline = ("update  ·  backup  ·  rescue" if recovery
               else tagline or "for the Flashforge AD5X")
    # "KILN RECOVERY" would not fit the panel at the lockup's scale
    words = [("RECOVERY", WARNING)] if recovery else [("KILN OS", TEXT)]
    polys = mark_polygons()

    # The content's box in lockup units (mark, wordmark, tagline), to centre it
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    wb = word_f.getbbox("".join(t for t, _ in words), anchor="ls")
    tb = tag_f.getbbox(tagline, anchor="ls")
    left, top = min(xs), min(ys + [WORD_Y + wb[1] / s, TAG_Y + tb[1] / s])
    right = max(xs + [WORD_X + wb[2] / s, TAG_X + tb[2] / s])
    bottom = max(ys + [WORD_Y + wb[3] / s, TAG_Y + tb[3] / s])
    ox = (w * SS - (right - left) * s) / 2 - left * s
    oy = (h * SS - (bottom - top) * s) / 2 - top * s

    def at(x, y):
        return ox + x * s, oy + y * s

    img = Image.new("RGB", (w * SS, h * SS), GROUND)
    d = ImageDraw.Draw(img)
    for p in polys:
        d.polygon([at(x, y) for x, y in p], fill=MARK)
    x, y = at(WORD_X, WORD_Y)
    for text, colour in words:
        d.text((x, y), text, font=word_f, fill=colour, anchor="ls")
        x += d.textlength(text, font=word_f)
    d.text(at(TAG_X, TAG_Y), tagline, font=tag_f, fill=TAGLINE, anchor="ls")
    return img.resize((w, h), Image.LANCZOS)


def parse_size(text):
    """'WxH' -> (W, H); ValueError for anything else."""
    size = tuple(int(v) for v in text.lower().split("x"))
    if len(size) != 2 or min(size) < 1:
        raise ValueError(text)
    return size


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-o", "--output", default="logo.jpg")
    ap.add_argument("--recovery", action="store_true",
                    help="recovery OS variant")
    ap.add_argument("--rgb565", metavar="PNG",
                    help="also write what a 16 bpp (RGB565) panel shows")
    ap.add_argument("--wordmark-font", metavar="TTF",
                    help="Fira Sans Compressed ExtraBold, if not in a system path")
    ap.add_argument("--tagline", metavar="TEXT",
                    help="the main logo's line under the wordmark "
                    "(default: for the Flashforge AD5X)")
    ap.add_argument("--tagline-size", metavar="N", type=float, default=TAG_SIZE,
                    help="its size in lockup units (default %(default)s)")
    ap.add_argument("--size", metavar="WxH", default="%dx%d" % (W, H),
                    help="panel size in pixels (default %(default)s)")
    args = ap.parse_args()
    try:
        size = parse_size(args.size)
    except ValueError:
        ap.error("--size: WIDTHxHEIGHT, e.g. 480x272")
    img = render(args.recovery, args.wordmark_font, args.tagline, size,
                 args.tagline_size)
    # baseline, full-resolution colour: what stock's cmd_jpeg_display reads
    img.save(args.output, "JPEG", quality=90, optimize=True, progressive=False,
             subsampling=0)
    print("wrote", args.output)
    if args.rgb565:
        rgb565_view(Image.open(args.output).convert("RGB")).save(args.rgb565)
        print("wrote", args.rgb565)


def load_fb_show():
    """ad5x-fb-show as a module: the frames are packed by its own code."""
    import sys
    import importlib.machinery
    import importlib.util
    sys.dont_write_bytecode = True    # no __pycache__ next to ad5x-fb-show
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                        "buildroot/package/kiln-system/bin/ad5x-fb-show")
    loader = importlib.machinery.SourceFileLoader("ad5x_fb_show", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    fb_show = importlib.util.module_from_spec(spec)
    loader.exec_module(fb_show)
    return fb_show


def open_sized(jpeg, size):
    im = Image.open(jpeg).convert("RGB")
    if im.size != size:
        print("make_logo.py: note: %s is %dx%d, scaled to %dx%d"
              % ((jpeg,) + im.size + size))
        im = im.resize(size)
    return im


def raw_frames(jpeg, size=(W, H), opaque=False):
    """make_logo.py --raw JPEG [--size WxH] [--opaque]:
    JPEG as the framebuffer's first
    frame, for S02ad5x-logo (busybox only, no Python that early): decoded
    and packed by ad5x-fb-show's own code, gzipped next to it, each line
    exactly the panel's width (no padding), at both depths S02 reads:
    16 bpp RGB565 little-endian (the 7.3 kernel) and 32 bpp XRGB8888 as
    BGRX bytes (6.6). The names are the ones S02ad5x-logo looks for:
      800 wide (the AD5X, the default): NAME-16.raw.gz (stride 1600) and
        NAME-32.raw.gz (stride 3200); tools/test_fb_show.sh fails when
        they no longer match the JPEG;
      any other width W: NAME-16-<W*2>.raw.gz and NAME-32-<W*4>.raw.gz
        (480x272: logo-16-960, logo-32-1920).
    A panel whose driver pads its lines (stride above W * bpp / 8) needs
    a frame of its own; S02 then finds none and S07 draws the logo.
    --opaque: the 32 bpp frame's fourth byte is 255 instead of 0. The
    Adventurer 5M's display (Allwinner, ARGB8888) reads it as opacity:
    with 0 the whole logo is transparent and the panel black."""
    import gzip
    fb_show = load_fb_show()
    w, h = size
    im = open_sized(jpeg, size)
    for bpp in (16, 32):
        line = w * bpp // 8
        if size == (W, H):
            out = "%s-%d.raw.gz" % (os.path.splitext(jpeg)[0], bpp)
            data = fb_show.frame(im, bpp, line)
        else:
            out = "%s-%d-%d.raw.gz" % (os.path.splitext(jpeg)[0], bpp, line)
            data = fb_show.pack(im, bpp)
        if opaque and bpp == 32:
            data = bytearray(data)
            data[3::4] = b"\xff" * (len(data) // 4)
        assert len(data) == line * h
        # mtime 0, no name: the same JPEG gives the same file
        with open(out, "wb") as f:
            f.write(gzip.compress(data, 9, mtime=0))
        print("wrote", out)


def raw_turned(jpeg, out, size=(W, H)):
    """make_logo.py --raw-turned JPEG OUT [--size WxH]: JPEG turned for a
    panel that sits turned 90 degrees in a landscape screen, as the
    Creator 5's 480x800 panel (fbcon=rotate:3): the WxH picture (default
    800x480) a quarter turn counterclockwise, packed as XRGB8888 (BGRX
    bytes, stride H * 4: 1920 on the Creator 5, 6.6) by ad5x-fb-show's
    own code and gzipped to OUT. The Creator 5 recovery OS's S07ad5x-board
    writes it to fb0 (board/creator5-recovery/rootfs-overlay)."""
    import gzip
    fb_show = load_fb_show()
    w, h = size
    im = open_sized(jpeg, size).transpose(Image.Transpose.ROTATE_90)
    data = fb_show.pack(im, 32)
    assert len(data) == h * w * 4
    with open(out, "wb") as f:
        f.write(gzip.compress(data, 9, mtime=0))
    print("wrote", out)


def raw_main(argv):
    """--raw JPEG / --raw-turned JPEG OUT, each with an optional --size WxH."""
    size = (W, H)
    opaque = "--opaque" in argv[:1] + argv[2:]
    if opaque:
        argv = [a for a in argv if a != "--opaque"]
    if "--size" in argv:
        i = argv.index("--size")
        try:
            size = parse_size(argv[i + 1])
        except (IndexError, ValueError):
            raise SystemExit("make_logo.py: --size: WIDTHxHEIGHT, "
                             "e.g. 480x272") from None
        argv = argv[:i] + argv[i + 2:]
    if len(argv) == 2 and argv[0] == "--raw":
        raw_frames(argv[1], size, opaque)
    elif len(argv) == 3 and argv[0] == "--raw-turned" and not opaque:
        raw_turned(argv[1], argv[2], size)
    else:
        raise SystemExit(
            "usage: make_logo.py --raw JPEG [--size WxH] [--opaque]\n"
            "       make_logo.py --raw-turned JPEG OUT [--size WxH]")


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] in (["--raw"], ["--raw-turned"]):
        raw_main(sys.argv[1:])
    else:
        main()
