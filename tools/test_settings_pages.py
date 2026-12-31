#!/usr/bin/env python3
"""The screen and the browser offer the same Kiln settings.

Runs tools/check_settings_pages.py on this repo, then on copies with one
thing changed, to see that it notices.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import check_settings_pages as csp  # noqa: E402

PATCH = "buildroot/patches/shared/helixscreen/9999-new.patch"
NEW = """diff --git a/ui_xml/settings_system_overlay.xml b/ui_xml/x
--- a/ui_xml/settings_system_overlay.xml
+++ b/ui_xml/settings_system_overlay.xml
@@ -1,1 +1,3 @@
 <x>
+      <setting_toggle_row name="row_new"
+                          label="New &amp; shiny" icon="tune"/>
"""


class SettingsPages(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        for sub in os.listdir(os.path.join(ROOT, "buildroot/patches")):
            src = os.path.join(ROOT, "buildroot/patches", sub, "helixscreen")
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(
                    self.d, "buildroot/patches", sub, "helixscreen"))
        for f in (csp.PAGE, csp.LIST):
            os.makedirs(os.path.join(self.d, os.path.dirname(f)),
                        exist_ok=True)
            shutil.copy(os.path.join(ROOT, f), os.path.join(self.d, f))

    def edit(self, path, old, new):
        p = os.path.join(self.d, path)
        text = csp.read(p)
        self.assertIn(old, text)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    def one(self, *words):
        bad = csp.check(self.d)[0]
        self.assertEqual(len(bad), 1, bad)
        for w in words:
            self.assertIn(w, bad[0])

    def test_repo(self):
        r = subprocess.run([sys.executable, os.path.join(
            HERE, "check_settings_pages.py")], capture_output=True,
            text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_new_on_the_screen(self):
        with open(os.path.join(self.d, PATCH), "w", encoding="utf-8") as f:
            f.write(NEW)
        self.one("New & shiny", "row_new", "isn't in")

    def test_new_in_the_browser(self):
        self.edit(csp.PAGE, 'act("restart", "Reboot"',
                  'act("info", "Extra", "", "x") + act("restart", "Reboot"')
        self.one("Extra", "isn't in")

    def test_new_page_in_the_browser(self):
        self.edit(csp.PAGE, '"nozzle", "camera"',
                  '"nozzle", "screen", "camera"')
        self.edit(csp.PAGE, '["updates", "system", "screen"]',
                  '["updates", "system"]')
        self.assertEqual(csp.check(self.d)[0], [])
        self.edit(csp.PAGE, "  screen: [", '  extra: ["Extra", "x", 1],\n'
                  "  screen: [")
        self.edit(csp.PAGE, '["updates", "system"]',
                  '["updates", "extra", "system"]')
        self.one("Extra", 'page "list"')

    def test_other_name(self):
        self.edit(csp.PAGE, '"Log detail", "Short', '"Logs", "Short')
        bad = csp.check(self.d)[0]
        self.assertEqual(len(bad), 2, bad)

    def test_other_order(self):
        self.edit(csp.PAGE, '"setup", "nozzle"', '"nozzle", "setup"')
        self.one("Nozzle Size", "comes before", "Run Setup Wizard")

    def test_gone_from_the_browser(self):
        self.edit(csp.PAGE, ', "plugins"].map', "].map")
        self.one('has no "Plugins"')

    def test_tree(self):
        os.makedirs(self.d + "/t/ui_xml")
        xml = self.d + "/t/ui_xml/settings_panel.xml"
        row = '<setting_action_row name="%s" label="%s"/>\n'
        with open(xml, "w", encoding="utf-8") as f:
            f.write(row % ("row_ad5x_nozzle", "Nozzle Size") +
                    row % ("row_ad5x_setup", "Set Up"))
        bad = csp.check(self.d, self.d + "/t")[0]
        self.assertEqual(len(bad), 2, bad)
        self.assertIn('"Set Up"', bad[0])
        self.assertIn("order", bad[1])


if __name__ == "__main__":
    unittest.main()
