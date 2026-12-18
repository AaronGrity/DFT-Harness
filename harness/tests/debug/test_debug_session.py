"""The unified debug session keeps legacy JSON stable and adds bounded evidence."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "integrations/wave-mcp/reset/synthetic.log"


class DebugSession(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-EsB", ROOT / "agent.py", "debug", str(LOG), *args],
            capture_output=True, text=True, check=True,
        )

    def test_legacy_json_does_not_change_without_session_flag(self):
        result = json.loads(self.run_cli().stdout)
        self.assertNotIn("debug_session", result)
        self.assertEqual(result["log_status"], "NO_ERROR_DETECTED")

    def test_text_contains_categories_and_next_action(self):
        output = self.run_cli("--format", "text").stdout
        self.assertIn("DFT Debug Session", output)
        self.assertIn("C27", output)
        self.assertIn("下一步", output)

    def test_session_json_has_bounded_evidence(self):
        result = json.loads(self.run_cli("--session").stdout)
        session = result["debug_session"]
        self.assertEqual(session["schema"], 1)
        self.assertEqual(session["evidence"]["categories"], ["C27"])
        self.assertIn("limitations", session)
