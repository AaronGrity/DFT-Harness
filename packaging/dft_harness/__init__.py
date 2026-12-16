"""Run the same isolated zipapp as a standalone DFT Harness installation."""

import os
from pathlib import Path
import sys


def main():
    app = Path(__file__).with_name("dft.pyz")
    os.execv(sys.executable, [sys.executable, "-IB", str(app), *sys.argv[1:]])
