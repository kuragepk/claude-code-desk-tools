"""settings_layers reads the layers and reports overlaps; it never writes."""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import settings_layers as sl  # noqa: E402

MANAGED = {
    "allowManagedPermissionRulesOnly": False,
    "permissions": {
        "defaultMode": "auto",
        "allow": ["Read", "Bash(git add:*)", "Bash(python bin/*)", "Bash(python bin/ship.py*)",
                  "mcp__remote", "mcp__remote__list", "Edit(//D:/Dev/**)"],
        "deny": ["Bash(*--host 0.0.0.0*)", "Edit(//C:/Program Files/ClaudeCode/**)"],
    },
}
USER = {
    "env": {"TOKEN_LIKE": "never printed"},
    "permissions": {
        "allow": ["Read", "Read(//C:/Users/x/Notes/**)"],
        "deny": ["Bash(*--host 0.0.0.0*)", "Bash(*0.0.0.0*)"],
        "additionalDirectories": ["D:/Dev", "D:/Dev/Tools", "D:\\Dev\\tmp", "C:/Users/x/Notes"],
    },
    "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"command": "a"}, {"command": "b"}]}]},
}


def write(tmp_path, name, data):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def paths(tmp_path):
    return {"managed": write(tmp_path, "managed.json", MANAGED), "user": write(tmp_path, "user.json", USER),
            "project": tmp_path / "repo" / ".claude" / "settings.json",
            "local": tmp_path / "repo" / ".claude" / "settings.local.json"}


def test_parse_and_covers():
    assert sl.parse("Bash(git add:*)") == ("Bash", "git add:*")
    assert sl.parse("Read") == ("Read", None)
    assert sl.covers("Bash(python bin/*)", "Bash(python bin/ship.py*)")
    assert not sl.covers("Bash(python bin/ship.py*)", "Bash(python bin/*)")
    assert sl.covers("mcp__remote", "mcp__remote__list")
    assert not sl.covers("mcp__remote", "mcp__remote2__list")
    assert sl.covers("Read", "Read(//C:/Users/x/Notes/**)")
    assert sl.covers("Edit(//D:/Dev/**)", "Edit(//d:/dev/tools/**)")  # paths compare without case
    assert not sl.covers("Bash(git add:*)", "Edit(git add:*)")
    assert not sl.covers("Read", "Read")


def test_missing_layers_are_empty(tmp_path):
    rep = sl.report(paths(tmp_path))
    assert rep["layers"]["project"] == {"present": False, "allow": 0, "ask": 0, "deny": 0,
                                        "additionalDirectories": 0, "hooks": {}, "flags": {}}
    assert rep["layers"]["managed"]["flags"] == {"allowManagedPermissionRulesOnly": False, "defaultMode": "auto"}
    assert rep["layers"]["user"]["hooks"] == {"PreToolUse": 2}


def test_findings(tmp_path):
    f = sl.report(paths(tmp_path))["findings"]
    assert {(x["list"], x["rule"]) for x in f["same"]} == {("allow", "Read"), ("deny", "Bash(*--host 0.0.0.0*)")}
    assert {(x["list"], x["rule"]) for x in f["lower_only"]} == {("allow", "Read(//C:/Users/x/Notes/**)"),
                                                                 ("deny", "Bash(*0.0.0.0*)")}
    assert {(x["rule"], x["by"]) for x in f["covered"]} == {
        ("Bash(python bin/ship.py*)", "Bash(python bin/*)"),
        ("mcp__remote__list", "mcp__remote"),
        ("Read(//C:/Users/x/Notes/**)", "Read"),
    }
    assert f["nested"] == [{"inner": "D:/Dev/Tools", "outer": "D:/Dev"}, {"inner": "D:\\Dev\\tmp", "outer": "D:/Dev"}]
    assert f["unguarded"] is True  # the managed folder is named, the user and project settings files are not
    assert "draft" not in f


def test_guard_rule_is_seen(tmp_path):
    p = paths(tmp_path)
    managed = json.loads(p["managed"].read_text(encoding="utf-8"))
    managed["permissions"]["deny"].append("Edit(//**/.claude/settings*.json)")
    p["managed"].write_text(json.dumps(managed), encoding="utf-8")
    assert sl.report(p)["findings"]["unguarded"] is False
    assert not sl.guards_settings_files(["Read(//**/.claude/settings*.json)"])  # a read rule does not guard writes


def test_draft_is_compared_with_managed(tmp_path):
    draft = write(tmp_path, "draft.json",
                  {"allowManagedPermissionRulesOnly": True, "permissions": {"allow": ["Read"], "deny": []}})
    d = sl.report(paths(tmp_path), draft)["findings"]["draft"]
    assert d["allow"] == {"draft": 1, "live": 7, "only_in_draft": 0, "only_in_live": 6}
    assert d["flags_differ"] == ["allowManagedPermissionRulesOnly"]


def test_text_and_json_never_show_env_values(tmp_path, capsys):
    p = paths(tmp_path)
    args = ["--managed", str(p["managed"]), "--user", str(p["user"]), "--root", str(tmp_path / "repo")]
    assert sl.main(args) == 0
    text = capsys.readouterr().out
    assert "same rule in two layers: 2" in text and "settings files named by a deny rule: no" in text
    assert sl.main(args + ["--json"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["findings"]["unguarded"] is True
    assert "never printed" not in text + out


def test_bad_json_is_a_usage_error(tmp_path, capsys):
    p = paths(tmp_path)
    p["user"].write_text("{not json", encoding="utf-8")
    assert sl.main(["--managed", str(p["managed"]), "--user", str(p["user"]), "--root", str(tmp_path)]) == 2
    assert "settings_layers:" in capsys.readouterr().err
