#!/usr/bin/env python3
"""Check that the printer's screen and the browser offer the same settings.

usage: check_settings_pages.py [-v] [--tree DIR] [--root DIR]

Kiln's own settings are rows that its HelixScreen patches add
(buildroot/patches/*/helixscreen) and rows of the browser's Settings page
(buildroot/package/kiln-system/web/settings/index.html).
tools/settings-pages.txt names each of them and says where it belongs; its
head explains the format. A finding is:

  - a row a patch adds, or one the browser page has, that isn't listed;
  - a listed row that is gone from the patches or from the browser page;
  - a "both" row under another name in the browser, or out of the screen's
    order.

--tree DIR also compares with a patched HelixScreen source (the build's, for
any printer): the names, and the order of the list, as the screen has them.
Rows made in C++ (the plugins themselves) and what a row's choices are can't
be seen here. -v lists what is still missing on one side. Exit status: 0
good, 1 a finding, 2 usage.
"""
import argparse
import fnmatch
import glob
import html
import os
import re
import sys

PATCHES = "buildroot/patches/*/helixscreen/*.patch"
PAGE = "buildroot/package/kiln-system/web/settings/index.html"
LIST = "tools/settings-pages.txt"
KINDS = ("both", "todo", "screen", "helix", "web", "web-todo")
ROW = re.compile(r"<(\w+_row)\b([^>]*)>", re.S)
ATTR = re.compile(r'(\w+)="([^"]*)"')


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def xml_rows(text):
    """[(name, label)] of the named rows with a label, in order"""
    rows = []
    for m in ROW.finditer(re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        a = dict(ATTR.findall(m.group(2)))
        if a.get("name") and a.get("label"):
            rows.append((a["name"], html.unescape(a["label"])))
    return rows


def patch_rows(root):
    """{(page, row): label} the patches leave behind"""
    rows = {}
    files = glob.glob(os.path.join(root, PATCHES))
    # shared/ first, as the build applies them
    files.sort(key=lambda p: ("/shared/" not in p.replace(os.sep, "/"), p))
    for path in files:
        for part in re.split(r"^diff --git ", read(path), flags=re.M)[1:]:
            m = re.search(r"^\+\+\+ b/ui_xml/(\w+)\.xml", part, re.M)
            if not m:
                continue
            body = part[m.end():].splitlines()
            for sign in "-+":
                text = "\n".join(ln[1:] if ln[:1] == sign else ">"
                                 for ln in body)
                for name, label in xml_rows(text):
                    if sign == "-":
                        rows.pop((m.group(1), name), None)
                    else:
                        rows[m.group(1), name] = label
    return rows


def web_rows(text):
    """{page: [label]} of the browser page; a ${...} in a label is a *"""
    lit = r"""("(?:[^"\\]|\\.)*"|`[^`]*`)"""
    clean = lambda s: re.sub(r"\$\{[^}]*\}", "*", s[1:-1])  # noqa: E731
    titles = {k: clean(t) for k, t in re.findall(
        r"^  (\w+): \[" + lit + r", ", text, re.M)}
    draw = re.search(r"^function drawList\(.*?^\}", text, re.M | re.S)
    if not titles or not draw:
        raise SystemExit("check_settings_pages: the page's list isn't found")
    label = re.compile(r"\b(?:row|act)\(\"\w+\", " + lit)
    pages = {"list": [titles[k] for keys in re.findall(
        r"\[([^\]]*)\]\.map\(item\)", draw.group(0))
        for k in re.findall(r'"(\w+)"', keys)]}
    pages["list"] += [clean(s) for s in label.findall(draw.group(0))]
    # rows written out, not made by row() or act()
    plain = re.compile(r'class="row[^`]*?<b>([^<$]+)</b>')
    marks = list(re.finditer(r"^VIEW\.(\w+) = ", text, re.M))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end]
        seen = [clean(s) for s in label.findall(body)] + plain.findall(body)
        pages[m.group(1)] = list(dict.fromkeys(seen))
    return pages


def read_list(path):
    """[(line, screen page, browser page, kind, row, label)]"""
    out, pages = [], None
    for n, ln in enumerate(read(path).splitlines(), 1):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        m = re.fullmatch(r"\[(\S+) > (\S+)\]", ln)
        if m:
            pages = m.groups()
            continue
        m = re.fullmatch(r'(\S+) ([\w*]+)?(?: ?"([^"]*)")?(: .+)?', ln)
        why = m and m.group(1) in ("todo", "screen", "web", "web-todo")
        if not m or not pages or m.group(1) not in KINDS or \
                bool(m.group(4)) != why or \
                bool(m.group(3)) != (m.group(1) in ("helix", "web",
                                                    "web-todo")):
            raise SystemExit("check_settings_pages: %s:%d: can't read: %s"
                             % (LIST, n, ln))
        out.append((n, *pages, *m.groups()[:3]))
    return out


def same(web, screen):
    """A label of the browser page against the screen's: a * fits anything"""
    return web == screen or ("*" in web and fnmatch.fnmatchcase(
        screen, web.replace("[", "[[]")))


def check(root, tree=None):
    """(findings, what is still missing on one side)"""
    bad, todo = [], []
    rows = patch_rows(root)
    web = web_rows(read(os.path.join(root, PAGE)))
    entries = read_list(os.path.join(root, LIST))
    left = {p: list(v) for p, v in web.items()}
    used, order = set(), {}
    for n, spage, wpage, kind, name, label in entries:
        at = "%s:%d: " % (LIST, n)
        if kind in ("both", "todo", "screen"):
            hits = [k for k in rows if k[0] == spage and
                    fnmatch.fnmatchcase(k[1], name)]
            used.update(hits)
            if not hits:
                bad.append(at + "no patch adds %s to %s.xml" % (name, spage))
                continue
            label = rows[hits[0]]
            if kind == "todo":
                todo += ["browser: %s (%s)" % (rows[k], k[1]) for k in hits]
            if kind != "both":
                continue
        found = [w for w in web.get(wpage, []) if same(w, label)]
        if not found:
            bad.append(at + 'the browser page "%s" has no "%s"'
                       % (wpage, label))
            continue
        if found[0] in left[wpage]:
            left[wpage].remove(found[0])
        if kind == "web-todo":
            todo.append("screen: %s > %s" % (wpage, label))
        if kind == "both":
            order.setdefault((spage, wpage), []).append(
                (web[wpage].index(found[0]), label))
    for page, name in sorted(set(rows) - used):
        bad.append('the screen\'s "%s" (%s, %s.xml) isn\'t in %s'
                   % (rows[page, name], name, page, LIST))
    for page, labels in left.items():
        bad += ['the browser\'s "%s" (page "%s") isn\'t in %s'
                % (w, page, LIST) for w in labels]
    for (spage, wpage), seen in order.items():
        for (a, la), (b, lb) in zip(seen, seen[1:]):
            if b < a:
                bad.append('browser page "%s": "%s" comes before "%s", not '
                           "so on the screen (%s)" % (wpage, lb, la, spage))
    if tree:
        bad += check_tree(tree, entries, web)
    return bad, todo


def check_tree(tree, entries, web):
    """The list's order and the browser's names against the patched XML (a
    printer's patch may rename a shared row: Return to ... firmware)"""
    bad, at = [], {}
    for _, spage, wpage, kind, name, _ in entries:
        if kind not in ("both", "helix"):
            continue
        path = os.path.join(tree, "ui_xml", spage + ".xml")
        if spage not in at:
            at[spage] = xml_rows(read(path)) if os.path.exists(path) else []
        names = [r for r, _ in at[spage]]
        if name not in names:
            # another printer's row, or HelixScreen's on another page
            continue
        got = at[spage][names.index(name)][1]
        if not any(same(w, got) for w in web.get(wpage, [])):
            bad.append('the screen calls %s "%s", the browser page "%s" '
                       "doesn't" % (name, got, wpage))
    for spage, xml in at.items():
        names = [r for r, _ in xml]
        mine = [e[4] for e in entries
                if e[1] == spage and e[3] == "both" and e[4] in names]
        if mine != sorted(mine, key=names.index):
            bad.append("%s: %s.xml has them in the order %s"
                       % (LIST, spage, " ".join(sorted(mine,
                                                       key=names.index))))
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-v", action="store_true")
    ap.add_argument("--tree")
    ap.add_argument("--root", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), ".."))
    a = ap.parse_args()
    if a.tree and not os.path.isdir(os.path.join(a.tree, "ui_xml")):
        ap.error("no ui_xml in " + a.tree)
    bad, todo = check(a.root, a.tree)
    for b in bad:
        print("FAIL " + b)
    if a.v:
        for t in todo:
            print("missing in the " + t if t.startswith("browser")
                  else "missing on the " + t)
    print("%d findings, %d settings still on one side only"
          % (len(bad), len(todo)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
