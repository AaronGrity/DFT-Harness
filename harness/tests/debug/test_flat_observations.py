"""Small, authored cases for local diagnostics. Never import raw licensed data."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dft_agent.advice import advisor
from dft_agent.diagnostics.logs import analyze
from dft_agent.inspection.navigator import recommend
from dft_agent.inspection.scene import project_scene


class NativeFacts(unittest.TestCase):
    def log(self, text, code=0):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name, "tool.log")
        path.write_text(text)
        path.with_suffix(".exit").write_text(f"{code}\n")
        return path

    def test_compare_scan_totals_only_in_the_current_import(self):
        log = (
            "//  command: set_current_design secret\n"
            "//  command: import_scan_mode secret_scan -fast_capture_mode on\n"
            "//  201 scan cells have been identified in 3 scan chains.\n"
        )
        info = analyze(log)
        self.assertEqual(info["scan_trace"], dict(cells=201, chains=3, fast_capture="on", line=3))
        self.assertEqual(analyze(log + "//  command: import_scan_mode other\n")["scan_trace"], {})
        self.assertEqual(analyze(log + "//  command: set_current_mode another\n")["scan_trace"], {})
        rec = recommend(project_scene(None, log=self.log(log)), "扫描链")
        self.assertTrue(any("201" in r["detail"] and "L3" in r["ref"] for r in rec["evidence"]))
        self.assertNotIn("secret", json.dumps(rec))

    def test_single_fault_evidence_requires_a_matching_summary(self):
        parts = (
            "//  command: create_patterns\n#test_patterns 91\n"
            "//  command: analyze_fault /private_macro/leaf/D -rise\n"
            "//  Current fault classification = AU (atpg_untestable)\n"
            "//      Launch transition at the fault site was successful (data in parallel_pattern 3).\n"
            "//    2 potential observation points were identified:\n"
            "//      The corresponding stuck-at-0 fault was propagated to '/private_out' successfully from fanin gate 61.\n"
            "//  Analysis summary:\n"
            "//    The fault site cannot propagate to any observation point.\n"
            "//  command: analyze_fault /private_macro/next/Q -fall\n"
            "//  Current fault classification = UO.AAB\n"
            "//  Analysis summary:\n"
            "//    The fault is detected successfully (data in parallel_pattern 5).\n"
            "//  command: exit\n"
        )
        d = analyze(parts, 0)["fault_analysis"]
        self.assertEqual(d["context"], "create_patterns")
        self.assertEqual(d["counts"], {"not_propagated": 1, "detected": 1})
        first, last = d["samples"]
        self.assertEqual(first["line"], 3)
        self.assertEqual(first["summary_line"], 9)
        self.assertEqual((first["class"], last["class"]), ("AU", "UO.AAB"))
        self.assertTrue(first["launch_confirmed"] and first["stuck_propagated"])
        self.assertEqual(first["candidates"], 2)
        self.assertNotIn("private_", json.dumps(d))
        scene = project_scene(None, log=self.log(parts))
        result = recommend(scene, "analyze_fault")
        self.assertEqual(result["primary"], "coverage")
        self.assertTrue(any("传播" in r["detail"] and "L9" in r["ref"] for r in result["evidence"]))
        self.assertNotIn("private_", json.dumps(result))
        self.assertEqual(
            analyze(parts.replace("//  Analysis summary:", ""))["fault_analysis"]["counts"], {"unresolved": 2}
        )
        self.assertEqual(
            analyze(parts.replace("create_patterns", "read_faults files"))["fault_analysis"]["context"],
            "read_faults",
        )
        self.assertEqual(analyze(parts + "//  command: set_context patterns -scan\n")["fault_analysis"], {})
        partial = analyze(parts.split("//  Analysis summary:")[0])["fault_analysis"]
        self.assertEqual(partial["counts"], {"unresolved": 1})

    def test_synthesis_cannot_hide_unresolved_links(self):
        text = "\n".join(
            [
                "Warning: Design 'private_chip' has '1' unresolved references. Try link. (UID-341)",
                "Warning: Unable to resolve reference 'private_macro' in 'private_cell'. (LINK-5)",
                "Warning: Unable to resolve reference 'private_macro' in 'private_cell'. (LINK-5)",
                "Thank you...",
            ]
        )
        facts = analyze(text, 0)
        self.assertEqual(facts["tool_event_lines"]["dc_unresolved"], 1)
        self.assertEqual(facts["dc_unresolved_reports"], 3)
        self.assertEqual(facts["error_count"], 0)
        self.assertTrue(any("LINK-5" in s for s in facts["checks"]))
        path = self.log(text)
        scene = project_scene(None, log=path)
        for query in ("综合是否通过", "DC link", "LINK-5", "synthesis", ""):
            rec = recommend(scene, query)
            self.assertEqual(rec["primary"], "synthesis", rec)
            self.assertTrue(any("未解析" in r["detail"] and "L1" in r["ref"] for r in rec["evidence"]))
            self.assertNotIn("private_", json.dumps(rec))
        self.assertNotIn("private_", json.dumps(advisor.pack("综合", log=path)["evidence"]))
        self.assertEqual(
            analyze("Warning: Design 'chip' has '0' unresolved references. (UID-341)", 0)[
                "dc_unresolved_reports"
            ],
            0,
        )

    def test_unprefixed_lc_write_before_crash(self):
        text = "\n".join(
            [
                "Wrote the 'my_hidden' library to '/home/hidden/mem.db' successfully",
                "Thank you...",
                "Fatal: Internal system error, cannot recover.",
                "Program = 'Library Compiler'",
            ]
        )
        facts = analyze(text, 139)
        self.assertEqual(facts["tool_event_lines"]["lc_reported_library_write"], 1)
        self.assertEqual(facts["log_status"], "FAIL")
        rec = recommend(project_scene(None, log=self.log(text, 139)), "库编译")
        self.assertEqual(rec["primary"], "synthesis")
        self.assertTrue(any("139" in r["detail"] for r in rec["evidence"]))
        self.assertNotIn("hidden", json.dumps(rec))

    def test_report_subset_is_not_all_patterns(self):
        text = "\n".join(
            [
                "//  command: # set_pattern_filtering -sample_per_type 3",
                "//  command: write_patterns private_path.v -verilog -parallel",
                "//  command: set_pattern_filtering -sample_per_type 4",
                "//  Internal pattern filtering is on: 1 pattern type(s), 4 selected pattern(s), 117 original pattern(s).",
                "//  command: write_patterns private_name.v -verilog -serial",
                "//  Note: pattern filtering is on, #-saved-pattern(s) = 4, #-total-pattern(s) = 117",
                "unscheduled 0 queued 0 running 0 pass 2 fail 0",
                "//  command: exit",
            ]
        )
        facts = analyze(text, 0)
        self.assertEqual(facts["filtered_exports"], [dict(kind="serial", selected=4, total=117, line=6)])
        self.assertEqual(analyze("//  command: # write_patterns -sample 10\n", 0)["filtered_exports"], [])
        path = self.log(text)
        for query in ("ATPG", "覆盖率", "图样仿真"):
            rec = recommend(project_scene(None, log=path), query)
            self.assertTrue(
                any("4 / 117" in e["detail"] and "串行" in e["detail"] for e in rec["evidence"]), rec
            )
            self.assertNotIn("private_", json.dumps(rec))
        subset = advisor.pack("ATPG", log=path)["evidence"]["E1"]["filtered_exports"]
        self.assertEqual(subset, facts["filtered_exports"])

    def test_native_memory_warnings_and_effective_ignore(self):
        text = "\n".join(
            [
                "//  Warning: There were 12 occurrences of uncontrolled RAMs during test procedures. (A6)",
                "//  Warning: All 3 RAMs are unobservable. (A14)",
                "//  Warning: All 3 RAMs cannot write. (A16)",
                "//  Warning: DRC handling for E11 rule has been set to ignore. Potential X-sources",
                "//  command: # Warning: All 3 RAMs are unobservable. (A14)",
            ]
        )
        facts = analyze(text, 0)
        self.assertEqual(facts["ignored_drc"], ["E11"])
        self.assertEqual(facts["warning_rules"], {"A6": 12, "A14": 3, "A16": 3})
        rec = recommend(project_scene(None, log=self.log(text)), "DRC")
        detail = str(rec["evidence"])
        self.assertIn("A14", detail)
        self.assertIn("E11", detail)
        self.assertIn("L4", detail)
        self.assertIn("A6", detail)

    def test_generated_port_literals(self):
        text = "//  command: add_clocks {bus[1]} -period 5ns\n//  command: add_clocks 0 {clk} -period 8ns\n"
        self.assertEqual(analyze(text, 0)["clocks"], ["bus[1]", "clk"])

    def test_database_lookup_error_classified_on_first_native_line(self):
        text = "\n".join(
            [
                "//  command: read_design secret_top -design_id rtl2",
                "//  Error: The directory 'dft_inserted_designs/secret_top_rtl1.dft_inserted_design'",
                "//         could not be found in any of the opened TSDBs.",
            ]
        )
        facts = analyze(text, 1)
        self.assertEqual(facts["first_errors"][0]["kind"], "TSDB")
        path = self.log(text, 1)
        rec = recommend(project_scene(None, log=path), "read_design 找不到 TSDB")
        self.assertEqual(rec["primary"], "tsdb")
        self.assertIn("open_tsdb", rec["next_check"])
        self.assertIn("L2", rec["evidence"][0]["ref"])
        self.assertNotIn("secret_top", json.dumps(rec))

    def test_fault_totals_subclasses_and_no_cross_scope_mix(self):
        report = """Fault Classes       #faults         #faults
                   (total)         (total relevant)
FU (full)               120          111
 UO (unobserved)         7 (5.83%) same (6.31%)
 DS (det_simulation)    84 (70.00%) same (75.68%)
 AU (atpg_untestable)   29 (24.17%) 20 (18.02%)
Fault Sub-classes
 AU (atpg_untestable)
   EDT (edt_blocks)  9 (7.50%) deleted
   TC (tied_cells)   8 (6.67%) same (7.21%)
   /private/path (123) T1 8 (6.67%)
   Unclassified      12 (10.00%) same (10.81%)
 UC+UO
   AAB (atpg_abort) 7 (5.83%) same (6.31%)
Coverage
 test_coverage 70.00% 75.68%
"""
        facts = analyze(report, 0)
        self.assertEqual(facts["fault_classes"]["AU"], {"total": 29, "relevant": 20})
        self.assertEqual(facts["fault_classes"]["DS"], {"total": 84, "relevant": 84})
        details = facts["fault_subclasses"]
        self.assertEqual(details["AU"]["Unclassified"], {"total": 12, "relevant": 12})
        self.assertEqual(details["AU"]["EDT"], {"total": 9})
        self.assertEqual(details["UC+UO"]["AAB"]["total"], 7)
        self.assertEqual(facts["source_lines"]["fault_classes.AU"], 6)
        p = self.log(report)
        for query in ("AU", "AAB", "ATPG 覆盖率"):
            rec = recommend(project_scene(None, log=p), query)
            self.assertEqual(rec["primary"], "coverage")
            text = str(rec["evidence"])
            self.assertIn("AU", text)
            self.assertIn("29", text)
            self.assertIn("120", text)
            self.assertNotIn("private", text)
        after = analyze(report + "//  command: set_current_mode alternate\n", 0)
        self.assertEqual(after["fault_classes"], {})
        self.assertEqual(after["fault_subclasses"], {})
        self.assertNotIn("fault_classes.AU", after["source_lines"])
        relevant = analyze(
            report + "Fault Classes\n (total relevant)\n FU (full) 223\n AU (atpg_untestable) 4 (1.79%)\n", 0
        )
        self.assertEqual(relevant["fault_classes"], {"AU": {"relevant": 4}})
        self.assertEqual(relevant["fault_subclasses"], {})

    def test_final_slack_and_native_sampling_are_visible_to_review(self):
        from dft_agent.checks.acceptance import check_log

        text = """Warning: Unable to resolve reference 'macro' in 'u'. (LINK-5)
    TIME      AREA      SLACK     COST    RULE COST         ENDPOINT
    0:05:01  101.9      6.2       400.0    13.0            sample_reg/D
    slack (VIOLATED) -0.61
    slack (MET) 0.45
    slack (VIOLATED) -0.08
Thank you...
"""
        facts = analyze(text, 0)
        summary = facts["timing_slack"]
        self.assertEqual(summary, {"reported": 3, "violated": 2, "minimum": -0.61, "line": 4})
        self.assertFalse(analyze("    slack (VIOLATED) ***\n", 0)["timing_slack"])
        scene = project_scene(None, log=self.log(text))
        self.assertIn("-0.61", str(recommend(scene, "综合")["evidence"]))
        self.assertIn("-0.61", str(recommend(scene, "负裕量")["evidence"]))
        risks = []
        check_log({"tool": "dc", "writes": ["g.vg"]}, {}, facts, [], [], risks)
        self.assertIn("timing_violation", risks)
        self.assertIn("unresolved_reference", risks)
        for saved, total in ((4, 100), (100, 100)):
            text = f"//  Note: pattern filtering is on, #-saved-pattern(s) = {saved}, #-total-pattern(s) = {total}\n"
            facts = analyze(text, 0)
            risks = []
            check_log({"tool": "dofile"}, {}, facts, [], [], risks)
            self.assertEqual("sampled" in risks, saved < total)

    def test_saved_chain_patterns_are_not_evidence_of_serial_comparison(self):
        log = "//  Note: Number of chain test patterns saved = 32.\n# Simulated 643 scan patterns\n"
        facts = analyze(log, 0)
        self.assertEqual(facts["saved_chain_patterns"], [32])
        self.assertEqual(facts["simulated_chain_patterns"], [])
        other = analyze(log + "# Simulated 32 chain test patterns\n", 0)
        self.assertEqual(other["simulated_scan_patterns"], [643])
        self.assertEqual(other["simulated_chain_patterns"], [32])
        self.assertEqual(other["source_lines"]["simulated_chain_patterns"], [3])

    def test_chain_serial_numbers_from_zero_must_be_complete(self):
        src = (
            "# Begin chain test\n# Simulated chain pattern          0\n# Simulated chain pattern 1\n"
            "# End chain test\n# Simulated 5 scan patterns\n"
        )
        self.assertEqual(analyze(src, 0)["simulated_chain_patterns"], [2])
        self.assertEqual(
            analyze(src.replace("Simulated chain pattern 1", "Simulated chain pattern 2"), 0)[
                "simulated_chain_patterns"
            ],
            [],
        )
        self.assertEqual(analyze(src.split("# End chain")[0], 0)["simulated_chain_patterns"], [])
        self.assertEqual(
            analyze(src.replace("Simulated chain pattern 1", "Skipped chain pattern 1"), 0)[
                "simulated_chain_patterns"
            ],
            [],
        )
        self.assertEqual(analyze("# Begin chain test\n# End chain test\n", 0)["simulated_chain_patterns"], [])

    def test_clock_and_ram_details_aggregate_without_paths(self):
        path = self.log("""// command: set_current_design hidden_top
// command: check_design_rules
// command: report_drc_rules C4 -verbose
// Clock /hidden_clk failed rule C4 on input 3 of /hidden_first (1). (C4-1)
// Source of violation: input 3 of /hidden_source (3).
// Clock /hidden_clk failed rule C4 on input 3 of /hidden_second (2). (C4-2)
// Source of violation: input 3 of /hidden_source (3).
// command: report_drc_rules A6 -verbose
// Warning: read line of RAM /hidden_mem (4) not off during time 20 of shift procedure. (A6-1)
// command: report_drc_rules A14 -verbose
// Warning: RAM '/hidden_mem/' (4) is unobservable. (A14-1)
// command: report_drc_rules A16 -verbose
// Warning: RAM '/hidden_mem/' (4) cannot write because its write control ports are constrained off. (A16-1)
// command: exit
""")
        for q, word in (("C4", "1 个源端"), ("A14", "同一批 1 个 RAM")):
            ans = recommend(project_scene(None, log=path), q)
            self.assertEqual(ans["primary"], "drc")
            self.assertIn(word, str(ans["evidence"][0]))
            self.assertNotIn("hidden_", str(ans))
