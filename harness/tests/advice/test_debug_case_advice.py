"""Structured debug suggestions can consume a bounded Debug Case."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class DebugCaseAdvice(unittest.TestCase):
    def test_offline_suggest_uses_case_without_project_catalog(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root) / "case.json"
            debug = subprocess.run(
                [
                    sys.executable, "-EsB", ROOT / "agent.py", "debug",
                    ROOT / "integrations/wave-mcp/reset/synthetic.log", "--session",
                    "--project-id", "flat", "--case-out", case,
                ], capture_output=True, text=True,
            )
            self.assertEqual(debug.returncode, 0, debug.stderr)
            result = subprocess.run(
                [
                    sys.executable, "-EsB", ROOT / "agent.py", "suggest", "C27",
                    "-p", ROOT / "examples/flat.json", "--task", "debug",
                    "--release", "2025.4", "--object", "u1", "--assembly", "A",
                    "--debug-case", case,
                ], capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            facts = json.loads(result.stdout)["facts"]
            self.assertEqual(len(facts), 1)
            self.assertIn("C27", facts[0]["text"])
