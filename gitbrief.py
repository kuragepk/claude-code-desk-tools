#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""gitbrief -- git の状態を 1 回の呼び出しで短く見る。読むだけ。

  python gitbrief.py [-C パス] [-n 12] [--log 5]   # 枝・master/main との差・変更の件数と一覧・最近のコミット
  python gitbrief.py diff [範囲] [-C パス]         # 変わった行の多いファイル順の短い --stat と合計
  python gitbrief.py repos パス…                    # リポジトリごとに 1 行（枝・未保存の数・差）

書き換える命令は流さない（fetch もしない）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path


def git(cwd, *args, ok=(0,)) -> str | None:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout if r.returncode in ok else None


def cut(s: str, w: int) -> str:
    return s if len(s) <= w else s[: w - 1] + "…"


def base_branch(cwd, cur: str) -> str | None:
    for b in ("master", "main"):
        if b != cur and git(cwd, "rev-parse", "--verify", "-q", b) is not None:
            return b
    return None


def ahead_behind(cwd, a: str, b: str) -> str:
    out = git(cwd, "rev-list", "--left-right", "--count", f"{a}...{b}")
    if not out:
        return ""
    l, r = out.split()
    return f"+{l}/-{r}"


def status_rows(cwd):
    out = git(cwd, "status", "--porcelain=v1") or ""  # 追跡外のフォルダは 1 行にまとまる
    rows = []
    for line in out.splitlines():
        if len(line) > 3:
            rows.append((line[:2], line[3:]))
    return rows


def head_line(cwd) -> str:
    cur = (git(cwd, "branch", "--show-current") or "").strip() or "(枝なし)"
    h = (git(cwd, "rev-parse", "--short", "HEAD") or "?").strip()
    parts = [f"枝 {cur} @ {h}"]
    base = base_branch(cwd, cur)
    if base:
        parts.append(f"{base} と {ahead_behind(cwd, 'HEAD', base)}")
    up = git(cwd, "rev-parse", "--abbrev-ref", "@{u}")
    if up:
        parts.append(f"{up.strip()} と {ahead_behind(cwd, 'HEAD', '@{u}')}")
    return "・".join(parts)


def cmd_brief(a) -> int:
    cwd = a.C
    if git(cwd, "rev-parse", "--git-dir") is None:
        print(f"{cwd}: git のリポジトリではない")
        return 1
    print(head_line(cwd))
    rows = status_rows(cwd)
    if rows:
        kinds = Counter("??" if x == "??" else x.strip()[:1] for x, _ in rows)
        print("未保存 " + str(len(rows)) + " 件（" + "・".join(f"{k} {v}" for k, v in kinds.most_common()) + "）")
        tracked = [r for r in rows if r[0] != "??"]
        untracked = [r for r in rows if r[0] == "??"]
        shown = (tracked + untracked)[: a.n]
        for x, p in shown:
            print(f"  {x} {cut(p, a.width)}")
        if len(rows) > len(shown):
            print(f"  …ほか {len(rows) - len(shown)} 件（-n で増やす）")
    else:
        print("未保存なし")
    if a.log:
        out = git(cwd, "log", f"-{a.log}", "--format=%h %ad %s", "--date=format:%m-%d %H:%M") or ""
        for l in out.splitlines():
            print("  " + cut(l, a.width))
    return 0


def cmd_diff(a) -> int:
    args = ["diff", "--numstat"] + ([a.range] if a.range else [])
    out = git(a.C, *args)
    if out is None:
        print("diff が取れない（範囲を確かめる）")
        return 1
    rows = []
    for l in out.splitlines():
        p = l.split("\t")
        if len(p) == 3:
            ad = int(p[0]) if p[0].isdigit() else 0
            de = int(p[1]) if p[1].isdigit() else 0
            rows.append((ad + de, ad, de, p[2], p[0] == "-"))
    if not rows:
        print("差分なし")
        return 0
    rows.sort(key=lambda r: -r[0])
    for tot, ad, de, path, binary in rows[: a.n]:
        print(f"  {'bin' if binary else f'+{ad} -{de}':>12}  {cut(path, a.width)}")
    if len(rows) > a.n:
        print(f"  …ほか {len(rows) - a.n} ファイル")
    print(f"{len(rows)} ファイル・+{sum(r[1] for r in rows)} -{sum(r[2] for r in rows)} 行"
          + (f"（{a.range}）" if a.range else "（作業中の変更）"))
    return 0


def cmd_repos(a) -> int:
    for p in a.paths:
        path = Path(p)
        if git(path, "rev-parse", "--git-dir") is None:
            print(f"{p}: git ではない")
            continue
        rows = status_rows(path)
        print(f"{cut(p, 50):50}  {head_line(path)}・未保存 {len(rows)}")
    return 0


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("-C", default=".", help="リポジトリのパス")
    ap.add_argument("-n", type=int, default=10, help="出す件数")
    ap.add_argument("--width", type=int, default=110)
    if argv and argv[0] == "diff":
        ap.add_argument("range", nargs="?")
        a = ap.parse_args(argv[1:])
        return cmd_diff(a)
    if argv and argv[0] == "repos":
        ap.add_argument("paths", nargs="+")
        a = ap.parse_args(argv[1:])
        return cmd_repos(a)
    ap.add_argument("--log", type=int, default=5, help="最近のコミットの数（0 で出さない）")
    a = ap.parse_args(argv)
    return cmd_brief(a)


if __name__ == "__main__":
    sys.exit(main())
