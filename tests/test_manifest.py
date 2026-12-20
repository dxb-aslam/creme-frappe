import yaml

from creme import manifest
from creme.config import Workspace
from conftest import git


def test_export_commits_and_pushes(env, tmp_path, monkeypatch):
    _, cfg = env
    ws = Workspace({**cfg, "github_user": "me"})
    ws.benches = {"b1": {"frappe": "version-16", "index": 3, "python": "python3.14"}}
    ws.sites = {"a.creme": {"bench": "b1", "apps": ["erpnext"], "primary_for": "erpnext", "side": ["x"]}}
    bare = tmp_path / "m.git"
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    clone = manifest.CONFIG_DIR / "manifest"
    clone.parent.mkdir(parents=True)
    git("clone", "-q", str(bare), str(clone), cwd=tmp_path)

    assert manifest.export(ws, quiet=True) == "me/creme-workspace"
    pushed = git("show", "main:creme.yaml", cwd=bare)
    data = yaml.safe_load(pushed)
    assert data["benches"] == {"b1": {"frappe": "version-16", "python": "python3.14"}}
    assert data["sites"] == {"a.creme": {"bench": "b1", "apps": ["erpnext"], "primary_for": "erpnext"}}
    assert git("log", "-1", "--format=%s", "main", cwd=bare).startswith("Record the workspace on ")

    count = git("rev-list", "--count", "main", cwd=bare)
    manifest.export(ws, quiet=True)
    assert git("rev-list", "--count", "main", cwd=bare) == count
