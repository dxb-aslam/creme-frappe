import json
from pathlib import Path

from creme import agent, config
from creme.config import Workspace


def ws_for(cfg):
    ws = Workspace(cfg)
    ws.root.mkdir(parents=True, exist_ok=True)
    return ws


def test_templates_render_with_the_own_name_rule(env):
    _, cfg = env
    ws = ws_for(cfg)
    for path, body in agent.rules_files(ws).items():
        assert "$tld" not in body and "$github_org" not in body
        assert "Co-Authored-By" in body
    claude = agent.template("CLAUDE.md", ws)
    assert "http://<name>.creme" in claude and 'creme which --cwd "$PWD"' in claude


def test_sync_writes_then_keeps_current(env):
    _, cfg = env
    ws = ws_for(cfg)
    assert set(agent.sync_rules(ws).values()) == {"missing"}
    assert set(agent.sync_rules(ws).values()) == {"current"}


def test_unstamped_file_from_older_creme_is_replaced(env):
    _, cfg = env
    ws = ws_for(cfg)
    (ws.root / "CLAUDE.md").write_text("old rules\n")
    assert agent.sync_rules(ws)[ws.root / "CLAUDE.md"] == "stale"
    assert agent.managed_state(ws.root / "CLAUDE.md", agent.template("CLAUDE.md", ws)) == "current"


def test_older_stamped_file_is_replaced(env):
    _, cfg = env
    ws = ws_for(cfg)
    (ws.root / "CLAUDE.md").write_text(agent.stamped("older template"))
    assert agent.sync_rules(ws)[ws.root / "CLAUDE.md"] == "stale"


def test_hand_edits_are_kept_and_new_version_goes_next_to_them(env):
    _, cfg = env
    ws = ws_for(cfg)
    agent.sync_rules(ws)
    path = ws.root / "CLAUDE.md"
    edited = path.read_text().replace("## Rules", "## Rules\n\n- My own rule")
    path.write_text(edited)
    assert agent.sync_rules(ws)[path] == "edited"
    assert path.read_text() == edited
    assert (ws.root / "CLAUDE.md.new").read_text() == agent.stamped(agent.template("CLAUDE.md", ws))


def test_install_merges_settings_and_keeps_commit_style(env):
    _, cfg = env
    ws = ws_for({**cfg, "agent_no_attribution": True})
    user = Path.home() / ".claude/settings.json"
    user.parent.mkdir(parents=True)
    user.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}))
    style = config.CONFIG_DIR / "commit-style.md"
    style.parent.mkdir(parents=True)
    style.write_text("mine\n")

    agent.install(ws)
    agent.install(ws)

    settings = json.loads(user.read_text())
    assert settings["permissions"] == {"allow": ["Bash(ls)"]}
    assert len(settings["hooks"]["SessionStart"]) == 1
    assert agent.attribution_off(user)
    assert agent.attribution_off(ws.root / ".claude/settings.json")
    assert style.read_text() == "mine\n"
    agent.install(ws, style=True)
    assert "Commit style" in style.read_text()


def test_user_settings_left_alone_without_consent(env):
    _, cfg = env
    ws = ws_for({**cfg, "agent_no_attribution": False})
    agent.install(ws)
    user = Path.home() / ".claude/settings.json"
    assert not agent.attribution_off(user)
    assert agent.attribution_off(ws.root / ".claude/settings.json")
