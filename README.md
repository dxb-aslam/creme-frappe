# creme

Run many local Frappe sites at the same time, across one or more benches. Each site gets its own hostname, like `http://experts.creme`, so logins stay apart. One command starts everything.

Works on macOS (Homebrew), Ubuntu (apt + systemd, desktop or headless) and Windows through WSL2.

## Set up from a Claude Code chat

Say "set up my benches using https://github.com/dxb-aslam/creme-frappe" in any Claude Code chat. These steps are for the agent:

1. Check for `pipx` (`brew install pipx` on macOS, `sudo apt install pipx` on Ubuntu). Ask before installing it.
2. `pipx install "git+https://github.com/dxb-aslam/creme-frappe"`
3. `gh auth status`. If it isn't logged in, ask the user to run `gh auth login` in their terminal.
4. Ask the user for the workspace folder (default `creme` in the current folder) and the GitHub orgs that hold their Frappe apps.
5. `creme init --print-sudo --yes --workspace <folder>`. If it prints commands, show them and ask the user to run them in their terminal. Never type or ask for a password.
6. `creme init --yes --workspace <folder> --github-org <org>[,<org>]`. If it stops with "Needs sudo", go back to step 5. If it says MariaDB has a root password creme doesn't know, ask the user to run `creme init` in their terminal.
7. `creme setup scan --json --fetch`. Show the benches, the apps (newest push first, with ahead and behind for the ones already cloned) and anything that exists only locally. Ask which to bring back, a few at a time.
8. Write the picks to a plan file and run `creme setup apply --plan <file> --dry-run`. Show the commands, then run it without `--dry-run`.

## Install

```bash
uv tool install git+https://github.com/dxb-aslam/creme-frappe
# or
pipx install git+https://github.com/dxb-aslam/creme-frappe
```

Then:

```bash
creme init
```

Run it from the folder you want the workspace in. `init` asks for a workspace folder (default `creme` in the current folder) and your GitHub org, then installs and sets up MariaDB, Redis, dnsmasq, Caddy and pm2. It is safe to run again. It ends with `creme doctor`.

Your settings live in `~/.config/creme/config.yaml`:

```yaml
tld: creme               # sites are <name>.creme
domain: dev.example.com  # only on a server, set by init --domain; replaces tld
workspace: ~/creme
github_org: your-org      # where your Frappe apps live
github_user: your-user
admin_password: admin     # for new sites
```

The MariaDB root password goes in the macOS Keychain (service `creme-mariadb`), or in that file (mode 600) on Linux. `CREME_DB_ROOT_PASSWORD` also works.

## Use

```bash
creme bench new v15-main --frappe version-15
creme bench new v16-lab --frappe version-16
creme site add experts --bench v15-main --apps erpnext,experts --company "Experts Consulting LLC"
creme up                      # start everything
creme open experts            # Chrome, logged in as Administrator
creme login experts --role "Projects User" --side
```

| Command | Does |
|---|---|
| `creme init [--yes] [--workspace X] [--github-org a,b]` | Install and configure everything. Safe to rerun. `--yes` asks nothing. |
| `creme init --print-sudo` | The commands init needs sudo for. Changes nothing. |
| `creme doctor` | Check DNS, ports, Caddy, MariaDB, Redis, the browser opener. Prints a fix for each failure. |
| `creme bench new <name> --frappe <branch> [--python X] [--index N]` | New bench with its own port block |
| `creme bench list` | Benches and their state |
| `creme site add <name> --bench <b> --apps a,b [--company X] [--no-sample-data]` | New site `<name>.<tld>`, developer mode on, setup wizard done, sample data added |
| `creme site add ... --from-backup x.sql.gz [--public-files t] [--private-files t]` | Same, with the data from a backup file. Skips the wizard and sample data |
| `creme site setup <name> [--company X] [--sample-data]` | Finish the setup wizard on an existing site |
| `creme site check [name] [--dry-run]` | Check setup finished on one site or all, and repair what a half finished setup left |
| `creme seed <name> [--file data.yaml]` | Add items, customers and suppliers to the site's company |
| `creme site drop <name>` | Drop a site (asks first) |
| `creme up [site\|bench\|all]` / `down` | Start / stop benches. `up <site>` also opens the site as Administrator; `--no-open` skips that |
| `creme status` | Sites, benches, what runs |
| `creme logs <site> [-f]` | Bench logs |
| `creme which --cwd <path> [--ensure-up]` | Folder to app, site, bench, URL |
| `creme open <site>` | Open logged in as Administrator |
| `creme login <site> --as <email or name> [--side]` | Open logged in as a user |
| `creme login <site> --role "<Role>" [--side]` | Same, picked by role. Several matches: lists them, exits 2. |
| `creme users <site> [--role X]` | Enabled users |
| `creme user add <site> --email x --role "R"` | Test user |
| `creme app new <app> --bench <b>` | New app, private repo in your org, pushed |
| `creme app get <app> --bench <b> [--branch]` | Clone, or a git worktree if another bench has it |
| `creme app status [--fetch]` | Branch, ahead/behind, changes for every app |
| `creme setup` | Guided: pick the benches, apps and sites to bring back, then create them |
| `creme setup scan [--json] [--fetch] [--all]` | Apps on GitHub by last push, with ahead/behind for clones, local-only work, benches and sites |
| `creme setup apply --plan p.json [--dry-run]` | Create the picks. Also `--bench name:version-NN`, `--app name@bench[:branch]`, `--site name:bench:a,b` |
| `creme export [--print]` | Save benches, sites and app branches to your private `creme-workspace` repo |
| `creme agent sync [--style]` | Rewrite the agent rules, settings and commit-msg hooks |
| `creme serve-lan [--off]` | Linux server: let other devices reach the sites |

### Setup wizard and sample data

`creme site add` runs the same setup the wizard's Finish button runs, so a new site opens straight to the desk. Administrator stays the only user and the onboarding sidebar is off. ERPNext sites need a company: pass `--company`, or creme asks for one.

After setup, creme checks that the home page isn't the wizard, the setup flags agree, and the tree roots (All Departments, All Item Groups and so on) exist with nothing above them. It repairs what it can and stops with an error otherwise. `creme site check` does the same on existing sites.

Region defaults are United Arab Emirates, AED, Asia/Dubai, a January fiscal year and the Standard chart of accounts. Change them in `creme.yaml`:

```yaml
defaults:
  country: India
  currency: INR
  timezone: Asia/Kolkata
  fy_start: "04-01"
```

The sample data is 5 items (3 with opening stock), 2 customers and 2 suppliers. For other data, pass a file to `creme seed`:

```yaml
items:
  - {item_code: EXT-6KG, item_name: Fire Extinguisher 6kg, rate: 180, buying_rate: 110, opening_qty: 40}
  - {item_code: INSPECT, item_name: Annual Inspection, stock: false, rate: 450}
customers: [{name: Marina Towers Owners Association}]
suppliers: [{name: Safequip Trading LLC}]
```

`--side` opens `<user>.<site>`, for example `john.experts.creme`. It is the same site, with its own cookies, so you can be Administrator in one tab and another user in the next.

Logins are logged to `<workspace>/logs/logins.log`.

## On a server with a real domain

```bash
creme init --domain dev.example.com
```

Ubuntu or Debian only. Point an A record at the server for each site, or one for `*.dev.example.com`, and open ports 80 and 443. What changes:

- Sites are `https://<name>.dev.example.com`. Caddy gets a certificate for each one. Nothing uses dnsmasq.
- `creme site add --from-backup` clears the old passwords, sessions and tokens, mutes emails and pauses the scheduler.
- `--side` opens `<name>--<user>.dev.example.com`, so one wildcard record covers it.
- Each new site gets a random Administrator password, kept in its `site_config.json`. `creme open` prints a login link. Treat that link like a password.
- Benches run as systemd user services instead of pm2. A bench you left up comes back after a reboot.
- Sites still run in developer mode. Keep the bench ports (8000 and up) closed to the internet.

## Bring your benches back

`creme setup` lists your Frappe apps on GitHub (your user and every org in `github_orgs`), newest push first, and shows for each clone its branch, ahead and behind, and uncommitted files. It also lists what exists only on this machine: apps with no GitHub remote, branches with no upstream, and benches or sites missing from creme.yaml. You pick what to bring back, and it runs `bench new`, `app get` and `site add` for you. It only adds. It never pulls, resets or drops anything.

Which sites to make comes from the manifest: `creme export` saves benches, sites and app branches (no data, no passwords) to a private repo `<github_user>/creme-workspace`. Set `auto_export: true` in the config to save it after every `site add` and `site drop`. Without a manifest, setup offers one site per app.

Sites come back empty. To bring data, restore a backup file you have with `site add --from-backup`. creme doesn't fetch backups from servers.

## How it works

- `<workspace>/creme.yaml` lists benches and sites. It is the only source of truth.
- Bench `i` uses web `8000+i`, socketio `9000+i`, redis cache `13000+i`, redis queue `11000+i`, file watcher `6787+i`.
- dnsmasq answers `*.<tld>` with 127.0.0.1. Caddy on port 80 sends each host to its bench. `<workspace>/Caddyfile` is generated on every change.
- pm2 runs `bench start` for each bench in the background (systemd on a server with a domain).
- Login makes a session in the site and opens `/app?sid=...`. No passwords are typed. With a real domain it prints a link that works once, within 10 minutes.

Platform notes:

- **Ubuntu**: dnsmasq listens on 127.0.0.1:5353 and systemd-resolved sends `~<tld>` to it. Change the port with `dns_port` in the config. Caddy runs as the packaged systemd service, as your user, on the workspace Caddyfile. On a headless server `open` and `login` print the URL.
- **WSL2**: keep the workspace in the Linux home. `init` turns on systemd in `/etc/wsl.conf` and prints the one-time PowerShell command for Windows DNS. If that doesn't work it falls back to the Windows hosts file. Mirrored networking is recommended.

## Coding agent

`creme init` sets up the rules a coding agent follows in the workspace:

- `<workspace>/CLAUDE.md`: workspace layout, creme commands and the git rules. Put your own notes in `<workspace>/CLAUDE.local.md`.
- A `creme` skill that maps plain requests ("open the site", "login as a project user", "side by side") to commands.
- `~/.config/creme/commit-style.md`, if you don't have one yet. Edit it to match how you write.
- Commits, PRs and comments go out under your own git name and email. Agent attribution is off in the workspace settings, and in `~/.claude/settings.json` if you agree at init. Each app repo gets a `commit-msg` hook that drops Co-Authored-By and "Generated with" lines naming Claude or Anthropic. A repo with its own `commit-msg` hook keeps it.
- A session start hook that runs `creme which --cwd "$PWD" --ensure-up --quiet`. It also refreshes CLAUDE.md and the skill after you update creme. If you edited CLAUDE.md by hand, the new version goes next to it as `CLAUDE.md.new`.

`creme agent sync` does all of this again by hand (`--style` also replaces your commit style). `creme doctor` reports anything out of date.

## Development

```bash
pip install -e ".[test]"
pytest -q
```

## License

Apache-2.0
