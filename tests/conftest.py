import subprocess

import pytest

from creme import agent, config, doctor, manifest, setup


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    """Every test gets its own home and git config, and a git identity.

    CI runners have no git identity, and a developer's own config must not leak in.
    """
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.com",
                 "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A throwaway creme config and workspace. Nothing outside tmp_path is touched."""
    cfg_dir = tmp_path / "cfg"
    for mod in (config, agent, doctor, manifest):
        monkeypatch.setattr(mod, "CONFIG_DIR", cfg_dir, raising=False)
    for mod in (config, setup):
        monkeypatch.setattr(mod, "CONFIG_FILE", cfg_dir / "config.yaml", raising=False)
    cfg = {**config.DEFAULTS, "workspace": str(tmp_path / "ws")}
    return tmp_path, cfg


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True, capture_output=True).stdout


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    git("init", "-q", cwd=path)
    git("commit", "-q", "--allow-empty", "-m", "Init", cwd=path)
    return path


@pytest.fixture
def public(env):
    from creme.config import Workspace

    _, cfg = env
    return Workspace({**cfg, "domain": "dev.example.com"})
