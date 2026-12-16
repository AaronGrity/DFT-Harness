"""Check only ordered MASTER rows of a complete scan-mode DRC report."""

import json
import tempfile
import unittest
from pathlib import Path

from tests.console.test_console import cli


def fixture(rows, fast="off"):
    parts = [
        "//  Tessent Shell  2025.4",
        "//  command: set_current_design private_soc",
        "//  command: set_current_mode private_pattern",
        "//  command: import_scan_mode private_scan -fast_capture_mode " + fast,
        "//  command: check_design_rules",
        f"//  Chain = private_c0 successfully traced with scan_cells = {len(rows)}.",
        "//  Chain = private_c1 successfully traced with scan_cells = 1.",
        f"//  {len(rows) + 1} scan cells have been identified in 2 scan chains.",
        "//  command: report_scan_cells -all",
        " cell# chain memory_type inv gate# shift_clock inv cell_name instance_name (ext. pin names)",
    ]
    for i, cell in enumerate(rows):
        parts.append(f' {i} private_c0 MASTER (FF-LE) FFFF {500 + i} /shift F ff /private_{cell} "" (SI,Q)')
    parts.extend(
        [
            ' COPY (FF-LE) FFFF 55 /clk F ff /private_copy "" (D,Q)',
            ' SCI TLA (LA-AL) F--- 57 /clk F ff /private_sci "" (D,Q)',
            ' SHADOW (FF-LE) FFFF 78 /clk F ff /private_shadow "" (D,Q)',
            ' 0 private_c1 MASTER (FF-TE) TFFF 852 /clk F ff /private_last "" (D,Q)',
            "//  command: exit",
        ]
    )
    return "\n".join(parts) + "\n"


class ChainComparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.root / "slow.log"
        self.b = self.root / "fast.log"
        for p in (self.a, self.b):
            p.with_suffix(".exit").write_text("0\n")
        self.a.write_text(fixture(["a", "b", "c"]))
        self.b.write_text(fixture(["a", "c"], "on"))

    def compare(self, *flags, fmt="json", rc=0):
        return cli("flow", "chains", self.a, self.b, "--format", fmt, *flags, status=rc)

    def test_deleted_master_does_not_multiply_into_fake_reorders(self):
        text = self.compare().stdout
        self.assertNotIn("private_", text)
        r = json.loads(text)
        self.assertFalse(r["signoff_granted"])
        self.assertEqual([r[k]["cells"] for k in ("left", "right")], [4, 3])
        self.assertEqual([r[k]["fast_capture"] for k in ("left", "right")], ["off", "on"])
        self.assertEqual(r["changed_chains"], 1)
        (row,) = r["changes"]
        self.assertEqual(
            [row["only_left"], row["only_right"], row["order_changed"], row["properties_changed"]],
            [1, 0, False, 0],
        )
        self.assertEqual(row["examples"][0]["position"], 1)
        self.assertEqual(row["examples"][0]["line"], 12)
        self.assertNotIn("private_", self.compare(fmt="text").stdout)
        self.assertIn("/private_b", self.compare("--names", fmt="text").stdout)

    def test_changed_order_and_distinct_master_pins(self):
        self.b.write_text(fixture(["c", "b", "a"], "on").replace("FFFF 500", "FTFF 500"))
        (row,) = json.loads(self.compare().stdout)["changes"]
        self.assertTrue(row["order_changed"])
        self.assertEqual(row["properties_changed"], 1)
        self.b.write_text(fixture(["a", "a", "c"]).replace('/private_a ""', "/private_a child", 1))
        (row,) = json.loads(self.compare("--limit", "1").stdout)["changes"]
        self.assertEqual((row["only_left"], row["only_right"]), (1, 1))
        self.assertEqual(len(row["examples"]), 1)

    def test_partial_duplicate_or_mixed_inputs_are_rejected(self):
        orig = self.b.read_text()
        for modified in (
            orig.replace("1 private_c0", "8 private_c0"),
            orig.replace("/private_c ", "/private_a "),
            orig.replace("3 scan cells", "4 scan cells"),
            orig.replace("private_soc", "another"),
            orig.replace("scan_cells = 2", "scan_cells = 1"),
            orig.replace("report_scan_cells -all", "report_scan_cells"),
            orig + orig,
            orig.replace("2025.4", "2026.1"),
            orig.replace("MASTER", "UNKNOWN"),
        ):
            with self.subTest(case=modified[-85:]):
                self.b.write_text(modified)
                self.assertTrue(self.compare(rc=1).stderr)
        self.b.write_text(orig)
        self.b.with_suffix(".exit").unlink()
        self.assertTrue(self.compare(rc=1).stderr)
