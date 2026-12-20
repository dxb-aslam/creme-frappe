"""Background processes, one per bench.

pm2 runs them on a dev machine, plus Caddy where the platform uses pm2 for it.
On a server with a real domain they are systemd user services, so they come back after a reboot.
"""
import json
import os
from pathlib import Path

from .config import load_config
from .util import die, out, run, which

UNIT = """[Unit]
Description=creme bench {bench}

[Service]
WorkingDirectory={path}
Environment="PATH={env_path}"
ExecStart="{binary}" start
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def systemd(cfg=None):
    return bool((cfg or load_config()).get("domain"))


def user_env():
    # Hooks and cron have no login session, and systemctl --user needs this to find the user's services.
    return {"XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"}


def systemctl(*args, check=True):
    return run(["systemctl", "--user", *args], capture=True, check=check, env=user_env())


def unit_path(bench):
    return Path.home() / ".config/systemd/user" / f"{proc(bench)}.service"


def systemd_statuses():
    r = systemctl("list-units", "--all", "--plain", "--no-legend", "creme-*.service", check=False)
    rows = [line.split() for line in r.stdout.splitlines()]
    return {c[0].removesuffix(".service"): "online" if c[2] == "active" else c[2] for c in rows if len(c) > 3}


def statuses():
    if systemd():
        return systemd_statuses()
    raw = out(["pm2", "jlist"])
    start = raw.find("[")
    if start < 0:
        return {}
    try:
        data = json.loads(raw[start:])
    except ValueError:
        return {}
    return {p["name"]: p.get("pm2_env", {}).get("status") for p in data}


def proc(bench):
    return f"creme-{bench}"


def running(bench, st=None):
    return (statuses() if st is None else st).get(proc(bench)) == "online"


def _start(name, binary, args, cwd, ws):
    if not which("pm2"):
        die("pm2 not found. Run `creme init`.")
    ws.logs.mkdir(parents=True, exist_ok=True)
    if name in statuses():
        run(["pm2", "delete", name], capture=True, check=False)
    run([
        "pm2", "start", binary, "--name", name, "--cwd", cwd, "--interpreter", "none", "--time",
        "--output", ws.logs / f"{name}.out.log", "--error", ws.logs / f"{name}.err.log",
        "--", *args,
    ], capture=True)


def start_bench(ws, bench):
    bench_bin = which("bench") or die("bench not found. Run `creme init`.")
    if systemd(ws.cfg):
        unit = unit_path(bench)
        unit.parent.mkdir(parents=True, exist_ok=True)
        path = os.environ.get("PATH", "")
        unit.write_text(UNIT.format(bench=bench, path=ws.bench_path(bench), binary=bench_bin,
                                    env_path=path.replace("%", "%%")))
        systemctl("daemon-reload")
        # enable: a bench that is up comes back after a reboot, one that is down stays down.
        systemctl("enable", "--now", unit.name)
        return
    _start(proc(bench), bench_bin, ["start"], ws.bench_path(bench), ws)


def stop_bench(bench):
    if systemd():
        systemctl("disable", "--now", unit_path(bench).name, check=False)
        return
    run(["pm2", "delete", proc(bench)], capture=True, check=False)


def start_caddy_pm2(ws):
    caddy = which("caddy") or die("caddy not found. Run `creme init`.")
    _start("creme-caddy", caddy, ["run", "--config", ws.caddyfile, "--adapter", "caddyfile"], ws.root, ws)


def show_logs(bench, lines, follow):
    if systemd():
        cmd = ["journalctl", "--user", "-u", unit_path(bench).name, "-n", lines, "-o", "cat"]
        cmd.append("-f" if follow else "--no-pager")
    else:
        cmd = ["pm2", "logs", proc(bench), "--lines", lines]
        if not follow:
            cmd.append("--nostream")
    run(cmd, quiet=True, check=False)
