# SPDX-License-Identifier: Apache-2.0
"""Rewrite wikilinks in a folder of Markdown notes to [[file_stem|shown_text]] so Obsidian resolves them.

  python memory_links.py FOLDER [--apply] [--missing]

Made for Claude Code memory folders, where a link names the note's `name:` and not its file. Dry run by default;
--apply writes. --missing lists links that lead nowhere. Only plain [[x]] links outside inline code change.
"""
import collections
import os
import pathlib
import re
import sys

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
if not ARGS:
    sys.exit(__doc__)
MEM = pathlib.Path(ARGS[0])
APPLY = "--apply" in sys.argv
LINK = re.compile(r"(?<!`)\[\[([^\]|#\n]+)\]\](?!`)")

files = sorted(MEM.glob("*.md"))
stems = {p.stem for p in files}
slug = {}
for p in files:
    m = re.search(r"^name:\s*(\S+)", p.read_text(encoding="utf-8")[:500], re.M)
    if m:
        slug.setdefault(m.group(1), p.stem)

count = collections.Counter()
missing = collections.Counter()
changed_files = 0


def norm(t):
    """'Background-First Operating Model' and 'x.md' name the same file as background_first_operating_model and x."""
    return re.sub(r"[^0-9a-z]+", "_", re.sub(r"\.md$", "", t).lower()).strip("_")


by_norm = {norm(s): s for s in stems}


def target(t):
    if t in stems:
        return None
    if t in slug and slug[t] in stems:
        return slug[t]
    alt = t.replace("-", "_")
    if alt in stems:
        return alt
    n = norm(t)
    for name in (n, "feedback_" + n):
        if name in by_norm:
            return by_norm[name]
    return None


for p in files:
    raw = p.read_bytes()
    text = raw.decode("utf-8")
    src = p.name

    def sub(m):
        t = m.group(1).strip()
        if t in stems:
            count["ok"] += 1
            return m.group(0)
        new = target(t)
        if new is None:
            count["missing"] += 1
            missing[f"{src}\t{t}"] += 1
            return m.group(0)
        count["rewritten"] += 1
        return f"[[{new}|{t}]]"

    out = LINK.sub(sub, text)
    if out != text:
        changed_files += 1
        if APPLY:
            tmp = p.with_suffix(".md.linkfix")
            tmp.write_bytes(out.encode("utf-8"))
            os.replace(tmp, p)

print(dict(count), "files changed:", changed_files, "apply:", APPLY)
if "--missing" in sys.argv:
    for k, v in sorted(missing.items()):
        print(v, k)
