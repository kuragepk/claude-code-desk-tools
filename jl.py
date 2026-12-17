#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""jl -- JSONL と JSON を、要る行・要る項目だけ短く読む。

  python jl.py runs.jsonl                        # 件数・項目名・末尾 5 行
  python jl.py F.jsonl --tail 10 -f ts,status,a.b # 項目を選ぶ（a.b で入れ子）
  python jl.py F.jsonl -w status=failed -w 'repo~foo'  # 絞る（= 一致、!= 不一致、~ 正規表現、> < 数や文字の比べ）
  python jl.py F.jsonl --since 6h                # 時刻の項目（ts・timestamp・time・at など）で絞る。6h・3d・2026-01-31
  python jl.py F.jsonl --count status            # 値ごとの件数
  python jl.py F.json -p windows.1w.calls        # JSON の一部（キーの並び、数字は配列の位置）
  python jl.py F.json --keys [-p a.b]            # 下のキーと型の一覧

出力は 1 件 1 行で --width 文字まで。壊れた行は数えて飛ばす。読むだけ。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

TIME_KEYS = ("ts", "timestamp", "time", "at", "created_at", "date", "started")


def get(obj, path: str):
    cur = obj
    for part in path.split(".") if path else []:
        if isinstance(cur, list) and re.fullmatch(r"-?\d+", part):
            i = int(part)
            if -len(cur) <= i < len(cur):
                cur = cur[i]
            else:
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def short(v, width: int) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    s = s.replace("\n", "⏎")
    return s if len(s) <= width else s[: width - 1] + "…"


_COND = re.compile(r"^([\w.\-]+)\s*(!=|=|~|>=|<=|>|<)\s*(.*)$")


def make_filter(expr: str):
    m = _COND.match(expr)
    if not m:
        raise SystemExit(f"絞り方 {expr!r} が分からない（k=v・k!=v・k~re・k>v）")
    k, op, v = m.groups()

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    def f(row):
        x = get(row, k)
        xs = "" if x is None else (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))
        if op == "=":
            return xs == v
        if op == "!=":
            return xs != v
        if op == "~":
            return re.search(v, xs, re.I) is not None
        a, b = num(x), num(v)
        if a is None or b is None:
            a, b = xs, v
        return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]

    return f


def parse_since(s: str) -> datetime:
    m = re.fullmatch(r"(\d+)([mhd])", s)
    now = datetime.now(timezone.utc)
    if m:
        n, u = int(m.group(1)), m.group(2)
        return now - {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[u]
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.astimezone()  # 時差の指定が無ければ、この PC の時刻


def row_time(row):
    if not isinstance(row, dict):
        return None
    for k in TIME_KEYS:
        v = row.get(k)
        if isinstance(v, (int, float)) and v > 1e9:
            return datetime.fromtimestamp(v / (1000 if v > 1e12 else 1), timezone.utc)
        if isinstance(v, str):
            try:
                d = datetime.fromisoformat(v.replace("Z", "+00:00"))
                return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def read_rows(p: Path):
    rows, bad = [], 0
    with p.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    return rows, bad


def fmt_row(row, fields, width):
    if fields:
        parts = [f"{f}={short(get(row, f), max(20, width // max(1, len(fields))))}" for f in fields]
        return short(" ".join(parts), width)
    return short(row, width)


def keys_of(obj, width):
    if isinstance(obj, dict):
        for k, v in obj.items():
            t = type(v).__name__
            extra = f"[{len(v)}]" if isinstance(v, (list, dict)) else short(v, 60)
            print(f"  {k}: {t} {extra}"[:width])
    elif isinstance(obj, list):
        print(f"  配列 {len(obj)} 件。先頭の型 {type(obj[0]).__name__ if obj else '-'}")
        if obj and isinstance(obj[0], dict):
            c = Counter(k for o in obj if isinstance(o, dict) for k in o)
            print("  項目（出る件数）: " + ", ".join(f"{k}({n})" for k, n in c.most_common(30)))
    else:
        print("  " + short(obj, width))


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("file", type=Path)
    ap.add_argument("-f", "--fields", help="a,b.c")
    ap.add_argument("-w", "--where", action="append", default=[])
    ap.add_argument("--since")
    ap.add_argument("--tail", type=int)
    ap.add_argument("--head", type=int)
    ap.add_argument("--count", help="値ごとに数える項目")
    ap.add_argument("-p", "--path", default="", help="JSON の一部")
    ap.add_argument("--keys", action="store_true")
    ap.add_argument("--width", type=int, default=200)
    a = ap.parse_args(argv)
    p = a.file
    if not p.is_file():
        print(f"{p}: ファイルが無い")
        return 1
    fields = [x.strip() for x in a.fields.split(",")] if a.fields else []

    is_jsonl = p.suffix == ".jsonl" or p.suffix == ".ndjson"
    if not is_jsonl:
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            is_jsonl = True  # 拡張子が .json でも 1 行 1 件のことがある
    if not is_jsonl:
        node = get(data, a.path)
        if a.keys or (isinstance(node, (dict, list)) and not (fields or a.where or a.count or a.tail or a.head)
                      and len(json.dumps(node, ensure_ascii=False)) > a.width * 8):
            print(f"{p.name}{(' › ' + a.path) if a.path else ''}")
            keys_of(node, a.width)
            return 0
        if isinstance(node, list) and (fields or a.where or a.count or a.tail or a.head):
            rows, bad = node, 0
        else:
            print(json.dumps(node, ensure_ascii=False, indent=1)[: a.width * 40])
            return 0
    else:
        rows, bad = read_rows(p)

    total = len(rows)
    for w in a.where:
        f = make_filter(w)
        rows = [r for r in rows if f(r)]
    if a.since:
        t0 = parse_since(a.since)
        rows = [r for r in rows if (t := row_time(r)) is not None and t >= t0]
    if a.keys:
        keys_of(rows, a.width)
        return 0
    if a.count:
        c = Counter(short(get(r, a.count), 80) for r in rows)
        for v, n in c.most_common(40):
            print(f"{n:>6}  {v}")
        print(f"計 {len(rows)} 件（全 {total} 件、読めない行 {bad}）")
        return 0
    explicit = a.tail or a.head or fields or a.where or a.since
    if a.head:
        sel = rows[: a.head]
    else:
        sel = rows[-(a.tail or 5):]
    if not explicit:
        c = Counter(k for r in rows if isinstance(r, dict) for k in r)
        print(f"{p.name}: {total} 件（読めない行 {bad}）。項目: " + ", ".join(k for k, _ in c.most_common(25)))
    for r in sel:
        print(fmt_row(r, fields, a.width))
    if explicit:
        print(f"（{len(sel)} / 該当 {len(rows)} / 全 {total} 件、読めない行 {bad}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
