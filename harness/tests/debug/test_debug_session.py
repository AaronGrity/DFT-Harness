"""The unified debug session keeps legacy JSON stable and adds bounded evidence."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from dft_agent.core.records import sha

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


    def test_failed_investigation_returns_blocked_exit(self):
        result = subprocess.run(
            [sys.executable, "-EsB", ROOT / "agent.py", "debug", str(LOG),
             "--x-case", str(ROOT / "integrations/wave-mcp/xtrace/single.json"),
             "--netlist", str(ROOT / "integrations/wave-mcp/xtrace/chip.sv"),
             "--wave", str(ROOT / "integrations/wave-mcp/xtrace/single.vcd"),
             "--format", "text"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("INCONCLUSIVE", result.stdout)

    def test_question_creates_local_ai_preview_without_sending(self):
        result = json.loads(self.run_cli("--question", "请分析 C27").stdout)
        self.assertTrue(result["advice"]["preview"])
        self.assertEqual(result["advice"]["task"], "调试")
        self.assertIn("messages", result["advice"])

    def test_send_requires_an_explicit_disclosure_policy(self):
        result = subprocess.run(
            [sys.executable, "-EsB", ROOT / "agent.py", "debug", str(LOG),
             "--question", "请分析 C27", "--send"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("--disclosure", result.stderr)

    def test_case_keeps_legacy_top_level_investigation(self):
        raw = subprocess.run(
            [sys.executable, "-EsB", ROOT / "agent.py", "debug", str(LOG),
             "--case", str(ROOT / "integrations/wave-mcp/reset/trace.json"),
             "--netlist", str(ROOT / "integrations/wave-mcp/reset/chip.sv")],
            capture_output=True, text=True,
        )
        result = json.loads(raw.stdout)
        self.assertIn("investigation", result)

    def test_session_json_has_bounded_evidence(self):
        result = json.loads(self.run_cli("--session").stdout)
        session = result["debug_session"]
        self.assertEqual(session["schema"], 1)
        self.assertEqual(session["evidence"]["categories"], ["C27"])
        self.assertIn("limitations", session)

    def test_undefined_module_stops_at_input_closure_and_keeps_first_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "native.log"
            log.with_suffix(".exit").write_text("1\n")
            for text, kind in (("Undefined module 'tile' found.", "UNDEFINED_MODULE"),
                               ("Instance of undefined model found.", "UNDEFINED_MODULE"),
                               ("Other tool failure.", "ERROR")):
                log.write_text("//  command: check_design_rules\n//  Error: " + text + "\n")
                result = subprocess.run([sys.executable, "-EsB", ROOT / "agent.py", "debug", log, "--session"],
                                        capture_output=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                session = json.loads(result.stdout)["debug_session"]
                self.assertEqual(session["decision"], "BLOCKED")
                self.assertEqual(session["evidence"]["first_errors"][0]["line"], 2)
                self.assertEqual(session["evidence"]["categories"], [kind])
                self.assertNotIn("没有足够", session["next_actions"][0])
                if kind == "UNDEFINED_MODULE":
                    self.assertIn("文件清单", session["next_actions"][0])
                    self.assertIn("黑盒", session["next_actions"][0])

    def test_successful_drc_with_same_run_exit_is_reviewable(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "rtl.drc.log"
            log.write_text(
                "// Tessent Shell 2025.4\n"
                "// command: set_current_design chip\n"
                "// command: check_design_rules\n"
                "// command: exit\n",
                encoding="utf-8",
            )
            log.with_suffix(".exit").write_text("0\n", encoding="ascii")
            result = subprocess.run(
                [sys.executable, "-EsB", ROOT / "agent.py", "debug", str(log), "--session"],
                capture_output=True, text=True, check=True,
            )
            session = json.loads(result.stdout)["debug_session"]
            self.assertEqual(session["decision"], "REVIEW")
            self.assertEqual(session["evidence"]["exit"], 0)
            self.assertTrue(session["evidence"]["normal_exit"])
            self.assertTrue(session["evidence"]["checked_drc"])
            self.assertIn("工具退出码为 0", session["next_actions"][0])

    def test_case_out_writes_traceable_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root) / "case.json"
            result = json.loads(self.run_cli("--session", "--case-out", str(case)).stdout)
            self.assertTrue(result["debug_case"]["case_id"].startswith("DC-"))
            manifest = json.loads(case.read_text(encoding="utf-8"))
            self.assertEqual(manifest["source"]["session_sha256"], sha(result["debug_session"]))
