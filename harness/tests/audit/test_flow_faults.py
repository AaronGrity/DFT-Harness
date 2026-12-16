"""Author-created rows. Fault grouping never depends on a customer file or a licensed executable."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path

from tests.console.test_console import cli

REPORT = """//  Tessent Shell  2025.4
//  command: set_current_design lab
//  command: set_current_mode edt_transition
//  command: import_scan_mode main
//  command: check_design_rules
//  command: set_fault_type transition
Fault Classes                       #faults   #faults
                                  (total)   (total relevant)
 FU (full)                              8   7
 AU (atpg_untestable)     4 (50.00%)  3 (42.86%)
 DS (det_simulation)      2 (25.00%)  same (28.57%)
 UO (unobserved)          2 (25.00%)  same (28.57%)
Fault Sub-classes
 AU (atpg_untestable)
   OCC (on_chip_clock_control) 1 (12.50%) deleted
   Unclassified      3 (37.50%)  same (42.86%)
 UC+UO
   AAB (atpg_abort) 1 (12.50%) same (14.29%)
   EAB (edt_abort) 1 (12.50%) same (14.29%)
Coverage
 test_coverage 25% 28.57%
#test_patterns 2
//  command: exit
"""
LIST = """FaultInformation {
 version : 1;
 FaultType (Transition) {
 FaultList {
   FaultCollapsing : FALSE;
   Format : Identifier, Class, Location;
   Instance ("") {
  0, AU, "/private_a/u1/A";
  0, EQ, "/private_b/z/P";
  1, AU, "/private_a/u1/Y";
  1, AU.OCC, "/private_c/u2/Z";
  0, DS, "/private_a/x/Y";
  1, EQ, "/private_a/x/A";
  1, UO.AAB, "/private_a/p/Y";
  0, UO.EAB, "/private_a/p/A";
 }
 }
 }
}
"""


class Localization(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.faults = self.base / "private_chip.faults.gz"
        self.faults.write_bytes(gzip.compress(LIST.encode()))
        self.log = self.base / "native.log"
        self.log.write_text(REPORT)
        self.log.with_suffix(".exit").write_text("0")

    def cmd(self, *extra, rc=0, fmt="json"):
        return cli("flow", "faults", self.faults, "--log", self.log, "--format", fmt, *extra, status=rc)

    def test_eq_uses_class_but_its_own_location_and_denominator(self):
        d = json.loads(self.cmd().stdout)
        self.assertNotIn("private", str(d))
        self.assertEqual(d["fault_model"], "transition")
        self.assertEqual((d["total"], d["equivalent_rows"], d["selected"]), (8, 2, 3))
        self.assertFalse(d["signoff_granted"] or d["site_verified"] or d["execution_authorized"])
        first, second = d["groups"]
        self.assertEqual((first["selected"], first["total"], first["first_line"]), (2, 6, 8))
        self.assertAlmostEqual(first["pct_of_group"], 33.3333, places=3)
        self.assertEqual((second["selected"], second["total"]), (1, 1))
        d = json.loads(self.cmd("--names", "--sort", "ratio", "--limit", "1").stdout)
        self.assertEqual(d["groups"][0]["instance"], "/private_b")
        self.assertEqual(d["omitted_selected"], 2)
        self.assertIn("未签核", self.cmd(fmt="text").stdout)

    def test_classes_scope_depth_and_plain_text(self):
        self.faults = self.base / "rows.faults"
        self.faults.write_text(LIST)
        for label, expected in [("AU", 4), ("AU.OCC", 1), ("EAB", 1), ("AAB", 1), ("AU.SEQ", 0)]:
            with self.subTest(label=label):
                d = json.loads(self.cmd("--class", label).stdout)
                self.assertEqual(d["selected"], expected)
        d = json.loads(self.cmd("--depth", "2", "--names", "--prefix", "/private_a").stdout)
        self.assertEqual(d["groups"][0]["instance"], "/private_a/u1")
        self.assertEqual((d["scoped_total"], d["selected"]), (6, 2))

    def test_wrong_header_corruption_and_wrong_population(self):
        for old, new in (
            ("0, AU,", "0, EQ,"),
            ("Transition", "Stuck"),
            ("FALSE", "TRUE"),
            ("UO.AAB", "UO.EAB"),
            ("AU.OCC", "AU"),
            ("1, EQ", "1, AU"),
            ("0, DS,", "9, DS,"),
            ("version : 1;", "version : 2;"),
            ("private_a/u1", "../x"),
            ("FaultList", "Other"),
        ):
            with self.subTest(old=old):
                self.faults.write_bytes(gzip.compress(LIST.replace(old, new).encode()))
                self.assertNotIn("private", self.cmd(rc=1).stderr)
        self.faults.write_bytes(gzip.compress(LIST.encode())[:-3])
        self.assertTrue(self.cmd(rc=1).stderr)
        self.faults.write_bytes(gzip.compress(LIST.encode()))
        self.log.write_text(REPORT.replace("8   7", "9   7"))
        self.assertTrue(self.cmd(rc=1).stderr)
        self.log.write_text(REPORT)
        self.log.with_suffix(".exit").unlink()
        self.assertTrue(self.cmd(rc=1).stderr)

    def test_symlink_and_invalid_scope(self):
        for args in (
            ("--limit", "0"),
            ("--depth", "0"),
            ("--prefix", "/unknown"),
            ("--prefix", "/private_a/../b"),
        ):
            self.assertTrue(self.cmd(*args, rc=1).stderr)
        source = self.faults
        self.faults = self.base / "other.gz"
        self.faults.symlink_to(source)
        self.assertTrue(self.cmd(rc=1).stderr)
