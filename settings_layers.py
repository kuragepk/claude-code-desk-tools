#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""settings_layers -- how the Claude Code settings layers sit on top of each other. Reads only.

Usage:
    python settings_layers.py            # counts per layer and the findings, as text
    python settings_layers.py --json     # the same, machine readable
    python settings_layers.py --managed FILE --user FILE --root DIR   # other files (tests, snapshots)

Layers read (a missing file is an empty layer):
    managed   C:/Program Files/ClaudeCode/managed-settings.json   (--managed on other systems)
    user      ~/.claude/settings.json
    project   <root>/.claude/settings.json
    local     <root>/.claude/settings.local.json
    draft     the file given with --draft   (only compared with managed)

Findings (each one is a list a person reads; nothing is changed, nothing is written):
    same       a permission rule written in two layers (the lower copy adds nothing while both are loaded)
    lower-only a rule that exists only below the managed layer (this is what the lower layers really add)
    covered    an allow rule that a broader allow rule already includes (heuristic, glob on the rule text)
    nested     an additional directory that sits inside another additional directory
    unguarded  no deny rule names the user or project settings files
    draft      the draft of the managed settings differs from the live file

It prints rule texts and counts only. Values under "env" and hook commands are never printed.
The "covered" check is a heuristic: it treats ":*" as "*" and compares texts with fnmatch, so it can
miss a pair or report one that Claude Code would treat differently.
Exit status: 0 read and reported / 2 usage error or a settings file that is not JSON.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import pathlib
import re
import sys

MANAGED = pathlib.Path(r"C:\Program Files\ClaudeCode") / "managed-settings.json"
USER = pathlib.Path.home() / ".claude" / "settings.json"
LISTS = ("allow", "ask", "deny")
PATH_TOOLS = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Glob", "Grep"}
FLAGS = ("allowManagedPermissionRulesOnly", "allowManagedHooksOnly")
PERMISSION_FLAGS = ("defaultMode", "disableBypassPermissionsMode", "blockWritesOutsideWorkingDirectories")
RULE = re.compile(r"^([A-Za-z0-9_.:-]+)(?:\((.*)\))?$", re.S)


def load(path: pathlib.Path) -> dict:
    """A settings file as a dict; {} when the file is not there."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: top level is not an object")
    return data


def rules(layer: dict, name: str) -> list[str]:
    got = layer.get("permissions", {}).get(name, [])
    return [r for r in got if isinstance(r, str)]


def parse(rule: str) -> tuple[str, str | None]:
    """'Bash(git add:*)' -> ('Bash', 'git add:*'); 'Read' -> ('Read', None)."""
    m = RULE.match(rule.strip())
    return (m.group(1), m.group(2)) if m else (rule.strip(), None)


def as_glob(tool: str, spec: str) -> str:
    spec = re.sub(r":\*$", "*", spec)
    return spec.lower().replace("\\", "/") if tool in PATH_TOOLS else spec


def covers(broad: str, narrow: str) -> bool:
    """True when the allow rule `broad` already includes the allow rule `narrow` (heuristic)."""
    if broad == narrow:
        return False
    bt, bs = parse(broad)
    nt, ns = parse(narrow)
    if bs is None:
        return nt == bt or (bt.startswith("mcp__") and nt.startswith(bt + "__"))
    if nt != bt or ns is None:
        return False
    bg, ng = as_glob(bt, bs), as_glob(nt, ns)
    # a glob that is only wildcards is as broad as the bare tool name; fnmatch handles it
    return bg != ng and fnmatch.fnmatchcase(ng, bg)


def summary(layer: dict) -> dict:
    perms = layer.get("permissions", {})
    hooks = layer.get("hooks", {})
    out: dict = {name: len(rules(layer, name)) for name in LISTS}
    out["additionalDirectories"] = len(perms.get("additionalDirectories", []))
    out["hooks"] = {event: sum(len(g.get("hooks", [])) for g in groups if isinstance(g, dict))
                    for event, groups in hooks.items() if isinstance(groups, list)}
    out["flags"] = {k: layer[k] for k in FLAGS if k in layer}
    out["flags"].update({k: perms[k] for k in PERMISSION_FLAGS if k in perms})
    return out


def nested(dirs: list[str]) -> list[tuple[str, str]]:
    norm = [(d, d.replace("\\", "/").rstrip("/").lower()) for d in dirs if isinstance(d, str)]
    return sorted((inner, outer) for inner, i in norm for outer, o in norm if i != o and i.startswith(o + "/"))


def guards_settings_files(deny: list[str]) -> bool:
    """True when some deny rule on a writing tool names .claude/settings (user or project settings files)."""
    for rule in deny:
        tool, spec = parse(rule)
        if tool in {"Edit", "Write", "MultiEdit"} and spec and ".claude/settings" in spec.replace("\\", "/").lower():
            return True
    return False


def findings(layers: dict[str, dict], draft: dict | None = None) -> dict:
    lower = [n for n in ("user", "project", "local") if n in layers]
    managed = layers.get("managed", {})
    same, lower_only = [], []
    for name in LISTS:
        top = set(rules(managed, name))
        for layer in lower:
            for rule in rules(layers[layer], name):
                (same if rule in top else lower_only).append({"list": name, "layer": layer, "rule": rule})
    merged_allow: list[str] = []
    for layer in ("managed", *lower):
        for rule in rules(layers.get(layer, {}), "allow"):
            if rule not in merged_allow:
                merged_allow.append(rule)
    covered = []
    for narrow in merged_allow:
        by = next((b for b in merged_allow if covers(b, narrow)), None)
        if by:
            covered.append({"rule": narrow, "by": by})
    dirs: list[str] = []
    for layer in ("managed", *lower):
        dirs += layers.get(layer, {}).get("permissions", {}).get("additionalDirectories", [])
    all_deny = [r for layer in layers.values() for r in rules(layer, "deny")]
    out = {
        "same": same,
        "lower_only": lower_only,
        "covered": covered,
        "nested": [{"inner": i, "outer": o} for i, o in nested(dirs)],
        "unguarded": not guards_settings_files(all_deny),
    }
    if draft is not None:
        compared: dict = {name: {"draft": len(rules(draft, name)), "live": len(rules(managed, name)),
                                 "only_in_draft": len(set(rules(draft, name)) - set(rules(managed, name))),
                                 "only_in_live": len(set(rules(managed, name)) - set(rules(draft, name)))}
                          for name in LISTS}
        compared["flags_differ"] = sorted(k for k in FLAGS if draft.get(k) != managed.get(k))
        out["draft"] = compared
    return out


def report(paths: dict[str, pathlib.Path], draft_path: pathlib.Path | None = None) -> dict:
    layers = {name: load(path) for name, path in paths.items()}
    present = {name: path.is_file() for name, path in paths.items()}
    draft = load(draft_path) if draft_path and draft_path.is_file() else None
    return {
        "layers": {name: {"present": present[name], **summary(layer)} for name, layer in layers.items()},
        "findings": findings(layers, draft),
    }


def as_text(rep: dict) -> str:
    lines = ["layer     file  allow  ask  deny  dirs  hooks  flags"]
    for name, s in rep["layers"].items():
        flags = " ".join(f"{k}={v}" for k, v in s["flags"].items())
        lines.append(f"{name:<9} {'yes' if s['present'] else 'no':<5} {s['allow']:>5} {s['ask']:>4} {s['deny']:>5} "
                     f"{s['additionalDirectories']:>5} {sum(s['hooks'].values()):>6}  {flags}")
    f = rep["findings"]
    lines.append("")
    lines.append(f"same rule in two layers: {len(f['same'])}")
    lines += [f"  {x['list']:<5} {x['layer']:<7} {x['rule']}" for x in f["same"]]
    lines.append(f"rules only below the managed layer: {len(f['lower_only'])}")
    lines += [f"  {x['list']:<5} {x['layer']:<7} {x['rule']}" for x in f["lower_only"]]
    lines.append(f"allow rules covered by a broader allow rule (heuristic): {len(f['covered'])}")
    lines += [f"  {x['rule']}  <-  {x['by']}" for x in f["covered"]]
    lines.append(f"additional directories inside another one: {len(f['nested'])}")
    lines += [f"  {x['inner']}  in  {x['outer']}" for x in f["nested"]]
    lines.append("settings files named by a deny rule: " + ("no" if f["unguarded"] else "yes"))
    if "draft" in f:
        d = f["draft"]
        parts = [f"{n} draft {d[n]['draft']} / live {d[n]['live']}" for n in LISTS]
        differ = any(d[n]["only_in_draft"] or d[n]["only_in_live"] for n in LISTS) or bool(d["flags_differ"])
        lines.append("draft of the managed settings: " + ("differs from the live file" if differ else "same as the live file")
                     + " (" + "; ".join(parts) + (f"; flags differ: {', '.join(d['flags_differ'])}" if d["flags_differ"] else "") + ")")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read the Claude Code settings layers and report overlaps. Reads only.")
    ap.add_argument("--managed", type=pathlib.Path, default=MANAGED)
    ap.add_argument("--user", type=pathlib.Path, default=USER)
    ap.add_argument("--root", type=pathlib.Path, default=pathlib.Path.cwd())
    ap.add_argument("--draft", type=pathlib.Path, help="a draft of the managed settings to compare")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    paths = {"managed": args.managed, "user": args.user,
             "project": args.root / ".claude" / "settings.json",
             "local": args.root / ".claude" / "settings.local.json"}
    try:
        rep = report(paths, args.draft)
    except (ValueError, json.JSONDecodeError) as e:
        print(f"settings_layers: {e}", file=sys.stderr)
        return 2
    print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else as_text(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
