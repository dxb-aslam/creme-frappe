import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import click


def die(msg, code=1):
    click.echo(msg, err=True)
    sys.exit(code)


def run(cmd, cwd=None, check=True, capture=False, input=None, secret=(), env=None, quiet=False):
    cmd = [str(c) for c in cmd]
    shown = " ".join(shlex.quote(c) for c in cmd)
    if cmd[0] == "sudo" and cmd[1:2] != ["-n"] and not sys.stdin.isatty():
        # No terminal (a coding agent, a hook): sudo can't ask, so fail fast and say what to run.
        r = run(["sudo", "-n", *cmd[1:]], cwd=cwd, check=False, capture=True, input=input, env=env, quiet=quiet)
        if check and r.returncode != 0:
            die(f"Needs sudo, and there is no terminal to ask for the password. Run this in your terminal:\n"
                f"  {shown}\nor all of them: `creme init --print-sudo`. Then run `creme init --yes` again.", code=3)
        return r
    for s in secret:
        if s:
            shown = shown.replace(str(s), "***")
    if not capture and not quiet:
        click.secho(f"$ {shown}", fg="bright_black", err=True)
    try:
        r = subprocess.run(
            cmd, cwd=cwd, text=True, input=input, capture_output=capture,
            env={**os.environ, **env} if env else None,
        )
    except FileNotFoundError:
        die(f"{cmd[0]} not found. Run `creme doctor`.")
    if check and r.returncode != 0:
        detail = (r.stderr or r.stdout or "").strip()[-2000:] if capture else ""
        die(f"Failed: {shown}\n{detail}".rstrip())
    return r


def out(cmd, cwd=None):
    """stdout of a command, or "" if it fails or is missing."""
    try:
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, text=True, capture_output=True)
    except FileNotFoundError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def which(name):
    return shutil.which(name)


def sudo_write(path, text, plan=None):
    """Write a root-owned file unless it already says this. Returns True if it changed.

    With plan (a list), only add the shell lines that would do it.
    """
    try:
        if open(path).read() == text:
            return False
    except OSError:
        pass
    if plan is not None:
        plan.append(f"sudo mkdir -p {os.path.dirname(path)}")
        plan.append(f"printf %s {shlex.quote(text)} | sudo tee {path} >/dev/null")
        return True
    click.secho(f"$ sudo tee {path}", fg="bright_black", err=True)
    run(["sudo", "mkdir", "-p", os.path.dirname(path)], quiet=True)
    run(["sudo", "tee", path], input=text, capture=True)
    return True


def sudo_run(args, plan=None):
    if plan is not None:
        plan.append("sudo " + " ".join(shlex.quote(str(a)) for a in args))
    else:
        run(["sudo", *args])


def resolves_to(host, ip):
    try:
        return socket.gethostbyname(host) == ip
    except OSError:
        return False


def port_open(port, host="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def wait_port(port, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        if port_open(port):
            return True
        time.sleep(1)
    return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http_head(url, timeout=2):
    """Headers of the first response, or None if nothing answers."""
    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=timeout) as r:
            return r.headers
    except urllib.error.HTTPError as e:
        return e.headers
    except OSError:
        return None


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "user"
