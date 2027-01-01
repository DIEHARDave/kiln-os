#!/usr/bin/env python3
"""The files part of a release's text on GitHub (tools/publish_github.sh;
docs/releasing.md, "The release text").

usage: tools/release_text.py TAG OWNER/REPO (--tree DIR | --commit REV)
                             [--check] < NAMES

NAMES: the release's file names, one a line. A printer has a row in the
table when the release has a file of its name (device.toml [release]
asset_prefix; the AD5X and the Neptune 4 Max also by the names from before
v1.3.0-rc6). What is said of it comes from its device.toml: [device] name
and status, [updates] package, and in [release] first_install (its install
guide, docs/<id>/install.md without it), notes and vendor_files.

--tree DIR: the public source tree (tools/export_public.sh), which the
links point into; --commit REV: that commit of this repository instead (the
text of a release that is out already). A printer without its guide there
stops with exit 1: no release with a dead link. --check: print nothing.
"""
import argparse
import importlib.util
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
BOARD = REPO / "buildroot" / "board"
STATES = {"official": "stable"}  # [device] status in the table
ORDER = ("official", "community", "experimental")
# The names from before v1.3.0-rc6, still there as copies while release.sh
# has OLD_NAMES on
OLD = {"ad5x": "", "neptune4max": "neptune4max-"}


def kiln_device():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(
        "kiln_device", BOARD / "common" / "kiln_device.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Release:
    def __init__(self, tag, repo, names, exists):
        self.tag, self.names, self.exists = tag, set(names), exists
        self.url = f"https://github.com/{repo}"
        kd = kiln_device()
        self.printers = []
        self.old = []
        for toml in sorted(BOARD.glob("*/device.toml")):
            data = kd.load(toml)
            did = data["device"]["id"]
            pre = f"kiln-os-{tag}-{kd.get(data, 'asset_prefix')}-"
            files = {n[len(pre):]: n for n in self.names if n.startswith(pre)}
            if did in OLD:
                past = f"kiln-os-{tag}-{OLD[did]}"
                kinds = ("install.zip", "update.zip", "update.swu",
                         "rescue.zip", "update.squashfs", "install.img.xz",
                         "install-kit.zip")
                olds = {k: past + k for k in kinds if past + k in self.names}
                if files:
                    self.old += sorted(olds.values())
                files = files or olds
            if files:
                self.printers.append(Printer(kd, data, files))
        self.printers.sort(key=lambda p: (ORDER.index(p.status), p.name))

    def missing(self):
        """The printers whose install guide isn't in the public tree"""
        return [f"{p.name}: no install guide {p.guide} in the public files "
                "(write it, or name another in its device.toml, [release] "
                "first_install)"
                for p in self.printers if not self.exists(p.guide)]

    def doc(self, path, text):
        return f"[{text}]({self.url}/blob/{self.tag}/{path})"

    def file(self, name, text=None):
        return (f"[{text or f'`{name}`'}]"
                f"({self.url}/releases/download/{self.tag}/{name})")

    def cell(self, printer, names):
        return "<br>".join(self.file(printer.files[n], n)
                           for n in names) or "-"

    def text(self):
        ps = self.printers
        out = ["Kiln OS is an operating system for 3D printers. Use only the "
               "files in your printer's row. Experimental means: not for a "
               "printer you rely on.", "",
               "| Printer | State | How to install | First install | Update |",
               "|---|---|---|---|---|"]
        out += [f"| {p.name} | {STATES.get(p.status, p.status)} | "
                f"{self.doc(p.guide, 'Install guide')} | "
                f"{self.cell(p, p.install())} | {self.cell(p, p.update())} |"
                for p in ps]
        notes = [p for p in ps if p.notes and not p.elsewhere()]
        if notes:
            out += ["", "Read this first:", ""]
            out += [f"- **{p.name}**: {p.notes}" for p in notes]
        out += ["", "## Already on Kiln OS", "",
                "In Fluidd: Settings > Software Updates > Kiln OS > Update. "
                "You need no file from this page."]
        off = [p for p in ps if p.package and p.update()]
        if off:
            out.append("")
        for p in off:
            page = f"docs/{p.id}/updates.md"
            page = page if self.exists(page) else p.guide
            out.append(f"- {p.name}: updates are off until you turn them on "
                       f"({self.doc(page, 'how')}).")
        out += ["", "## Other files", ""]
        for p in ps:
            page = f"docs/{p.id}/emmc-repair.md"
            how = f" ({self.doc(page, 'how')})" if self.exists(page) else ""
            out += [f"- {p.name} that doesn't start at all: {self.file(f)} "
                    f"has the PC tools to check, back up and repair it{how}."
                    for k, f in sorted(p.files.items())
                    if k.startswith("rescue.")]
        if self.old:
            out.append("- " + ", ".join(self.file(f) for f in self.old)
                       + ": the same update files under their old names, for "
                       "printers on v1.3.0-rc5 and older.")
        vendor = [p for p in ps if p.vendor_files]
        if vendor:
            out.append("- Files of the printers' makers:")
            out += [f"  - {p.name}: {p.vendor_files}" for p in vendor]
        lic = f"kiln-os-{self.tag}-licenses.tar.gz"
        out.append(f"- Source code: this repository at `{self.tag}`. "
                   f"Third-party sources: the [sources]({self.url}/releases/"
                   f"tag/sources) release, listed with their licences in "
                   f"{self.file(lic)}.")
        return "\n".join(out) + "\n"


class Printer:
    def __init__(self, kd, data, files):
        self.files = files  # {what follows the prefix: file name}
        self.id = data["device"]["id"]
        self.name = data["device"]["name"]
        if data["device"]["model"] not in self.name:  # (AD5X)
            self.name += f" ({data['device']['model']})"
        self.status = data["device"]["status"]
        # with a package its updates wait for the owner's switch
        # (/data/ad5x/os-updates.enable, docs/devices.md)
        self.package = kd.get(data, "package")
        self.guide = kd.get(data, "first_install")
        self.notes = kd.get(data, "release_notes")
        self.vendor_files = kd.get(data, "vendor_files")

    def install(self):
        return sorted(k for k in self.files if k.startswith("install"))

    def update(self):
        """One file: the .zip where there is a .swu too (the AD5X)"""
        ups = sorted((k for k in self.files if k.startswith("update.")),
                     key=lambda k: (k != "update.zip", k))
        return ups[:1]

    def elsewhere(self):
        """Built by its maintainer (tools/release_device.py): its own
        paragraph has the notes"""
        return "licenses.tar.gz" in self.files


def main(argv):
    ap = argparse.ArgumentParser(usage=__doc__.split("\n\n")[1])
    ap.add_argument("tag")
    ap.add_argument("repo")
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--tree", type=pathlib.Path)
    where.add_argument("--commit")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)

    def exists(path):
        if a.tree:
            return (a.tree / path).is_file()
        return subprocess.run(
            ["git", "-C", str(REPO), "cat-file", "-e", f"{a.commit}:{path}"],
            stderr=subprocess.DEVNULL, check=False).returncode == 0

    rel = Release(a.tag, a.repo, sys.stdin.read().split(), exists)
    missing = rel.missing()
    for m in missing:
        print(f"release_text: {m}", file=sys.stderr)
    if missing:
        return 1
    if not a.check:
        sys.stdout.write(rel.text())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
