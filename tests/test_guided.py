import json

import pytest
from click.testing import CliRunner

from creme import config, guided
from creme.config import Workspace
from conftest import git


def repo_node(name, pushed, pyproject="[tool.bench.dev-dependencies]\n", refs=(), archived=False, fork=False):
    return {"name": name, "pushedAt": pushed, "isArchived": archived, "isFork": fork,
            "url": f"https://github.com/o/{name}", "defaultBranchRef": {"name": "main"},
            "pyproject": {"text": pyproject} if pyproject is not None else None, "setup": None,
            "refs": {"nodes": [{"name": r} for r in refs]}}


def page(nodes, next_cursor=None):
    return {"repositoryOwner": {"repositories": {
        "pageInfo": {"hasNextPage": bool(next_cursor), "endCursor": next_cursor}, "nodes": nodes}}}


def test_frappe_app_detection_and_version():
    assert guided.is_frappe_app(repo_node("a", "", '[project]\ndependencies = [\n # "frappe~=15.0.0" # Installed and managed by bench.\n]'))
    assert not guided.is_frappe_app(repo_node("site", "", '[project]\nname = "website"\n'))
    assert not guided.is_frappe_app(repo_node("x", "", None))
    assert guided.frappe_major(repo_node("a", "", '# "frappe~=15.0.0"')) == 15
    assert guided.frappe_major(repo_node("a", "", '[tool.bench.frappe-dependencies]\nfrappe = ">=16.0.0,<17.0.0"\n')) == 16
    assert guided.frappe_major(repo_node("a", "", "[tool.bench]\n", refs=["version-14", "version-15", "version-x"])) == 15
    assert guided.frappe_major(repo_node("a", "", "[tool.bench]\n")) is None


def test_remote_apps_pages_sorts_and_dedupes(monkeypatch):
    pages = {
        ("org", None): page([repo_node("old", "2026-01-01T00:00:00Z")], "c1"),
        ("org", "c1"): page([repo_node("new", "2026-06-01T00:00:00Z"), repo_node("site", "2026-07-01T00:00:00Z", None)]),
        ("me", None): page([repo_node("new", "2026-08-01T00:00:00Z"), repo_node("mine", "2026-03-01T00:00:00Z")]),
    }
    monkeypatch.setattr(guided, "gh_graphql", lambda q, owner, cursor=None: pages.get((owner, cursor)))
    apps, failed = guided.remote_apps(["org", "me", "gone"])
    assert [a["name"] for a in apps] == ["new", "mine", "old"]
    assert apps[0]["owner"] == "org"
    assert failed == ["gone"]


@pytest.fixture
def workspace(env, monkeypatch, tmp_path):
    """A bench with a clone of a GitHub app (one commit behind), a local-only app and a stray site."""
    _, cfg = env
    cfg = {**cfg, "github_user": "me", "github_org": "org"}
    config.save_config(cfg)
    ws = Workspace(cfg)
    apps = ws.benches_dir / "b1" / "apps"
    apps.mkdir(parents=True)
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    seed = tmp_path / "seed"
    git("clone", "-q", str(remote), str(seed), cwd=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "One", cwd=seed)
    git("push", "-q", "origin", "HEAD:main", cwd=seed)
    git("clone", "-q", str(remote), str(apps / "shop"), cwd=tmp_path)
    git("remote", "set-url", "origin", "git@github.com:org/shop.git", cwd=apps / "shop")
    git("remote", "add", "real", str(remote), cwd=apps / "shop")
    git("commit", "-q", "--allow-empty", "-m", "Two", cwd=seed)
    git("push", "-q", "origin", "HEAD:main", cwd=seed)
    git("fetch", "-q", "real", cwd=apps / "shop")
    git("branch", "-q", "-u", "real/main", cwd=apps / "shop")
    (apps / "notes").mkdir()
    git("init", "-q", cwd=apps / "notes")
    git("commit", "-q", "--allow-empty", "-m", "Start", cwd=apps / "notes")
    (ws.benches_dir / "b1" / "sites" / "stray.creme").mkdir(parents=True)
    (ws.benches_dir / "b1" / "sites" / "stray.creme" / "site_config.json").write_text("{}")
    ws.benches = {"b1": {"frappe": "version-16", "index": 0}}
    ws.sites = {"a.creme": {"bench": "b1", "apps": ["erpnext", "shop"], "primary_for": "shop"}}
    ws.save()
    monkeypatch.setattr(guided, "gh_graphql", lambda q, owner, cursor=None: page(
        [repo_node("shop", "2026-05-01T00:00:00Z"), repo_node("blog", "2026-09-01T00:00:00Z", refs=["version-16"])]
    ) if owner == "org" else page([]))
    return Workspace(cfg)


def test_scan(workspace):
    manifest = {"benches": {"b2": {"frappe": "version-15"}},
                "sites": {"old.creme": {"bench": "b2", "apps": ["erpnext", "blog"]}},
                "apps": {"b2/blog": {"branch": "develop"}}}
    r = guided.scan(workspace, manifest=manifest)
    assert [a["name"] for a in r["apps"]] == ["blog", "shop"]
    blog, shop = r["apps"]
    assert blog["local"] == [] and blog["frappe"] == 16 and blog["branch"] == "develop"
    assert shop["local"] == [{"bench": "b1", "branch": "main", "ahead": 0, "behind": 1, "changed": 0}]
    kinds = {(x["kind"], x["name"]) for x in r["local_only"]}
    assert kinds == {("app", "notes"), ("site", "stray.creme")}
    assert {(b["name"], b["state"]) for b in r["benches"]} == {("b1", "registered"), ("b2", "manifest")}
    assert {(s["name"], s["state"]) for s in r["sites"]} == {("a.creme", "registered"), ("old.creme", "manifest")}
    json.dumps(r)


def test_plan_steps_skip_what_is_there_and_note_behind(workspace):
    plan = {"benches": [{"name": "b1", "frappe": "version-16"}, {"name": "b2", "frappe": "version-15", "python": "python3.11"}],
            "apps": [{"name": "blog", "bench": "b2", "branch": "develop"}],
            "sites": [{"name": "a.creme", "bench": "b1", "apps": ["erpnext", "shop"]},
                      {"name": "blog.creme", "bench": "b2", "apps": ["erpnext", "blog"], "primary_for": "blog"},
                      {"name": "shop2", "bench": "b1", "apps": ["shop"]}]}
    steps, notes = guided.plan_steps(workspace, plan)
    assert steps == [
        ["bench", "new", "b2", "--frappe", "version-15", "--python", "python3.11"],
        ["app", "get", "blog", "--bench", "b2", "--branch", "develop"],
        ["app", "get", "erpnext", "--bench", "b1"],
        ["app", "get", "erpnext", "--bench", "b2"],
        ["site", "add", "blog", "--bench", "b2", "--apps", "erpnext,blog", "--primary", "blog",
         "--company", "Blog Trading LLC"],
        ["site", "add", "shop2", "--bench", "b1", "--apps", "shop"],
    ]
    assert len(notes) == 1 and "shop in b1 is 1 behind" in notes[0]


def test_plan_needs_a_bench_when_there_are_several(workspace):
    plan = {"benches": [{"name": "b2", "frappe": "version-15"}], "apps": [{"name": "blog"}], "sites": []}
    with pytest.raises(SystemExit):
        guided.plan_steps(workspace, plan)


def test_flags_and_numbers():
    plan = guided.parse_flags(["b2:version-15:python3.11"], ["blog@b2:develop", "shop"], ["s1:b2:erpnext,blog"])
    assert plan == {"benches": [{"name": "b2", "frappe": "version-15", "python": "python3.11"}],
                    "apps": [{"name": "blog", "bench": "b2", "branch": "develop"},
                             {"name": "shop", "bench": None, "branch": None}],
                    "sites": [{"name": "s1", "bench": "b2", "apps": ["erpnext", "blog"]}]}
    numbers = {1: "a", 2: "b", 3: "c", 4: "d"}
    assert guided.parse_numbers("1, 3-4", numbers) == ["a", "c", "d"]
    assert guided.parse_numbers("all", numbers) == ["a", "b", "c", "d"]
    with pytest.raises(Exception):
        guided.parse_numbers("9", numbers)


def test_apply_dry_run_changes_nothing(workspace, tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"sites": [{"name": "new", "bench": "b1", "apps": ["shop"]}]}))
    before = workspace.registry_file.read_text()
    r = CliRunner().invoke(guided.setup_apply, ["--plan", str(plan), "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "creme site add new --bench b1 --apps shop" in r.output
    assert workspace.registry_file.read_text() == before


def test_apply_refuses_an_unknown_bench(workspace):
    r = CliRunner().invoke(guided.setup_apply, ["--site", "x:nope:shop"])
    assert r.exit_code != 0
    assert "neither in creme.yaml nor in the plan" in r.output


def test_apply_stops_at_a_failing_step(workspace, monkeypatch):
    ran = []

    def fake_main(args, **kw):
        ran.append(args)
        if args[0] == "app":
            raise SystemExit("clone failed")

    monkeypatch.setattr(guided.cli, "main", fake_main)
    r = CliRunner().invoke(guided.setup_apply, ["--app", "blog@b1", "--site", "blog:b1:blog"])
    assert r.exit_code != 0
    assert ran == [["app", "get", "blog", "--bench", "b1"]]
    assert "Stopped at step 1" in r.output


def test_doctor_sees_disk_and_registry_apart(workspace, monkeypatch):
    from creme import doctor
    monkeypatch.setattr(doctor, "which", lambda name: None)
    (name, ok, detail, _), = [c for c in doctor.setup_checks(workspace) if c[0] == "creme.yaml vs disk"]
    assert not ok
    assert "only on disk: b1/stray.creme" in detail
    assert "only in creme.yaml: a.creme" in detail
