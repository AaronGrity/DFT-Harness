"""Resource root in a source tree or a zipapp. Never change the caller's directory."""

import hashlib
import os
import sys
import zipfile
from pathlib import Path

from dft_agent.core.errors import require

HARNESS_VERSION = "0.2.0"
HOME = Path(__file__).resolve().parents[2]
ASSETS = HOME if HOME.is_dir() else zipfile.Path(str(HOME))


def project_license():
    """Read the same license from a source checkout or a standalone zipapp."""
    root = HOME.parent if HOME.is_dir() else ASSETS
    return (root / "LICENSE").read_text(encoding="utf-8")


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def invocation(argv):
    # Keep venv's interpreter path even when it is a symlink to a system Python.
    python = os.path.abspath(sys.executable)
    if HOME.is_file():
        cmd = ["-I", "-B", str(HOME), *argv]
    else:
        cmd = ["-E", "-s", "-B", str(HOME / "agent.py"), *argv]
    require(
        all(all(c.isprintable() for c in s) for s in [python, *cmd]), "control characters in client paths"
    )
    return python, cmd
