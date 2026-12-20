#!/usr/bin/env python3
"""Kiln OS web brand files: the lockup with its text as outlines, the
social preview and the org avatar.

usage: make_brand_assets.py [--outdir docs/brand] [--wordmark-font TTF]
                            [--tagline TEXT]

Writes, under OUTDIR:
  logo/kiln-lockup-dark.svg      the lockup (mark, "KILN OS", the public
                                 tagline), text as paths: GitHub shows an
                                 SVG as an image and loads no web fonts
  logo/kiln-lockup-dark.png      the same at 960x280 (the README hero)
  web/social-preview.svg/.png    1280x640, GitHub's size for a repository
                                 social preview
  web/org-avatar.svg/.png        500x500, the mark on the ground, ring at
                                 69% of the width (as the Discord icon)

The lockup keeps make_logo.py's geometry (480x140 units, mark at
translate(8 10) scale(0.9), wordmark baseline (150, 84) at 64, tagline
baseline (154, 116) at 22). Fonts: Fira Sans Compressed ExtraBold for
the wordmark, Noto Sans Regular for the tagline (both SIL OFL). Needs
fontTools and uharfbuzz (pip) to outline the text, and rsvg-convert
(librsvg) for the PNGs. Run by hand when the lockup changes; no build
step calls it.
"""

import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_logo as ml

from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
import uharfbuzz as hb

TAGLINE = "open firmware for 3D printers"


def hexc(rgb):
    return "#%02X%02X%02X" % rgb


def text_path(fontfile, text, size, x, y):
    """TEXT shaped by HarfBuzz (kerning as in a browser) as one SVG path,
    baseline at (x, y), SIZE units per em. Returns (d, advance)."""
    blob = hb.Blob.from_file_path(fontfile)
    face = hb.Face(blob)
    font = hb.Font(face)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"kern": True, "liga": True})
    tt = TTFont(fontfile)
    glyphs = tt.getGlyphSet()
    order = tt.getGlyphOrder()
    k = size / tt["head"].unitsPerEm
    pen = SVGPathPen(
        glyphs, ntos=lambda v: ("%.2f" % v).rstrip("0").rstrip(".")
    )
    pen_x = 0
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        gx = x + (pen_x + pos.x_offset) * k
        gy = y - pos.y_offset * k
        glyphs[order[info.codepoint]].draw(
            TransformPen(pen, (k, 0, 0, -k, gx, gy))
        )
        pen_x += pos.x_advance
    return pen.getCommands(), pen_x * k


def k_path():
    """The K's two polygons (make_logo.K_STEM, K_ARMS) as one SVG path."""
    def poly(pts):
        return "M" + "L".join("%s %s" % (round(x, 4), round(y, 4))
                              for x, y in pts) + "Z"
    return poly(ml.K_STEM) + poly(ml.K_ARMS)


def mark_group(transform):
    """The mark (docs/brand/logo/kiln-mark-single.svg), in MARK."""
    c = hexc(ml.MARK)
    return (
        '<g transform="%s">\n'
        '    <g fill="none" stroke="%s" stroke-width="8">\n'
        '      <path d="M62.4 14.06 A46 46 0 0 1 105.94 57.6"/>\n'
        '      <path d="M105.94 62.4 A46 46 0 0 1 62.4 105.94"/>\n'
        '      <path d="M57.6 105.94 A46 46 0 0 1 14.06 62.4"/>\n'
        '      <path d="M14.06 57.6 A46 46 0 0 1 57.6 14.06"/>\n'
        "    </g>\n"
        '    <path fill="%s" d="%s"/>\n'
        "  </g>" % (transform, c, c, k_path())
    )


def lockup_body(wordmark_font, tagline):
    """The lockup's content in its 480x140 units, and its right edge."""
    wd, wadv = text_path(
        wordmark_font, "KILN OS", ml.WORD_SIZE, ml.WORD_X, ml.WORD_Y
    )
    noto = "%s/NotoSans-Regular.ttf" % ml.FONTS
    td, tadv = text_path(noto, tagline, ml.TAG_SIZE, ml.TAG_X, ml.TAG_Y)
    body = (
        "  %s\n  <path fill=\"%s\" d=\"%s\"/>\n  <path fill=\"%s\" d=\"%s\"/>"
        % (
            mark_group("translate(8 10) scale(0.9)"),
            hexc(ml.TEXT),
            wd,
            hexc(ml.TAGLINE),
            td,
        )
    )
    return body, max(ml.WORD_X + wadv, ml.TAG_X + tadv)


def svg(w, h, label, body, view=None):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s" '
        'width="%d" height="%d" role="img" aria-label="%s">\n'
        "  <title>%s</title>\n"
        '  <rect width="100%%" height="100%%" fill="%s"/>\n%s\n</svg>\n'
        % (
            view or "0 0 %d %d" % (w, h),
            w,
            h,
            label,
            label,
            hexc(ml.GROUND),
            body,
        )
    )


def png(svgfile, w, h):
    out = os.path.splitext(svgfile)[0] + ".png"
    subprocess.run(
        ["rsvg-convert", "-w", str(w), "-h", str(h), "-o", out, svgfile],
        check=True,
    )
    print("wrote", out)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--outdir",
        default=os.path.normpath(
            os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                os.pardir,
                "docs/brand",
            )
        ),
    )
    ap.add_argument("--wordmark-font", metavar="TTF")
    ap.add_argument("--tagline", default=TAGLINE)
    args = ap.parse_args()
    wf = next(
        (
            p
            for p in ([args.wordmark_font] if args.wordmark_font else ml.FIRA)
            if p and os.path.isfile(p)
        ),
        None,
    )
    if not wf:
        raise SystemExit(
            "make_brand_assets.py: Fira Sans Compressed ExtraBold not found"
        )
    body, right = lockup_body(wf, args.tagline)
    # The lockup's 480 units hold the tagline with at least 8 units to spare
    if right > 472:
        raise SystemExit(
            "make_brand_assets.py: tagline too long for the lockup "
            "(ends at %.0f of 480 units)" % right
        )

    lock = os.path.join(args.outdir, "logo/kiln-lockup-dark.svg")
    write(lock, svg(480, 140, "Kiln OS: " + args.tagline, body))
    png(lock, 960, 280)

    # Social preview: the lockup at 2.2x, centred on its content box
    # (mark left edge 16.6 units, content right edge RIGHT, top 22, bottom 121)
    s = 2.2
    left, top, bottom = 8 + 0.9 * 10, 10 + 0.9 * 10, 121
    ox = (1280 - (right - left) * s) / 2 - left * s
    oy = (640 - (bottom - top) * s) / 2 - top * s
    social = os.path.join(args.outdir, "web/social-preview.svg")
    write(
        social,
        svg(
            1280,
            640,
            "Kiln OS: " + args.tagline,
            '  <g transform="translate(%.1f %.1f) scale(%s)">\n%s\n  </g>'
            % (ox, oy, s, body),
        ),
    )
    png(social, 1280, 640)

    # Org avatar: ring outer diameter (46+4)*2 = 100 mark units = 69% of 500
    k = 0.69 * 500 / 100
    off = 250 - 60 * k
    avatar = os.path.join(args.outdir, "web/org-avatar.svg")
    write(
        avatar,
        svg(
            500,
            500,
            "Kiln OS",
            "  "
            + mark_group("translate(%.2f %.2f) scale(%.3f)" % (off, off, k)),
        ),
    )
    png(avatar, 500, 500)


if __name__ == "__main__":
    main()
