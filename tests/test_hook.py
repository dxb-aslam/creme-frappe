import subprocess
from importlib import resources

from creme import agent
from conftest import git

HOOK = str(resources.files("creme").joinpath("templates", "commit-msg"))


def filtered(tmp_path, text):
    msg = tmp_path / "msg"
    msg.write_text(text)
    subprocess.run(["sh", HOOK, str(msg)], check=True)
    return msg.read_text()


def test_drops_agent_lines_and_keeps_people(tmp_path):
    text = (
        "Fix the thing\n\n"
        "Co-Authored-By: Jane Doe <jane@example.com>\n\n"
        "\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)\n\n"
        "Co-Authored-By: Claude <noreply@anthropic.com>\n"
    )
    assert filtered(tmp_path, text) == "Fix the thing\n\nCo-Authored-By: Jane Doe <jane@example.com>\n"


def test_leaves_plain_message(tmp_path):
    assert filtered(tmp_path, "Add login\n\nBody line\n") == "Add login\n\nBody line\n"


def test_installs_once_and_covers_worktrees(env, repo):
    tmp, _ = env
    wt = tmp / "wt"
    git("worktree", "add", "-q", str(wt), "-b", "side", cwd=repo)
    assert agent.install_git_hook(wt) == "missing"
    assert agent.hook_state(repo) == "ok"
    assert agent.install_git_hook(repo) == "ok"
    git("commit", "-q", "--allow-empty", "-m", "Do x\n\nCo-Authored-By: Claude <noreply@anthropic.com>", cwd=wt)
    assert git("log", "-1", "--format=%B", cwd=wt).strip() == "Do x"


def test_keeps_a_foreign_hook(repo):
    hook = repo / ".git/hooks/commit-msg"
    hook.write_text("#!/bin/sh\nexit 0\n")
    assert agent.install_git_hook(repo) == "foreign"
    assert hook.read_text() == "#!/bin/sh\nexit 0\n"


def test_stale_hook_is_rewritten(repo):
    agent.install_git_hook(repo)
    hook = repo / ".git/hooks/commit-msg"
    hook.write_text(hook.read_text() + "# old\n")
    assert agent.install_git_hook(repo) == "stale"
    assert agent.hook_state(repo) == "ok"
