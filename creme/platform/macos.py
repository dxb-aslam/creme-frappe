from pathlib import Path

from ..util import die, out, port_open, resolves_to, run, sudo_run, sudo_write, wait_port, which

name = "macos"

MARIADB_CNF = """[mysqld]
character-set-client-handshake = FALSE
character-set-server = utf8mb4
collation-server = utf8mb4_unicode_ci

[mysql]
default-character-set = utf8mb4
"""


def prefix():
    return Path(out(["brew", "--prefix"]) or "/opt/homebrew")


def check_system(cfg):
    if not which("brew"):
        die("Homebrew is needed: https://brew.sh")


def install_deps(cfg):
    need = [pkg for binary, pkg in [
        ("mariadb", "mariadb"), ("redis-server", "redis"), ("caddy", "caddy"),
        ("node", "node"), ("git", "git"), ("gh", "gh"), ("pkg-config", "pkg-config"),
    ] if not which(binary)]
    if not (prefix() / "sbin/dnsmasq").exists():
        need.append("dnsmasq")
    if need:
        run(["brew", "install", *need])
    npm = [p for p in ("pm2", "yarn") if not which(p)]
    if npm:
        run(["npm", "install", "-g", *npm])


def mariadb_formula():
    for f in out(["brew", "list", "--formula"]).split():
        if f.startswith("mariadb"):
            return f
    return "mariadb"


def setup_mariadb():
    cnf_dir = prefix() / "etc/my.cnf.d"
    cnf = cnf_dir / "creme.cnf"
    if not cnf.exists():
        cnf_dir.mkdir(parents=True, exist_ok=True)
        cnf.write_text(MARIADB_CNF)
        if port_open(3306):
            run(["brew", "services", "restart", mariadb_formula()])
    start_mariadb()


def start_mariadb():
    if port_open(3306) or wait_port(3306, 15):
        return
    # Already loaded but still starting is fine, so don't stop on a start error.
    run(["brew", "services", "start", mariadb_formula()], check=False)
    if not wait_port(3306, 60):
        die(f"MariaDB did not start. Check `brew services info {mariadb_formula()}`.")


def mariadb_admin_cmd():
    # Homebrew MariaDB lets the installing macOS user in over the socket.
    return ["mariadb", "-u", out(["whoami"])]


def setup_dns(cfg, plan=None):
    tld, ip = cfg["tld"], cfg.get("lan_ip") or "127.0.0.1"
    etc = prefix() / "etc"
    conf_dir = etc / "dnsmasq.d"
    main = etc / "dnsmasq.conf"
    line = f"conf-dir={conf_dir}/,*.conf"
    text = main.read_text() if main.exists() else ""
    conf = conf_dir / f"{tld}.conf"
    want = f"address=/{tld}/{ip}\n"
    changed = line not in text.splitlines() or not conf.exists() or conf.read_text() != want
    if changed and plan is None:
        conf_dir.mkdir(parents=True, exist_ok=True)
        if line not in text.splitlines():
            main.write_text(text + ("\n" if text and not text.endswith("\n") else "") + line + "\n")
        conf.write_text(want)
    changed |= sudo_write(f"/etc/resolver/{tld}", "nameserver 127.0.0.1\n", plan)
    if changed or not resolves_to(f"doctor.{tld}", ip):
        sudo_run(["brew", "services", "restart", "dnsmasq"], plan)


def sudo_commands(cfg, ws):
    plan = []
    setup_dns(cfg, plan)
    return plan


def setup_caddy(ws):
    pass


def start_caddy(ws):
    from ..procs import start_caddy_pm2
    start_caddy_pm2(ws)


CHROME = Path("/Applications/Google Chrome.app")


def open_url(url):
    if CHROME.exists():
        run(["open", "-a", str(CHROME), url], quiet=True)
    else:
        run(["open", url], quiet=True)
    return True


def opener():
    return which("open")


def after_change(ws):
    pass


def dns_fix(cfg):
    return f"Run `creme init` again. Check /etc/resolver/{cfg['tld']} and `sudo brew services list | grep dnsmasq`."


def mariadb_fix():
    return f"brew services start {mariadb_formula()}"


def install_hint(pkg):
    return f"brew install {pkg}"
