import os
import re
import secrets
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


def check_domain(domain, plat):
    if plat.name != "linux":
        die("--domain is for Linux servers that the internet can reach.")
    if not re.fullmatch(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", domain):
        die(f"Bad domain: {domain}")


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


def root_never_had_password(plat):
    """Ubuntu's MariaDB lets root in over the socket and marks the password "invalid"."""
    r = run([*plat.mariadb_admin_cmd(), "-N", "-e",
             "select json_value(Priv, '$.authentication_string') from mysql.global_priv "
             "where User='root' and Host='localhost'"], capture=True, check=False)
    return r.returncode == 0 and r.stdout.strip() == "invalid"


def set_root_password(plat, pw):
    quoted = pw.replace("\\", "\\\\").replace("'", "\\'")
    sql = (
        "ALTER USER 'root'@'localhost' IDENTIFIED VIA mysql_native_password "
        f"USING PASSWORD('{quoted}') OR unix_socket;\nFLUSH PRIVILEGES;\n"
    )
    run(plat.mariadb_admin_cmd(), input=sql, capture=True, secret=[pw])
    if not mariadb_login_ok(pw):
        die("Still can't log in to MariaDB as root. Check it by hand.")


def ensure_db_password(cfg, plat, fresh=False, ask=True):
    """fresh: init just installed MariaDB, so creme picks the root password and nobody types it."""
    pw = db_root_password(cfg, required=False)
    if pw and mariadb_login_ok(pw):
        return
    if not pw and fresh:
        pw = secrets.token_urlsafe(18)
        set_root_password(plat, pw)
    else:
        if not ask or not sys.stdin.isatty():
            die("MariaDB has a root password creme doesn't know. Run `creme init` in your own terminal to enter it.")
        if not pw:
            pw = click.prompt("MariaDB root password to use", hide_input=True, confirmation_prompt=True)
        if not mariadb_login_ok(pw):
            if not click.confirm("MariaDB root does not accept that password. Set it as the root password now?"):
                die("Set the MariaDB root password, then run `creme init` again.")
            set_root_password(plat, pw)
    if sys.platform == "darwin":
        run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", "root", "-w", pw],
            capture=True, secret=[pw])
        cfg.pop("mariadb_root_password", None)
    else:
        cfg["mariadb_root_password"] = pw
    save_config(cfg)


def ensure_git_identity(ask=True):
    """Commits go out under the user's own name. Ask only when git has none."""
    for key, label, field in (("user.name", "Your name for git commits", ".name"),
                              ("user.email", "Your email for git commits", ".email")):
        if out(["git", "config", key]):
            continue
        guess = out(["gh", "api", "user", "-q", field]) or None
        if not ask:
            if not guess:
                die(f"git has no {key}. Set it with `git config --global {key} ...`, then run init again.")
            value = guess
        else:
            value = click.prompt(label, default=guess)
        run(["git", "config", "--global", key, value])


def github_orgs(cfg):
    """The GitHub user and every org whose repos hold the user's Frappe apps, no repeats."""
    names = [cfg.get("github_user"), cfg.get("github_org"), *(cfg.get("github_orgs") or [])]
    return list(dict.fromkeys(n for n in names if n))


@cli.command()
@click.option("--workspace", help="Workspace folder. Default: creme in the current folder.")
@click.option("--github-user", help="Your GitHub login.")
@click.option("--github-org", "orgs", multiple=True, help="GitHub org with your Frappe apps. Repeat or comma separate.")
@click.option("--attribution/--no-attribution", "attribution", default=None,
              help="Leave Claude Code's Co-Authored-By lines on, or turn them off in ~/.claude/settings.json.")
@click.option("--domain", help="Real domain for a public Linux server, e.g. dev.example.com. Sites get HTTPS.")
@click.option("--yes", is_flag=True, help="Ask nothing. Use the flags and the defaults.")
@click.option("--print-sudo", is_flag=True, help="Print the commands init needs sudo for, and change nothing.")
def init(workspace, github_user, orgs, attribution, domain, yes, print_sudo):
    """Install and configure MariaDB, Redis, dnsmasq, Caddy and pm2. Safe to rerun."""
    plat = detect()
    first = not CONFIG_FILE.exists()
    cfg = load_config()
    orgs = [o.strip() for o in ",".join(orgs).split(",") if o.strip()]

    def ask(text, default, given):
        if given:
            return given
        return default if yes else click.prompt(text, default=default)

    if first or workspace:
        cfg["workspace"] = ask("Workspace folder", str(Path.cwd() / "creme"), workspace)
    if first or github_user:
        cfg["github_user"] = ask("GitHub user", out(["gh", "api", "user", "-q", ".login"]) or "", github_user)
    if first or orgs:
        first_org = ask("GitHub org for your Frappe apps", cfg["github_user"], orgs[0] if orgs else None)
        cfg["github_org"] = first_org
        cfg["github_orgs"] = list(dict.fromkeys([first_org, *orgs[1:]]))
    if domain:
        check_domain(domain, plat)
        if Workspace(cfg).sites and domain != cfg.get("domain"):
            die("This workspace already has sites on another address. Use a new workspace for a new domain.")
        cfg["domain"] = domain
    if print_sudo:
        lines = plat.sudo_commands(cfg, Workspace(cfg))
        click.echo("\n".join(lines) if lines else "Nothing left that needs sudo.")
        return
    ensure_git_identity(ask=not yes)
    if attribution is not None:
        cfg["agent_no_attribution"] = not attribution
    elif "agent_no_attribution" not in cfg:
        cfg["agent_no_attribution"] = yes or click.confirm(
            "Turn off Claude Code's Co-Authored-By lines and PR footers in all your projects "
            "(~/.claude/settings.json)?", default=True)
    if not cfg.get("domain"):
        check_tld(cfg["tld"])
    # Hooks and the desktop app start creme with a short PATH; keep this one for later runs.
    cfg["path"] = os.environ.get("PATH", "")
    save_config(cfg)

    plat.check_system(cfg)
    fresh_db = not (which("mariadb") or which("mysql"))
    plat.install_deps(cfg)
    ensure_bench_cli()
    plat.setup_mariadb()
    if not fresh_db and plat.name == "linux" and not db_root_password(cfg, required=False):
        fresh_db = root_never_had_password(plat)
    ensure_db_password(cfg, plat, fresh=fresh_db, ask=not yes)

    ws = Workspace(cfg)
    for d in (ws.root, ws.benches_dir, ws.logs):
        d.mkdir(parents=True, exist_ok=True)
    if not ws.registry_file.exists():
        ws.save()

    plat.setup_dns(cfg)
    plat.setup_caddy(ws)
    if ws.domain:
        plat.setup_boot()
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
    if cfg.get("domain"):
        die(f"Sites on {cfg['domain']} are public already.")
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
