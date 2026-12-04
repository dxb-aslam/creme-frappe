import click

from .agent import install_git_hook
from .base import cli
from .benches import FRAPPE_APPS, pick_bench
from .config import Workspace
from .util import die, out, run, which


def find_copy(ws, app, skip_bench):
    for b in ws.benches:
        path = ws.bench_path(b) / "apps" / app
        if b != skip_bench and (path / ".git").exists():
            return path
    return None


def install_into_bench(ws, bench, app):
    bp = ws.bench_path(bench)
    python = bp / "env/bin/python"
    if which("uv"):
        run(["uv", "pip", "install", "--python", python, "-e", bp / "apps" / app])
    else:
        run([python, "-m", "pip", "install", "-q", "-e", bp / "apps" / app])
    apps_txt = bp / "sites/apps.txt"
    listed = apps_txt.read_text().split() if apps_txt.exists() else []
    if app not in listed:
        apps_txt.write_text("\n".join(listed + [app]) + "\n")
    run(["bench", "build", "--app", app], cwd=bp)


def repo_owner(ws, app):
    """The first of the user and orgs that has a repo named app."""
    from .setup import github_orgs
    names = github_orgs(ws.cfg) or die("Set github_org in ~/.config/creme/config.yaml")
    user = ws.cfg.get("github_user")
    owners = [n for n in names if n != user] + [n for n in names if n == user]
    for owner in owners:
        if out(["gh", "repo", "view", f"{owner}/{app}", "--json", "name"]):
            return owner
    return ws.cfg.get("github_org") or owners[0]


def get_app(ws, app, bench, branch):
    bp = ws.bench_path(bench)
    dest = bp / "apps" / app
    if dest.exists():
        die(f"{app} is already in {bench}.")
    src = find_copy(ws, app, bench)
    if src:
        # Same repo in another bench: share it with a worktree instead of a second clone.
        current = out(["git", "-C", src, "rev-parse", "--abbrev-ref", "HEAD"])
        if not branch or branch == current:
            branch = current
            run(["git", "-C", src, "worktree", "add", "-b", f"{branch}-{bench}", dest, branch])
        else:
            run(["git", "-C", src, "worktree", "add", dest, branch])
        install_git_hook(dest)
        install_into_bench(ws, bench, app)
        return
    if app in FRAPPE_APPS:
        url = f"https://github.com/frappe/{app}"
        branch = branch or ws.benches[bench]["frappe"]
    else:
        owner = repo_owner(ws, app)
        url = f"git@github.com:{owner}/{app}.git"
    cmd = ["bench", "get-app", url]
    if branch:
        cmd += ["--branch", branch]
    run(cmd, cwd=bp)
    install_git_hook(dest)


@cli.group()
def app():
    """Manage app repos."""


@app.command("new")
@click.argument("name")
@click.option("--bench", "bench_name")
def app_new(name, bench_name):
    """Create an app and a private repo for it, then push."""
    ws = Workspace()
    bench_name = pick_bench(ws, bench_name)
    org = ws.cfg.get("github_org") or die("Set github_org in ~/.config/creme/config.yaml")
    repo = f"{org}/{name}"
    if out(["gh", "repo", "view", repo, "--json", "name"]):
        die(f"{repo} already exists on GitHub. Use `creme app get {name}`.")
    bp = ws.bench_path(bench_name)
    title = name.replace("_", " ").title()
    author = out(["git", "config", "user.name"]) or die("Set git user.name first.")
    email = out(["git", "config", "user.email"]) or die("Set git user.email first.")
    # Answers for bench new-app: title, description, publisher, email; defaults for the rest.
    answers = f"{title}\n{title}\n{author}\n{email}\n" + "\n" * 6
    run(["bench", "new-app", name], cwd=bp, input=answers)
    path = bp / "apps" / name
    if not out(["git", "-C", path, "rev-parse", "HEAD"]):
        run(["git", "-C", path, "add", "-A"])
        run(["git", "-C", path, "commit", "-qm", "Initialize app"])
    install_git_hook(path)
    run(["gh", "repo", "create", repo, "--private", "--source", path, "--remote", "origin", "--push"])
    click.echo(f"{name} created in {bench_name} and pushed to github.com/{repo}")


@app.command("get")
@click.argument("name")
@click.option("--bench", "bench_name")
@click.option("--branch")
def app_get(name, bench_name, branch):
    """Clone an app into a bench, or add a worktree if another bench has it."""
    ws = Workspace()
    get_app(ws, name, pick_bench(ws, bench_name), branch)


def remote_url(path):
    """URL of origin, else upstream (bench get-app names it so), else the first remote."""
    names = out(["git", "-C", path, "remote"]).split()
    for name in ("origin", "upstream", *names):
        if name in names:
            return out(["git", "-C", path, "remote", "get-url", name]) or None
    return None


def repo_state(path, fetch=False):
    """Branch, ahead/behind its upstream (None without one), changed files and origin of a clone."""
    if fetch:
        run(["git", "-C", path, "fetch", "-q"], check=False, capture=True)
    counts = out(["git", "-C", path, "rev-list", "--left-right", "--count", "HEAD...@{u}"]).split()
    return {
        "branch": out(["git", "-C", path, "rev-parse", "--abbrev-ref", "HEAD"]),
        "ahead": int(counts[0]) if len(counts) == 2 else None,
        "behind": int(counts[1]) if len(counts) == 2 else None,
        "changed": len(out(["git", "-C", path, "status", "--porcelain"]).splitlines()),
        "origin": remote_url(path),
    }


@app.command("status")
@click.option("--fetch", is_flag=True, help="git fetch first.")
def app_status(fetch):
    """Branch, ahead/behind and local changes for each app in each bench."""
    ws = Workspace()
    click.echo(f"{'BENCH':14} {'APP':22} {'BRANCH':24} {'AHEAD':>5} {'BEHIND':>6} {'CHANGED':>7}")
    for b in ws.benches:
        apps_dir = ws.bench_path(b) / "apps"
        if not apps_dir.is_dir():
            continue
        for path in sorted(p for p in apps_dir.iterdir() if (p / ".git").exists()):
            st = repo_state(path, fetch)
            ahead = "-" if st["ahead"] is None else st["ahead"]
            behind = "-" if st["behind"] is None else st["behind"]
            click.echo(f"{b:14} {path.name:22} {st['branch']:24} {ahead:>5} {behind:>6} {st['changed']:>7}")
