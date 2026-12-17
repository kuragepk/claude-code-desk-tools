#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Close up spaces between Japanese and half-width text inside string literals of code or JSON.

For projects whose style is no space between Japanese and Latin letters or digits. textlint can do this for
Markdown (textlint-rule-ja-space-between-half-and-full-width, "space": "never"); this does the same kind of
thing for string values in source files, which textlint does not parse. It picks lines by a regular expression
and rewrites only the quoted value at the end of each. It also closes the space between a placeholder and
Japanese, so {n} reads like the number it stands for ("{n} 小節" -> "{n}小節").

  python ja_spacing_strings.py FILE --line-regex '^\\s+"ja": "' [--from N --to M] [--check]

Left alone: spaces next to Japanese punctuation, text in `backquotes`, and escapes such as \\n.
One value per line, at the end of the line. Exit 1 with --check when something would change.
Standard library only.
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

JA = r"[぀-ヿ㐀-鿿！-｠、。「」『』・ー]"
JA_LETTER = r"[ぁ-ゖァ-ヺー々㐀-䶿一-鿿豈-﫿]"  # no punctuation
VALUE = re.compile(r"""(?P<q>["'])(?P<v>(?:\\.|(?!(?P=q)).)*)(?P=q)(?P<tail>,?\s*)$""")
KEEP = re.compile(r"(`[^`]*`|\\(?:u[0-9A-Fa-f]{4}|x[0-9A-Fa-f]{2}|.))")


def close_spaces(v: str) -> str:
    parts = KEEP.split(v)  # odd items are code spans and escapes
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"(?<=%s) +(?=[A-Za-z0-9])" % JA_LETTER, "", parts[i])
        parts[i] = re.sub(r"(?<=[A-Za-z0-9]) +(?=%s)" % JA_LETTER, "", parts[i])
    return "".join(parts)


def close_placeholders(v: str) -> str:
    v = re.sub(r"\} +(?=%s)" % JA, "}", v)
    return re.sub(r"(%s) +(?=\{)" % JA, r"\1", v)


def process(text: str, line_regex: str, lo: int = 1, hi: int = 10**9) -> tuple[str, int]:
    sel = re.compile(line_regex)
    lines = text.split("\n")
    changed = 0
    for i, line in enumerate(lines, start=1):
        if not (lo <= i <= hi and sel.search(line)):
            continue
        m = VALUE.search(line)
        if not m or not re.search(JA, m.group("v")):
            continue
        new = close_placeholders(close_spaces(m.group("v")))
        if new != m.group("v"):
            lines[i - 1] = line[: m.start("v")] + new + line[m.end("v"):]
            changed += 1
    return "\n".join(lines), changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file", type=pathlib.Path)
    ap.add_argument("--line-regex", required=True)
    ap.add_argument("--from", dest="lo", type=int, default=1)
    ap.add_argument("--to", dest="hi", type=int, default=10**9)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    raw = a.file.read_bytes().decode("utf-8")
    new, changed = process(raw, a.line_regex, a.lo, a.hi)
    print(f"ja_spacing_strings: {a.file.name}: {changed} value(s) {'would change' if a.check else 'changed'}")
    if a.check:
        return 1 if changed else 0
    if changed:
        a.file.write_bytes(new.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
