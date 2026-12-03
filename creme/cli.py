from . import access, apps, benches, doctor, setup  # noqa: F401  (registers commands)
from .base import cli


def main():
    cli()
