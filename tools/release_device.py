#!/usr/bin/env python3
"""The files of a printer built elsewhere, for a Kiln OS release
(docs/devices.md, "Release files from a port's maintainer").

usage: tools/release_device.py check DIR... [OPTIONS]
       tools/release_device.py add DIST DIR... --version V --commit C [OPTIONS]

DIR is one printer's folder, as its maintainer hands it over:
  release.toml   id, version, kiln_os_commit (40 digits), kernel (true
                 when any of the files has or installs a kernel)
  device.toml    the printer's profile (docs/devices.md); may be left out
                 when Kiln's tree has buildroot/board/<id>/device.toml, and
                 must be the same file when both are there
  kiln-os-VERSION-PREFIX-update.PACKAGE
                 its update file: PREFIX is the profile's [release]
                 asset_prefix, PACKAGE its [updates] package
  kiln-os-VERSION-PREFIX-install.*, -install-kit.*, -rescue.*  (optional)
  sources.csv    package,version,licence,archive,url,sha256: every package
                 in the files. archive: a file in sources/, or "kiln-os"
                 (in this repository), or the name for what url and sha256
                 give, which is downloaded and checked
  sources/       the source archives without a url
  licenses/      the licence texts
  SHA256SUMS     every other file above (sha256sum's format)

check: every rule below; what a maintainer runs before handing over. add:
the same, then into DIST (tools/release.sh --device-files): the files,
kiln-os-VERSION-PREFIX-licenses.tar.gz, sources/src-SHA-NAME for GitHub's
"sources" release, and devices/ (notes.md for the release notes, manifest
for a stage's manifest.txt). Nothing is copied unless every DIR passes.

  --version V, --commit C    the release's. Without them check compares
                 with nothing and only says that the owner's switch below
                 will be needed
  --experimental ID          the owner's decision to publish the update
                 file of the experimental printer ID
  --experimental-install ID  the same for its install files

Rules: the names, the version and the commit (in release.toml and in the
image's own /etc/kiln-version) are the release's; the image's
/etc/kiln/device.json is this printer's; the checksums match; an ext4
image has no journal; tools/check_vendor_free.sh passes on every file,
compared with the printer's stock firmware too when firmware/stock-<id>/
is there; sources.csv lists the build scripts and, with a kernel, linux,
and every archive is there.

Downloads are kept in KILN_SOURCES_CACHE (~/.cache/kiln-release-sources).
Needs xz and debugfs (ext4.xz) or unsquashfs, and curl for url rows.
Exit codes: 0 fine, 1 refused, 2 usage.
"""
import argparse
import csv
import gzip
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib

REPO = pathlib.Path(__file__).resolve().parent.parent
BOARD = REPO / "buildroot" / "board"
# release.sh makes these printers' files itself
BUILT_HERE = {"ad5x": "always in a release",
              "neptune4max": "release.sh --neptune4max"}
COLUMNS = ["package", "version", "licence", "archive", "url", "sha256"]
FIXED = {"release.toml", "device.toml", "sources.csv", "SHA256SUMS"}
FOLDERS = {"sources", "licenses"}
EXTRA_RE = re.compile(r"(install|install-kit|rescue)(\.[a-z0-9]+)+")
VERSION_RE = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]*")
MAX_IMAGE = 8 << 30
HAS_JOURNAL = 4     # ext4 superblock, s_feature_compat


class Refused(Exception):
    pass


def kiln_device():
    path = BOARD / "common" / "kiln_device.py"
    spec = importlib.util.spec_from_file_location("kiln_device", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Device:
    """One printer's folder, checked by check()"""

    def __init__(self, folder):
        self.dir = pathlib.Path(folder)
        self.label = str(folder)
        self.install = []
        self.archives = {}     # name in the "sources" release -> file

    def refuse(self, why):
        raise Refused(f"{self.label}: {why}")

    def check(self, version, commit, tmp):
        if not self.dir.is_dir():
            self.refuse("no such folder")
        self.read_files()
        self.read_release(version, commit)
        self.read_profile()
        self.check_names()
        self.check_sums()
        self.read_sources()
        self.check_image(tmp)
        self.check_vendor()

    def read_files(self):
        """Every file by its path in the folder; links are refused, as
        they would publish something outside it"""
        self.files = {}
        for p in sorted(self.dir.rglob("*")):
            rel = p.relative_to(self.dir).as_posix()
            if p.is_symlink() or not (p.is_file() or p.is_dir()):
                self.refuse(f"{rel}: only plain files and folders")
            if p.is_file():
                self.files[rel] = p
        for need in ("release.toml", "sources.csv", "SHA256SUMS"):
            if need not in self.files:
                self.refuse(f"no {need}")

    def read_release(self, version, commit):
        try:
            rel = tomllib.loads(self.files["release.toml"].read_text())
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            self.refuse(f"release.toml: {e}")
        want = {"id", "version", "kiln_os_commit", "kernel"}
        if set(rel) != want:
            self.refuse("release.toml: exactly the keys "
                        + ", ".join(sorted(want)))
        self.id, self.version = rel["id"], rel["version"]
        self.commit, self.kernel = rel["kiln_os_commit"], rel["kernel"]
        if not isinstance(self.version, str) or \
                not VERSION_RE.fullmatch(self.version):
            self.refuse(f"release.toml version {self.version!r}: "
                        "like v1.3.1")
        if not isinstance(self.commit, str) or \
                not re.fullmatch(r"[0-9a-f]{40}", self.commit):
            self.refuse("release.toml kiln_os_commit: the whole commit, "
                        "40 digits")
        if not isinstance(self.kernel, bool):
            self.refuse("release.toml kernel: true or false")
        if version and self.version != version:
            self.refuse(f"built as {self.version}, the release is {version}")
        if commit and self.commit != commit:
            self.refuse(f"built from kiln-os {self.commit[:12]}, the release "
                        f"is {commit[:12]}")

    def read_profile(self):
        kd = kiln_device()
        if not isinstance(self.id, str) or not kd.ID_RE.match(self.id):
            self.refuse(f"release.toml id {self.id!r}: lower case letters "
                        "and digits")
        if self.id in BUILT_HERE:
            self.refuse(f"{self.id} is built with the release "
                        f"({BUILT_HERE[self.id]})")
        own, tree = self.files.get("device.toml"), \
            BOARD / self.id / "device.toml"
        if own is None and not tree.is_file():
            self.refuse(f"no device.toml, and none for {self.id} in Kiln's "
                        "tree")
        if own and tree.is_file() and own.read_bytes() != tree.read_bytes():
            self.refuse(f"device.toml is not buildroot/board/{self.id}/"
                        "device.toml: which is right?")
        others = [p for p in sorted(BOARD.glob("*/device.toml"))
                  if p != tree]
        try:
            self.profile = kd.load(own or tree)
            errs = kd.clashes([(p, kd.load(p)) for p in others]
                              + [(own or tree, self.profile)])
        except kd.Invalid as e:
            self.refuse(f"device.toml: {e}")
        if errs:
            self.refuse("; ".join(errs))
        dev = self.profile["device"]
        if dev["id"] != self.id:
            self.refuse(f"device.toml is the {dev['id']}'s, release.toml "
                        f"says {self.id}")
        self.prefix = kd.asset_prefix(self.profile)
        self.package = self.profile["updates"].get("package")
        if not self.prefix:
            self.refuse("device.toml has no [release] asset_prefix")
        if not self.package:
            self.refuse("device.toml has no [updates] package: its printers "
                        "would never look for an update")
        self.name, self.status = dev["name"], dev["status"]

    def check_names(self):
        base = f"kiln-os-{self.version}-{self.prefix}-"
        self.update = f"{base}update.{self.package}"
        self.licences = f"{base}licenses.tar.gz"
        if self.update not in self.files:
            self.refuse(f"no {self.update}")
        for rel in self.files:
            top, _, rest = rel.partition("/")
            if (rest and top in FOLDERS) or rel in FIXED or \
                    rel == self.update:
                continue
            if rel.startswith(base) and EXTRA_RE.fullmatch(rel[len(base):]):
                self.install.append(rel)
                continue
            self.refuse(f"{rel}: not a file of this folder (its release "
                        f"files are {self.update} and {base}install.*, "
                        "-install-kit.*, -rescue.*)")

    def check_sums(self):
        listed = {}
        for line in self.files["SHA256SUMS"].read_text().splitlines():
            m = re.fullmatch(r"([0-9a-f]{64}) [ *](?:\./)?(.+)", line)
            if not m:
                self.refuse(f"SHA256SUMS: not a sha256sum line: {line!r}")
            listed[m.group(2)] = m.group(1)
        have = set(self.files) - {"SHA256SUMS"}
        for rel in sorted(have - set(listed)):
            self.refuse(f"{rel} is not in SHA256SUMS")
        for rel in sorted(set(listed) - have):
            self.refuse(f"SHA256SUMS lists {rel}, which is not there")
        for rel, want in listed.items():
            if sha256(self.files[rel]) != want:
                self.refuse(f"{rel} doesn't match SHA256SUMS")
        self.sums = listed

    def read_sources(self):
        """sources.csv: every archive there, none left over"""
        if not any(f.startswith("licenses/") for f in self.files):
            self.refuse("licenses/ is empty: the licence texts go there")
        text = self.files["sources.csv"].read_text()
        rd = csv.DictReader(io.StringIO(text), strict=True)
        try:
            rows = list(rd)
        except csv.Error as e:
            self.refuse(f"sources.csv: {e}")
        if rd.fieldnames != COLUMNS:
            self.refuse("sources.csv: the first line is " + ",".join(COLUMNS))
        used, self.rows = set(), []
        for n, row in enumerate(rows, 2):
            where = f"sources.csv row {n}"
            if None in row or None in row.values():
                self.refuse(f"{where}: {len(COLUMNS)} fields")
            for key in ("package", "version", "licence", "archive"):
                if not row[key].strip():
                    self.refuse(f"{where}: no {key}")
            arc = row["archive"]
            if arc == "kiln-os":
                self.rows.append((row, f"this repository at {self.version}"))
                continue
            if not NAME_RE.fullmatch(arc):
                self.refuse(f"{where}: archive {arc!r}: a plain file name")
            if row["url"]:
                path, digest = self.fetch(where, row), row["sha256"]
            else:
                rel = f"sources/{arc}"
                if rel not in self.files:
                    self.refuse(f"{where}: {row['package']}: no {rel} and "
                                "no url: its source code would be missing")
                path, digest = self.files[rel], self.sums[rel]
                used.add(rel)
            # The hash in the name: another printer's (or the AD5X's)
            # archive of the same name is never taken for this one, and
            # the same archive is uploaded once
            name = f"src-{digest[:12]}-{arc}"
            self.archives[name] = path
            self.rows.append((row, name))
        for rel in self.files:
            if rel.startswith("sources/") and rel not in used:
                self.refuse(f"{rel} is in no row of sources.csv")
        for need, why in (("build-scripts", "the scripts and config the "
                           "images were built with, at their commit"),
                          ("linux", "release.toml says kernel = true")):
            if need == "linux" and not self.kernel:
                continue
            if not any(r["package"] == need for r, _ in self.rows):
                self.refuse(f"sources.csv has no {need} row ({why})")

    def fetch(self, where, row):
        url, want = row["url"], row["sha256"]
        if not url.startswith("https://"):
            self.refuse(f"{where}: url: https only")
        if not re.fullmatch(r"[0-9a-f]{64}", want):
            self.refuse(f"{where}: a url needs its file's sha256")
        cache = pathlib.Path(os.environ.get("KILN_SOURCES_CACHE") or
                             pathlib.Path.home() / ".cache" /
                             "kiln-release-sources")
        path = cache / want
        if not path.is_file():
            cache.mkdir(parents=True, exist_ok=True)
            part = cache / f"{want}.part"
            r = subprocess.run(["curl", "-fsSL", "--retry", "2", "-o",
                                str(part), url], check=False)
            if r.returncode or not part.is_file():
                self.refuse(f"{where}: downloading {url} failed")
            if sha256(part) != want:
                part.unlink()
                self.refuse(f"{where}: {url} is not the file with that "
                            "sha256")
            part.replace(path)
        return path

    def check_image(self, tmp):
        """What the printer will read in the update file itself"""
        cat = getattr(self, "open_" + self.package.replace(".", "_"),
                      None)
        if cat is None:
            self.refuse(f"{self.update}: no check for {self.package} images")
        read = cat(self.files[self.update], tmp)
        ver = dict(ln.split("=", 1) for ln in
                   read("etc/kiln-version").splitlines() if "=" in ln)
        if ver.get("VERSION") != self.version:
            self.refuse(f"{self.update}: the image says it is "
                        f"{ver.get('VERSION') or 'unversioned'}, not "
                        f"{self.version} (/etc/kiln-version)")
        if ver.get("COMMIT") != self.commit:
            self.refuse(f"{self.update}: the image was built from kiln-os "
                        f"{ver.get('COMMIT') or '(no commit)'}, not "
                        f"{self.commit} (/etc/kiln-version)")
        try:
            dev = json.loads(read("etc/kiln/device.json") or "{}")
            got = (dev.get("id"), dev.get("release", {}).get("asset_prefix"),
                   dev.get("updates", {}).get("package"))
        except (ValueError, AttributeError):
            got = None
        want = (self.id, self.prefix, self.package)
        if got != want:
            self.refuse(f"{self.update}: the image's /etc/kiln/device.json "
                        f"has id, asset_prefix and package {got}, "
                        f"device.toml {want}")

    def open_ext4_xz(self, path, tmp):
        img = pathlib.Path(tmp) / f"{self.id}.ext4"
        with subprocess.Popen(["xz", "-dc", str(path)],
                              stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as p, \
                img.open("wb") as f:
            size = 0
            while block := p.stdout.read(1 << 20):
                size += len(block)
                if size > MAX_IMAGE:
                    p.kill()
                    self.refuse(f"{path.name} unpacks to more than "
                                f"{MAX_IMAGE >> 30} GiB")
                f.write(block)
        if p.returncode:
            self.refuse(f"{path.name}: xz can't unpack it")
        with img.open("rb") as f:
            f.seek(1024)
            sb = f.read(1024)
        if sb[56:58] != b"\x53\xef":
            self.refuse(f"{path.name}: no ext4 image inside")
        if int.from_bytes(sb[92:96], "little") & HAS_JOURNAL:
            self.refuse(f"{path.name}: the image has a journal; make it "
                        "with mke2fs -O ^has_journal (docs/devices.md, "
                        "\"Root agent\")")
        return lambda name: self.output("debugfs", "-R", f"cat /{name}",
                                        str(img))

    def open_squashfs(self, path, _tmp):
        tool = "unsquashfs"
        for out in ("output", "output-recovery"):
            host = REPO / "buildroot" / out / "host" / "bin" / tool
            if host.is_file():
                tool = str(host)
                break
        return lambda name: self.output(tool, "-cat", str(path), name)

    @staticmethod
    def output(*cmd):
        r = subprocess.run(cmd, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, check=False)
        return r.stdout.decode(errors="replace")

    def check_vendor(self):
        cmd = [str(REPO / "tools" / "check_vendor_free.sh"), "-q"]
        stock = REPO / "firmware" / f"stock-{self.id}"
        if stock.is_dir():
            # -s replaces the script's own references: named again
            for d in (stock, REPO / "firmware/ff-repo/stock5x",
                      REPO / "firmware/stock-3.1.0/unpacked"):
                if d.is_dir():
                    cmd += ["-s", str(d)]
        else:
            print(f"release_device: note: no firmware/stock-{self.id}/ here: "
                  f"{self.label} is checked for vendor files by names and "
                  "types, not against the printer's stock firmware")
        for rel in [self.update, *self.install]:
            r = subprocess.run([*cmd, str(self.files[rel])], text=True,
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, check=False)
            if r.returncode:
                self.refuse(f"{rel}: check_vendor_free.sh doesn't pass:\n"
                            + r.stdout.strip())

    # --- the release's side --------------------------------------------------

    def allowed(self, update, install):
        """The owner's switches (docs/devices.md, "Status")"""
        if self.status != "experimental":
            return
        if self.id not in update:
            self.refuse(f"{self.name} is experimental: its files are "
                        "published only when the owner decides so "
                        f"(--experimental {self.id})")
        if self.install and self.id not in install:
            self.refuse(f"{self.name} is experimental: its install files "
                        "are the owner's decision of their own "
                        f"(--experimental-install {self.id}): "
                        + ", ".join(self.install))

    def notes(self):
        """The release notes' paragraph, from the profile"""
        who = ", ".join(self.profile["device"]["maintainers"])
        kind = f"{self.status}, " if self.status != "official" else ""
        out = [f"{self.name} ({kind}built by its maintainer, {who}; only "
               "for this printer):",
               f"`{self.update}` is its Kiln OS update. Updates are",
               "off on this printer until its owner turns them on",
               "(`/data/ad5x/os-updates.enable`)."]
        if self.status == "experimental":
            out.append("Experimental: Kiln OS is in bring-up on it, not for "
                       "a printer you rely on.")
        if self.install:
            out.append("Installing: "
                       + ", ".join(f"`{f}`" for f in self.install) + ".")
        more = self.profile["release"].get("notes")
        if more:
            out.append(more)
        out.append(f"Licences and source list: `{self.licences}`.")
        return "\n".join(out) + "\n"

    def readme(self):
        rows = sorted(f"{r['package']} | {r['version']} | {r['licence']} | "
                      f"{where}" for r, where in self.rows)
        return "\n".join([
            f"Kiln OS {self.version}, {self.name}: licences and source code",
            "",
            "Licence texts: licenses/. The list as the maintainer wrote it: "
            "sources.csv.",
            "The source archives (src-...) are in the release \"sources\", "
            "next to this one.",
            f"Kiln OS's own code is this repository at {self.version}.",
            "",
            "PACKAGE | VERSION | LICENCE | SOURCE", *rows]) + "\n"

    def add(self, dist):
        for rel in [self.update, *self.install]:
            shutil.copyfile(self.files[rel], dist / rel)
        top = self.licences.removesuffix(".tar.gz")
        members = {"README.txt": self.readme().encode()}
        for rel, p in self.files.items():
            if rel == "sources.csv" or rel.startswith("licenses/"):
                members[rel] = p.read_bytes()
        # The same bytes for the same folder
        with (dist / self.licences).open("wb") as raw, \
                gzip.GzipFile("", "wb", fileobj=raw, mtime=0) as gz, \
                tarfile.open(fileobj=gz, mode="w") as tar:
            for rel, data in sorted(members.items()):
                info = tarfile.TarInfo(f"{top}/{rel}")
                info.size, info.mode = len(data), 0o644
                tar.addfile(info, io.BytesIO(data))
        src = dist / "sources"
        src.mkdir(exist_ok=True)
        for name, path in self.archives.items():
            shutil.copyfile(path, src / name)


def add_all(devices, dist):
    for d in devices:
        d.add(dist)
    src = dist / "sources"
    (src / "SHA256SUMS").write_text("".join(
        f"{sha256(p)}  {p.name}\n" for p in sorted(src.glob("src-*"))))
    info = dist / "devices"
    info.mkdir()
    (info / "notes.md").write_text("\n".join(d.notes() for d in devices))
    (info / "manifest").write_text("".join(
        "device=" + " ".join([d.id, d.update, *d.install, d.licences]) + "\n"
        for d in devices))


def main(argv):
    ap = argparse.ArgumentParser(usage=__doc__.split("\n\n")[1])
    ap.add_argument("command", choices=("check", "add"))
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--version")
    ap.add_argument("--commit")
    ap.add_argument("--experimental", action="append", default=[])
    ap.add_argument("--experimental-install", action="append", default=[])
    a = ap.parse_args(argv)
    if a.command == "add" and (len(a.folders) < 2 or not a.version
                               or not a.commit):
        ap.error("add: DIST, a DIR, --version and --commit")
    if bool(a.version) != bool(a.commit):
        ap.error("--version and --commit go together")
    dist = pathlib.Path(a.folders.pop(0)) if a.command == "add" else None
    devices = [Device(f) for f in a.folders]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for d in devices:
                d.check(a.version, a.commit, tmp)
                if a.version:
                    d.allowed(a.experimental, a.experimental_install)
                elif d.status == "experimental":
                    print(f"release_device: {d.name} is experimental: the "
                          "release needs the owner's --experimental "
                          f"{d.id}" + (f" --experimental-install {d.id}"
                                       if d.install else ""))
                print(f"release_device: {d.label}: {d.name} {d.version} is "
                      "fine")
        ids = [d.id for d in devices]
        if len(set(ids)) != len(ids):
            raise Refused("two folders for one printer: " + ", ".join(ids))
        for i in a.experimental + a.experimental_install:
            if i not in ids:
                raise Refused(f"--experimental {i}: no folder of that "
                              "printer")
        if dist:
            add_all(devices, dist)
    except Refused as e:
        sys.stderr.write(f"release_device: {e}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
