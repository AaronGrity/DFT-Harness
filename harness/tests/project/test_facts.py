"""Parser checks with small invented fault populations and command sequences."""
import tempfile
import unittest
from pathlib import Path

from dft_agent.checks.acceptance import metrics
from dft_agent.diagnostics.logs import scan_lines
from dft_agent.project import profiles as projects
from dft_agent.project import stack as dft


class Facts(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.header = """// Tessent Shell 2025.4_1
// command: set_current_design core
// command: set_current_mode capture -type internal
// command: import_scan_mode toy_scan -fast_capture off
// command: set_fault_type stuck
(total) (total relevant)
FU (full) 160 140
"""
        self.log = self.header + "test_coverage 87.5% 100.0%\n#test_patterns 16\n// command: exit\n"
        self.sa = scan_lines(iter(self.log.splitlines()), None)
        self.tdf = scan_lines(iter(["// command: set_current_mode capture",
                                    "// command: set_fault_type transition",
                                    "test_coverage 75.0% 82.0%", "atpg_effectiveness 93.75% 93.75%",
                                    "#test_patterns 32"]), 0)

    def limit(self, column):
        return dict(schema=1, mode="capture", min_coverage={"test_coverage." + column: 90})

    def test_coverage_columns(self):
        self.assertEqual(self.sa["atpg_test_patterns"], 16)
        self.assertEqual(self.sa["coverage_pct"]["test_coverage"], dict(total=87.5, relevant=100.0))
        self.assertEqual(self.tdf["atpg_test_patterns"], 32)
        self.assertEqual(self.tdf["coverage_pct"]["test_coverage"], dict(total=75.0, relevant=82.0))
        self.assertTrue(metrics(self.sa, self.limit("total"))["failed"])
        self.assertFalse(metrics(self.sa, self.limit("relevant"))["failed"])
        self.assertTrue(metrics(self.tdf, self.limit("relevant"))["failed"])
        self.assertFalse(metrics(self.sa, {})["failed"])
        for row in ("atpg_effectiveness 93.75% 93.75%", "test_coverage 98.00%"):
            facts = scan_lines(iter([self.header.splitlines()[2], row]), 0)
            self.assertTrue(metrics(facts, self.limit("relevant"))["missing"])

    def test_scope(self):
        for field, value in (("scope", {"mode": "other"}), ("scan_mode", "other"),
                             ("mode", "other"), ("design", "other"), ("fault_model", "transition"),
                             ("denominator", "relevant"), ("faults", {"total": 123})):
            result = metrics(self.sa, dict(self.limit("total"), **{field: value}))
            self.assertTrue(result["missing"], field)
            self.assertFalse(result["failed"])
        self.assertEqual(self.sa["faults"], dict(total=160, relevant=140))
        self.assertEqual(self.sa["tessent"], "2025.4_1")
        self.assertEqual(self.sa["source_lines"]["test_coverage"], 8)
        self.assertIsNone(self.sa["exit"])
        self.assertTrue(self.sa["normal_exit"])

    def test_design_boundaries(self):
        prior = self.header + """// command: add_clocks sys
// command: check_design_rules
Scan mode 'ext' has 6 scan chains:
test_coverage 99% 99%
"""
        stage = dict(id="scan", design="second", scan_chains={"ext": 6}, script="run", tool="tessent")
        for split in ("", "// command: set_context patterns\n"):
            log = prior + split + "// command: set_current_design second\n// command: exit\n"
            checked = projects.assess(self.root, stage, log, 0, 0)
            self.assertEqual(checked["status"], "FAIL")
            for key in ("clocks", "scan_chains", "coverage_pct", "checked_drc"):
                self.assertFalse(checked[key])
            self.assertEqual(set(checked["source_lines"]), {"design", "stage_design", "tessent", "normal_exit"})

        log = prior + "// command: set_context patterns\ntest_coverage 98% 99%\n// command: exit\n"
        facts = scan_lines(iter(log.splitlines()), 0)
        self.assertIsNone(facts["design"])
        self.assertNotIn("design", facts["source_lines"])
        self.assertTrue(metrics(facts, dict(design="core", min_coverage={"test_coverage.total": 90}))["missing"])

    def test_single_denominator(self):
        facts = scan_lines(iter(["// command: set_current_mode capture", "(total relevant)",
                                 "test_coverage 98%"]), 0)
        self.assertTrue(metrics(facts, self.limit("total"))["missing"])
        self.assertFalse(metrics(facts, self.limit("relevant"))["missing"])
        self.assertFalse(metrics(self.sa, self.limit("relevant"))["missing"])

    def test_separate_reports(self):
        for split in ("// command: set_current_mode other", "// command: set_fault_type transition",
                      "// command: set_current_design second", "Fault Classes   #faults   #faults"):
            facts = scan_lines(iter(self.log.splitlines() + [split, "fault_coverage 98% 99%"]), 0)
            self.assertTrue(metrics(facts, self.limit("total"))["missing"])

    def test_clocks_and_chains(self):
        facts = scan_lines(iter(["// command: add_clocks sys -period 3ns", "User-defined Clocks (1):",
                                 "  'clk'  clk  0 No", "Scan mode 'test_bus' has 2 scan chains:",
                                 "Scan mode 'toy_scan' has 8 scan chains:",
                                 "Scan mode 'test_bus' has 6 scan chains:"]), 0)
        self.assertEqual(facts["scan_chains"], {"toy_scan": 8, "test_bus": 6})
        self.assertEqual(facts["clocks"], ["clk", "sys"])

    def test_adapters(self):
        for column, expected in (("total", "FAIL"), ("relevant", "PASS")):
            stage = dict(self.limit(column), id="01", script="run", tool="tessent", design="core",
                         task="check", view="rtl", sims=0)
            self.assertEqual(dft.check(stage, self.log, 0, self.root)["status"], expected)
            self.assertEqual(projects.assess(self.root, stage, self.log, 0, 0)["status"], expected)

    def test_design_mode_pair_requires_same_context(self):
        stage = dict(id="01", script="run", tool="tessent", design="core",
                     task="atpg", mode="capture", view="rtl", sims=0)
        prefix = "// command: set_current_design core\n// command: set_context patterns\n"
        log = prefix + "// command: set_current_mode capture\n// command: exit\n"
        self.assertIn("wrong or missing current design", dft.check(stage, log, 0, self.root)["errors"])
        self.assertIn("wrong or missing design", projects.assess(self.root, stage, log, 0, 0)["errors"])

        scan = dict(stage, task="check", mode="")
        completed = prefix.replace("patterns", "patterns -ijtag") + "// command: exit\n"
        self.assertEqual(dft.check(scan, completed, 0, self.root)["status"], "PASS")
        self.assertEqual(projects.assess(self.root, scan, completed, 0, 0)["status"], "PASS")

    def test_native_pattern_task_requires_nonzero_production(self):
        from dft_agent.checks.acceptance import check_log
        for count in (None,0,16):
            info=dict(self.sa,atpg_test_patterns=count)
            failed,missing=[],[]
            check_log(dict(tool="dofile",task="patterns"),dict(coverage=True,design="core"),
                       info,failed,missing,[])
            self.assertEqual("positive ATPG pattern count" in missing,count in (None,0))
