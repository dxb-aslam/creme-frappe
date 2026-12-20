# Plan: creme's own agent rules and a guided bench setup

Status: draft for review. Nothing here is built yet.

Two pieces:

1. creme ships the agent rules itself, so every install gets them and they stay current.
2. A user can open a fresh Claude Code chat, say "set up my benches using https://github.com/dxb-aslam/creme-frappe", and be walked through rebuilding the benches, apps and sites they pick.

## 1. Rules creme installs

### What exists today

- `creme init` writes `<workspace>/CLAUDE.md` from `creme/templates/CLAUDE.md` and `~/.claude/skills/creme/SKILL.md` from `creme/templates/SKILL.md`. It also turns off attribution in `<workspace>/.claude/settings.json` and adds the session start hook to `~/.claude/settings.json`.
- The commit style lives only in `~/.config/creme/commit-style.md`. It was written by hand and is not in the repo, so a new machine doesn't get it.
- Attribution is turned off only in the workspace settings. Claude Code looks for project settings from the folder a session starts in, and a session started inside an app repo (`benches/dev16/apps/x`, its own git root) may not read them. Then Co-Authored-By lines can come back.
- The rules are only there while the template happens to be rewritten, which happens on `creme init`. Updating creme with pipx changes nothing until init runs again.

### Changes

**Templates in the repo** (`creme/templates/`):

| File | Installed to | Holds |
|---|---|---|
| `CLAUDE.md` | `<workspace>/CLAUDE.md` | Workspace layout, creme commands, git and GitHub rules (as now, plus the identity rule below) |
| `SKILL.md` | `~/.claude/skills/creme/SKILL.md` | Plain request to command map, plus "set up my benches" |
| `commit-style.md` (new) | `~/.config/creme/commit-style.md` | The current commit style, made general: no names of my orgs, examples from creme itself |
| `commit-msg` (new) | `.git/hooks/commit-msg` in each app repo | Safety net, see below |

**Identity rule**, in CLAUDE.md and the skill, stated once and plainly:

> Commits, PRs, issues and comments are written as me. Use my git `user.name` and `user.email` as they are. Never name Claude, Anthropic, an AI, an agent or a tool. No Co-Authored-By lines, no "Generated with" lines.

**Where each rule is enforced**:

- Settings: write `includeCoAuthoredBy: false` and `attribution: {commit: "", pr: ""}` to `~/.claude/settings.json` as well as the workspace. This is the only thing that stops PR bodies from getting a footer, because git hooks never see PRs. It changes the user's global Claude settings, so init asks once (default yes) and remembers the answer in the creme config.
- Git hook: a small `commit-msg` script that removes `Co-Authored-By:` lines naming Claude or Anthropic, and lines starting with "Generated with" or "🤖". creme puts it in every app repo it clones or creates (`app get`, `app new`, `setup`), and `init` adds it to repos already in the workspace. Worktrees share the hook with their main clone. It goes in `.git/hooks`, not in global `core.hooksPath`, so the user's other repos and their existing hooks aren't touched. If a repo already has a `commit-msg` hook that isn't creme's, creme leaves it and doctor reports it.
- Git identity: init checks that `git config user.name` and `user.email` are set. If not, it asks, with the name from `gh api user` as the default, and sets them globally only after that question. It never changes an identity that is already set.
- commit-style.md: installed only if missing. The user's own file is never overwritten. `creme agent sync --style` replaces it on request.

**Staying in step after an update**:

- Each rendered file starts with a line `<!-- creme rules <hash> -->`, where the hash is of the template.
- The session start hook already runs `creme which ... --quiet` at the start of every session. It compares the hash and rewrites CLAUDE.md and SKILL.md when they differ. That takes a few milliseconds, so after `pipx upgrade` (or `pipx install --force`) the next session has the new rules with no extra step.
- New command `creme agent sync` does the same by hand and also adds missing git hooks.
- If the user edited the rendered CLAUDE.md, the hash of the file no longer matches its stamp. Sync then writes the new version next to it as `CLAUDE.md.new` and says so, so their edits aren't lost. Local additions go in `<workspace>/CLAUDE.local.md`, which creme never writes.

## 2. Bootstrap from the repo URL

The user says, in any Claude Code chat: "set up my benches using https://github.com/dxb-aslam/creme-frappe".

The agent reads the README, so the README gets a short section near the top, **Set up from a Claude Code chat**, written as steps for the agent:

1. Check for `pipx` (install it with Homebrew or apt if missing, after asking).
2. `pipx install "git+https://github.com/dxb-aslam/creme-frappe"`.
3. Check `gh auth status`. If not logged in, ask the user to run `gh auth login` themselves.
4. Run `creme init`. Steps that need sudo, and the MariaDB root password, are for the user, not the agent (see below).
5. Run `creme setup` the agent way (section 3) and walk the user through it.

**init without typing in a terminal**:

- New flags: `creme init --workspace PATH --github-user U --github-org O[,O2] --yes`. With them, init asks nothing. The agent first asks the user in chat for the folder (default `<cwd>/creme`) and the orgs.
- sudo: init needs it for the resolver file and the services. The agent can't type passwords. Two options, my pick first:
  - a. `creme init --print-sudo` prints the exact sudo commands. The agent shows them and asks the user to run them in their terminal tab, then runs `creme init --yes` again, which goes past the steps that are already done.
  - b. The agent asks the user to run the whole `creme init` in a terminal and say when it's done.
- MariaDB root password: on a fresh MariaDB, init makes a random one and stores it in the Keychain (macOS) or the config file (Linux), so nobody types it. It asks only when MariaDB already exists with a password it doesn't know, and that question is for the user in a terminal, never in chat.

## 3. Guided restore: `creme setup`

The same command serves both a person and an agent. It only adds things. It never changes or drops a bench, app or site that already exists.

### Step 1: scan (`creme setup scan [--json] [--fetch]`)

Gathers, without changing anything:

- **Remote apps**: repos of the GitHub user and each org in `github_orgs` (from `gh repo list` or one GraphQL query per owner), sorted by `pushedAt`, newest first. Archived repos and forks are hidden by default (`--all` shows them). It keeps only Frappe apps: repos whose `pyproject.toml` has `[tool.bench` or that have a `<pkg>/hooks.py`, read through the same GraphQL query, so there's one request per 100 repos.
- **Wanted Frappe version** per app: from `[tool.bench.frappe-dependencies]`, or else from `version-NN` branches. This decides which bench each app fits.
- **Local only**:
  - apps in `benches/*/apps` with no `origin`, or whose origin isn't on GitHub
  - branches with no upstream
  - sites in `benches/*/sites` that are missing from creme.yaml
  - benches on disk that are missing from creme.yaml
- **Local state of cloned apps**: for each one, the branch, ahead and behind its upstream, and uncommitted files (the logic of `creme app status`, reused). `--fetch` runs `git fetch` first. Without it, ahead/behind is as of the last fetch, and the output says so.
- **Manifest** (if there is one, see below): the benches and sites the user had before.

Text output for a person:

```
Benches
  [1] dev16   version-16   in manifest, not on disk

Apps (newest push first)                       local
  [2] internal_pms   erpuae   2026-12-03     dev16: main  ahead 2  behind 0  3 changed
  [3] xite_billing   erpuae   2026-12-01     not cloned
  [4] spi_hrms       erpuae   2026-11-20     not cloned
  ...
Local only
  [9] scratch_app    dev16    no origin       12 commits
Sites
  [10] int.creme  dev16  erpnext,hrms,internal_pms,...   in manifest
```

`--json` prints the same data with stable ids, so the agent can build its own question.

### Step 2: choose

- In a terminal: `creme setup` runs the scan, prints the list and asks for numbers ("2,3,10" or "all"), then for the bench of each picked app if it's unclear, then for any site names that aren't in the manifest.
- In a chat: the agent runs `creme setup scan --json --fetch`. It shows the benches, apps (by last push) and local-only items as short tables, and asks the user which to bring back, a few at a time. Then it writes their picks to a plan.

### Step 3: apply (`creme setup apply --plan plan.json [--dry-run]`)

The plan is a small JSON file (`{benches: [...], apps: [...], sites: [...]}`). It can also be given with flags: `--bench dev16:version-16`, `--app internal_pms@dev16`, `--site int:dev16:erpnext,hrms,internal_pms`.

- `--dry-run` prints the creme commands it would run, in order. The agent shows these before applying.
- Apply runs the existing commands: `bench new`, then `app get` (plus the commit-msg hook), then `site add`. It skips anything already there, so running it again after a failure carries on from where it stopped.
- It never pulls into a clone that has local changes, and never resets or rebases. If an app's branch is behind, it says so and leaves it.
- At the end it runs `creme status` and `creme doctor`.

### Where the list of sites comes from

Sites can't be found on GitHub, so creme needs a record of them. Options, my pick first:

1. **Manifest repo.** New command `creme export` writes the registry (benches, sites, apps per site, branch per app, `primary_for`) to a private repo `<github_user>/creme-workspace` and pushes it. It holds no data and no passwords. `setup` reads it if the repo exists. The rules tell the agent to run `creme export` after `site add` or `site drop`, or creme does it on its own (off by default).
2. **No manifest.** `setup` suggests one site per picked custom app, named after the app, with erpnext plus that app. The user can rename it or merge apps onto one site.

### Data

The first version makes empty sites with developer mode on. Restoring data is out of scope, with one small addition: `creme site add ... --from-backup <file.sql.gz> [--files <tar>]` runs `bench --site X restore` for a backup file the user already has on disk. creme won't fetch backups from production or Frappe Cloud. That would need credentials creme must never handle.

## 4. creme doctor

New checks:

- Workspace CLAUDE.md and the skill have the current rules hash (fix: `creme agent sync`).
- `~/.config/creme/commit-style.md` exists.
- Attribution is off in both `~/.claude/settings.json` and the workspace settings (unless the user said no at init).
- Every app repo in the workspace has creme's commit-msg hook, or reports a foreign hook by name.
- `git config user.name` and `user.email` are set.
- `gh auth status` passes and can see each configured org.
- creme.yaml and the disk agree: no benches or sites on only one side.

## 5. Tests

The repo has no tests yet. Add `pytest` with `tests/`, run by `pytest -q`, plus a GitHub Actions workflow on Ubuntu with Python 3.11 and 3.14. Nothing touches system services: config and workspace go in `tmp_path` through `CREME_CONFIG_DIR` and `--workspace`, and `gh` and `run` are stubbed.

- Template rendering, and the stamp and hash (rewrite when stale, `.new` file when edited by hand).
- Settings merge keeps the user's other keys (permissions, hooks).
- commit-msg hook: strips the agent lines and keeps the user's own trailers (for example a real co-author).
- init prompts: workspace default is `<cwd>/creme`, no TLD question, `--yes` asks nothing.
- scan: Frappe app detection and sorting from fixture GraphQL JSON. Ahead/behind/changed from a real temp git repo with a bare remote. Local-only detection.
- apply: plan to command order. Dry run. Skips existing items. Refuses to touch a dirty clone.
- export/import of the manifest round-trips.

## Build order

Small commits on short branches, one PR each:

1. Rules: commit-style template, identity rule, user-level attribution, commit-msg hook, `agent sync` with the hash stamp, doctor checks, tests.
2. Non-interactive init flags and `--print-sudo`, generated MariaDB password, README section for the chat bootstrap.
3. `setup scan` (text and JSON) and tests.
4. `setup apply` and the terminal guided flow.
5. `creme export` manifest and `--from-backup`.

## Questions for you

1. May creme write the attribution settings to your global `~/.claude/settings.json` (asked once at init)?
2. Manifest repo (`<you>/creme-workspace`, private) for the site list, or one site per app suggested each time?
3. Data restore: is "from a backup file you already have" enough for now?
4. sudo during a chat bootstrap: option a (print the sudo commands for you to run) or b (you run the whole init in a terminal)?
5. Should creme support several GitHub orgs (`github_orgs: [erpuae, dxb-aslam]`) for the app list? Today it has one.
