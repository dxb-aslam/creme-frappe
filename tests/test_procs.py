import subprocess

import pytest

from creme import config, procs
from creme.config import Workspace
from creme.platform import linux


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake(cmd, **kw):
        seen.append([str(c) for c in cmd])
        return subprocess.CompletedProcess(cmd, 0, "creme-b1.service loaded active running creme bench b1\n"
                                                   "creme-b2.service loaded activating auto-restart creme bench b2\n", "")

    monkeypatch.setattr(procs, "run", fake)
    monkeypatch.setattr(procs, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(procs, "out", lambda cmd, **k: "[]")
    return seen


def test_dev_machine_keeps_pm2(env, calls):
    _, cfg = env
    config.save_config(cfg)
    procs.start_bench(Workspace(cfg), "b1")
    assert calls[-1][:2] == ["pm2", "start"]


def test_server_runs_benches_as_services_that_start_at_boot(env, calls, monkeypatch):
    _, cfg = env
    cfg["domain"] = "dev.example.com"
    config.save_config(cfg)
    ws = Workspace(cfg)
    procs.start_bench(ws, "b1")
    unit = procs.unit_path("b1").read_text()
    assert f"WorkingDirectory={ws.bench_path('b1')}" in unit and 'ExecStart="/bin/bench" start' in unit
    assert calls[-1] == ["systemctl", "--user", "enable", "--now", "creme-b1.service"]
    procs.stop_bench("b1")
    assert calls[-1] == ["systemctl", "--user", "disable", "--now", "creme-b1.service"]
    assert procs.running("b1") and not procs.running("b2")


def test_real_domain_needs_no_dnsmasq(env, monkeypatch):
    _, cfg = env
    monkeypatch.setattr(linux, "out", lambda cmd, **k: "")
    assert "dnsmasq" in linux.missing_packages(cfg)
    cfg["domain"] = "dev.example.com"
    assert "dnsmasq" not in linux.missing_packages(cfg)
    plan = []
    linux.setup_dns(cfg, plan=plan)
    assert plan == []
