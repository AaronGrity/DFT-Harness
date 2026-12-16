"""Bundle the existing allowlisted application in the Python wheel."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildCLI(build_py):
    def run(self):
        super().run()
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "dft.pyz"
            subprocess.run([sys.executable, "-IB", "harness/build.py", "--cli-only",
                            "--out", str(app)], check=True)
            shutil.copyfile(app, Path(self.build_lib) / "dft_harness" / app.name)


setup(cmdclass={"build_py": BuildCLI})
