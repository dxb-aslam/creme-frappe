"""Windows through WSL2 with Ubuntu inside. Same as Linux, plus DNS and browser on the Windows side."""
from pathlib import Path

import click

from ..config import save_config
from ..util import die, out, run, sudo_run, which
from . import linux
from .linux import (  # noqa: F401
    dns_fix, install_hint, mariadb_admin_cmd, mariadb_fix, setup_caddy, setup_mariadb,
    start_caddy, start_mariadb,
)

name = "wsl"
HOSTS = Path("/mnt/c/Windows/System32/drivers/etc/hosts")
BEGIN, END = "# creme begin", "# creme end"


def install_deps(cfg, plan=None):
    linux.install_deps(cfg, plan)
    if not which("wslview"):
        sudo_run(["apt-get", "install", "-y", "-q", "wslu"], plan)


def sudo_commands(cfg, ws):
    plan = []
    if "systemd=true" not in (Path("/etc/wsl.conf").read_text() if Path("/etc/wsl.conf").exists() else "").replace(" ", ""):
        plan.append("printf '\\n[boot]\\nsystemd=true\\n' | sudo tee -a /etc/wsl.conf")
    install_deps(cfg, plan)
    linux.setup_mariadb(plan)
    linux.setup_dns(cfg, default_port=53, plan=plan)
    linux.setup_caddy(ws, plan)
    return plan


def check_system(cfg):
    linux.check_system(cfg)
    if str(Path(cfg["workspace"]).expanduser()).startswith("/mnt/"):
        die("Keep the workspace in the Linux home (e.g. ~/creme). /mnt/c is very slow.")
    wsl_conf = Path("/etc/wsl.conf")
    text = wsl_conf.read_text() if wsl_conf.exists() else ""
    if "systemd=true" not in text.replace(" ", ""):
        run(["sudo", "tee", "-a", str(wsl_conf)], input="\n[boot]\nsystemd=true\n", capture=True)
        die("Turned on systemd in /etc/wsl.conf. In Windows run `wsl --shutdown` once, "
            "open Ubuntu again and rerun `creme init`.")
    win_user = out(["cmd.exe", "/c", "echo %USERNAME%"]).strip()
    wslconfig = Path(f"/mnt/c/Users/{win_user}/.wslconfig")
    if not (wslconfig.exists() and "networkingMode=mirrored" in wslconfig.read_text().replace(" ", "")):
        click.echo("Tip: add `networkingMode=mirrored` under [wsl2] in %UserProfile%\\.wslconfig, "
                   "then `wsl --shutdown`. Windows then reaches WSL on 127.0.0.1.")


def windows_resolves(host):
    ip = out(["powershell.exe", "-NoProfile", "-Command",
              f"(Resolve-DnsName -Name {host} -Type A -ErrorAction SilentlyContinue).IPAddress"])
    return "127.0.0.1" in ip


def setup_dns(cfg):
    # Windows asks 127.0.0.1:53, which mirrored mode passes to dnsmasq in WSL.
    linux.setup_dns(cfg, default_port=53)
    tld = cfg["tld"]
    if windows_resolves(f"doctor.{tld}"):
        cfg.pop("hosts_fallback", None)
        save_config(cfg)
        return
    click.echo("Run this once in PowerShell as admin so Windows sends ." + tld + " to WSL:")
    click.echo(f'  Add-DnsClientNrptRule -Namespace ".{tld}" -NameServers "127.0.0.1"')
    click.pause("Press any key when done...")
    if windows_resolves(f"doctor.{tld}"):
        cfg.pop("hosts_fallback", None)
    else:
        cfg["hosts_fallback"] = True
        click.echo("Windows still can't resolve it. Falling back to the Windows hosts file.")
        click.echo("Run this once in an admin Command Prompt so creme can edit it:")
        click.echo('  icacls C:\\Windows\\System32\\drivers\\etc\\hosts /grant "%USERNAME%":M')
    save_config(cfg)


def sync_hosts(ws):
    names = []
    for site, s in ws.sites.items():
        names.append(site)
        names += [f"{x}.{site}" for x in s.get("side", [])]
    try:
        lines = HOSTS.read_text(errors="replace").splitlines()
    except OSError:
        return
    kept, skip = [], False
    for line in lines:
        if line.strip() == BEGIN:
            skip = True
        elif line.strip() == END:
            skip = False
        elif not skip:
            kept.append(line)
    block = [BEGIN] + [f"127.0.0.1 {n}" for n in sorted(names)] + [END]
    try:
        HOSTS.write_text("\r\n".join(kept + block) + "\r\n")
    except PermissionError:
        click.echo("Can't write the Windows hosts file. Run once in an admin Command Prompt:\n"
                   '  icacls C:\\Windows\\System32\\drivers\\etc\\hosts /grant "%USERNAME%":M', err=True)


def after_change(ws):
    if ws.cfg.get("hosts_fallback"):
        sync_hosts(ws)


def open_url(url):
    if which("wslview"):
        run(["wslview", url], quiet=True, check=False, capture=True)
    else:
        run(["cmd.exe", "/c", "start", "", url], quiet=True, check=False, capture=True)
    return True


def opener():
    return which("wslview") or which("cmd.exe")


def headless():
    return False

