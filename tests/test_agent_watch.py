# SPDX-License-Identifier: Apache-2.0
"""agent_watch on made-up transcripts: finished, working, a fresh tool call, and a stalled one."""
import datetime as dt
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import agent_watch as aw  # noqa: E402

NOW = dt.datetime(2026, 11, 8, 12, 0, tzinfo=dt.timezone.utc)


def t(minutes_ago):
    return (NOW - dt.timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def task(text, ago):
    return {"type": "user", "timestamp": t(ago), "message": {"content": text}}


def call(i, cmd, ago):
    return {"type": "assistant", "timestamp": t(ago),
            "message": {"content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": cmd}}]}}


def result(i, ago):
    return {"type": "user", "timestamp": t(ago), "message": {"content": [{"type": "tool_result", "tool_use_id": i}]}}


def say(text, ago):
    return {"type": "assistant", "timestamp": t(ago), "message": {"content": [{"type": "text", "text": text}]}}


def write(root, name, recs):
    p = root / "proj" / "sess" / "subagents" / f"agent-{name}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\nnot json\n", encoding="utf-8")


def test_states_and_the_stall_mark(tmp_path):
    write(tmp_path, "aaaa", [task("Recensio: do the rows", 200), call("1", "curl -s https://example.org", 190)])
    write(tmp_path, "bbbb", [task("Bitorium P1", 60), call("1", "ls", 50), result("1", 49), say("Report: done", 48)])
    write(tmp_path, "cccc", [task("Godot work", 30), call("1", "godot --import", 5)])
    write(tmp_path, "dddd", [task("Thinking", 20), call("1", "ls", 10), result("1", 9)])
    write(tmp_path, "eeee", [task("Handed back", 90), call("1", "ls", 80), result("1", 79),
                             {"type": "assistant", "timestamp": t(78), "message": {"content": [
                                 {"type": "tool_use", "id": "2", "name": "SubagentHandback", "input": {}}]}}])
    write(tmp_path, "ffff", [task("Killed", 300), call("1", "curl x", 290), result("1", 120)])
    rows = {r["agent"]: r for r in aw.scan(tmp_path, 12, 30, NOW)}
    assert rows["aaaa"]["state"] == "tool-wait" and rows["aaaa"]["stalled"] is True
    assert "curl -s" in rows["aaaa"]["last_tool"]
    assert rows["aaaa"]["task"] == "Recensio: do the rows"
    assert rows["bbbb"]["state"] == "finished" and rows["bbbb"]["stalled"] is False
    assert rows["cccc"]["state"] == "tool-wait" and rows["cccc"]["stalled"] is False
    assert rows["dddd"]["state"] == "working"
    assert rows["aaaa"]["age_min"] == 190
    assert rows["eeee"]["state"] == "finished" and rows["eeee"]["stalled"] is False
    assert rows["ffff"]["state"] == "silent" and rows["ffff"]["stalled"] is False


def test_exit_code_marks_a_stall(tmp_path, capsys):
    write(tmp_path, "aaaa", [task("x", 100), call("1", "wsl.exe -e sh", 90)])
    # main uses the real clock, so the made-up times are hours old: the open call is a stall
    assert aw.main(["--root", str(tmp_path), "--hours", "100000"]) == 1
    assert "STALLED" in capsys.readouterr().out


def test_nothing_recent(tmp_path, capsys):
    assert aw.main(["--root", str(tmp_path)]) == 0
    assert "no subagent transcript" in capsys.readouterr().out


def test_printed_text_hides_terminal_codes_and_secrets():
    # A transcript may hold an escape sequence or a token, and the printout may be kept in a log.
    assert aw.safe("ok[2Jcleared") == "ok?[2Jcleared"
    assert aw.safe("curl -H 'Authorization: Bearer abc123'") == "curl -H 'Authorization: Bearer ***"
    assert aw.safe("API_KEY=sk_live_123 run") == "API_KEY=*** run"
    assert aw.safe("x " + "a1" * 20 + " y") == "x *** y"
    assert aw.safe("git push origin main") == "git push origin main"



def test_brief_hides_finished_and_counts(tmp_path, capsys):
    write(tmp_path, "aaaa", [task("open call", 100), call("1", "wsl.exe -e sh", 90)])
    write(tmp_path, "bbbb", [task("done one", 60), call("1", "ls", 50), result("1", 49), say("Report", 48)])
    assert aw.main(["--root", str(tmp_path), "--hours", "100000", "--brief"]) == 1
    out = capsys.readouterr().out
    lines = out.strip().splitlines()
    assert len(lines) == 2 and lines[0].startswith("STALLED") and "wsl.exe" in lines[0]
    assert "bbbb" not in out and "STALLED 1" in lines[1] and "finished 1" in lines[1]
