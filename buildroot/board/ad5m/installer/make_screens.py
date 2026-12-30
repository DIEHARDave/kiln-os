#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The installer's and ad5m-mcu's screens, as the frame buffer has them.

usage: make_screens.py

Writes screens/NAME.raw.gz next to this file (boards*.raw.gz are
ad5m-mcu's, post-build.sh puts them into the image): 800x480, four bytes a dot
(blue, green, red, spare). They are in the tree, so that building a package
needs no fonts (tools/make_logo.py names them). Run it after a change here.
"""
import gzip
import os
import sys
import tempfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../../../tools"))
from make_install_screens import screen  # noqa: E402

SCREENS = {
    "install": ("busy", "Installing Kiln OS", "This takes a few minutes."),
    "install-done": ("done", "Kiln OS is installed",
                     "Take out the USB stick. The printer restarts now."),
    "remove": ("busy", "Removing Kiln OS", "This takes about a minute."),
    "remove-done": ("done", "Kiln OS is removed",
                    "Take out the USB stick. The printer starts as before."),
    "boards": ("busy", "Updating the printer's boards",
               "This takes about two minutes."),
    "boards-off": ("power", "Switch the printer off and on",
                   "Wait 10 seconds before you switch it on.",
                   "The update of the boards goes on then."),
    "failed": ("fail", "Not done", "The reason is in kiln-install.txt",
               "on the USB stick. The printer starts as before."),
}


def picture(kind, title, line1, line2=""):
    """As the frame buffer has it: 800x480, blue green red and a spare"""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "s.jpg")
        screen(path, kind, title, line1, line2,
               foot="Do not switch the printer off" if kind == "busy"
               else "")
        img = Image.open(path).convert("RGB")
        if img.size != (800, 480):
            sys.exit("make_screens: a screen isn't 800x480")
        return gzip.compress(img.convert("RGBA").tobytes("raw", "BGRA"), 9,
                             mtime=0)


os.makedirs(os.path.join(HERE, "screens"), exist_ok=True)
for name, words in SCREENS.items():
    with open(os.path.join(HERE, "screens", name + ".raw.gz"), "wb") as f:
        f.write(picture(*words))
