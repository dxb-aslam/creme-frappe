import subprocess

import pytest
import yaml
from click.testing import CliRunner

from creme import config, setup, util


def test_sudo_write_plan_and_skip(tmp_path):
    path = tmp_path / "etc" / "x.conf"
    plan = []
    assert util.sudo_write(str(path), "a=1\n", plan) is True
    assert plan[0] == f"sudo mkdir -p {path.parent}"
    assert plan[1].endswith(f"| sudo tee {path} >/dev/null")
    path.parent.mkdir()
    path.write_text("a=1\n")
    plan = []
    assert util.sudo_write(str(path), "a=1\n", plan) is False and plan == []


def test_sudo_without_terminal_fails_fast(monkeypatch):
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "", "sudo: a password is required")

    monkeypatch.setattr(util.subprocess, "run", fake)
    monkeypatch.setattr(util.sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit) as e:
        util.run(["sudo", "systemctl", "restart", "x"])
    assert e.value.code == 3
    assert calls == [["sudo", "-n", "systemctl", "restart", "x"]]


class FakePlatform:
    name = "fake"

    @staticmethod
    def sudo_commands(cfg, ws):
        return [f"sudo touch /etc/{cfg['tld']}"]


def test_print_sudo_changes_nothing(env, monkeypatch, tmp_path):
    monkeypatch.setattr(setup, "detect", lambda: FakePlatform)
    monkeypatch.setattr(setup, "out", lambda *a, **k: "")
    r = CliRunner().invoke(setup.init, ["--print-sudo", "--yes", "--workspace", str(tmp_path / "w")])
    assert r.exit_code == 0, r.output
    assert r.output.strip() == "sudo touch /etc/creme"
    assert not config.CONFIG_FILE.exists()


def test_yes_with_flags_asks_nothing(env, monkeypatch, tmp_path):
    class Stop(Exception):
        pass

    class P:
        @staticmethod
        def check_system(cfg):
            raise Stop()

    monkeypatch.setattr(setup, "detect", lambda: P)
    monkeypatch.setattr(setup, "check_tld", lambda t: None)
    monkeypatch.setattr(setup, "out", lambda cmd, **k: "set" if cmd[:2] == ["git", "config"] else "")
    r = CliRunner().invoke(setup.init, ["--yes", "--workspace", str(tmp_path / "w"), "--github-user", "me",
                                        "--github-org", "org1,org2", "--github-org", "org3"], input="")
    assert isinstance(r.exception, Stop), r.output
    saved = yaml.safe_load(config.CONFIG_FILE.read_text())
    assert saved["workspace"] == str(tmp_path / "w")
    assert saved["github_org"] == "org1" and saved["github_orgs"] == ["org1", "org2", "org3"]
    assert saved["agent_no_attribution"] is True
    assert setup.github_orgs(saved) == ["me", "org1", "org2", "org3"]


def test_fresh_mariadb_gets_a_generated_password(env, monkeypatch):
    _, cfg = env
    set_to = []
    monkeypatch.setattr(setup, "db_root_password", lambda cfg, required=False: None)
    monkeypatch.setattr(setup, "set_root_password", lambda plat, pw: set_to.append(pw))
    monkeypatch.setattr(setup.sys, "platform", "linux")
    setup.ensure_db_password(cfg, plat=None, fresh=True, ask=False)
    assert len(set_to) == 1 and len(set_to[0]) >= 20
    assert cfg["mariadb_root_password"] == set_to[0]


def test_unknown_password_without_terminal_stops(env, monkeypatch):
    _, cfg = env
    monkeypatch.setattr(setup, "db_root_password", lambda cfg, required=False: None)
    with pytest.raises(SystemExit):
        setup.ensure_db_password(cfg, plat=None, fresh=False, ask=False)
