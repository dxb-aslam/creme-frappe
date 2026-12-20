"""The workspace manifest: benches, sites and app branches, kept in a private GitHub repo.

It holds no data and no passwords, only what `creme setup` needs to bring the same sites back.
"""
import socket

import click
import yaml

from .apps import repo_state
from .base import cli
from .config import CONFIG_DIR, Workspace
from .util import die, out, run

REPO_NAME = "creme-workspace"
FILE = "creme.yaml"


def repo(ws):
    user = ws.cfg.get("github_user") or die("Set github_user in ~/.config/creme/config.yaml")
    return f"{user}/{ws.cfg.get('manifest_repo') or REPO_NAME}"


def build(ws):
    apps = {}
    for bench in ws.benches:
        apps_dir = ws.bench_path(bench) / "apps"
        if not apps_dir.is_dir():
            continue
        for path in sorted(p for p in apps_dir.iterdir() if (p / ".git").exists()):
            st = repo_state(path)
            apps[f"{bench}/{path.name}"] = {"remote": st["origin"], "branch": st["branch"]}
    return {
        "benches": {n: {k: b[k] for k in ("frappe", "python") if b.get(k)} for n, b in ws.benches.items()},
        "sites": {n: {k: s[k] for k in ("bench", "apps", "primary_for", "company") if s.get(k)} for n, s in ws.sites.items()},
        "apps": apps,
    }


def load(ws):
    """The manifest from GitHub, or None if there isn't one."""
    if not ws.cfg.get("github_user"):
        return None
    text = out(["gh", "api", f"repos/{repo(ws)}/contents/{FILE}", "-H", "Accept: application/vnd.github.raw"])
    if not text:
        return None
    try:
        return yaml.safe_load(text) or None
    except yaml.YAMLError:
        return None


def export(ws, quiet=False):
    """Write the manifest to the local clone of the manifest repo, commit and push. Returns the repo."""
    name = repo(ws)
    clone = CONFIG_DIR / "manifest"
    if not (clone / ".git").exists():
        if out(["gh", "repo", "view", name, "--json", "name"]):
            run(["gh", "repo", "clone", name, clone], capture=quiet)
        else:
            clone.mkdir(parents=True, exist_ok=True)
            run(["git", "init", "-q", "-b", "main", clone], capture=quiet)
            (clone / "README.md").write_text(
                "Benches and sites for `creme setup`. Written by `creme export`. No data, no passwords.\n")
    else:
        run(["git", "-C", clone, "pull", "-q", "--ff-only"], check=False, capture=True)
    (clone / FILE).write_text(yaml.safe_dump(build(ws), sort_keys=False))
    run(["git", "-C", clone, "add", "-A"], capture=True)
    if not out(["git", "-C", clone, "status", "--porcelain"]):
        if not quiet:
            click.echo(f"{name} is up to date.")
        return name
    run(["git", "-C", clone, "commit", "-qm", f"Record the workspace on {socket.gethostname().split('.')[0]}"],
        capture=True)
    if out(["git", "-C", clone, "remote"]):
        run(["git", "-C", clone, "push", "-q"], capture=quiet)
    else:
        run(["gh", "repo", "create", name, "--private", "--source", clone, "--remote", "origin", "--push"],
            capture=quiet)
    if not quiet:
        click.echo(f"Saved {len(ws.sites)} sites and {len(ws.benches)} benches to github.com/{name}")
    return name


def auto_export(ws):
    if ws.cfg.get("auto_export"):
        try:
            export(ws, quiet=True)
        except SystemExit:
            click.echo("Could not update the manifest. Run `creme export`.", err=True)


@cli.command("export")
@click.option("--print", "show", is_flag=True, help="Print the manifest and change nothing.")
def export_cmd(show):
    """Save benches, sites and app branches to a private GitHub repo, for `creme setup` elsewhere."""
    ws = Workspace()
    if show:
        click.echo(yaml.safe_dump(build(ws), sort_keys=False), nl=False)
    else:
        export(ws)
