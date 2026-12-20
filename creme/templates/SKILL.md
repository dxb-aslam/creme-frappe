---
name: creme
description: Run local Frappe sites with the creme CLI. Use when I ask to open a site, log in as a user or role, work side by side in another tab, make a new site, bench or app, check what is running, or push my work.
---

# creme

Local Frappe sites live at `http://<name>.$tld`. Find the current site with `creme which --cwd "$$PWD"`. Use that site when I don't name one.

| I say | You run |
|---|---|
| "open the site" | `creme open <site>` |
| "login as a project user" | `creme login <site> --role "Projects User"` |
| "login as <role-ish words>" | map to the Frappe role name, then `creme login <site> --role "<Role>"` |
| "login as john" | `creme users <site>`, find john, then `creme login <site> --as <email>` |
| "side by side", "in another tab" | add `--side` to the login |
| "new site for X" | `creme site add <x> --bench <bench> --apps erpnext,<x app> --company "<Company>"` |
| "add sample data" | write a YAML with `items`, `customers`, `suppliers`, then `creme seed <site> --file <file>` |
| "new app X" | `creme app new <x> --bench <bench>` |
| "start it", "is it running" | `creme up <site>` (opens it as Administrator), `creme status` |
| "show the logs" | `creme logs <site>` |
| "push it" | commit in my style (`~/.config/creme/commit-style.md`) and push to the current branch |

- Login exits with code 2 and a list when several users match. Show me the list and ask.
- No user with that role: tell me, and offer `creme user add <site> --email <email> --role "<Role>"`.
- Company for a new ERPNext site: the client's name for a client project, else a realistic name that fits the work. Ask me if unsure.
- Never type passwords into the browser. `creme` logs in by session.
- Commits and PRs are mine: my git name and email, never the name of Claude, an AI or a tool. No Co-Authored-By or "Generated with" lines.
- For "push it": never push to `main`, `master`, `develop` or `version-*` of a `$github_org` app without asking. Make a short branch first. Never force push.
