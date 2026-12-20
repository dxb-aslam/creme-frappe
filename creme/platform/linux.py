import getpass
import grp
import os
import sys

import click

from ..util import die, out, port_open, resolves_to, run, sudo_run, sudo_write, which

name = "linux"
DEFAULT_DNS_PORT = 5353

APT_PACKAGES = [
    "mariadb-server", "mariadb-client", "redis-server", "dnsmasq", "git", "curl", "pkg-config",
    "libmariadb-dev", "python3-dev", "python3-venv", "build-essential",
]

CADDY_REPO = (
    "curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key"
    " | sudo gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg"
    " && curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt"
    " | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null"
)

MARIADB_CNF = """[mysqld]
character-set-client-handshake = FALSE
character-set-server = utf8mb4
collation-server = utf8mb4_unicode_ci

[mysql]
default-character-set = utf8mb4
"""
MARIADB_CNF_PATH = "/etc/mysql/mariadb.conf.d/99-creme.cnf"


def sudo(*args):
    """sudo that won't hang when there is no terminal (e.g. in the session hook)."""
    if sys.stdin.isatty():
        return run(["sudo", *args]).returncode == 0
    r = run(["sudo", "-n", *args], check=False, capture=True)
    if r.returncode:
        click.echo(f"Needs sudo: run `sudo {' '.join(args)}`", err=True)
    return r.returncode == 0


def check_system(cfg):
    if not which("apt-get"):
        die("Only apt based systems (Ubuntu, Debian) are supported.")


def missing_packages(cfg):
    # A real domain has its own DNS.
    return [p for p in APT_PACKAGES if not (p == "dnsmasq" and cfg.get("domain"))
            and "install ok installed" not in out(["dpkg-query", "-W", "-f=${Status}", p])]


def install_deps(cfg, plan=None):
    need = missing_packages(cfg)
    if need:
        sudo_run(["apt-get", "update", "-q"], plan)
        sudo_run(["apt-get", "install", "-y", "-q", *need], plan)
    if not which("caddy"):
        sudo_run(["apt-get", "install", "-y", "-q", "debian-keyring", "debian-archive-keyring", "apt-transport-https", "gpg"], plan)
        if plan is not None:
            plan.append(CADDY_REPO)
        else:
            run(["bash", "-c", CADDY_REPO])
        sudo_run(["apt-get", "update", "-q"], plan)
        sudo_run(["apt-get", "install", "-y", "-q", "caddy"], plan)
    if plan is not None:
        return
    if not which("node"):
        die("Install Node 18 or newer (for example with nvm), then run `creme init` again.")
    npm = [p for p in (("yarn",) if cfg.get("domain") else ("pm2", "yarn")) if not which(p)]
    if npm:
        if run(["npm", "install", "-g", *npm], check=False).returncode:
            run(["sudo", "npm", "install", "-g", *npm])
    if not which("gh"):
        click.echo("GitHub CLI not found. App repo commands need it: https://cli.github.com")


def service_on(name):
    return out(["systemctl", "is-enabled", name]) == "enabled" and out(["systemctl", "is-active", name]) == "active"


def setup_mariadb(plan=None):
    if sudo_write(MARIADB_CNF_PATH, MARIADB_CNF, plan) and port_open(3306):
        sudo_run(["systemctl", "restart", "mariadb"], plan)
    if not service_on("mariadb"):
        sudo_run(["systemctl", "enable", "--now", "mariadb"], plan)


def start_mariadb():
    if not port_open(3306):
        sudo("systemctl", "start", "mariadb")


def mariadb_admin_cmd():
    return ["sudo", "mariadb"]


def dns_conf(cfg, default_port=DEFAULT_DNS_PORT):
    tld, lan = cfg["tld"], cfg.get("lan_ip")
    if lan:
        # Other devices can only ask port 53.
        return (f"port=53\nlisten-address=127.0.0.1,{lan}\nbind-interfaces\naddress=/{tld}/{lan}\n", "127.0.0.1")
    port = int(cfg.get("dns_port") or default_port)
    server = "127.0.0.1" if port == 53 else f"127.0.0.1:{port}"
    return (f"port={port}\nlisten-address=127.0.0.1\nbind-interfaces\naddress=/{tld}/127.0.0.1\n", server)


def setup_dns(cfg, default_port=DEFAULT_DNS_PORT, plan=None):
    if cfg.get("domain"):
        return
    conf, server = dns_conf(cfg, default_port)
    changed = sudo_write("/etc/dnsmasq.d/creme.conf", conf, plan)
    resolved = sudo_write("/etc/systemd/resolved.conf.d/creme.conf",
                          f"[Resolve]\nDNS={server}\nDomains=~{cfg['tld']}\n", plan)
    ip = cfg.get("lan_ip") or "127.0.0.1"
    if changed or resolved or not service_on("dnsmasq") or not resolves_to(f"doctor.{cfg['tld']}", ip):
        sudo_run(["systemctl", "enable", "dnsmasq"], plan)
        sudo_run(["systemctl", "restart", "dnsmasq"], plan)
        sudo_run(["systemctl", "restart", "systemd-resolved"], plan)


def setup_caddy(ws, plan=None):
    caddy = which("caddy") or ("/usr/bin/caddy" if plan is not None else die("caddy not found"))
    user = getpass.getuser()
    group = grp.getgrgid(os.getgid()).gr_name
    # Run the packaged service as me, on the workspace Caddyfile. The unit keeps its :80 capability.
    dropin = (
        f"[Service]\nUser={user}\nGroup={group}\n"
        f"ExecStart=\nExecStart={caddy} run --environ --config {ws.caddyfile} --adapter caddyfile\n"
        f"ExecReload=\nExecReload={caddy} reload --config {ws.caddyfile} --adapter caddyfile --force\n"
    )
    if sudo_write("/etc/systemd/system/caddy.service.d/creme.conf", dropin, plan):
        sudo_run(["systemctl", "daemon-reload"], plan)
        if out(["systemctl", "is-active", "caddy"]) == "active":
            # A reload would keep the old user. caddy.ensure starts it again with the new unit.
            sudo_run(["systemctl", "stop", "caddy"], plan)
    if out(["systemctl", "is-enabled", "caddy"]) != "enabled":
        sudo_run(["systemctl", "enable", "caddy"], plan)


def sudo_commands(cfg, ws):
    plan = []
    install_deps(cfg, plan)
    setup_mariadb(plan)
    setup_dns(cfg, plan=plan)
    setup_caddy(ws, plan)
    if ws.domain:
        setup_boot(plan)
    return plan


def lingers():
    return out(["loginctl", "show-user", getpass.getuser(), "-p", "Linger", "--value"]) == "yes"


def setup_boot(plan=None):
    """Let my services start at boot, with nobody logged in."""
    if not lingers():
        sudo_run(["loginctl", "enable-linger", getpass.getuser()], plan)


def start_caddy(ws):
    sudo("systemctl", "restart", "caddy")


def headless():
    return not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def open_url(url):
    if headless() or not which("xdg-open"):
        return False
    run(["xdg-open", url], quiet=True, check=False, capture=True)
    return True


def opener():
    return "print only (headless)" if headless() else which("xdg-open")


def after_change(ws):
    pass


def dns_fix(cfg):
    if cfg.get("domain"):
        return f"Add an A record for it (or for *.{cfg['domain']}) pointing to this server."
    return ("Run `creme init` again. Check `systemctl status dnsmasq` and "
            "`resolvectl query doctor." + cfg["tld"] + "`.")


def mariadb_fix():
    return "sudo systemctl start mariadb"


def install_hint(pkg):
    return f"sudo apt-get install {pkg}"
