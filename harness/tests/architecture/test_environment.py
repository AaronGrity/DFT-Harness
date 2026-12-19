"""Public doctor contract with no EDA installation or network."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class Environment(unittest.TestCase):
    def doctor(self, *args, **env):
        return subprocess.run([sys.executable, "-EsB", str(ROOT / "harness/agent.py"), "doctor", *args],
                              env={"PATH": "", **env}, capture_output=True, text=True)

    def test_missing_is_optional_unless_requested(self):
        result = self.doctor()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["executables"]["tessent"])
        self.assertTrue(report["capabilities"]["knowledge"]["ok"])
        self.assertGreaterEqual(report["knowledge"]["reviewed_count"], 21)
        self.assertFalse(report["live_checks"])
        result = self.doctor("--text", "--require", "tessent", "--require", "ai")
        self.assertEqual(result.returncode, 2)
        for message in ("DFT_API_MODEL", "command -v tessent", "ATPG", "离线"):
            self.assertIn(message, result.stdout)

    def test_knowledge_can_be_required_without_starting_tools(self):
        result = self.doctor("--require", "knowledge")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertNotIn("body", report["knowledge"])

    def test_partial_questa(self):
        with tempfile.TemporaryDirectory() as tmp:
            for tool in ("vlib", "vsim"):
                (Path(tmp) / tool).symlink_to(sys.executable)
            result = self.doctor("--require", "questa", PATH=tmp)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["capabilities"]["questa"]["missing"], ["vlog"])

    def test_model_is_static_and_redacted(self):
        env = dict(DFT_API_KEY="secret123", DFT_API_MODEL="local")
        for url, code in [("https://secret123@example.org/api", 2), ("http://example.org/api", 2),
                          ("https://[bad", 2), ("http://localhost:1/api", 0)]:
            result = self.doctor("--require", "ai", DFT_API_URL=url, **env)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertNotIn("secret123", result.stdout + result.stderr)
            self.assertFalse(json.loads(result.stdout)["live_checks"])
