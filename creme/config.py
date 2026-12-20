import os
import sys
from pathlib import Path

import yaml

from .util import die, out

CONFIG_DIR = Path(os.environ.get("CREME_CONFIG_DIR", "~/.config/creme")).expanduser()
CONFIG_FILE = CONFIG_DIR / "config.yaml"
KEYCHAIN_SERVICE = "creme-mariadb"

DEFAULTS = {
    "tld": "creme",
    "workspace": "~/frappe-dev",  # only for configs written before init saved the folder
    "github_org": "",
    "github_user": "",
    "admin_password": "admin",
    "first_index": 0,
}


def load_config():
    data = {}
    if CONFIG_FILE.exists():
        data = yaml.safe_load(CONFIG_FILE.read_text()) or {}
    return {**DEFAULTS, **data}


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(yaml.safe_dump(cfg, sort_keys=False))
    CONFIG_FILE.chmod(0o600)


def db_root_password(cfg, required=True):
    pw = os.environ.get("CREME_DB_ROOT_PASSWORD") or cfg.get("mariadb_root_password")
    if not pw and sys.platform == "darwin":
        pw = out(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "root", "-w"])
    if not pw and required:
        die("No MariaDB root password found. Run `creme init`.")
    return pw or None


class Workspace:
    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        self.tld = self.cfg["tld"]
        self.root = Path(self.cfg["workspace"]).expanduser()
        self.registry_file = self.root / "creme.yaml"
        self.benches_dir = self.root / "benches"
        self.logs = self.root / "logs"
        self.caddyfile = self.root / "Caddyfile"
        data = {}
        if self.registry_file.exists():
            data = yaml.safe_load(self.registry_file.read_text()) or {}
        self.benches = data.get("benches") or {}
        self.sites = data.get("sites") or {}
        self.defaults = data.get("defaults") or {}

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry_file.write_text(
            yaml.safe_dump(
                {**({"defaults": self.defaults} if self.defaults else {}),
                 "benches": self.benches, "sites": self.sites},
                sort_keys=False,
            )
        )

    def site_name(self, name):
        return name if name.endswith("." + self.tld) else f"{name}.{self.tld}"

    def site(self, name):
        full = self.site_name(name)
        if full not in self.sites:
            die(f"No site {full} in the registry. See `creme status`.")
        return full, self.sites[full]

    def bench(self, name):
        if name not in self.benches:
            die(f"No bench {name} in the registry. Known: {', '.join(self.benches) or 'none'}")
        return self.benches[name]

    def bench_path(self, name):
        return self.benches_dir / name

    def ports(self, bench):
        i = self.bench(bench)["index"]
        return {
            "web": 8000 + i,
            "socketio": 9000 + i,
            "redis_cache": 13000 + i,
            "redis_queue": 11000 + i,
            "watcher": 6787 + i,
        }

    def sites_on(self, bench):
        return [n for n, s in self.sites.items() if s["bench"] == bench]
