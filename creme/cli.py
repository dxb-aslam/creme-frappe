from . import access, apps, benches, setup  # noqa: F401  (registers commands)
from .base import cli


def main():
    cli()
