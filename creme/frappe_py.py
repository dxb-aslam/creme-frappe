"""Run short Python snippets inside a bench, connected to a site."""
import json
import subprocess
import textwrap

from .util import die

MARK = "@@CREME@@"

RUNNER = """
import json, sys
import frappe
frappe.init(site=sys.argv[1], sites_path=".")
frappe.connect()
try:
    args = json.loads(sys.argv[2])
    result = None
__BODY__
    frappe.db.commit()
    print("__MARK__" + json.dumps(result, default=str))
finally:
    frappe.destroy()
"""

LOGIN = """
from frappe.auth import CookieManager, LoginManager
frappe.utils.set_request(path="/")
frappe.local.cookie_manager = CookieManager()
frappe.local.login_manager = LoginManager()
frappe.local.login_manager.login_as(args["user"])
result = frappe.session.sid
"""

# Frappe's own one-time link: the key works once and expires.
LOGIN_KEY = """
if not frappe.db.exists("User", {"name": args["user"], "enabled": 1}):
    frappe.throw(f"No enabled user {args['user']}")
result = frappe.generate_hash(length=40)
frappe.cache.set_value(f"one_time_login_key:{result}", args["user"], expires_in_sec=args["seconds"])
"""

# Every way in that came with a backup, except Administrator's new password.
CLEAR_LOGINS = """
db = frappe.db
db.sql("delete from __Auth where doctype='User' and fieldname='password' and name!='Administrator'")
db.sql("delete from tabSessions where sid!=''")
db.sql("update tabUser set reset_password_key=null, api_key=null where name!=''")
for t in ("OAuth Bearer Token", "OAuth Authorization Code"):
    if db.table_exists(t):
        db.sql(f"delete from `tab{t}` where name!=''")
"""

USERS = """
roles = {}
for r in frappe.get_all("Has Role", filters={"parenttype": "User"}, fields=["parent", "role"]):
    roles.setdefault(r.parent, []).append(r.role)
result = [
    {"email": u.name, "name": u.full_name or "", "type": u.user_type, "roles": roles.get(u.name, [])}
    for u in frappe.get_all("User", filters={"enabled": 1, "name": ["!=", "Guest"]},
                            fields=["name", "full_name", "user_type"], order_by="name")
]
"""

USER_ADD = """
for role in args["roles"]:
    if not frappe.db.exists("Role", role):
        frappe.throw(f"No role named {role}")
user = frappe.get_doc({
    "doctype": "User",
    "email": args["email"],
    "first_name": args["first_name"],
    "user_type": "System User",
    "send_welcome_email": 0,
})
user.flags.no_welcome_mail = True
user.insert(ignore_permissions=True)
user.add_roles(*args["roles"])
result = user.name
"""


def call(ws, site, body, **args):
    bench = ws.sites[site]["bench"]
    bp = ws.bench_path(bench)
    code = RUNNER.replace("__BODY__", textwrap.indent(textwrap.dedent(body).strip(), "    ")).replace("__MARK__", MARK)
    r = subprocess.run(
        [str(bp / "env/bin/python"), "-c", code, site, json.dumps(args)],
        cwd=bp / "sites", capture_output=True, text=True,
    )
    for line in reversed(r.stdout.splitlines()):
        if line.startswith(MARK):
            return json.loads(line[len(MARK):])
    die(f"Frappe call failed on {site}:\n{(r.stderr or r.stdout).strip()[-1500:]}")
