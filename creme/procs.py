"""Background processes under pm2: one per bench, plus Caddy where the platform uses pm2 for it."""
import json

from .util import die, out, run, which


def statuses():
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
    _start(proc(bench), bench_bin, ["start"], ws.bench_path(bench), ws)


def stop_bench(bench):
    run(["pm2", "delete", proc(bench)], capture=True, check=False)


def start_caddy_pm2(ws):
    caddy = which("caddy") or die("caddy not found. Run `creme init`.")
    _start("creme-caddy", caddy, ["run", "--config", ws.caddyfile, "--adapter", "caddyfile"], ws.root, ws)
