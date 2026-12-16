"""Public debug and disclosure behavior on small, hand-checked logs."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PREFIX = """//  command: set_current_design chip
//  command: check_design_rules
"""


class DebugDetails(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / "chip.log"
        self.log.with_suffix(".exit").write_text("0\n")

    def inspect(self, text):
        self.log.write_text(text)
        result = subprocess.run([sys.executable, "-B", ROOT / "agent.py", "debug", self.log],
                                capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_c27_wave_example_matches_the_current_debug_command(self):
        samples = ROOT / "integrations/wave-mcp/example"
        debug = subprocess.check_output(
            [sys.executable, "-EsB", ROOT / "agent.py", "debug", "synthetic.log"], cwd=samples, timeout=15
        )
        self.assertEqual(debug, (samples / "debug.json").read_bytes())
        for name in ("case.json", "result.json"):
            with self.subTest(name=name):
                record = json.loads((samples / name).read_bytes())
                self.assertEqual(record["debug_sha256"], hashlib.sha256(debug).hexdigest())
                self.assertEqual(record["wave_sha256"], hashlib.sha256((samples / "edges.vcd").read_bytes()).hexdigest())

    def test_clock_violations_have_specific_endpoints_and_immediate_sources(self):
        data = self.inspect(PREFIX + r"""//  Warning: There were 1 clock rule C2 fails (reachability check).
//  There were 2 clock rule C3 fails (clock may capture data affected by its captured data).
//  command: report_drc_rules C2 -verbose
//  Warning: Clock /scan cannot reach the clock port of any memory element. (C2-1)
//  command: report_drc_rules C3 -verbose
//  Clock /tck failed rule C3 on input 3 of /a/retime (91). (C3-1)
//  Clock /tck failed rule C3 on input 3 of /b/retime (92). (C3-2)
//  Source of violation: input 3 of /b/\tdr[0]  (90).
//  command: exit
""")
        self.assertEqual([x["id"] for x in data.get("drc_findings", [])], ["C2@6", "C3@8", "C3@9"])
        c2, first, second = data["drc_findings"]
        self.assertEqual((c2["clock"], c2["check_line"], c2["disposition"]), ("/scan", 2, "OPEN"))
        self.assertNotEqual(c2["next_check"], first["next_check"])
        self.assertIsNone(first["source"])
        self.assertEqual(second["endpoint"], {"path": "/b/retime", "input": 3, "line": 9})
        self.assertEqual(second["source"], {"path": r"/b/\tdr[0]", "input": 3, "line": 10})
        self.assertEqual(data["other_rule_reports"], {"C3": 2})

    def test_loads_and_drivers_bound_to_detail_and_current_mode(self):
        block = r"""// sub-command: import_scan_mode internal
// sub-command: check_design_rules
// Warning: There was 1 C27 violation (potential glitches on set/reset).
// sub-command: report_drc_rules C27 -verbose
// Warning: Internal pin '/g/Y' (22) may generate a glitch that propagates to reset ports of 2 sequential elements causing simulation mismatches, which are
//   '/a/\reg[1] /' (5)
//   '/b/\reg[1] /' (8)
//   The glitch point is drivens by 1 gates:
//   '/source/' (56) (C27-1)
"""
        out = self.inspect(PREFIX + block + block.replace("internal", "external").replace(
            "'/b/", "'/a/") + "// command: exit\n")
        rows = out.get("drc_findings", [])
        self.assertEqual([x["id"] for x in rows], ["C27@7", "C27@16"])
        self.assertEqual([x["mode"] for x in rows], ["internal", "external"])
        self.assertEqual([x["complete"] for x in rows], [True, False])
        self.assertEqual(rows[0]["loads"], [dict(path=r"/a/\reg[1] /", line=8),
                                            dict(path=r"/b/\reg[1] /", line=9)])
        self.assertEqual(rows[0]["reported_drivers"], [dict(path="/source/", line=11)])
        for partial in (block.split(" (C27-1)")[0], block.replace("2 sequential", "1 sequential"),
                        block.replace("1 gates", "2 gates"), block.replace("check_design_rules", "new_context")):
            self.assertFalse(self.inspect(PREFIX + partial)["drc_findings"][0]["complete"])

    def test_compare_modes_by_object_sets_including_drivers_not_just_counts(self):
        block = """// command: import_scan_mode int
// command: check_design_rules
// command: report_drc_rules C27 -verbose
// Warning: Internal pin '/g/Y' (22) may generate a glitch that propagates to reset ports of 2 sequential elements
//   '/left/reg/' (11)
//   '/right/reg/' (12)
//   The glitch point is driven by 1 gate:
//   '/driver/' (13) (C27-1)
"""
        other = block.replace("mode int", "mode ext").replace("left", "temp").replace(
            "right", "left").replace("temp", "right")
        for external, expected in ((other, 2), (other.replace("left", "third"), None),
                                   (other.replace("/driver/", "/different/"), None)):
            result = self.inspect(PREFIX + block + external + "// command: exit\n")
            self.assertIn("c27_comparison", result)
            self.assertEqual(result["c27_comparison"]["shared_load_count"], expected)

    def test_c4_source_grouping_and_ram_scope_do_not_add_overlapping_rules(self):
        from dft_agent.diagnostics.drc import answer
        parsed = self.inspect(PREFIX + """// command: report_drc_rules C4 -verbose
// Clock /clk failed rule C4 on input 2 of /top/a (100). (C4-1)
// Source of violation: input 1 of /top/gate (1).
// Clock /clk failed rule C4 on input 2 of /top/b (101). (C4-2)
// Source of violation: input 1 of /top/gate (1).
// Clock /clk failed rule C4 on input 2 of /top/c (102). (C4-3)
// command: report_drc_rules A6 -verbose
// Warning: read line of RAM /top/mem (103) not off during time 20 of shift procedure. (A6-1)
// command: report_drc_rules A14 -verbose
// Warning: RAM '/top/mem/' (103) is unobservable. (A14-1)
// sub-command: report_drc_rules A16 -verbose
// Warning: RAM '/top/mem/' (103) cannot write because its write control ports are constrained off. (A16-1)
// command: set_current_mode other
// command: check_design_rules
// command: report_drc_rules A6 -verbose
// Warning: read line of RAM /top/mem (107) not off during time 22 of shift procedure. (A6-1)
// command: exit
""")
        rows = parsed["drc_findings"]
        self.assertEqual([r["rule"] for r in rows], ["C4","C4","C4","A6","A14","A16","A6"])
        self.assertEqual(rows[3]["procedure"],"shift")
        self.assertEqual(rows[3]["procedure_time"],"20")
        self.assertEqual({r["memory"] for r in rows[3:]},{"/top/mem"})
        self.assertFalse(answer("dft_explain_rule",rows[2]["id"],parsed,None)["detail_complete"])
        self.assertNotIn("/top",str(answer("dft_explain_rule",rows[4]["id"],parsed,None)))
        self.assertNotIn("/top",str(parsed["drc_groups"]))
        clock,ram,other=parsed["drc_groups"]
        self.assertEqual((clock["sources"],clock["endpoints"],clock["max_endpoints_per_source"]),(1,3,2))
        self.assertEqual(clock["source_missing"],1)
        self.assertEqual((ram["distinct_memories"],ram["common_a6_a14_a16"]),(1,1))
        self.assertEqual(other["common_a6_a14_a16"],0)
        self.assertFalse(parsed["drc_truncated"])

    def test_an_oversubscribed_rule_does_not_displace_the_next_rule(self):
        parsed = self.inspect(PREFIX + "// command: report_drc_rules C3 -verbose\n" +
            "".join(f"// Clock /clk failed rule C3 on input 3 of /i{n} (1). (C3-{n})\n" for n in range(1,515))+
            "// command: report_drc_rules C4 -verbose\n// Clock /clk failed rule C4 on input 3 of /i (1). (C4-1)\n"
            "// command: exit\n")
        self.assertEqual(len(parsed["drc_findings"]),513)
        self.assertEqual(parsed["drc_findings"][-1]["rule"],"C4")
        self.assertTrue(parsed["drc_truncated"])
