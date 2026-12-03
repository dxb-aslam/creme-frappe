import sys

from ..util import die


def detect():
    if sys.platform == "darwin":
        from . import macos
        return macos
    if sys.platform.startswith("linux"):
        from . import linux
        return linux
    die("Unsupported platform.")
