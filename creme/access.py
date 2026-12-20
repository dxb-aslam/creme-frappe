import datetime

import click

from . import caddy, frappe_py
from .base import cli
from .benches import ensure_up
from .config import Workspace
from .platform import detect
from .util import die, slug

LINK_MINUTES = 10


def list_users(ws, site, role=None):
    users = frappe_py.call(ws, site, frappe_py.USERS)
    if role:
        users = [u for u in users if role in u["roles"] and u["email"] != "Administrator"]
    return users


def print_users(users):
    for u in users:
        roles = ", ".join(r for r in u["roles"] if r not in ("All", "Guest", "Desk User"))
        click.echo(f"{u['email']:36} {u['name'][:24]:24} {roles[:80]}")


def side_slug(user):
    return "admin" if user == "Administrator" else slug(user.split("@")[0])


def login(ws, site, user, side=False):
    host = site
    if side:
        s = side_slug(user)
        host = ws.side_host(site, s)
        sides = ws.sites[site].setdefault("side", [])
        if s not in sides:
            sides.append(s)
            ws.save()
            caddy.refresh(ws)
    ensure_up(ws, ws.sites[site]["bench"], wait=True)
    if ws.domain:
        # These links get sent around, so they must not carry a session id.
        key = frappe_py.call(ws, site, frappe_py.LOGIN_KEY, user=user, seconds=LINK_MINUTES * 60)
        url = f"{ws.url(host)}/api/method/frappe.www.login.login_via_key?key={key}"
    else:
        sid = frappe_py.call(ws, site, frappe_py.LOGIN, user=user)
        url = f"{ws.url(host)}/app?sid={sid}"
    ws.logs.mkdir(parents=True, exist_ok=True)
    with open(ws.logs / "logins.log", "a") as f:
        f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}\t{host}\t{user}\n")
    if detect().open_url(url):
        click.echo(f"Opened {ws.url(host)} as {user}")
    else:
        note = f" (works once, within {LINK_MINUTES} minutes)" if ws.domain else ""
        click.echo(f"Open this to log in as {user}{note}:\n{url}")


@cli.command("open")
@click.argument("site")
def open_cmd(site):
    """Open a site logged in as Administrator."""
    ws = Workspace()
    full, _ = ws.site(site)
    login(ws, full, "Administrator")


@cli.command("login")
@click.argument("site")
@click.option("--as", "as_user", help="Email, or part of a name or email.")
@click.option("--role", help="Log in as the user who has this role.")
@click.option("--side", is_flag=True, help="Use a second address so other tabs stay logged in.")
def login_cmd(site, as_user, role, side):
    """Open a site logged in as a user."""
    ws = Workspace()
    full, _ = ws.site(site)
    if bool(as_user) == bool(role):
        die("Pass one of --as or --role.")
    if as_user and (as_user == "Administrator" or "@" in as_user):
        return login(ws, full, as_user, side)
    if role:
        matches = list_users(ws, full, role)
        if not matches:
            die(f"No enabled user on {full} has the role {role}.\n"
                f"Create one: creme user add {site} --email <email> --role \"{role}\"")
        what = f"the role {role}"
    else:
        needle = as_user.lower()
        matches = [u for u in list_users(ws, full)
                   if needle in u["email"].lower() or needle in u["name"].lower()]
        if not matches:
            die(f"No enabled user on {full} matches {as_user}. See `creme users {site}`.")
        what = f"'{as_user}'"
    if len(matches) > 1:
        click.echo(f"Several users match {what} on {full}:")
        print_users(matches)
        click.echo("Pick one and run: creme login " + site + " --as <email>" + (" --side" if side else ""))
        raise SystemExit(2)
    login(ws, full, matches[0]["email"], side)


@cli.command()
@click.argument("site")
@click.option("--role")
def users(site, role):
    """List enabled users."""
    ws = Workspace()
    full, s = ws.site(site)
    ensure_up(ws, s["bench"], wait=True)
    print_users(list_users(ws, full, role))


@cli.group()
def user():
    """Manage test users."""


@user.command("add")
@click.argument("site")
@click.option("--email", required=True)
@click.option("--role", "roles", multiple=True, required=True, help="Repeat for more roles.")
@click.option("--name", help="First name. Defaults to the part before @.")
def user_add(site, email, roles, name):
    """Create a test user with roles."""
    ws = Workspace()
    full, s = ws.site(site)
    ensure_up(ws, s["bench"], wait=True)
    first = name or email.split("@")[0].replace(".", " ").title()
    created = frappe_py.call(ws, full, frappe_py.USER_ADD, email=email, roles=list(roles), first_name=first)
    click.echo(f"Created {created} on {full} with {', '.join(roles)}")
