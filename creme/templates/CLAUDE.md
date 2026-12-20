# Frappe dev workspace

This folder is run by `creme`. creme rewrites this file when it is updated, so edit the template in the creme repo instead. Put your own notes in `CLAUDE.local.md`.

Each site has its own hostname: `$scheme://<name>.$tld`. `creme.yaml` lists benches and sites and is the only source of truth. `Caddyfile` is generated from it.

```
benches/<bench>/            Frappe benches
benches/<bench>/apps/<app>  app repos
creme.yaml                  benches and sites
logs/                       process logs, logins.log
```

## Rules

- Use `creme` commands for benches, sites, ports and processes. Never edit ports, Procfile, `common_site_config.json` ports or the Caddyfile by hand.
- Never run `bench start` yourself. Use `creme up <site>` and `creme down <site>`.
- Not sure which site belongs to the app you are in? Run `creme which --cwd "$$PWD"`.
- Migrate per site, from the bench folder: `bench --site <site> migrate`.
- To log in, use `creme open` or `creme login`. Never type, ask for or store passwords.
- If `creme login --role` lists several users, show them to me and ask which one.
- New ERPNext sites need `--company`. For a client project use the client's name. Otherwise pick a realistic company name that fits the work (a fire safety app gets a fire safety company). If you can't tell, ask me.
- `creme site add` finishes the setup wizard and adds a few sample items, customers and suppliers. When the task needs other data, write a YAML file with `items`, `customers` and `suppliers` and run `creme seed <site> --file <file>`.

## Commands

| Need | Command |
|---|---|
| What is this folder | `creme which --cwd "$$PWD" --ensure-up` |
| Start / stop | `creme up [site\|all]` (a site also opens as Administrator, `--no-open` to skip), `creme down [site\|all]` |
| What is running | `creme status` |
| Logs | `creme logs <site>` (`-f` to follow) |
| Open as Administrator | `creme open <site>` |
| Log in as a user | `creme login <site> --as <email or name>` |
| Log in by role | `creme login <site> --role "Projects User"` |
| Keep other tabs logged in | add `--side` |
| Users | `creme users <site> [--role X]` |
| Test user | `creme user add <site> --email x@example.com --role "Role"` |
| New bench | `creme bench new <name> --frappe version-15` |
| New site | `creme site add <name> --bench <bench> --apps erpnext,<app> --company "<Company>"` |
| Finish setup on an old site | `creme site setup <site> --company "<Company>"` |
| Site keeps jumping to the setup wizard | `creme site check <site>` |
| More sample data | `creme seed <site> [--file data.yaml]` |
| Drop site | `creme site drop <name>` (ask me first) |
| New app | `creme app new <app> --bench <bench>` |
| Get app | `creme app get <app> --bench <bench> [--branch x]` |
| App repos state | `creme app status` |
| Save benches and sites to GitHub | `creme export` (after `site add` or `site drop`) |
| Bring benches, apps and sites back | `creme setup scan --json --fetch`, then `creme setup apply --plan <file>` |
| Health check | `creme doctor` |

## Git and GitHub

These apply to every commit, push, PR, issue and code comment.

- Everything is written as me. Use my git `user.name` and `user.email` as they are, and don't change git config.
- Never name Claude, Anthropic, an AI, an agent or a tool, and never say "generated". No Co-Authored-By lines, no "Generated with" lines, no emoji.
- Write commits like me. Read `~/.config/creme/commit-style.md` before the first commit in a session and follow it.
- Small commits, one change each. Commit when a piece of work is done and working, then push to the current branch.
- Never force push. Never push to `main`, `master`, `develop` or `version-*` of a `$github_org` app unless I say so. Use a short branch name for new work.
- Code comments only where the code isn't obvious. Short, plain words. No "robust", "seamless", "leverage", "comprehensive", "ensure", "utilize".
- README and docs: plain and short.
