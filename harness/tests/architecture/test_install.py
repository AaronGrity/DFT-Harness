"""Exercise public installers without network, site files or credentials."""

import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class Install(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.base = Path(area.name)
        self.prefix = self.base / "工程 tools"
        self.binary = self.prefix / "bin/dft"

    def install(self, *args):
        return subprocess.run(
            [ROOT / "install.sh", "--prefix", self.prefix, "--offline", *args],
            env=dict(HOME=str(self.base), PATH="/usr/bin:/bin", DFT_PYTHON=sys.executable),
            capture_output=True, text=True, cwd=self.base, timeout=40,
        )

    def test_offline_core_from_foreign_directory(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        env = dict(HOME=str(self.base), PATH="/usr/bin:/bin")
        report = json.loads(subprocess.check_output([self.binary, "doctor"], cwd=self.base, env=env))
        version = re.search(r'^version = "([^"]+)"$', (ROOT / "pyproject.toml").read_text(), re.M)[1]
        displayed = subprocess.check_output([self.binary, "--version"], cwd=self.base, env=env, text=True)
        self.assertEqual(displayed.strip(), "DFT Harness " + version)
        self.assertEqual(report["harness_version"], version)
        self.assertFalse(report["pair_compatible"])
        self.assertFalse(report["live_checks"])
        self.assertFalse(report["optional"]["display_configured"])
        self.assertIn("pywellen", report["optional"]["waveform_packages"])
        self.assertIn("hints", report["optional"])
        output = subprocess.check_output(
            [self.binary, "--plain", "--example", "stack", "--view", "stages", "--select", "12"],
            cwd=self.base, env=env,
        )
        self.assertIn(b"INCOMPLETE", output)
        self.assertNotEqual(self.install().returncode, 0)
        self.assertTrue(self.binary.is_file())

    def test_preserve_existing_command(self):
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text("existing tool")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.binary.read_text(), "existing tool")
        self.assertFalse((self.prefix / "lib").exists())

    def test_offline_wave_requires_local_wheels(self):
        self.assertNotEqual(self.install("--wave").returncode, 0)
        self.assertFalse(self.prefix.exists())
