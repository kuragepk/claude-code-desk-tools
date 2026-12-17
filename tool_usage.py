#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""会話の記録から、道具とスクリプトの使われ方を期間ごとに数える。

読むもの: ~/.claude/projects/**/*.jsonl（サブエージェントの記録も含む）。読むだけで書き換えない。
数えるもの:
  - 道具の名前（Bash・Read・Grep など）ごとの回数
  - Bash の命令を「型」に丸めたもの（引用・数字を伏せる）ごとの回数
  - 返ってきた結果の文字数（トークンの目安。1 トークン ≒ 3 文字として概算）
  - 同じ会話の中で続けて出た Bash の型の並び（2 つ組・3 つ組）
出力: 既定は Markdown の表。--json で JSON。結果の本文は出さないが、読んだファイルのパスとスクリプトの名前は出る。
人に見せる前に確かめること。

使い方:
  python tool_usage.py                 # 1w/1m/2m/3m の表
  python tool_usage.py --top 40 --json > out.json
  python tool_usage.py --kind script   # bin/・tools/・scripts/ のスクリプトだけ
  python tool_usage.py --save          # 直近 1 週の集計を logs/tool_usage/YYYY-MM-DD.json に残す（--save-dir で変える）
  python tool_usage.py --trend         # 残した週の集計を並べて、型ごとの回数の推移を出す
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

WINDOWS = [("1w", 7), ("1m", 30), ("2m", 60), ("3m", 90)]
CHARS_PER_TOKEN = 3.0

_QUOTED = re.compile(r"""("([^"\\]|\\.)*"|'[^']*')""")
_NUM = re.compile(r"\b\d+\b")
_SCRIPT = re.compile(r"(?:^|[\s/\\])((?:bin|tools|scripts)/[\w./-]+\.(?:py|sh|ps1|mjs|js))")
_HEREDOC = re.compile(r"<<-?\s*'?(\w+)'?.*", re.S)
_SPLIT = re.compile(r"\s*(?:&&|\|\||;|\n)\s*")


def _home_projects() -> Path:
    return Path(os.path.expanduser("~")) / ".claude" / "projects"


def norm_segment(seg: str) -> str:
    """命令 1 つを型に丸める。先頭の語と、スクリプトならその名前と最初の下位命令だけ残す。"""
    seg = seg.strip()
    if not seg:
        return ""
    seg = re.sub(r"^(?:\w+=\S+\s+)+", "", seg)  # 先頭の環境変数
    seg = seg.split("|")[0].strip()
    m = _SCRIPT.search(seg)
    words = seg.split()
    if not words:
        return ""
    head = os.path.basename(words[0]).lower()
    if head in ("cd", "export", "set", "true", ":"):
        return ""
    if m:
        script = m.group(1).replace("\\", "/")
        rest = seg[m.end():].split()
        sub = rest[0] if rest and re.fullmatch(r"[a-z][\w-]*", rest[0]) else ""
        return f"{script} {sub}".strip()
    if head in ("python", "python3", "py", "node", "bash", "sh", "pwsh", "powershell", "powershell.exe"):
        if "<<HEREDOC" in seg or (len(words) > 1 and words[1] == "-"):
            return f"{head} (heredoc)"
        if len(words) > 1 and words[1] in ("-c", "-Command", "-I", "-X", "-NoProfile"):
            return f"{head} -c (inline)"
        if len(words) > 1:
            return f"{head} {os.path.basename(words[1])}"
    if head == "git" and len(words) > 1:
        i = 1
        while i < len(words) - 1 and words[i] in ("-C", "-c"):
            i += 2
        return f"git {words[i]}"
    if head in ("gh", "npm", "pnpm", "npx", "ollama", "docker", "wsl", "winget", "pip", "uv") and len(words) > 1:
        return f"{head} {words[1]}"
    return head


_HEREDOC_BODY = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?([^\n]*)\n.*?\n\s*\1\s*(?=\n|$)", re.S)


def bash_types(cmd: str) -> list[str]:
    cmd = _HEREDOC_BODY.sub(lambda m: "<<HEREDOC" + m.group(2), cmd)
    cmd = _QUOTED.sub("Q", cmd)
    cmd = _NUM.sub("N", cmd)
    out = []
    for seg in _SPLIT.split(cmd):
        t = norm_segment(seg)
        if t:
            out.append(t)
    return out


_READERS = ("sed", "cat", "head", "tail", "grep", "rg", "wc")


def read_targets(cmd: str) -> list[str]:
    """sed・cat などで読んだファイルのパス（今のフォルダの中なら、そこからの相対）。"""
    cmd = _HEREDOC_BODY.sub("", cmd)
    cmd = _QUOTED.sub(" ", cmd)
    out = []
    for seg in _SPLIT.split(cmd):
        for part in seg.split("|")[:1]:
            w = part.split()
            if not w or os.path.basename(w[0]) not in _READERS:
                continue
            for x in w[1:]:
                if x.startswith("-") or "." not in x or x.startswith(">"):
                    continue
                out.append(short_path(x))
    return out


def short_path(p: str) -> str:
    p = p.replace("\\", "/")
    here = Path.cwd().as_posix().rstrip("/") + "/"
    if p.lower().startswith(here.lower()):
        return p[len(here):]
    if "/.claude/" in p:
        p = "~/.claude/" + p.split("/.claude/")[-1]
    return p


def result_len(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        n = 0
        for c in content:
            if isinstance(c, dict):
                if c.get("type") == "text":
                    n += len(c.get("text") or "")
                elif c.get("type") == "image":
                    n += 4500  # 画像はおよそ 1500 トークン
        return n
    return 0


def parse_ts(s: str):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def scan(root: Path, since: datetime):
    """呼び出しを 1 件ずつ返す: (ts, session, tool, types, result_chars, is_sub, input_chars)"""
    calls = []
    for path in root.rglob("*.jsonl"):
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < since:
                continue
        except OSError:
            continue
        is_sub = "subagents" in path.parts
        pending: dict[str, dict] = {}
        try:
            fh = path.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"tool_use"' not in line and '"tool_result"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                msg = ev.get("message") or {}
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                ts = parse_ts(ev.get("timestamp") or "")
                for c in content:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "tool_use":
                        if ts is None or ts < since:
                            continue
                        name = c.get("name") or "?"
                        inp = c.get("input") or {}
                        types: list[str] = []
                        if name in ("Bash", "PowerShell") and isinstance(inp.get("command"), str):
                            types = bash_types(inp["command"])
                        elif name == "Skill":
                            types = [f"skill:{inp.get('skill')}"]
                        elif name in ("Agent", "Task"):
                            types = [f"agent:{inp.get('subagent_type') or 'default'}"]
                        elif name == "Read" and isinstance(inp.get("file_path"), str):
                            p = inp["file_path"].replace("\\", "/")
                            types = ["read:" + short_path(p)]
                        tg = read_targets(inp["command"]) if name == "Bash" and isinstance(inp.get("command"), str) else []
                        if name == "Read" and isinstance(inp.get("file_path"), str):
                            tg = [short_path(inp["file_path"])]
                        rec = {"tg": tg, "ts": ts, "session": path.stem if not is_sub else path.parent.parent.name,
                               "tool": name, "types": types, "res": 0, "sub": is_sub,
                               "inp": len(json.dumps(inp, ensure_ascii=False))}
                        calls.append(rec)
                        if c.get("id"):
                            pending[c["id"]] = rec
                    elif c.get("type") == "tool_result":
                        rec = pending.pop(c.get("tool_use_id"), None)
                        if rec is not None:
                            rec["res"] = result_len(c.get("content"))
    return calls


def summarize(calls, now: datetime, top: int, kind: str):
    out = {"generated": now.isoformat(), "chars_per_token": CHARS_PER_TOKEN, "windows": {}}
    for label, days in WINDOWS:
        since = now - timedelta(days=days)
        sel = [c for c in calls if c["ts"] >= since]
        tool_n, tool_chars = Counter(), Counter()
        type_n, type_chars, type_sessions = Counter(), Counter(), defaultdict(set)
        bigram, trigram = Counter(), Counter()
        file_n, file_chars, file_sessions = Counter(), Counter(), defaultdict(set)
        last_types: dict[str, list[str]] = defaultdict(list)
        for c in sorted(sel, key=lambda x: x["ts"]):
            tool_n[c["tool"]] += 1
            tool_chars[c["tool"]] += c["res"] + c["inp"]
            ts_ = c["types"]
            for f in c.get("tg") or []:
                file_n[f] += 1
                file_chars[f] += c["res"] / max(1, len(c["tg"]))
                file_sessions[f].add(c["session"])
            for t in ts_:
                if kind == "script" and not re.match(r"(bin|tools|scripts)/", t):
                    continue
                type_n[t] += 1
                type_chars[t] += (c["res"] + c["inp"]) / max(1, len(ts_))
                type_sessions[t].add(c["session"])
            if c["tool"] in ("Bash", "PowerShell") and ts_:
                seq = last_types[c["session"]]
                seq.append(ts_[0])
                if len(seq) >= 2:
                    bigram[(seq[-2], seq[-1])] += 1
                if len(seq) >= 3:
                    trigram[(seq[-3], seq[-2], seq[-1])] += 1
        out["windows"][label] = {
            "calls": len(sel),
            "sessions": len({c["session"] for c in sel}),
            "est_tokens": round(sum(c["res"] + c["inp"] for c in sel) / CHARS_PER_TOKEN),
            "tools": [{"tool": t, "n": n, "est_tokens": round(tool_chars[t] / CHARS_PER_TOKEN)}
                      for t, n in tool_n.most_common(top)],
            "types": [{"type": t, "n": n, "sessions": len(type_sessions[t]),
                       "est_tokens": round(type_chars[t] / CHARS_PER_TOKEN),
                       "avg_tokens": round(type_chars[t] / CHARS_PER_TOKEN / n)}
                      for t, n in type_n.most_common(top)],
            "files": [{"file": f, "n": n, "sessions": len(file_sessions[f]),
                       "est_tokens": round(file_chars[f] / CHARS_PER_TOKEN)}
                      for f, n in file_n.most_common(top)],
            "bigrams": [{"seq": list(k), "n": n} for k, n in bigram.most_common(top)
                        if k[0] != k[1]],
            "trigrams": [{"seq": list(k), "n": n} for k, n in trigram.most_common(top)],
        }
    return out


def to_md(s) -> str:
    lines = [f"# 道具の利用状況（{s['generated'][:16]} UTC 時点）", "",
             f"トークンは結果と入力の文字数を {s['chars_per_token']} で割った概算。", "",
             "| 期間 | 呼び出し | 会話 | 概算トークン |", "|---|---|---|---|"]
    for k, w in s["windows"].items():
        lines.append(f"| {k} | {w['calls']} | {w['sessions']} | {w['est_tokens']:,} |")
    for k, w in s["windows"].items():
        lines += ["", f"## {k}", "", "| 型 | 回数 | 会話数 | 概算トークン | 1 回平均 |", "|---|---|---|---|---|"]
        for r in w["types"]:
            lines.append(f"| `{r['type']}` | {r['n']} | {r['sessions']} | {r['est_tokens']:,} | {r['avg_tokens']:,} |")
        lines += ["", "よく読まれるファイル", "", "| ファイル | 回数 | 会話数 | 概算トークン |", "|---|---|---|---|"]
        for r in w["files"]:
            lines.append(f"| `{r['file']}` | {r['n']} | {r['sessions']} | {r['est_tokens']:,} |")
        lines += ["", "続けて出る並び（3 つ組）", ""]
        for r in w["trigrams"][:15]:
            lines.append(f"- {r['n']} 回: " + " → ".join(f"`{x}`" for x in r["seq"]))
    return "\n".join(lines) + "\n"


def trend(save_dir: Path, top: int) -> int:
    snaps = sorted(save_dir.glob("*.json"))
    if not snaps:
        print("残した集計が無い（--save を先に）")
        return 1
    data = [(p.stem, json.loads(p.read_text(encoding="utf-8"))) for p in snaps[-8:]]
    names = Counter()
    for _, d in data:
        for r in d.get("types", []):
            names[r["type"]] += r["n"]
    print("| 型 | " + " | ".join(k[5:] for k, _ in data) + " |")
    print("|---|" + "---|" * len(data))
    print("| （計・概算トークン） | " + " | ".join(f"{d['est_tokens']:,}" for _, d in data) + " |")
    for t, _ in names.most_common(top):
        row = [str(next((r["n"] for r in d.get("types", []) if r["type"] == t), 0)) for _, d in data]
        print(f"| `{t}` | " + " | ".join(row) + " |")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=_home_projects())
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--kind", choices=["all", "script"], default="all")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--trend", action="store_true")
    ap.add_argument("--save-dir", type=Path, default=Path("logs") / "tool_usage")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    save_dir = a.save_dir
    if a.trend:
        return trend(save_dir, a.top)
    now = datetime.now(timezone.utc)
    calls = scan(a.root, now - timedelta(days=WINDOWS[-1][1]))
    s = summarize(calls, now, a.top, a.kind)
    if a.save:
        save_dir.mkdir(parents=True, exist_ok=True)
        w = s["windows"]["1w"]
        out = save_dir / f"{now.astimezone():%Y-%m-%d}.json"
        out.write_text(json.dumps({"generated": s["generated"], "window": "1w", **w}, ensure_ascii=False, indent=0),
                       encoding="utf-8")
        print(f"{out.name}: 呼び出し {w['calls']}・会話 {w['sessions']}・概算 {w['est_tokens']:,} トークン")
        return 0
    print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else to_md(s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
