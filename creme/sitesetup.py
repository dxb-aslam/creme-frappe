"""Finish the setup wizard for a new site and add sample data."""
import datetime
import json
import re
import sys
from pathlib import Path

import click
import yaml

from . import frappe_py
from .benches import site
from .base import cli
from .config import Workspace
from .util import die

DEFAULTS = {
    "country": "United Arab Emirates",
    "currency": "AED",
    "timezone": "Asia/Dubai",
    "language": "English",
    "chart_of_accounts": "Standard",
    "fy_start": "01-01",  # month-day
}

# The wizard's Finish button calls setup_complete with these args.
# No email, so no user is made: Administrator stays the only login.
SETUP = """
from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

# Run queued jobs inline, the bench may be stopped.
_enqueue = frappe.enqueue
def _now(*a, **kw):
    kw["now"] = True
    kw.pop("enqueue_after_commit", None)
    return _enqueue(*a, **kw)
frappe.enqueue = _now

done = frappe.is_setup_complete()
if not done:
    setup_complete(args["wizard"])
if frappe.get_meta("System Settings").has_field("enable_onboarding"):
    frappe.db.set_single_value("System Settings", "enable_onboarding", 0)
result = {
    "already": done,
    "company": frappe.db.get_single_value("Global Defaults", "default_company")
    if "erpnext" in frappe.get_installed_apps() else None,
}
"""

# A setup that fails half way can leave the desk bouncing between home and
# the wizard. Check what the wizard should have left behind and fix it.
CHECK = """
from frappe.utils.nestedset import rebuild_tree

fixed, problems = [], []
installed = frappe.get_installed_apps()

if not frappe.is_setup_complete():
    problems.append("the setup wizard never finished")
else:
    if frappe.db.get_default("desktop:home_page") in (None, "", "setup-wizard") or frappe.db.exists(
        "DefaultValue", {"defkey": "desktop:home_page", "defvalue": "setup-wizard"}
    ):
        frappe.db.delete("DefaultValue", {"defkey": "desktop:home_page", "defvalue": "setup-wizard"})
        frappe.db.set_default("desktop:home_page", "workspace")
        fixed.append("home page was setup-wizard, now workspace")

    if not frappe.db.get_single_value("System Settings", "setup_complete"):
        frappe.db.set_single_value("System Settings", "setup_complete", 1)
        fixed.append("System Settings setup_complete set")

ROOTS = {
    "Item Group": "All Item Groups",
    "Customer Group": "All Customer Groups",
    "Supplier Group": "All Supplier Groups",
    "Territory": "All Territories",
    "Sales Person": "Sales Team",
    "Department": "All Departments",
}
for doctype, root in ROOTS.items():
    if not frappe.is_setup_complete() or not frappe.db.table_exists(doctype):
        continue
    parent = frappe.get_meta(doctype).nsm_parent_field or "parent_" + frappe.scrub(doctype)
    before = len(fixed)
    if not frappe.db.exists(doctype, root):
        doc = frappe.get_doc({"doctype": doctype, frappe.scrub(doctype) + "_name": root, "is_group": 1})
        doc.flags.ignore_mandatory = True
        doc.insert(ignore_permissions=True, set_name=root)
        frappe.db.set_value(doctype, root, parent, "")
        fixed.append(f"created {doctype} root {root}")
    elif frappe.db.get_value(doctype, root, parent):
        frappe.db.set_value(doctype, root, parent, "")
        fixed.append(f"{doctype} {root} was under another record, now it is the root")
    # Any other top level row goes under the root.
    for name in frappe.get_all(doctype, filters=[[parent, "is", "not set"], ["name", "!=", root]], pluck="name"):
        frappe.db.set_value(doctype, name, parent, root)
        fixed.append(f"moved {doctype} {name} under {root}")
    if len(fixed) > before:
        rebuild_tree(doctype)

if "erpnext" in installed and frappe.db.table_exists("Department"):
    for company in frappe.get_all("Company", pluck="name"):
        if not frappe.db.exists("Department", {"company": company}):
            frappe.get_doc("Company", company).create_default_departments()
            fixed.append(f"added default departments for {company}")

if "erpnext" in installed and frappe.is_setup_complete() and not frappe.db.get_single_value("Global Defaults", "default_company"):
    problems.append("no default company in Global Defaults")

if args.get("dry_run"):
    frappe.db.rollback()
result = {"fixed": fixed, "problems": problems}
"""

SEED = """
from frappe.utils import nowdate

company = frappe.db.get_single_value("Global Defaults", "default_company")
if not company:
    frappe.throw("No default company. Run `creme site setup` first.")
data = args["data"]
made = {"items": [], "customers": [], "suppliers": []}

def first(doctype, *names):
    for n in names:
        if n and frappe.db.exists(doctype, n):
            return n
    return frappe.db.get_value(doctype, {"is_group": 0}) if frappe.get_meta(doctype).has_field("is_group") else None

customer_group = first("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group"), "Commercial")
territory = first("Territory", frappe.db.get_single_value("Selling Settings", "territory"),
                  frappe.db.get_value("Company", company, "country"), "All Territories")
supplier_group = first("Supplier Group", frappe.db.get_single_value("Buying Settings", "supplier_group"), "Local")
warehouse = (frappe.db.get_value("Warehouse", {"company": company, "warehouse_name": "Stores", "is_group": 0})
             or frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}))
opening = []

for it in data.get("items", []):
    code = it["item_code"]
    if frappe.db.exists("Item", code):
        continue
    stock = bool(it.get("stock", True))
    item = frappe.get_doc({
        "doctype": "Item",
        "item_code": code,
        "item_name": it.get("item_name") or code,
        "description": it.get("description") or it.get("item_name") or code,
        "item_group": first("Item Group", it.get("item_group"), "Products" if stock else "Services", "All Item Groups"),
        "stock_uom": it.get("uom") or "Nos",
        "is_stock_item": int(stock),
        "include_item_in_manufacturing": 0,
    })
    item.insert(ignore_permissions=True)
    for field, price_list in (("rate", "Standard Selling"), ("buying_rate", "Standard Buying")):
        if it.get(field) and frappe.db.exists("Price List", price_list):
            frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": price_list,
                            "price_list_rate": it[field]}).insert(ignore_permissions=True)
    if stock and it.get("opening_qty"):
        opening.append({"item_code": code, "warehouse": warehouse, "qty": it["opening_qty"],
                        "valuation_rate": it.get("buying_rate") or it.get("rate") or 1})
    made["items"].append(code)

if opening and warehouse:
    sr = frappe.get_doc({
        "doctype": "Stock Reconciliation",
        "company": company,
        "purpose": "Opening Stock",
        "posting_date": nowdate(),
        "expense_account": frappe.db.get_value("Account", {"company": company, "account_type": "Temporary"}),
        "items": opening,
    })
    sr.insert(ignore_permissions=True)
    sr.submit()

for c in data.get("customers", []):
    if frappe.db.exists("Customer", {"customer_name": c["name"]}):
        continue
    frappe.get_doc({"doctype": "Customer", "customer_name": c["name"],
                    "customer_type": c.get("type", "Company"), "customer_group": customer_group,
                    "territory": territory}).insert(ignore_permissions=True)
    made["customers"].append(c["name"])

for s in data.get("suppliers", []):
    if frappe.db.exists("Supplier", {"supplier_name": s["name"]}):
        continue
    frappe.get_doc({"doctype": "Supplier", "supplier_name": s["name"],
                    "supplier_type": s.get("type", "Company"),
                    "supplier_group": supplier_group}).insert(ignore_permissions=True)
    made["suppliers"].append(s["name"])

result = {"company": company, **made}
"""

SAMPLE = {
    "items": [
        {"item_code": "LAPTOP-14", "item_name": "Laptop 14 inch", "rate": 3200, "buying_rate": 2600, "opening_qty": 20},
        {"item_code": "MONITOR-27", "item_name": "Monitor 27 inch", "rate": 950, "buying_rate": 720, "opening_qty": 30},
        {"item_code": "KEYBOARD-WL", "item_name": "Wireless Keyboard", "rate": 120, "buying_rate": 80, "opening_qty": 50},
        {"item_code": "INSTALL", "item_name": "Installation Service", "stock": False, "rate": 250},
        {"item_code": "AMC-1Y", "item_name": "Annual Maintenance Contract", "stock": False, "rate": 1800},
    ],
    "customers": [{"name": "Al Noor Trading LLC"}, {"name": "Gulf Horizon Contracting LLC"}],
    "suppliers": [{"name": "Emirates Tech Distribution LLC"}, {"name": "Desert Line Logistics LLC"}],
}


def site_defaults(ws):
    return {**DEFAULTS, **(ws.defaults or {})}


def abbr_for(company):
    """Initials, like the wizard suggests: Kaizen Fire Safety -> KFS."""
    words = re.findall(r"[A-Za-z0-9]+", company)
    return "".join(w[0] for w in words).upper()[:5] or company[:3].upper()


def suggest_company(name):
    base = name.split(".")[0].replace("-", " ").replace("_", " ").title()
    return f"{base} Trading LLC"


def wizard_args(d, company=None, abbr=None):
    year = datetime.date.today().year
    month, day = (int(x) for x in str(d["fy_start"]).split("-"))
    start = datetime.date(year, month, day)
    if start > datetime.date.today():
        start = start.replace(year=year - 1)
    end = start.replace(year=start.year + 1) - datetime.timedelta(days=1)
    args = {
        "language": d["language"],
        "country": d["country"],
        "currency": d["currency"],
        "timezone": d["timezone"],
    }
    if company:
        args.update({
            "company_name": company,
            "company_abbr": abbr or abbr_for(company),
            "chart_of_accounts": d["chart_of_accounts"],
            "fy_start_date": start.isoformat(),
            "fy_end_date": end.isoformat(),
        })
    return args


def needs_company(apps):
    return "erpnext" in apps


def ask_company(name, company):
    if company:
        return company
    if not sys.stdin.isatty():
        die("Pass --company \"<name>\". ERPNext needs a company to finish setup.")
    return click.prompt("Company name", default=suggest_company(name))


def finish_setup(ws, full, company=None, abbr=None):
    apps = ws.sites[full].get("apps", [])
    args = wizard_args(site_defaults(ws), company if needs_company(apps) else None, abbr)
    click.echo(f"Finishing the setup wizard on {full}" + (f" for {company}" if company else ""))
    r = frappe_py.call(ws, full, SETUP, wizard=args)
    if r["already"]:
        click.echo("Setup was already complete.")
    if r.get("company"):
        ws.sites[full]["company"] = r["company"]
        ws.save()
    check(ws, full, args)
    return r


def check(ws, full, args=None, strict=True, dry_run=False):
    """Repair what a half finished setup leaves behind. Stops on what it can't repair."""
    if args is None:
        args = wizard_args(site_defaults(ws), ws.sites[full].get("company"))
    r = frappe_py.call(ws, full, CHECK, wizard=args, dry_run=dry_run)
    for line in r["fixed"]:
        click.echo(("Would fix: " if dry_run else "Fixed: ") + line)
    if r["problems"] and not strict:
        for line in r["problems"]:
            click.secho(f"Problem: {line}", fg="red")
    elif r["problems"]:
        die(f"Setup on {full} is not right:\n  " + "\n  ".join(r["problems"])
            + f"\nRun `creme site setup {full.split('.')[0]} --company \"<Company>\"` to finish it.")
    if not r["fixed"] and not r["problems"]:
        click.echo("Setup checks out.")
    return r


def seed(ws, full, data=None):
    r = frappe_py.call(ws, full, SEED, data=data or SAMPLE)
    click.echo(f"Sample data in {r['company']}:")
    for key in ("items", "customers", "suppliers"):
        click.echo(f"  {key}: {', '.join(r[key]) or 'none new'}")
    return r


def load_data(path):
    text = Path(path).read_text()
    data = json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
    if not isinstance(data, dict):
        die(f"{path} should hold items, customers and suppliers.")
    return data


@site.command("setup")
@click.argument("name")
@click.option("--company", help="Company name. Asked for when ERPNext is installed and none is set.")
@click.option("--abbr", help="Company abbreviation. Defaults to the initials.")
@click.option("--sample-data/--no-sample-data", default=False, help="Also add sample items, customers and suppliers.")
def site_setup(name, company, abbr, sample_data):
    """Finish the setup wizard on an existing site."""
    ws = Workspace()
    full, s = ws.site(name)
    if needs_company(s.get("apps", [])):
        company = ask_company(full, company or s.get("company"))
    finish_setup(ws, full, company, abbr)
    if sample_data and needs_company(s.get("apps", [])):
        seed(ws, full)


@site.command("check")
@click.argument("name", required=False)
@click.option("--dry-run", is_flag=True, help="Only say what would be fixed.")
def site_check(name, dry_run):
    """Check that setup finished, and repair what it left half done. No name checks every site."""
    ws = Workspace()
    names = [ws.site(name)[0]] if name else sorted(ws.sites)
    for full in names:
        click.echo(f"== {full}")
        check(ws, full, strict=False, dry_run=dry_run)


@cli.command("seed")
@click.argument("name")
@click.option("--file", "path", type=click.Path(exists=True, dir_okay=False),
              help="YAML or JSON with items, customers and suppliers. Defaults to a small built-in set.")
def seed_cmd(name, path):
    """Add sample items, customers and suppliers to a site's company."""
    ws = Workspace()
    full, s = ws.site(name)
    if "erpnext" not in s.get("apps", []):
        die(f"{full} has no ERPNext.")
    seed(ws, full, load_data(path) if path else None)
