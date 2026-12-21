#!/usr/bin/env python3
# SAVE_CONFIG waits for queued moves before it reads and writes the config
# (buildroot/patches/shared/klipper/0015): Klipper at klipper.mk's revision
# from firmware/builds/klipper-mainline with the shared patches, its
# configfile.py against fakes. Without that checkout: skipped.
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
REPO = os.path.join(ROOT, 'firmware', 'builds', 'klipper-mainline')
PATCHES = os.path.join(ROOT, 'buildroot', 'patches', 'shared', 'klipper')

FAILED = []


def check(name, ok):
    print("%s %s" % ("ok  " if ok else "FAIL", name))
    if not ok:
        FAILED.append(name)


def klipper_rev():
    with open(os.path.join(ROOT, 'buildroot', 'package', 'klipper',
                           'klipper.mk')) as f:
        m = re.search(r'^KLIPPER_VERSION\s*=\s*(\S+)', f.read(), re.M)
    return m.group(1)


def patched_configfile(tmp):
    """klippy/configfile.py with the shared patches, as a module."""
    arch = subprocess.run(['git', '-C', REPO, 'archive', klipper_rev(),
                           'klippy'], check=True, capture_output=True).stdout
    subprocess.run(['tar', '-x', '-C', tmp], input=arch, check=True)
    for p in sorted(os.listdir(PATCHES)):
        if p.endswith('.patch'):
            with open(os.path.join(PATCHES, p), 'rb') as f:
                subprocess.run(['patch', '-s', '-p1', '-d', tmp,
                                '--no-backup-if-mismatch'], stdin=f,
                               check=True)
    path = os.path.join(tmp, 'klippy', 'configfile.py')
    spec = importlib.util.spec_from_file_location('configfile_patched', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stop(Exception):
    pass


class Toolhead:
    def __init__(self, log):
        self.log = log

    def wait_moves(self):
        self.log.append('wait_moves')


class Printer:
    def __init__(self, log, toolhead=True):
        self.objs = {'toolhead': Toolhead(log)} if toolhead else {}

    def lookup_object(self, name, default=None):
        return self.objs.get(name, default)


class FileConfig:
    def __init__(self, sections):
        self._s = sections

    def sections(self):
        return self._s


def run(mod, sections, toolhead=True):
    """cmd_SAVE_CONFIG up to its first look at the config: the order of
    the toolhead wait and the config read."""
    log = []
    asave = object.__new__(mod.ConfigAutoSave)
    asave.printer = Printer(log, toolhead)
    asave.fileconfig = FileConfig(sections)
    orig = mod.ConfigFileReader.build_config_string

    def build(self, fileconfig):
        log.append('build_config_string')
        raise Stop()
    mod.ConfigFileReader.build_config_string = build
    try:
        asave.cmd_SAVE_CONFIG(None)
        log.append('returned')
    except Stop:
        pass
    finally:
        mod.ConfigFileReader.build_config_string = orig
    return log


def main():
    if not os.path.isdir(os.path.join(REPO, '.git')) and not os.path.isfile(
            os.path.join(REPO, '.git')):
        print("skipped: no %s checkout" % os.path.relpath(REPO, ROOT))
        return 0
    tmp = tempfile.mkdtemp(prefix='kiln-save-config-')
    try:
        mod = patched_configfile(tmp)
        check("SAVE_CONFIG waits for the queued moves before it builds and "
              "writes the config",
              run(mod, ['bed_mesh default']) ==
              ['wait_moves', 'build_config_string'])
        check("nothing to save: returns without waiting",
              run(mod, []) == ['returned'])
        check("no toolhead (a config without kinematics): no wait, no error",
              run(mod, ['bed_mesh default'], toolhead=False) ==
              ['build_config_string'])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("all passed" if not FAILED else "%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
