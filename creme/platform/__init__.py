import sys
from pathlib import Path

from ..util import die


def is_wsl():
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def detect():
    if sys.platform == "darwin":
        from . import macos
        return macos
    if sys.platform.startswith("linux"):
        if is_wsl():
            from . import wsl
            return wsl
        from . import linux
        return linux
    die("Unsupported platform. On Windows, run creme inside WSL2.")
