# Kiln OS brand

The look of Kiln OS: the logo, its colours and the rules for new screens and pages.

## Logo

- `logo/kiln-mark-single.svg`: the mark. A frost-blue ring with four gaps and a solid K.
  The gaps are part of the drawing and stand for nothing (not slots, not printers).
  One colour, no hue carries meaning.
- `logo/kiln-lockup-dark.svg`: the lockup: the mark, "KILN OS" and the public tagline
  "open firmware for 3D printers", for the dark ground. Its text is drawn as outlines, so
  it looks the same everywhere (GitHub shows an SVG as an image and loads no fonts).
  `logo/kiln-lockup-dark.png` is the same at 960x280, for places that take no SVG.
- `logo/kiln-lockup-single-dark.svg`: the AD5X's lockup ("for the Flashforge AD5X"), for the
  AD5X's own pages. Its text is live, so it needs the fonts installed to look right.
- `logo/kiln-icon-single.svg`: the mark on a rounded square, for the touch screen and app icons.
- `web/social-preview.png` (1280x640, GitHub's size for a repository's social preview) and
  `web/org-avatar.png` (500x500, the mark on the ground, ring 69% of the width, so it stays
  inside a round crop). Their SVG sources sit beside them.

The K is a shape, not live text, so the mark needs no font installed.
`tools/make_brand_assets.py` remakes the outlined lockup, the social preview and the avatar
(it needs fontTools, uharfbuzz and rsvg-convert; run by hand, no build step calls it).

## Brand system: one lockup, a tagline per place

The lockup is never redrawn per printer: the same mark, "KILN OS" in Fira Sans Compressed
ExtraBold, the tagline in Noto Sans Regular, on Ground. Only the tagline changes.

| Where | Tagline |
|---|---|
| Public: README, wiki, social preview, Discord, org pages | open firmware for 3D printers |
| A printer's start-up screen | for the *printer* (below) |
| Every recovery OS | update · backup · rescue (under "RECOVERY", in Warning) |

- *printer* is the maker and model as plain text, as in the printer's `device.toml`
  (`[device] name`): "for the Elegoo Neptune 4 Max". When one image covers several models,
  use the family's name: the Creator 5 and 5 Pro share "for the Flashforge Creator 5".
- **Width limit:** the lockup takes at most 90% of the panel's width. That is about 28
  characters of tagline. Measured at 800x480: AD5X 76%, Neptune 4 Max 89%,
  "for the FLSUN T1 & T1 Pro" 80%; "for the Flashforge Creator 5 Pro" would be 92%, too wide.
  A longer name that can't be cut gets a smaller tagline (`--tagline-size`), nothing else
  changes: "for the Adventurer 5M (AD5M) / Pro" at 18.5 instead of 22 is 89%.
  The lockup scales with the panel by the smaller of its two ratios to 800x480, so the
  share holds on other panels.
- **No maker marks.** Printer makers' logos, icons and pictures are never used, and no file
  from a maker's firmware goes into a logo. Names appear only as plain text, with the
  trademark note on public pages.
- **One language per screen.** The tagline is English; a translated image replaces it, never
  sits next to it.

## Sizes

| Asset | Size | File |
|---|---|---|
| Start-up logo, AD5X | 800x480 | `buildroot/board/ad5x/rootfs-overlay/usr/share/ad5x/logo.jpg` + `logo-16.raw.gz`, `logo-32.raw.gz` |
| Start-up logo, Creator 5 / 5 Pro | 800x480, turned for its 480x800 panel | `board/creator5/.../logo.jpg` + `logo-32-1920.raw.gz` |
| Start-up logo, Adventurer 5M | 800x480 | `board/ad5m/.../logo.jpg` + `logo-32.raw.gz` |
| Start-up logo, Snapmaker U1 | 480x320 | `board/snapmakeru1/.../logo.jpg` + `logo-16-960.raw.gz`, `logo-32-1920.raw.gz`; the same lockup as `board/snapmakeru1/boot-image/logo.bmp` (U-Boot and kernel) |
| Recovery logo (shared) | 800x480 | `board/common/recovery/.../recovery-logo.jpg` (+ the Creator 5's turned frame) |
| Start-up and recovery logo, a new printer | its panel, e.g. 480x272 or 1024x600 | `board/<id>/` and `board/<id>-recovery/` (below) |
| README hero | 480x140 SVG, 960x280 PNG | `logo/kiln-lockup-dark.*` |
| Social preview | 1280x640 PNG | `web/social-preview.png` |
| Org avatar | 500x500 PNG | `web/org-avatar.png` |

The Neptune 4 Max has no framebuffer: its TJC screen runs its own UI firmware, so Kiln shows
no logo on it.

## Logo for a new printer

A port makes its two start-up screens with `tools/make_logo.py` (it needs Pillow, Noto Sans
and Fira Sans Compressed ExtraBold, both SIL OFL; Arch: `ttf-fira-sans`, `noto-fonts`).
For a 480x272 panel (replace the size, the name and `<id>`, the folder name in
`buildroot/board/`):

```sh
# the main OS: the lockup with "for the <maker> <model>"
python3 tools/make_logo.py --size 480x272 --tagline "for the FLSUN T1 & T1 Pro" \
    -o buildroot/board/<id>/rootfs-overlay/usr/share/ad5x/logo.jpg --rgb565 /tmp/t1-565.png
# its frames for the early logo (S02ad5x-logo, Kiln's kernels): logo-16-960.raw.gz and
# logo-32-1920.raw.gz next to the JPEG, each line exactly the panel's width
python3 tools/make_logo.py --raw buildroot/board/<id>/rootfs-overlay/usr/share/ad5x/logo.jpg \
    --size 480x272
# the recovery OS: "RECOVERY", the same tagline on every printer
python3 tools/make_logo.py --recovery --size 480x272 \
    -o buildroot/board/<id>-recovery/rootfs-overlay/usr/share/ad5x/recovery-logo.jpg
```

- Look at the `--rgb565` preview: it is what a 16 bpp panel shows.
- Each recovery OS's own `S07ad5x-board` draws its logo, from a frame when it has one (the
  AD5X: `recovery-logo-32.raw.gz` from `--raw`; the Creator 5: `--raw-turned`). A new
  printer's recovery uses `--raw ... --size WxH` on its `recovery-logo.jpg` the same way.
- A panel that sits turned in its case (as the Creator 5's) takes
  `--raw-turned JPEG OUT --size WxH` instead of `--raw`.
- A display that reads the fourth byte of a 32 bpp pixel as opacity (the Adventurer 5M's)
  shows a black panel without `--raw ... --opaque`.
- A panel whose driver pads its lines (stride above width x bytes per pixel) gets no early
  frame; S07ad5x-board draws the JPEG instead.
- Check the tagline on the printer itself, at arm's length, before the port's first
  release: on a 480x272 panel its font size is about 20 px. The pairs are the ones above, so the
  contrast needs no new check.

## Colours (dark, the Nord ground)

| Role | Hex | Contrast on ground #2E3440 |
|---|---|---|
| Ground | #2E3440 | - |
| Text | #ECEFF4 | 10.8:1 |
| Accent (mark, buttons) | #88C0D0 | 6.2:1 |
| OK | #A3BE8C | 6.1:1 |
| Warning | #EBCB8B | 8.0:1 |

Accent is the only brand colour in the mark. Warning and OK keep their own meaning in the UI.

## Rules

- Text needs 4.5:1 against its ground; large text and graphics need 3:1 (WCAG 2.2 AA).
- Never use colour alone to show a state. Pair it with an icon, a label or a shape.
- Touch targets are at least 44 px (about 1 cm on the 800x480 panel), with 8 mm between them.
- One accent colour. Surfaces are neutral and dark-first, with no pure black and no shadows.

## Screens

- **Boot splash: the lockup**, not the mark alone (`tools/make_logo.py`). The same panel shows
  stock's, zMod's and the recovery's start-up screens, so the name says which system is starting;
  the lockup is the only approved composition, and the mark alone would still need a word for
  recovery. Flat ground, no gradient: the 7.3 kernel's framebuffer is 16 bpp and gradients band.
- **Recovery splash:** the same mark at the same size, with "RECOVERY" in Warning in place of
  "KILN OS". A word and a colour, not colour alone. "KILN RECOVERY" does not fit at the
  lockup's scale, and a smaller lockup would make the two screens look unrelated.
- **Install-stick and board-update screens** (`tools/make_install_screens.py`): the mark, then a
  badge whose shape says the state (step number, tick, cross, !, i, arrow, power), the title,
  and a segmented step bar. They use Noto Sans only, so the builder can make them.
- **Danger** is Nord red #BF616A: fills under Text (3.5:1) and large titles (3.05:1, large
  text needs 3:1). Red text or icons on cards use #CC8C93 (danger + 30% Text, 3.7:1 on
  #3B4252). The recovery UI (`recovery-ui/src/ui.c`) uses these colours and HelixScreen's Nord
  surfaces (#3B4252, #434C5E, #4C566A), with #5E81AC under button text, because Text on the
  accent is only 1.7:1.
- The wordmark font (Fira Sans Compressed ExtraBold, SIL OFL) is needed only to remake the two
  splash JPEGs by hand; they are committed files, and no build step makes them.

## Open

- The light version of the lockup is not made yet. Its colours need a contrast check first.
- The AD5X's lockup (`kiln-lockup-single-dark.svg`) still has live text; it can be outlined
  the same way when it is next changed.
