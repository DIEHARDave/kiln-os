#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The formats of another printer's Kiln OS update file ([updates] package,
docs/devices.md "Root agent"), the same everywhere they are named:
  - kiln_device.py's PACKAGES (what device.toml may name) and kiln_os.py's
    DEVICE_PACKAGES (what Moonraker offers) are the same list, and
    "ext4.xz" is in it;
  - kiln_device.py accepts each one with root_agent and refuses a name
    that isn't one;
  - KilnDeploy.file_names puts the whole format, "ext4.xz" included,
    after "-update." in both file names;
  - Source.fetch_checked deletes an old download of every format from the
    download folder, so none fills up /data.
kiln_os.py needs Moonraker to import, so its parts are read from the source
(ast) and the two small functions run on their own.

usage: python3 tools/test_device_packages.py
"""
import ast
import pathlib
import sys
import unittest
from typing import List

ROOT = pathlib.Path(__file__).resolve().parent.parent
KILN_OS = ROOT / "moonraker" / "components" / "kiln_os.py"
sys.path.insert(0, str(ROOT / "buildroot" / "board" / "common"))

import kiln_device  # noqa: E402

SOURCE = KILN_OS.read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def constant(name):
    """A module-level NAME = <literal> of kiln_os.py"""
    for node in TREE.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"kiln_os.py has no {name}")


def method(cls, name):
    """The FunctionDef of CLS.NAME in kiln_os.py"""
    for node in TREE.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and item.name == name:
                    return item
    raise AssertionError(f"kiln_os.py has no {cls}.{name}")


class Deploy:
    """What file_names reads of a KilnDeploy"""

    def __init__(self, device, prefix):
        self.device, self.prefix = device, prefix


def file_names(device, prefix, tag="v1.4.0"):
    node = method("KilnDeploy", "file_names")
    code = ast.get_source_segment(SOURCE, node)
    lines = code.splitlines()
    indent = len(lines[0]) - len(lines[0].lstrip())
    space = {"List": List}
    exec("\n".join(line[indent:] for line in lines), space)
    return space["file_names"](Deploy(device, prefix), tag)


def profile(pkg, agent=True):
    return {"device": {"id": "flsunt1"}, "kiln": {"root_agent": agent},
            "updates": {"package": pkg}}


class DevicePackages(unittest.TestCase):
    def test_same_list(self):
        self.assertEqual(tuple(kiln_device.PACKAGES),
                         tuple(constant("DEVICE_PACKAGES")))
        self.assertIn("squashfs", kiln_device.PACKAGES)
        self.assertIn("ext4.xz", kiln_device.PACKAGES)

    def test_profile_check(self):
        for pkg in kiln_device.PACKAGES:
            self.assertEqual(kiln_device.agent_errors(profile(pkg)), [], pkg)
            self.assertTrue(kiln_device.agent_errors(profile(pkg, False)), pkg)
        for bad in ("ext4", "xz", "img.xz", "ext4.gz", "zip"):
            errs = kiln_device.agent_errors(profile(bad))
            self.assertTrue(errs and "one of" in errs[0], bad)

    def test_file_names(self):
        self.assertEqual(
            file_names(("flsunt1", "ext4.xz"), "flsun-flsunt1"),
            ["kiln-os-v1.4.0-flsun-flsunt1-update.ext4.xz",
             "kiln-os-v1.4.0-flsunt1-update.ext4.xz"])
        self.assertEqual(
            file_names(("neptune4max", "squashfs"), None),
            ["kiln-os-v1.4.0-neptune4max-update.squashfs"])
        self.assertEqual(file_names(None, "flashforge-ad5x"),
                         ["kiln-os-v1.4.0-flashforge-ad5x-update.zip",
                          "kiln-os-v1.4.0-update.zip"])

    def test_old_downloads_deleted(self):
        node = method("Source", "fetch_checked")
        loop = next(n for n in ast.walk(node) if isinstance(n, ast.For)
                    and ast.unparse(n.iter) == "WORK_DIR.iterdir()")
        test = loop.body[0].test
        self.assertEqual(ast.unparse(test.func), "old.name.endswith")
        ends = eval(compile(ast.Expression(test.args[0]), "kiln_os.py",
                            "eval"),
                    {"DEVICE_PACKAGES": constant("DEVICE_PACKAGES")})
        for name in ("kiln-os-v1.4.0-update.zip", "x.tar.gz", "x.part",
                     "kiln-os-v1.4.0-neptune4max-update.squashfs",
                     "kiln-os-v1.4.0-flsun-flsunt1-update.ext4.xz"):
            self.assertTrue(name.endswith(ends), name)
        self.assertFalse("printer.cfg".endswith(ends))


if __name__ == "__main__":
    unittest.main()
