import json
import secrets
from pathlib import Path

import click

from . import caddy, frappe_py, procs
from .base import cli
from .config import Workspace, db_root_password
from .platform import detect
from .util import die, port_open, run, which

FRAPPE_APPS = {
    "erpnext", "hrms", "payments", "crm", "helpdesk", "insights", "lms", "builder",
    "print_designer", "wiki", "drive", "gameplan", "raven", "webshop", "ecommerce_integrations",
    "lending", "healthcare", "education", "non_profit", "hospitality",
}


def default_python(frappe_branch):
    wanted = ["python3.14", "python3.13"] if frappe_branch in ("version-16", "develop") else [
        "python3.11", "python3.12", "python3.10"]
    return next((p for p in wanted if which(p)), None)


def set_ports(ws, bench):
    p = ws.ports(bench)
    cwd = ws.bench_path(bench)
    values = [
        ("webserver_port", p["web"]),
        ("socketio_port", p["socketio"]),
        ("file_watcher_port", p["watcher"]),
        ("redis_cache", f"redis://127.0.0.1:{p['redis_cache']}"),
        ("redis_queue", f"redis://127.0.0.1:{p['redis_queue']}"),
        ("redis_socketio", f"redis://127.0.0.1:{p['redis_queue']}"),
    ]
    for key, value in values:
        flag = ["-p"] if isinstance(value, int) else []
        run(["bench", "set-config", "-g", *flag, key, value], cwd=cwd)
    run(["bench", "setup", "redis"], cwd=cwd)
    run(["bench", "setup", "procfile"], cwd=cwd, input="y\n")


def bench_has_app(ws, bench, app):
    return (ws.bench_path(bench) / "apps" / app).is_dir()


def pick_bench(ws, bench):
    if bench:
        ws.bench(bench)
        return bench
    if len(ws.benches) == 1:
        return next(iter(ws.benches))
    die("Pass --bench. Known: " + (", ".join(ws.benches) or "none, run `creme bench new` first"))


def ensure_up(ws, bench, wait=False):
    """Start what a bench needs. Returns True if it was already running."""
    plat = detect()
    if not port_open(3306):
        plat.start_mariadb()
    if not caddy.running():
        caddy.ensure(ws, plat)
    if procs.running(bench):
        return True
    procs.start_bench(ws, bench)
    if wait:
        from .util import wait_port
        if not wait_port(ws.ports(bench)["web"]):
            die(f"Bench {bench} did not come up. See `creme logs`.")
    return False


# ---- bench ---------------------------------------------------------------

@cli.group()
def bench():
    """Manage benches."""


@bench.command("new")
@click.argument("name")
@click.option("--frappe", "frappe_branch", required=True, help="Frappe branch, e.g. version-15")
@click.option("--python", "python", help="Python binary, e.g. python3.11")
@click.option("--index", type=int, help="Port block. Defaults to the next free one.")
def bench_new(name, frappe_branch, python, index):
    """Create a bench with its own port block."""
    ws = Workspace()
    if name in ws.benches:
        if not (ws.bench_path(name) / "apps/frappe").is_dir():
            die(f"Bench {name} is in the registry but its folder is missing. Remove it from creme.yaml first.")
        # bench init already ran; a later step failed. Finish the setup.
        click.echo(f"Bench {name} exists. Setting its ports again.")
        set_ports(ws, name)
        p = ws.ports(name)
        click.echo(f"Bench {name} ready. web {p['web']}, socketio {p['socketio']}")
        return
    used = {b["index"] for b in ws.benches.values()}
    if index is None:
        index = max(used) + 1 if used else ws.cfg.get("first_index", 0)
    elif index in used:
        die(f"Index {index} is taken.")
    path = ws.bench_path(name)
    if path.exists():
        die(f"{path} already exists.")
    ws.benches_dir.mkdir(parents=True, exist_ok=True)
    python = python or default_python(frappe_branch)
    cmd = ["bench", "init", path, "--frappe-branch", frappe_branch, "--skip-redis-config-generation"]
    if python:
        cmd += ["--python", python]
    run(cmd, cwd=ws.benches_dir)
    ws.benches[name] = {"frappe": frappe_branch, "index": index}
    if python:
        ws.benches[name]["python"] = python
    ws.save()
    set_ports(ws, name)
    p = ws.ports(name)
    click.echo(f"Bench {name} ready. web {p['web']}, socketio {p['socketio']}")


@bench.command("list")
def bench_list():
    """List benches."""
    ws = Workspace()
    st = procs.statuses()
    for name, b in ws.benches.items():
        state = "running" if procs.running(name, st) else "stopped"
        click.echo(f"{name:16} {b['frappe']:12} web {ws.ports(name)['web']}  {state}")


# ---- site ----------------------------------------------------------------

def new_admin_password(ws):
    """Random on a public server. On a dev machine it is the one from the config."""
    return secrets.token_urlsafe(18) if ws.domain else str(ws.cfg.get("admin_password") or "admin")


def save_admin_password(config_file, pw):
    data = json.loads(config_file.read_text())
    data["admin_password"] = pw
    config_file.write_text(json.dumps(data, indent=1, sort_keys=True))
    config_file.chmod(0o600)


@cli.group()
def site():
    """Manage sites."""


@site.command("add")
@click.argument("name")
@click.option("--bench", "bench_name")
@click.option("--apps", default="", help="Comma separated, e.g. erpnext,experts")
@click.option("--primary", help="App this site is the main site for. Defaults to the last app.")
@click.option("--company", help="Company for the setup wizard. Asked for when ERPNext is installed.")
@click.option("--abbr", help="Company abbreviation. Defaults to the initials.")
@click.option("--sample-data/--no-sample-data", default=True, help="Add sample items, customers and suppliers.")
@click.option("--from-backup", "backup", type=click.Path(exists=True, dir_okay=False),
              help="Database backup (.sql.gz) on this machine to restore into the new site.")
@click.option("--public-files", type=click.Path(exists=True, dir_okay=False), help="Public files tar from the same backup.")
@click.option("--private-files", type=click.Path(exists=True, dir_okay=False), help="Private files tar from the same backup.")
def site_add(name, bench_name, apps, primary, company, abbr, sample_data, backup, public_files, private_files):
    """Create <name>.<tld>, install apps and finish the setup wizard, or restore a backup."""
    from . import sitesetup
    from .apps import get_app

    ws = Workspace()
    full = ws.site_name(name)
    if full in ws.sites:
        die(f"{full} already exists.")
    bench_name = pick_bench(ws, bench_name)
    bp = ws.bench_path(bench_name)
    app_list = [a.strip() for a in apps.split(",") if a.strip()]
    if not backup and sitesetup.needs_company(app_list):
        company = sitesetup.ask_company(full, company)
    for app in app_list:
        if not bench_has_app(ws, bench_name, app):
            get_app(ws, app, bench_name, None)
    pw = db_root_password(ws.cfg)
    admin_pw = new_admin_password(ws)
    cmd = ["bench", "new-site", full, "--db-root-password", pw, "--admin-password", admin_pw]
    for app in app_list:
        cmd += ["--install-app", app]
    if not port_open(3306):
        detect().start_mariadb()
    run(cmd, cwd=bp, secret=[pw, admin_pw])
    if backup:
        if ws.domain:
            # A copy must not email real people or run the original's jobs.
            for key in ("mute_emails", "pause_scheduler"):
                run(["bench", "--site", full, "set-config", "-p", key, "1"], cwd=bp)
        restore = ["bench", "--site", full, "restore", Path(backup).resolve(), "--db-root-password", pw]
        if public_files:
            restore += ["--with-public-files", Path(public_files).resolve()]
        if private_files:
            restore += ["--with-private-files", Path(private_files).resolve()]
        run(restore, cwd=bp, secret=[pw])
        if ws.domain:
            # The backup may carry a weak password, and this site is on the internet.
            # restore's own --admin-password doesn't change it.
            run(["bench", "--site", full, "set-admin-password", admin_pw], cwd=bp, secret=[admin_pw])
        run(["bench", "--site", full, "migrate"], cwd=bp)
        click.echo("Restored. " + ("Old passwords are cleared, emails are muted and the scheduler is paused"
                                   if ws.domain else "Users and passwords are the ones in the backup")
                   + "; `creme open` still logs you in.")
    run(["bench", "--site", full, "set-config", "-p", "developer_mode", "1"], cwd=bp)
    # Without a port, Frappe adds the bench's own in developer mode, and that one is closed outside.
    host = ws.url(full) + (":443" if ws.domain else "")
    run(["bench", "--site", full, "set-config", "host_name", host], cwd=bp)
    if ws.domain:
        save_admin_password(bp / "sites" / full / "site_config.json", admin_pw)
        click.echo(f"The Administrator password is in {bp / 'sites' / full / 'site_config.json'}")
        # The browser opens live updates on this port. The bench's own port is not open to the internet.
        run(["bench", "--site", full, "set-config", "-p", "socketio_port", "443"], cwd=bp)
    ws.sites[full] = {"bench": bench_name, "apps": app_list}
    primary = primary or (app_list[-1] if app_list else None)
    if primary:
        ws.sites[full]["primary_for"] = primary
    if backup and ws.domain:
        # Before Caddy serves the site.
        frappe_py.call(ws, full, frappe_py.CLEAR_LOGINS)
    ws.save()
    caddy.refresh(ws)
    if not backup:
        # A restored site already went through the wizard.
        sitesetup.finish_setup(ws, full, company, abbr)
        if sample_data and sitesetup.needs_company(app_list):
            sitesetup.seed(ws, full)
    from .manifest import auto_export
    auto_export(ws)
    click.echo(f"Site ready: {ws.url(full)}  (run `creme up {name}` if the bench is stopped)")


@site.command("drop")
@click.argument("name")
@click.option("--yes", is_flag=True, help="Skip the question.")
def site_drop(name, yes):
    """Drop a site and its database."""
    ws = Workspace()
    full, s = ws.site(name)
    if not yes:
        click.confirm(f"Drop {full} and its database? This can't be undone", abort=True)
    pw = db_root_password(ws.cfg)
    run(["bench", "drop-site", full, "--db-root-password", pw, "--force"],
        cwd=ws.bench_path(s["bench"]), secret=[pw])
    del ws.sites[full]
    ws.save()
    caddy.refresh(ws)
    from .manifest import auto_export
    auto_export(ws)
    click.echo(f"Dropped {full}")


# ---- up / down / status / logs --------------------------------------------

def target_benches(ws, target):
    if target in (None, "all"):
        return list(ws.benches)
    if target in ws.benches:
        return [target]
    _, s = ws.site(target)
    return [s["bench"]]


@cli.command()
@click.argument("target", required=False)
@click.option("--no-open", is_flag=True, help="Don't open the site in the browser.")
def up(target, no_open):
    """Start the benches behind a site, or all of them.

    A single site also opens in the browser as Administrator."""
    ws = Workspace()
    plat = detect()
    if not port_open(3306):
        plat.start_mariadb()
    caddy.ensure(ws, plat)
    st = procs.statuses()
    for b in target_benches(ws, target):
        if procs.running(b, st):
            click.echo(f"{b}: already running")
        else:
            procs.start_bench(ws, b)
            click.echo(f"{b}: started")
    for name in sorted(ws.sites):
        if ws.sites[name]["bench"] in target_benches(ws, target):
            click.echo(f"  {ws.url(name)}")
    if target and not no_open and target not in ws.benches and target != "all":
        from .access import login
        login(ws, ws.site(target)[0], "Administrator")


@cli.command()
@click.argument("target", required=False)
def down(target):
    """Stop the benches behind a site, or all of them."""
    ws = Workspace()
    for b in target_benches(ws, target):
        procs.stop_bench(b)
        click.echo(f"{b}: stopped")


@cli.command()
def status():
    """Show sites, benches and what is running."""
    ws = Workspace()
    st = procs.statuses()
    click.echo(f"caddy {'up' if caddy.running() else 'down'}, mariadb {'up' if port_open(3306) else 'down'}")
    if not ws.sites:
        click.echo("No sites yet. `creme site add <name> --bench <bench> --apps ...`")
    for name in sorted(ws.sites):
        s = ws.sites[name]
        state = "running" if procs.running(s["bench"], st) else "stopped"
        click.echo(f"{name:28} {s['bench']:14} :{ws.ports(s['bench'])['web']:<6} {state:8} {','.join(s.get('apps', []))}")


@cli.command()
@click.argument("target")
@click.option("-n", "--lines", default=100)
@click.option("-f", "--follow", is_flag=True)
def logs(target, lines, follow):
    """Show bench logs for a site or bench."""
    ws = Workspace()
    b = target_benches(ws, target)[0]
    procs.show_logs(b, lines, follow)


# ---- which ---------------------------------------------------------------

def site_for(ws, bench, app):
    names = ws.sites_on(bench)
    for test in (
        lambda s: app and s.get("primary_for") == app,
        lambda s: app and app in s.get("apps", []),
        lambda s: True,
    ):
        for n in names:
            if test(ws.sites[n]):
                return n
    return None


@cli.command("which")
@click.option("--cwd", default=".", help="Folder to look up.")
@click.option("--ensure-up", "start", is_flag=True, help="Start the bench if it is stopped.")
@click.option("--json", "as_json", is_flag=True)
@click.option("--quiet", is_flag=True, help="Print nothing outside the workspace.")
def which_cmd(cwd, start, as_json, quiet):
    """Map a folder to its app, site, bench and URL."""
    ws = Workspace()
    if quiet:
        # This is the session start hook: bring the agent rules up to date after a creme update.
        from .agent import sync_rules
        try:
            if (ws.root / "CLAUDE.md").exists():
                sync_rules(ws)
        except OSError:
            pass
    path = Path(cwd).expanduser().resolve()
    try:
        rel = path.relative_to(ws.benches_dir.resolve())
    except ValueError:
        if quiet:
            return
        die(f"{path} is not inside {ws.benches_dir}")
    if not rel.parts or rel.parts[0] not in ws.benches:
        if quiet:
            return
        die(f"{path} is not inside a registered bench")
    bench_name = rel.parts[0]
    app = rel.parts[2] if len(rel.parts) >= 3 and rel.parts[1] == "apps" else None
    site_name = site_for(ws, bench_name, app)
    state = "running" if procs.running(bench_name) else "stopped"
    if start and state == "stopped":
        ensure_up(ws, bench_name)
        state = "starting"
    info = {
        "app": app,
        "bench": bench_name,
        "frappe": ws.benches[bench_name]["frappe"],
        "web_port": ws.ports(bench_name)["web"],
        "site": site_name,
        "url": ws.url(site_name) if site_name else None,
        "state": state,
        "other_sites": [n for n in ws.sites_on(bench_name) if n != site_name],
    }
    if as_json:
        click.echo(json.dumps(info))
        return
    click.echo("creme workspace")
    for k in ("app", "site", "url", "bench", "frappe", "web_port", "state"):
        if info[k]:
            click.echo(f"{k}: {info[k]}")
    if info["other_sites"]:
        click.echo("other sites on this bench: " + ", ".join(info["other_sites"]))
    if not site_name:
        click.echo(f"No site on this bench yet. `creme site add <name> --bench {bench_name} --apps ...`")

