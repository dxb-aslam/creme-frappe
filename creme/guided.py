"""creme setup: find the user's Frappe apps, benches and sites, and bring back the ones they pick."""
import json
import re
from pathlib import Path

import click

from .apps import repo_state
from .base import cli
from .benches import FRAPPE_APPS
from .config import Workspace
from .setup import github_orgs
from .util import die, out

REPOS_QUERY = """
query($owner: String!, $cursor: String) {
  repositoryOwner(login: $owner) {
    repositories(first: 100, after: $cursor, orderBy: {field: PUSHED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name pushedAt isArchived isFork url
        defaultBranchRef { name }
        pyproject: object(expression: "HEAD:pyproject.toml") { ... on Blob { text } }
        setup: object(expression: "HEAD:setup.py") { ... on Blob { text } }
        refs(refPrefix: "refs/heads/", query: "version-", first: 30) { nodes { name } }
      }
    }
  }
}
"""


def gh_graphql(query, **variables):
    """Run a GraphQL query with gh. Returns the data, or None if gh fails."""
    cmd = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        if v is not None:
            cmd += ["-F", f"{k}={v}"]
    text = out(cmd)
    return json.loads(text).get("data") if text else None


FRAPPE_DEP = re.compile(r'"frappe\s*[~=<>!]=?\s*(\d+)')


def is_frappe_app(repo):
    pyproject = (repo.get("pyproject") or {}).get("text") or ""
    setup = (repo.get("setup") or {}).get("text") or ""
    return ("[tool.bench" in pyproject or "managed by bench" in pyproject or bool(FRAPPE_DEP.search(pyproject))
            or "frappe" in setup.lower())


def frappe_major(repo):
    """The Frappe major an app is made for: from its frappe dependency, else its version-NN branches."""
    pyproject = (repo.get("pyproject") or {}).get("text") or ""
    m = (re.search(r'\[tool\.bench\.frappe-dependencies\][^\[]*?frappe\s*=\s*"[^"\d]*(\d+)', pyproject)
         or FRAPPE_DEP.search(pyproject))
    if m:
        return int(m.group(1))
    majors = [int(r["name"].split("-")[1]) for r in (repo.get("refs") or {}).get("nodes", [])
              if re.fullmatch(r"version-\d+", r["name"])]
    return max(majors) if majors else None


def remote_apps(owners):
    """Frappe app repos of each owner, newest push first. Returns (apps, owners gh could not read)."""
    apps, failed = {}, []
    for owner in owners:
        cursor = None
        while True:
            data = gh_graphql(REPOS_QUERY, owner=owner, cursor=cursor)
            node = (data or {}).get("repositoryOwner")
            if not node:
                failed.append(owner)
                break
            repos = node["repositories"]
            for r in repos["nodes"]:
                if not is_frappe_app(r) or r["name"] in apps:
                    continue
                apps[r["name"]] = {
                    "name": r["name"], "owner": owner, "url": r["url"], "pushed_at": r["pushedAt"],
                    "default_branch": (r.get("defaultBranchRef") or {}).get("name"),
                    "frappe": frappe_major(r), "archived": r["isArchived"], "fork": r["isFork"],
                }
            if not repos["pageInfo"]["hasNextPage"]:
                break
            cursor = repos["pageInfo"]["endCursor"]
    ordered = sorted(apps.values(), key=lambda a: a["pushed_at"] or "", reverse=True)
    return ordered, failed


def github_repo(url):
    """owner/name from a GitHub remote URL, or None."""
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url or "")
    return f"{m.group(1)}/{m.group(2)}" if m else None


def disk_benches(ws):
    if not ws.benches_dir.is_dir():
        return []
    return sorted(p.name for p in ws.benches_dir.iterdir() if (p / "apps").is_dir())


def local_apps(ws, fetch):
    """Every clone in every bench on disk, with its git state."""
    found = []
    for bench in disk_benches(ws):
        for path in sorted((ws.benches_dir / bench / "apps").iterdir()):
            if (path / ".git").exists():
                found.append({"name": path.name, "bench": bench, **repo_state(path, fetch)})
    return found


def disk_sites(ws, bench):
    sites = ws.benches_dir / bench / "sites"
    if not sites.is_dir():
        return []
    return sorted(p.name for p in sites.iterdir() if (p / "site_config.json").exists())


def scan(ws, fetch=False, show_all=False, manifest=None):
    owners = github_orgs(ws.cfg)
    user = ws.cfg.get("github_user")
    # Orgs first, so an org repo wins over a fork of the same name under the user.
    remote, failed = remote_apps([o for o in owners if o != user] + [o for o in owners if o == user])
    if not show_all:
        remote = [a for a in remote if not a["archived"] and not a["fork"]]
    local = local_apps(ws, fetch)
    remote_names = {a["name"] for a in remote}
    manifest = manifest or {}
    on_disk = disk_benches(ws)

    benches = []
    for name, b in {**manifest.get("benches", {}), **ws.benches}.items():
        state = "registered" if name in ws.benches else "manifest"
        benches.append({"id": f"bench:{name}", "name": name, "frappe": b.get("frappe"),
                        "python": b.get("python"), "state": state, "on_disk": name in on_disk})

    apps = []
    for a in remote:
        clones = [{k: c[k] for k in ("bench", "branch", "ahead", "behind", "changed")}
                  for c in local if c["name"] == a["name"]]
        apps.append({"id": f"app:{a['name']}", **a, "local": clones})

    local_only = []
    for c in local:
        if c["name"] in remote_names or c["name"] in FRAPPE_APPS or c["name"] == "frappe":
            continue
        repo = github_repo(c["origin"])
        why = "no remote" if not c["origin"] else ("not on GitHub" if not repo else f"origin {repo} not in {', '.join(owners)}")
        local_only.append({"id": f"local-app:{c['bench']}/{c['name']}", "kind": "app", "name": c["name"],
                           "bench": c["bench"], "detail": why, "branch": c["branch"],
                           "ahead": c["ahead"], "behind": c["behind"], "changed": c["changed"]})
    for c in local:
        if c["name"] in remote_names and c["ahead"] is None:
            local_only.append({"id": f"local-branch:{c['bench']}/{c['name']}", "kind": "branch", "name": c["name"],
                               "bench": c["bench"], "detail": f"branch {c['branch']} has no upstream",
                               "branch": c["branch"], "changed": c["changed"]})
    for bench in on_disk:
        if bench not in ws.benches:
            local_only.append({"id": f"local-bench:{bench}", "kind": "bench", "name": bench, "bench": bench,
                               "detail": "on disk, not in creme.yaml"})
        for site in disk_sites(ws, bench):
            if site not in ws.sites:
                local_only.append({"id": f"local-site:{bench}/{site}", "kind": "site", "name": site,
                                   "bench": bench, "detail": "on disk, not in creme.yaml"})

    sites = []
    for name, s in {**manifest.get("sites", {}), **ws.sites}.items():
        sites.append({"id": f"site:{name}", "name": name, "bench": s.get("bench"), "apps": s.get("apps", []),
                      "primary_for": s.get("primary_for"),
                      "state": "registered" if name in ws.sites else "manifest"})

    return {"owners": owners, "unreadable_owners": failed, "fetched": fetch, "benches": benches,
            "apps": apps, "local_only": local_only, "sites": sites}


def ahead_behind(c):
    if c.get("ahead") is None:
        return "no upstream"
    return f"ahead {c['ahead']} behind {c['behind']}"


def print_scan(result):
    """The scan as numbered lists. Returns {number: id}."""
    numbers, n = {}, 0

    def num(item):
        nonlocal n
        n += 1
        numbers[n] = item["id"]
        return f"[{n}]"

    if result["unreadable_owners"]:
        click.echo("Could not list repos of: " + ", ".join(result["unreadable_owners"]) + " (check `gh auth status`)")
    if not result["fetched"]:
        click.echo("Ahead and behind are as of the last git fetch. Add --fetch for fresh numbers.")
    click.echo("\nBenches")
    for b in result["benches"]:
        where = "in creme.yaml" if b["state"] == "registered" else "in manifest" + ("" if b["on_disk"] else ", not on disk")
        click.echo(f"  {num(b):5} {b['name']:16} {b['frappe'] or '?':12} {where}")
    click.echo("\nApps, newest push first")
    for a in result["apps"]:
        local = "; ".join(f"{c['bench']}: {c['branch']} {ahead_behind(c)}, {c['changed']} changed" for c in a["local"])
        frappe = f"v{a['frappe']}" if a["frappe"] else ""
        click.echo(f"  {num(a):5} {a['name']:24} {a['owner']:14} {a['pushed_at'][:10]}  {frappe:4} {local or 'not cloned'}")
    if result["local_only"]:
        click.echo("\nOnly on this machine")
        for x in result["local_only"]:
            click.echo(f"  {num(x):5} {x['kind']:6} {x['name']:24} {x['bench']:12} {x['detail']}")
    if result["sites"]:
        click.echo("\nSites")
        for s in result["sites"]:
            where = "in creme.yaml" if s["state"] == "registered" else "in manifest"
            click.echo(f"  {num(s):5} {s['name']:24} {s['bench'] or '?':12} {','.join(s['apps'])}  {where}")
    return numbers


@cli.group("setup", invoke_without_command=True)
@click.pass_context
def setup_group(ctx):
    """Guided setup: pick the benches, apps and sites to bring back."""
    if ctx.invoked_subcommand is None:
        die("Run `creme setup scan` to see what can be brought back.")


@setup_group.command("scan")
@click.option("--json", "as_json", is_flag=True, help="Print JSON, for a coding agent.")
@click.option("--fetch", is_flag=True, help="git fetch each clone first.")
@click.option("--all", "show_all", is_flag=True, help="Include archived repos and forks.")
def setup_scan(as_json, fetch, show_all):
    """List apps on GitHub (newest push first), what is only local, and benches and sites. Changes nothing."""
    result = scan(Workspace(), fetch=fetch, show_all=show_all)
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        print_scan(result)


# ---- apply ---------------------------------------------------------------

def parse_flags(benches, apps, sites):
    """--bench name:frappe[:python], --app name@bench[:branch], --site name:bench:app,app"""
    plan = {"benches": [], "apps": [], "sites": []}
    for b in benches:
        name, _, rest = b.partition(":")
        frappe, _, python = rest.partition(":")
        if not frappe:
            die(f"--bench {b}: give it as name:version-NN")
        plan["benches"].append({"name": name, "frappe": frappe, "python": python or None})
    for a in apps:
        name, _, rest = a.partition("@")
        bench, _, branch = rest.partition(":")
        plan["apps"].append({"name": name, "bench": bench or None, "branch": branch or None})
    for s in sites:
        parts = s.split(":")
        if len(parts) != 3:
            die(f"--site {s}: give it as name:bench:app,app")
        plan["sites"].append({"name": parts[0], "bench": parts[1], "apps": [x for x in parts[2].split(",") if x]})
    return plan


def plan_steps(ws, plan):
    """The creme commands that bring the plan about, skipping what is already there."""
    steps, notes = [], []
    bench_names = set(ws.benches)
    for b in plan.get("benches", []):
        if b["name"] in ws.benches:
            continue
        cmd = ["bench", "new", b["name"], "--frappe", b["frappe"]]
        if b.get("python"):
            cmd += ["--python", b["python"]]
        steps.append(cmd)
        bench_names.add(b["name"])

    def one_bench(what):
        if len(bench_names) == 1:
            return next(iter(bench_names))
        die(f"Say which bench {what} goes in.")

    wanted = []
    for a in plan.get("apps", []):
        wanted.append((a["name"], a.get("bench") or one_bench(a["name"]), a.get("branch")))
    for s in plan.get("sites", []):
        for app in s.get("apps", []):
            wanted.append((app, s.get("bench") or one_bench(s["name"]), None))
    seen = set()
    for app, bench, branch in wanted:
        if app == "frappe" or (app, bench) in seen:
            continue
        seen.add((app, bench))
        if bench not in bench_names:
            die(f"Bench {bench} for {app} is neither in creme.yaml nor in the plan.")
        path = ws.bench_path(bench) / "apps" / app
        if path.exists():
            st = repo_state(path)
            if st["behind"]:
                notes.append(f"{app} in {bench} is {st['behind']} behind its upstream. creme doesn't pull; "
                             f"run `git pull` in {path} when it suits you.")
            continue
        cmd = ["app", "get", app, "--bench", bench]
        if branch:
            cmd += ["--branch", branch]
        steps.append(cmd)

    for s in plan.get("sites", []):
        if ws.site_name(s["name"]) in ws.sites:
            continue
        cmd = ["site", "add", s["name"].removesuffix("." + ws.tld), "--bench", s.get("bench") or one_bench(s["name"]),
               "--apps", ",".join(s.get("apps", []))]
        if s.get("primary_for"):
            cmd += ["--primary", s["primary_for"]]
        steps.append(cmd)
    return steps, notes


def run_steps(steps):
    for i, step in enumerate(steps, 1):
        click.secho(f"\n[{i}/{len(steps)}] creme {' '.join(step)}", bold=True)
        try:
            cli.main(args=step, prog_name="creme", standalone_mode=False)
        except click.ClickException as e:
            e.show()
            die(f"Stopped at step {i}. Fix it and run the same apply again: finished steps are skipped.")
        except SystemExit as e:
            if e.code:
                die(f"Stopped at step {i}. Fix it and run the same apply again: finished steps are skipped.", code=e.code)


def apply_plan(ws, plan, dry_run):
    steps, notes = plan_steps(ws, plan)
    for n in notes:
        click.echo(n)
    if not steps:
        click.echo("Nothing to do: everything in the plan is already here.")
        return
    click.echo("Steps:")
    for step in steps:
        click.echo("  creme " + " ".join(step))
    if dry_run:
        return
    run_steps(steps)
    click.echo("\nDone.")
    cli.main(args=["status"], prog_name="creme", standalone_mode=False)


@setup_group.command("apply")
@click.option("--plan", "plan_file", type=click.Path(exists=True, dir_okay=False), help="JSON: {benches, apps, sites}.")
@click.option("--bench", "benches", multiple=True, help="name:version-NN[:python]")
@click.option("--app", "apps", multiple=True, help="name@bench[:branch]")
@click.option("--site", "sites", multiple=True, help="name:bench:app,app")
@click.option("--dry-run", is_flag=True, help="Print the steps and change nothing.")
def setup_apply(plan_file, benches, apps, sites, dry_run):
    """Create the picked benches, apps and sites with bench new, app get and site add. Only adds."""
    ws = Workspace()
    plan = parse_flags(benches, apps, sites)
    if plan_file:
        loaded = json.loads(Path(plan_file).read_text())
        for k in plan:
            plan[k] = (loaded.get(k) or []) + plan[k]
    if not any(plan.values()):
        die("Nothing picked. Give --plan or --bench/--app/--site.")
    apply_plan(ws, plan, dry_run)
