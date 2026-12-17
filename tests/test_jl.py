# SPDX-License-Identifier: Apache-2.0
"""jl.py と tool_usage.py の試験。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tool_usage  # noqa: E402


def jl(tmp, *args):
    r = subprocess.run([sys.executable, str(ROOT / "jl.py"), *args], cwd=tmp, capture_output=True)
    return r.returncode, r.stdout.decode("utf-8")


def test_jsonl_filters(tmp_path):
    rows = [{"ts": "2026-01-01T00:00:00Z", "st": "ok", "n": 1},
            {"ts": "2099-01-01T00:00:00Z", "st": "failed", "n": 5, "m": {"x": "deep"}},
            {"ts": "2099-01-02T00:00:00Z", "st": "ok", "n": 9}]
    (tmp_path / "a.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nbroken\n", encoding="utf-8")
    rc, out = jl(tmp_path, "a.jsonl", "-w", "st=failed", "-f", "n,m.x")
    assert rc == 0 and "n=5 m.x=deep" in out and "読めない行 1" in out
    rc, out = jl(tmp_path, "a.jsonl", "--count", "st")
    assert "2  ok" in out
    rc, out = jl(tmp_path, "a.jsonl", "--since", "2030-01-01", "-f", "n")
    assert "該当 2" in out
    rc, out = jl(tmp_path, "a.jsonl", "-w", "n>4", "-f", "n")
    assert "n=5" in out and "n=9" in out and "n=1\n" not in out


def test_json_path_and_keys(tmp_path):
    (tmp_path / "b.json").write_text(json.dumps({"a": {"b": [10, 20, {"c": "x"}]}}), encoding="utf-8")
    rc, out = jl(tmp_path, "b.json", "-p", "a.b.2.c")
    assert out.strip() == '"x"'
    rc, out = jl(tmp_path, "b.json", "--keys", "-p", "a")
    assert "b: list [3]" in out


def test_tool_usage_bash_types():
    t = tool_usage.bash_types
    assert t("cd /x && python - <<'EOF'\nimport a\nfor x in y:\n  pass\nEOF\necho ok") == ["python (heredoc)", "echo"]
    assert t("python -X utf8 bin/note.py find abc") == ["bin/note.py find"]
    assert t("git -C ../x log --oneline -5") == ["git log"]
    assert tool_usage.short_path(str(Path.cwd() / "a" / "x.md")) == "a/x.md"
    assert tool_usage.short_path("C:/Users/u/.claude/skills/x.md") == "~/.claude/skills/x.md"
