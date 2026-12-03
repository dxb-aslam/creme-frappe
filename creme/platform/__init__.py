import sys

from ..util import die


def detect():
    if sys.platform == "darwin":
        from . import macos
        return macos
    die("This platform is not supported yet.")
