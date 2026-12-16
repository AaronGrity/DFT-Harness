"""Build small project inputs in new directories for each test."""

import tempfile
from pathlib import Path

from tools.synthetic import NAMES, synthetic


def design(test, name):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    return synthetic(Path(tmp.name), name)
