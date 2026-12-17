#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""agent_watch -- which background agents are still working, which finished, and which seem stuck. Reads only.

A background agent can wait for hours on an approval nobody sees. This reads the subagent transcripts (~/.claude/projects/*/*/subagents/
agent-*.jsonl) changed in the last hours and prints, for each: the last record's age, its state, and the last tool call.

States:
  finished   the agent handed its report back, or its last record is its own text with no tool call after it
  tool-wait  the last record is a tool call that has not returned yet
  working    a tool result came back recently and the agent is thinking
  silent     like working, but nothing was written for longer than --stall minutes (stopped, killed, or gone)
A tool-wait older than --stall minutes is marked STALLED: often an approval nobody can give, or a command that hangs.

Usage: python agent_watch.py [--hours 12] [--stall 30] [--root DIR]
Exit 0, or 1 when some agent is STALLED (so a watch can act on it).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys

TAIL_BYTES = 400_000
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# A transcript can hold a token in a command; the printout may be kept in a log, so anything that looks like one is hidden.
SECRET = re.compile(r"(?i)((?:token|key|secret|password|passwd|auth)[\w-]*\s*[=:]\s*(?:bearer\s+)?|bearer\s+)\S+"
                    r"|\b[A-Za-z0-9_\-]{32,}\b")


def safe(text: str) -> str:
    """Printable text: control characters (a forged terminal sequence) become '?', likely secrets become '***'."""
    text = SECRET.sub(lambda m: (m.group(1) or "") + "***", text)
    return CONTROL.sub("?", text)


def records(path: pathlib.Path) -> list[dict]:
    """The last records of a transcript; a big file is read from its tail only."""
    size = path.stat().st_size
    with path.open("rb") as f:
        if size > TAIL_BYTES:
            f.seek(size - TAIL_BYTES)
            f.readline()  # drop the cut line
        raw = f.read().decode("utf-8", errors="replace")
    out = []
    for ln in raw.splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def first_task(path: pathlib.Path) -> str:
    """The first line of the task the agent was given, short."""
    with path.open("rb") as f:
        for _ in range(20):
            ln = f.readline()
            if not ln:
                break
            try:
                d = json.loads(ln.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if d.get("type") == "user":
                c = (d.get("message") or {}).get("content")
                text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                return " ".join(text.split())[:48]
    return ""


def when(d: dict) -> dt.datetime | None:
    t = d.get("timestamp")
    if not isinstance(t, str):
        return None
    try:
        return dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None


def state_of(recs: list[dict]) -> tuple[str, str]:
    """(state, last tool call) from the transcript's last records."""
    pending: dict[str, str] = {}
    last_tool = ""
    last_kind = ""
    for d in recs:
        m = d.get("message") or {}
        c = m.get("content")
        if d.get("type") == "assistant" and isinstance(c, list):
            uses = [x for x in c if isinstance(x, dict) and x.get("type") == "tool_use"]
            for u in uses:
                inp = u.get("input") or {}
                brief = inp.get("command") or inp.get("description") or inp.get("file_path") or inp.get("url") or ""
                last_tool = f"{u.get('name')}: {' '.join(str(brief).split())[:70]}"
                pending[u.get("id", "")] = last_tool
            if uses:
                last_kind = "tool"
            elif any(isinstance(x, dict) and x.get("type") == "text" and x.get("text", "").strip() for x in c):
                last_kind = "text"
        elif d.get("type") == "user" and isinstance(c, list):
            for x in c:
                if isinstance(x, dict) and x.get("type") == "tool_result":
                    pending.pop(x.get("tool_use_id", ""), None)
                    last_kind = "result"
    if last_tool.startswith("SubagentHandback"):
        return "finished", last_tool
    if pending:
        return "tool-wait", list(pending.values())[-1]
    if last_kind == "text":
        return "finished", last_tool
    return "working", last_tool


def scan(root: pathlib.Path, hours: float, stall: float, now: dt.datetime) -> list[dict]:
    rows = []
    since = now.timestamp() - hours * 3600
    for p in root.glob("*/*/subagents/agent-*.jsonl"):
        try:
            if p.stat().st_mtime < since:
                continue
            recs = records(p)
        except OSError:
            continue
        stamps = [t for t in (when(d) for d in recs) if t]
        last = max(stamps) if stamps else dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc)
        age = (now - last).total_seconds() / 60
        state, tool = state_of(recs)
        if state == "working" and age > stall:
            state = "silent"
        rows.append({"agent": p.stem.removeprefix("agent-")[:10], "task": first_task(p), "age_min": round(age),
                     "state": state, "stalled": state == "tool-wait" and age > stall, "last_tool": tool})
    rows.sort(key=lambda r: r["age_min"])
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("--hours", type=float, default=12)
    ap.add_argument("--stall", type=float, default=30, help="minutes a tool call may stay open")
    ap.add_argument("--root", default=str(pathlib.Path.home() / ".claude" / "projects"))
    ap.add_argument("--brief", action="store_true",
                    help="one line per agent, finished ones only counted")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a task text in Japanese is garbled by cp932
    rows = scan(pathlib.Path(a.root), a.hours, a.stall, dt.datetime.now(dt.timezone.utc))
    if not rows:
        print(f"agent_watch: no subagent transcript changed in the last {a.hours:g} h")
        return 0
    if a.brief:
        counts: dict[str, int] = {}
        for r in rows:
            mark = "STALLED" if r["stalled"] else r["state"]
            counts[mark] = counts.get(mark, 0) + 1
            if mark == "finished":
                continue
            last = f"  | {safe(r['last_tool'])[:60]}" if r["last_tool"] else ""
            print(f"{mark:9} {r['age_min']:5} min  {safe(r['agent'])}  {safe(r['task'])[:40]}{last}")
        print("agent_watch: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f" (last {a.hours:g} h)")
        return 1 if any(r["stalled"] for r in rows) else 0
    for r in rows:
        mark = "STALLED" if r["stalled"] else r["state"]
        print(f"{mark:9} {r['age_min']:5} min  {safe(r['agent'])}  {safe(r['task'])}")
        if r["last_tool"]:
            print(f"{'':17}last: {safe(r['last_tool'])}")
    return 1 if any(r["stalled"] for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
