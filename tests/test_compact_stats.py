from __future__ import annotations

import importlib.util
import json
import pathlib

SPEC = importlib.util.spec_from_file_location("compact_stats", pathlib.Path(__file__).resolve().parents[1] / "compact_stats.py")
cs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cs)


def line(trigger, pre, post, ms, ts="2026-10-20T00:00:00Z"):
    return json.dumps({"type": "system", "subtype": "compact_boundary", "content": "SECRET TEXT", "timestamp": ts,
                       "compactMetadata": {"trigger": trigger, "preTokens": pre, "postTokens": post, "durationMs": ms}})


def test_counts_main_and_subagent_separately(tmp_path):
    proj = tmp_path / "p"
    (proj / "s1" / "subagents").mkdir(parents=True)
    (proj / "a.jsonl").write_text("\n".join([line("auto", 100, 10, 2000), line("auto", 300, 30, 4000),
                                             '{"type":"user","message":"hello"}', "not json"]) + "\n", encoding="utf-8")
    (proj / "s1" / "subagents" / "x.jsonl").write_text(line("auto", 50, 5, 1000) + "\n", encoding="utf-8")
    res = cs.summarise(cs.iter_events(tmp_path))
    assert res["2026-10 main auto"] == {"count": 2, "median_pre_tokens": 200, "median_post_tokens": 20, "median_seconds": 3}
    assert res["2026-10 subagent auto"]["count"] == 1


def test_since_filters_and_text_is_never_returned(tmp_path):
    (tmp_path / "a.jsonl").write_text("\n".join([line("manual", 1, 1, 1, "2026-09-01T00:00:00Z"),
                                                 line("auto", 2, 2, 2, "2026-10-19T00:00:00Z")]) + "\n", encoding="utf-8")
    res = cs.summarise(cs.iter_events(tmp_path), since="2026-10-01")
    assert list(res) == ["2026-10 main auto"]
    assert "SECRET" not in json.dumps(res)
