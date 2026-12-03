"""Workspace notes, session hook and skill for the coding agent."""
import json
from importlib import resources
from pathlib import Path
from string import Template

import click

HOOK_COMMAND = 'creme which --cwd "$PWD" --ensure-up --quiet'
NO_ATTRIBUTION = {"includeCoAuthoredBy": False, "attribution": {"commit": "", "pr": ""}}


def template(name, ws):
    text = resources.files("creme").joinpath("templates", name).read_text()
    return Template(text).safe_substitute(tld=ws.tld, github_org=ws.cfg.get("github_org") or "your org")


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def add_hook(settings):
    entries = settings.setdefault("hooks", {}).setdefault("SessionStart", [])
    for entry in entries:
        for h in entry.get("hooks", []):
            if h.get("command", "").startswith("creme which"):
                h["command"] = HOOK_COMMAND
                return
    entries.append({"hooks": [{"type": "command", "command": HOOK_COMMAND}]})


def install(ws):
    (ws.root / "CLAUDE.md").write_text(template("CLAUDE.md", ws))

    local = ws.root / ".claude/settings.json"
    write_json(local, {**read_json(local), **NO_ATTRIBUTION})

    # The hook and skill go in the user folder too, so sessions started inside an
    # app repo get them. The hook prints nothing outside the workspace.
    user = Path.home() / ".claude/settings.json"
    settings = read_json(user)
    add_hook(settings)
    write_json(user, settings)

    skill = Path.home() / ".claude/skills/creme/SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(template("SKILL.md", ws))
    click.echo(f"Installed {ws.root / 'CLAUDE.md'}, session hook and skill")
