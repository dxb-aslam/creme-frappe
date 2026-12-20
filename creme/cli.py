import os

from . import access, agent, apps, benches, doctor, guided, manifest, setup, sitesetup  # noqa: F401  (registers commands)
from .base import cli
from .config import load_config


def main():
    saved = load_config().get("path")
    if saved:
        current = os.environ.get("PATH", "").split(os.pathsep)
        extra = [d for d in saved.split(os.pathsep) if d and d not in current]
        os.environ["PATH"] = os.pathsep.join(current + extra)
    cli()
