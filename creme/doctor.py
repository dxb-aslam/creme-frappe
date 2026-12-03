import socket

import click

from . import caddy, procs
from .base import cli
from .config import Workspace, db_root_password
from .platform import detect
from .setup import mariadb_login_ok
from .util import http_head, port_open, which


def mariadb_ok(cfg):
    pw = db_root_password(cfg, required=False)
    return bool(pw) and mariadb_login_ok(pw)


def checks(ws, plat):
    tld = ws.tld
    want = ws.cfg.get("lan_ip") or "127.0.0.1"
    try:
        got = socket.gethostbyname(f"doctor.{tld}")
    except OSError:
        got = None
    yield "DNS", got == want, f"doctor.{tld} -> {got or 'nothing'}", plat.dns_fix(ws.cfg)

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

    opener = plat.opener()
    yield "Browser", bool(opener), str(opener or "none"), {
        "macos": "`open` should always exist",
        "linux": "sudo apt-get install xdg-utils",
        "wsl": "sudo apt-get install wslu",
    }[plat.name]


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
