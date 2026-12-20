import socket
from pathlib import Path

import click

from . import agent, caddy, procs
from .config import CONFIG_DIR
from .base import cli
from .config import Workspace, db_root_password
from .platform import detect
from .setup import mariadb_login_ok
from .util import http_head, out, port_open, which


def mariadb_ok(cfg):
    pw = db_root_password(cfg, required=False)
    return bool(pw) and mariadb_login_ok(pw)


def local_dns(ws, plat):
    want = ws.cfg.get("lan_ip") or "127.0.0.1"
    got = lookup(f"doctor.{ws.tld}")
    return "DNS", got == want, f"doctor.{ws.tld} -> {got or 'nothing'}", plat.dns_fix(ws.cfg)


def public_checks(ws, plat):
    hosts = [h for site in sorted(ws.sites)
             for h in (site, *(ws.side_host(site, s) for s in ws.sites[site].get("side", [])))]
    lost = [h for h in hosts if not lookup(h)]
    detail = "no DNS for " + ", ".join(lost) if lost else f"{len(hosts)} address(es) on {ws.domain} resolve"
    yield "DNS", not lost, detail, plat.dns_fix(ws.cfg)
    yield "Start at boot", plat.lingers(), "benches left up come back after a reboot", "creme init"


def lookup(host):
    try:
        return socket.gethostbyname(host)
    except OSError:
        return None


def checks(ws, plat):
    if ws.domain:
        yield from public_checks(ws, plat)
    else:
        yield local_dns(ws, plat)

    yield "MariaDB", mariadb_ok(ws.cfg), "root login on localhost", (
        plat.mariadb_fix() if not port_open(3306) else "Root login failed. Run `creme init` to set the password.")
    yield "Redis", bool(which("redis-server")), "redis-server binary", plat.install_hint("redis")

    for tool, fix in [
        ("bench", "uv tool install frappe-bench  (or pipx install frappe-bench)"),
        ("pm2", "npm install -g pm2"),
        ("node", "Install Node 18 or newer"),
        ("yarn", "npm install -g yarn"),
        ("caddy", plat.install_hint("caddy")),
        ("git", plat.install_hint("git")),
        ("gh", "Install the GitHub CLI: https://cli.github.com"),
    ]:
        if tool == "pm2" and procs.systemd(ws.cfg):
            continue
        yield tool, bool(which(tool)), which(tool) or "not found", fix

    yield "Caddy", caddy.running(), "admin API on localhost:2019", "creme up"
    headers = http_head("http://127.0.0.1:80/")
    server = (headers.get("Server") if headers else None) or "nothing"
    if ws.sites or headers:
        yield "Port 80", "Caddy" in server, f"answered by {server}", (
            "Something else holds port 80. Stop it, then `creme up`." if headers else "creme up")
    else:
        yield "Port 80", True, "free (Caddy listens once there is a site)", ""

    st = procs.statuses()
    for b in ws.benches:
        p = ws.ports(b)
        if procs.running(b, st):
            yield f"Bench {b}", port_open(p["web"]), f"web on {p['web']}", f"creme logs {b}"
        else:
            taken = [f"{k} {v}" for k, v in p.items() if port_open(v)]
            yield f"Bench {b} ports", not taken, "free" if not taken else "taken: " + ", ".join(taken), (
                "Another process uses these ports. Stop it, or recreate the bench with a free --index.")

    yield from agent_checks(ws)
    yield from setup_checks(ws)

    opener = plat.opener()
    yield "Browser", bool(opener), str(opener or "none"), {
        "macos": "`open` should always exist",
        "linux": "sudo apt-get install xdg-utils",
        "wsl": "sudo apt-get install wslu",
    }[plat.name]


def agent_checks(ws):
    for path, body in agent.rules_files(ws).items():
        state = agent.managed_state(path, body)
        fix = (f"Merge your edits into {path.name}.new, then move it over {path.name}. Notes go in CLAUDE.local.md."
               if state == "edited" else "creme agent sync")
        yield f"Rules {path.name}", state == "current", f"{state}: {path}", fix

    style = CONFIG_DIR / "commit-style.md"
    yield "Commit style", style.exists(), str(style), "creme agent sync"

    places = [ws.root / ".claude/settings.json"]
    if ws.cfg.get("agent_no_attribution"):
        places.append(Path.home() / ".claude/settings.json")
    off = [p for p in places if agent.attribution_off(p)]
    yield "Attribution off", len(off) == len(places), ", ".join(str(p) for p in places), "creme agent sync"

    name, email = out(["git", "config", "user.name"]), out(["git", "config", "user.email"])
    yield "Git identity", bool(name and email), f"{name or '?'} <{email or '?'}>", (
        "git config --global user.name \"Your Name\"; git config --global user.email you@example.com")

    states = {}
    for repo in agent.app_repos(ws):
        states.setdefault(agent.hook_state(repo), []).append(f"{repo.parent.parent.name}/{repo.name}")
    bad = {k: v for k, v in states.items() if k in ("missing", "stale")}
    detail = ", ".join(f"{len(v)} {k}" for k, v in sorted(states.items())) or "no app repos"
    if states.get("foreign"):
        detail += " (own hook kept: " + ", ".join(states["foreign"]) + ")"
    yield "commit-msg hooks", not bad, detail, "creme agent sync"


def setup_checks(ws):
    from .guided import disk_benches, disk_sites
    from .setup import github_orgs
    owners = github_orgs(ws.cfg)
    if which("gh") and owners:
        hidden = [o for o in owners if not out(["gh", "api", f"users/{o}", "-q", ".login"])]
        yield "GitHub access", not hidden, ", ".join(owners) + (f" (can't see: {', '.join(hidden)})" if hidden else ""), (
            "gh auth login, and check the org names in ~/.config/creme/config.yaml")
    on_disk = disk_benches(ws)
    stray = [b for b in on_disk if b not in ws.benches]
    stray += [f"{b}/{s}" for b in on_disk for s in disk_sites(ws, b) if s not in ws.sites]
    missing = [b for b in ws.benches if b not in on_disk]
    missing += [s for s, v in ws.sites.items() if v.get("bench") in on_disk and s not in disk_sites(ws, v["bench"])]
    detail = "match" if not (stray or missing) else "; ".join(
        x for x in (stray and "only on disk: " + ", ".join(stray), missing and "only in creme.yaml: " + ", ".join(missing)) if x)
    yield "creme.yaml vs disk", not (stray or missing), detail, "creme setup scan shows them. Fix creme.yaml or the folders by hand."


def run_checks(ws, plat):
    failed = 0
    for name, ok, detail, fix in checks(ws, plat):
        mark = click.style("ok  ", fg="green") if ok else click.style("FAIL", fg="red")
        click.echo(f"{mark} {name:20} {detail}")
        if not ok:
            failed += 1
            click.echo(f"     fix: {fix}")
    click.echo("All good." if not failed else f"{failed} problem(s).")
    return failed


@cli.command()
def doctor():
    """Check DNS, ports, Caddy, MariaDB, Redis and the browser opener."""
    raise SystemExit(1 if run_checks(Workspace(), detect()) else 0)
