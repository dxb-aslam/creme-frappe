import subprocess

import yaml
from click.testing import CliRunner

from creme import benches, config, setup
from creme.config import Workspace


class Stop(Exception):
    pass


class FakePlatform:
    def check_system(self, cfg):
        raise Stop()


def test_first_run_prompts(env, monkeypatch, tmp_path):
    monkeypatch.setattr(setup, "detect", FakePlatform)
    monkeypatch.setattr(setup, "check_tld", lambda tld: None)
    monkeypatch.setattr(setup, "out", lambda *a, **k: "someone")
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(setup.init, input="\n\n\n\n")

    assert "TLD" not in result.output
    assert f"Workspace folder [{tmp_path / 'creme'}]" in result.output
    assert "Co-Authored-By" in result.output
    saved = yaml.safe_load(config.CONFIG_FILE.read_text())
    assert saved["tld"] == "creme"
    assert saved["workspace"] == str(tmp_path / "creme")
    assert saved["agent_no_attribution"] is True


def test_git_identity_asked_only_when_missing(env, monkeypatch):
    calls = []
    monkeypatch.setattr(setup, "out", lambda cmd, **k: "Set Name" if cmd[:2] == ["git", "config"] else "")
    monkeypatch.setattr(setup, "run", lambda cmd, **k: calls.append(cmd))
    setup.ensure_git_identity()
    assert calls == []


def test_which_quiet_outside_workspace_prints_nothing(env, tmp_path, monkeypatch):
    _, cfg = env
    config.save_config(cfg)
    Workspace(cfg).root.mkdir(parents=True)
    result = CliRunner().invoke(benches.which_cmd, ["--cwd", str(tmp_path), "--quiet"])
    assert result.exit_code == 0 and result.output == ""


def test_which_quiet_refreshes_rules(env, tmp_path):
    _, cfg = env
    config.save_config(cfg)
    ws = Workspace(cfg)
    ws.root.mkdir(parents=True)
    (ws.root / "CLAUDE.md").write_text("old rules\n")
    CliRunner().invoke(benches.which_cmd, ["--cwd", str(tmp_path), "--quiet"])
    assert "<!-- creme rules" in (ws.root / "CLAUDE.md").read_text()


def test_socket_only_root_counts_as_fresh(monkeypatch):
    class P:
        mariadb_admin_cmd = staticmethod(lambda: ["sudo", "mariadb"])

    def answer(text, code=0):
        monkeypatch.setattr(setup, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, code, text, ""))
        return setup.root_never_had_password(P)

    assert answer("invalid\n")
    assert not answer("*94BDCEBE19083CE2A1F959FD02F964C7AF4CFC29\n")
    assert not answer("", 1)
