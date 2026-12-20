"""Workspace notes, session hook and skill for the coding agent."""
import hashlib
import json
import re
import shutil
import sys
from importlib import resources
from pathlib import Path
from string import Template

import click

from .base import cli
from .config import CONFIG_DIR, Workspace
from .util import out


def hook_command():
    # Full path: the agent runs hooks with its own PATH, which may not include ~/.local/bin.
    creme = shutil.which("creme") or str(Path(sys.argv[0]).resolve())
    return f'"{creme}" which --cwd "$PWD" --ensure-up --quiet'

NO_ATTRIBUTION = {"includeCoAuthoredBy": False, "attribution": {"commit": "", "pr": ""}}


def template(name, ws):
    text = resources.files("creme").joinpath("templates", name).read_text()
    return Template(text).safe_substitute(
        tld=ws.tld, scheme=ws.scheme, github_org=ws.cfg.get("github_org") or "your org")


HOOK_MARK = "# creme commit-msg hook"


def app_repos(ws):
    if not ws.benches_dir.is_dir():
        return
    for apps in sorted(ws.benches_dir.glob("*/apps")):
        for path in sorted(apps.iterdir()):
            if (path / ".git").exists():
                yield path


def hook_path(repo):
    rel = out(["git", "-C", repo, "rev-parse", "--git-path", "hooks"])
    if not rel or out(["git", "-C", repo, "config", "core.hooksPath"]):
        return None
    return (Path(repo) / rel) / "commit-msg"


def hook_state(repo):
    """ok, stale, missing, foreign (a hook that isn't creme's) or skipped (no repo, or core.hooksPath)."""
    hook = hook_path(repo)
    if hook is None:
        return "skipped"
    if not hook.exists():
        return "missing"
    text = hook.read_text(errors="ignore")
    if HOOK_MARK not in text:
        return "foreign"
    return "ok" if text == resources.files("creme").joinpath("templates", "commit-msg").read_text() else "stale"


def install_git_hook(repo):
    """Add creme's commit-msg hook unless the repo has its own. Returns the state before."""
    state = hook_state(repo)
    if state in ("missing", "stale"):
        hook = hook_path(repo)
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(resources.files("creme").joinpath("templates", "commit-msg").read_text())
        hook.chmod(0o755)
    return state


STAMP = re.compile(r"\n\n<!-- creme rules ([0-9a-f]{12}) -->\n\Z")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def stamped(body):
    body = body.rstrip("\n")
    return f"{body}\n\n<!-- creme rules {digest(body)} -->\n"


def managed_state(path, body):
    """current, missing, stale (older creme) or edited (changed by hand)."""
    if not path.exists():
        return "missing"
    cur = path.read_text()
    if cur == stamped(body):
        return "current"
    m = STAMP.search(cur)
    return "edited" if m and digest(cur[:m.start()]) != m.group(1) else "stale"


def write_managed(path, body):
    """Write a rules file creme owns. Returns its state before.

    A file whose text no longer matches its own stamp was edited by hand: leave it
    and put the new version next to it as <name>.new.
    """
    state = managed_state(path, body)
    if state == "edited":
        path.with_name(path.name + ".new").write_text(stamped(body))
    elif state != "current":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(stamped(body))
    return state


def attribution_off(path):
    s = read_json(path)
    return s.get("includeCoAuthoredBy") is False and s.get("attribution") == NO_ATTRIBUTION["attribution"]


def rules_files(ws):
    return {
        ws.root / "CLAUDE.md": template("CLAUDE.md", ws),
        Path.home() / ".claude/skills/creme/SKILL.md": template("SKILL.md", ws),
    }


def sync_rules(ws):
    """Rewrite CLAUDE.md and the skill when creme's templates changed. Returns {path: state}."""
    return {path: write_managed(path, body) for path, body in rules_files(ws).items()}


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
            if " which --cwd" in h.get("command", "") and "creme" in h.get("command", ""):
                h["command"] = hook_command()
                return
    entries.append({"hooks": [{"type": "command", "command": hook_command()}]})


def install(ws, style=False):
    for path, state in sync_rules(ws).items():
        if state == "edited":
            click.echo(f"{path} was edited by hand. The new version is in {path.name}.new")

    local = ws.root / ".claude/settings.json"
    write_json(local, {**read_json(local), **NO_ATTRIBUTION})

    # The hook and skill go in the user folder too, so sessions started inside an
    # app repo get them. The hook prints nothing outside the workspace.
    user = Path.home() / ".claude/settings.json"
    settings = read_json(user)
    add_hook(settings)
    if ws.cfg.get("agent_no_attribution"):
        # Sessions started inside an app repo don't read the workspace settings.
        settings.update(NO_ATTRIBUTION)
    write_json(user, settings)

    path = CONFIG_DIR / "commit-style.md"
    if style or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template("commit-style.md", ws))

    for repo in app_repos(ws):
        if install_git_hook(repo) == "foreign":
            click.echo(f"{repo.name} has its own commit-msg hook. Left it alone.")
    click.echo(f"Installed {ws.root / 'CLAUDE.md'}, session hook, skill and commit-msg hooks")


@cli.group()
def agent():
    """Rules and hooks for the coding agent."""


@agent.command("sync")
@click.option("--style", is_flag=True, help="Also replace ~/.config/creme/commit-style.md with creme's.")
def agent_sync(style):
    """Rewrite CLAUDE.md, the skill, settings and commit-msg hooks from this creme."""
    install(Workspace(), style=style)
