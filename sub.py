#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""sub -- ファイルの決まった文字列を置き換える。回数が合わなければ何も書かない。

決まり:
  - 既定は「ちょうど 1 回」。0 回や 2 回以上なら、どの行にあったかを出して止まる（全部書かない）。
    回数は x2・all で指定する。
  - ファイルが CRLF なら、指定の改行も CRLF に合わせる。BOM は残す。書き込みは一時ファイルから置き換え。
  - 出力は 1 ファイル 1 行。差分を見たいときは --diff。

使い方（ヒアドキュメント。@@ で始まる行が区切り。中身はそのまま、引用符の逃がしは要らない）:

  python sub.py <<'EOF'
  @@file src/foo.py
  @@old
  def a():
      return 1
  @@new
  def a():
      return 2
  @@old x2            # ちょうど 2 回。all は 1 回以上すべて、re は正規表現（re x2 / re all も可）
  foo
  @@new
  bar
  @@file docs/b.md
  @@old
  古い文
  @@new
  新しい文
  EOF

  python sub.py FILE "古い" "新しい" [--count 2 | --all]   # 1 行で済むとき
  --dry   書かずに結果だけ   --diff  変わった行を出す
"""
from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Edit:
    old: str
    new: str = ""
    count: int | None = 1  # None は all
    regex: bool = False
    line: int = 0  # 指定の何行目か（エラーの案内用）


@dataclass
class FileSpec:
    path: str
    edits: list[Edit] = field(default_factory=list)


class SpecError(Exception):
    pass


_OLD = re.compile(r"^@@old(?:\s+(.*))?$")


def _parse_opts(s: str | None, lineno: int) -> tuple[int | None, bool]:
    count: int | None = 1
    regex = False
    for tok in (s or "").split():
        if tok.startswith("#"):
            break
        if tok == "all":
            count = None
        elif tok == "re":
            regex = True
        elif re.fullmatch(r"x\d+", tok):
            count = int(tok[1:])
        else:
            raise SpecError(f"{lineno} 行め: @@old の指定 {tok!r} が分からない（x2・all・re）")
    return count, regex


def parse_spec(text: str) -> list[FileSpec]:
    files: list[FileSpec] = []
    cur_file: FileSpec | None = None
    cur: Edit | None = None
    mode = None  # "old" | "new"
    buf: list[str] = []

    def flush():
        nonlocal buf
        if cur is None or mode is None:
            if any(x.strip() for x in buf):
                raise SpecError("@@old の前に中身がある")
            buf = []
            return
        val = "\n".join(buf)
        if mode == "old":
            cur.old = val
        else:
            cur.new = val
        buf = []

    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for i, raw in enumerate(lines, 1):
        line = raw.rstrip("\r")
        if line.startswith("@@file"):
            flush()
            p = line[len("@@file"):].strip()
            if not p:
                raise SpecError(f"{i} 行め: @@file にパスが無い")
            cur_file = FileSpec(p)
            files.append(cur_file)
            cur, mode = None, None
            continue
        m = _OLD.match(line)
        if m:
            flush()
            if cur_file is None:
                raise SpecError(f"{i} 行め: @@old の前に @@file が無い")
            count, regex = _parse_opts(m.group(1), i)
            cur = Edit(old="", count=count, regex=regex, line=i)
            cur_file.edits.append(cur)
            mode = "old"
            continue
        if line.strip() == "@@new":
            if mode != "old":
                raise SpecError(f"{i} 行め: @@new の前に @@old が無い")
            flush()
            mode = "new"
            continue
        if line.strip() == "@@end":
            flush()
            mode = None
            continue
        buf.append(line)
    flush()
    for f in files:
        for e in f.edits:
            if e.old == "":
                raise SpecError(f"{f.path} の {e.line} 行めの @@old が空")
    return files


def _line_of(s: str, idx: int) -> int:
    return s.count("\n", 0, idx) + 1


def apply_edits(text: str, edits: list[Edit], crlf: bool) -> tuple[str, list[str]]:
    """置き換えた本文と、各指定の結果の短い文を返す。合わなければ SpecError。"""
    notes = []
    for e in edits:
        old, new = e.old, e.new
        if crlf and not e.regex:
            old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
        if e.regex:
            pat = re.compile(old, re.M)
            hits = [m.start() for m in pat.finditer(text)]
        else:
            hits, start = [], 0
            while True:
                k = text.find(old, start)
                if k < 0:
                    break
                hits.append(k)
                start = k + max(1, len(old))
        n = len(hits)
        want = e.count
        ok = n >= 1 if want is None else n == want
        if not ok:
            where = ", ".join(str(_line_of(text, h)) for h in hits[:8])
            head = old.strip().split("\n")[0][:60]
            exp = "1 回以上" if want is None else f"{want} 回"
            msg = f"{e.line} 行めの指定「{head}」: {exp}のはずが {n} 回"
            if where:
                msg += f"（{where} 行め）"
            raise SpecError(msg)
        if e.regex:
            text = pat.sub(new, text)
        else:
            text = text.replace(old, new)
        notes.append(f"{n}")
    return text, notes


def process(files: list[FileSpec], dry: bool, show_diff: bool, base: Path) -> int:
    planned = []
    for f in files:
        p = (base / f.path) if not os.path.isabs(f.path) else Path(f.path)
        if not p.is_file():
            raise SpecError(f"{f.path}: ファイルが無い")
        raw = p.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        try:
            text = raw[3 if bom else 0:].decode("utf-8")
        except UnicodeDecodeError:
            raise SpecError(f"{f.path}: UTF-8 で読めない")
        crlf = "\r\n" in text
        try:
            new_text, notes = apply_edits(text, f.edits, crlf)
        except SpecError as ex:
            raise SpecError(f"{f.path}: {ex}")
        planned.append((p, f, text, new_text, bom, notes))
    # 全部の照合が通ってから書く
    for p, f, old_t, new_t, bom, notes in planned:
        a, b = old_t.splitlines(), new_t.splitlines()
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        plus = minus = 0
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != "equal":
                minus += i2 - i1
                plus += j2 - j1
        state = "書かない（--dry）" if dry else ("変化なし" if old_t == new_t else "ok")
        print(f"{f.path}: {len(f.edits)} 件 {state}（回数 {'/'.join(notes)}、+{plus} -{minus} 行）")
        if show_diff:
            for d in difflib.unified_diff(a, b, lineterm="", n=1):
                if d.startswith(("---", "+++")):
                    continue
                print("  " + d[:200])
        if not dry and old_t != new_t:
            data = new_t.encode("utf-8")
            if bom:
                data = b"\xef\xbb\xbf" + data
            fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".sub_", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, p)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
    return 0


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("args", nargs="*", help="FILE OLD NEW（無ければ標準入力の指定を読む）")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--re", action="store_true", help="1 行の形で正規表現を使う")
    ap.add_argument("--spec", type=Path, help="指定をファイルから読む")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--diff", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.args:
            if len(a.args) != 3:
                raise SpecError("1 行の形は FILE OLD NEW の 3 つ")
            files = [FileSpec(a.args[0], [Edit(a.args[1], a.args[2], None if a.all else a.count, a.re)])]
        else:
            if a.spec:
                text = a.spec.read_text(encoding="utf-8")
            else:
                if sys.stdin.isatty():
                    ap.print_help()
                    return 2
                text = sys.stdin.buffer.read().decode("utf-8")
            files = parse_spec(text)
            if not files:
                raise SpecError("@@file が 1 つも無い")
        return process(files, a.dry, a.diff, Path.cwd())
    except SpecError as ex:
        print(f"止めた（何も書いていない）: {ex}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
