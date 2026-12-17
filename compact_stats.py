#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Count context compactions in Claude Code transcripts, without reading message text.

Each compaction leaves a system line with subtype "compact_boundary" and a
compactMetadata object (trigger, preTokens, postTokens, durationMs). This prints
counts and token figures per month and trigger, for the main sessions and for
subagents separately. Only those numeric fields are read.

  python compact_stats.py [--root DIR] [--since YYYY-MM-DD] [--json]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

DEFAULT_ROOT = pathlib.Path.home() / ".claude" / "projects"


def iter_events(root: pathlib.Path):
    """Yield (kind, metadata) for every compact_boundary line under root."""
    for path in root.rglob("*.jsonl"):
        kind = "subagent" if "subagents" in path.parts else "main"
        try:
            with path.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"compact_boundary"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if rec.get("subtype") != "compact_boundary":
                        continue
                    meta = rec.get("compactMetadata") or {}
                    yield kind, {
                        "time": str(rec.get("timestamp", "")),
                        "trigger": str(meta.get("trigger", "unknown")),
                        "pre": meta.get("preTokens"),
                        "post": meta.get("postTokens"),
                        "ms": meta.get("durationMs"),
                    }
        except OSError:
            continue


def summarise(events, since: str = "") -> dict:
    groups: dict[str, list[dict]] = {}
    for kind, ev in events:
        if since and ev["time"][:10] < since:
            continue
        key = f"{ev['time'][:7] or 'unknown'} {kind} {ev['trigger']}"
        groups.setdefault(key, []).append(ev)

    def med(vals):
        vals = [v for v in vals if isinstance(v, (int, float))]
        return int(statistics.median(vals)) if vals else None

    out = {}
    for key in sorted(groups):
        evs = groups[key]
        out[key] = {
            "count": len(evs),
            "median_pre_tokens": med(e["pre"] for e in evs),
            "median_post_tokens": med(e["post"] for e in evs),
            "median_seconds": (lambda m: None if m is None else round(m / 1000))(med(e["ms"] for e in evs)),
        }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=pathlib.Path, default=DEFAULT_ROOT)
    ap.add_argument("--since", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = summarise(iter_events(a.root), a.since)
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    print("| month kind trigger | count | median pre | median post | median s |")
    print("|---|---|---|---|---|")
    for key, v in res.items():
        print(f"| {key} | {v['count']} | {v['median_pre_tokens']} | {v['median_post_tokens']} | {v['median_seconds']} |")
    if not res:
        print("(no compactions found)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
