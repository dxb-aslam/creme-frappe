import os
import re
import sys
import urllib.request
from pathlib import Path

import click

from . import agent, caddy
from .base import cli
from .config import CONFIG_FILE, KEYCHAIN_SERVICE, Workspace, db_root_password, load_config, save_config
from .platform import detect
from .util import die, out, run, which

IANA_TLDS = "https://data.iana.org/TLD/tlds-alpha-by-domain.txt"


def check_tld(tld):
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", tld):
        die(f"Bad TLD: {tld}")
    try:
        text = urllib.request.urlopen(IANA_TLDS, timeout=10).read().decode()
    except OSError:
        click.echo("Could not fetch the IANA TLD list. Skipping the check.")
        return
    if tld.upper() in text.split():
        die(f".{tld} is a real TLD. Pick another one.")


def ensure_bench_cli():
    if which("bench"):
        return
    if which("uv"):
        run(["uv", "tool", "install", "frappe-bench"])
    elif which("pipx"):
        run(["pipx", "install", "frappe-bench"])
    else:
        die("Install uv or pipx, then run `creme init` again.")


def mariadb_login_ok(pw):
    client = which("mariadb") or which("mysql")
    if not client:
        return False
    r = run([client, "-uroot", "-hlocalhost", "-e", "select 1"], capture=True, check=False, env={"MYSQL_PWD": pw})
    return r.returncode == 0


def ensure_db_password(cfg, plat):
    pw = db_root_password(cfg, required=False)
    if pw and mariadb_login_ok(pw):
        return
    if not pw:
        pw = click.prompt("MariaDB root password to use", hide_input=True, confirmation_prompt=True)
    if not mariadb_login_ok(pw):
        if not click.confirm("MariaDB root does not accept that password. Set it as the root password now?"):
            die("Set the MariaDB root password, then run `creme init` again.")
        quoted = pw.replace("\\", "\\\\").replace("'", "\\'")
        sql = (
            "ALTER USER 'root'@'localhost' IDENTIFIED VIA mysql_native_password "
            f"USING PASSWORD('{quoted}') OR unix_socket;\nFLUSH PRIVILEGES;\n"
        )
        run(plat.mariadb_admin_cmd(), input=sql, capture=True)
        if not mariadb_login_ok(pw):
            die("Still can't log in to MariaDB as root. Check it by hand.")
    if sys.platform == "darwin":
        run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", "root", "-w", pw],
            capture=True, secret=[pw])
        cfg.pop("mariadb_root_password", None)
    else:
        cfg["mariadb_root_password"] = pw
    save_config(cfg)


def ensure_git_identity():
    """Commits go out under the user's own name. Ask only when git has none."""
    for key, label, field in (("user.name", "Your name for git commits", ".name"),
                              ("user.email", "Your email for git commits", ".email")):
        if out(["git", "config", key]):
            continue
        value = click.prompt(label, default=out(["gh", "api", "user", "-q", field]) or None)
        run(["git", "config", "--global", key, value])


@cli.command()
def init():
    """Install and configure MariaDB, Redis, dnsmasq, Caddy and pm2. Safe to rerun."""
    plat = detect()
    first = not CONFIG_FILE.exists()
    cfg = load_config()
    if first:
        cfg["workspace"] = click.prompt("Workspace folder", default=str(Path.cwd() / "creme"))
        cfg["github_user"] = click.prompt("GitHub user", default=out(["gh", "api", "user", "-q", ".login"]) or "")
        cfg["github_org"] = click.prompt("GitHub org for your Frappe apps", default=cfg["github_user"])
    ensure_git_identity()
    if "agent_no_attribution" not in cfg:
        cfg["agent_no_attribution"] = click.confirm(
            "Turn off Claude Code's Co-Authored-By lines and PR footers in all your projects "
            "(~/.claude/settings.json)?", default=True)
    check_tld(cfg["tld"])
    # Hooks and the desktop app start creme with a short PATH; keep this one for later runs.
    cfg["path"] = os.environ.get("PATH", "")
    save_config(cfg)

    plat.check_system(cfg)
    plat.install_deps()
    ensure_bench_cli()
    plat.setup_mariadb()
    ensure_db_password(cfg, plat)

    ws = Workspace(cfg)
    for d in (ws.root, ws.benches_dir, ws.logs):
        d.mkdir(parents=True, exist_ok=True)
    if not ws.registry_file.exists():
        ws.save()

    plat.setup_dns(cfg)
    plat.setup_caddy(ws)
    caddy.ensure(ws, plat)
    agent.install(ws)
    click.echo(f"Workspace ready at {ws.root}\n")
    from .doctor import run_checks
    run_checks(ws, plat)


@cli.command("serve-lan")
@click.option("--off", is_flag=True, help="Go back to this machine only.")
def serve_lan(off):
    """Let other devices reach the sites (Linux server, Tailscale if present)."""
    plat = detect()
    if plat.name != "linux":
        die("serve-lan is for Linux servers.")
    cfg = load_config()
    if off:
        cfg.pop("lan_ip", None)
    else:
        ip = (out(["tailscale", "ip", "-4"]).split() or out(["hostname", "-I"]).split() or [None])[0]
        if not ip:
            die("Could not find this server's IP.")
        cfg["lan_ip"] = ip
    save_config(cfg)
    plat.setup_dns(cfg)
    if off:
        click.echo("Sites are local only again.")
        return
    tld = cfg["tld"]
    click.echo(f"Caddy already listens on all interfaces. *.{tld} now resolves to {ip} on this server.")
    click.echo("Point other devices at this server for ." + tld + ":")
    if which("tailscale"):
        click.echo(f"  Tailscale admin > DNS > Add nameserver > Custom: {ip}, restrict to domain: {tld}")
        click.echo("  That covers phones and tablets on the tailnet too.")
    else:
        click.echo(f"  Split DNS on your router or devices: send {tld} to {ip}")
        click.echo(f"  dnsmasq line for a router: server=/{tld}/{ip}")
    click.echo("Open port 80 and 53 in the firewall if one is on (e.g. `sudo ufw allow 80,53/tcp && sudo ufw allow 53/udp`).")
