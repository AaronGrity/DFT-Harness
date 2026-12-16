"""Resource root in a source tree or a zipapp. Never change the caller's directory."""

import hashlib
import zipfile
from pathlib import Path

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
