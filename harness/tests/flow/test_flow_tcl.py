"""Real Tcl parser, intercepted EDA commands. No tool or model is invoked."""

import unittest

from dft_agent.flow.graph import derive
from dft_agent.flow.spec import propose
from dft_agent.flow.tcl import emit

from tests.flow.test_flow_graph import FACTS

FULL = {
    **FACTS,
    "rtl": ["rtl/SOC top.sv", "rtl/stage.v"],
    "libraries": ["lib/standard.tcelllib"],
    "timing_libraries": ["lib/ss.db"],
    "sdc": ["constraints/chip.sdc"],
    "clocks": {"clk0": 5, "clk1": 6.25},
    "features": ["edt", "occ"],
    "faults": ["stuck", "transition"],
    "edt": dict(
        chains=100,
        inputs=2,
        outputs=2,
        min_length=30,
        max_length=70,
        input_pins=["si[0]", "si[1]"],
        output_pins=["so[0]", "so[1]"],
    ),
    "occ": {"sysclk": "clk_tree/in"},
    "signals": dict(scan_en="SE", test_clock="clk_test", edt_update="load"),
    "simulation_libraries": ["lib/cells.v"],
    "scan_mode": "core_edt",
    "modes": dict(stuck="edt_sa", transition="edt_tr"),
    "capture_ns": 8,
    "bench_tops": {"stuck": {"parallel": "tb_pa", "serial": "tb_se"}},
}


def scripts(**changes):
    spec, arch = propose({**FULL, **changes})
    rows = derive(spec, arch)
    return {row["id"]: emit(row, spec) for row in rows if emit(row, spec)}


class ScriptGeneration(unittest.TestCase):
    def test_drc_logic_scan_and_synthesis(self):
        out = scripts()
        _, dr = out["rtl.drc"]
        self.assertIn("read_verilog {rtl/SOC top.sv} -format sv2012", dr)
        self.assertIn("read_cell_library {lib/standard.tcelllib}", dr)
        self.assertIn("add_clocks {clk1} -period 6.25ns", dr)
        self.assertNotIn("process_dft_specification", dr)
        self.assertNotIn("error {", dr)
        _, logic = out["rtl.logic"]
        self.assertIn("set_context dft -rtl -design_id rtl1", logic)
        self.assertIn("Controller(sysclk)", logic)
        self.assertIn("clock_intercept_node : clk_tree/in", logic)
        self.assertIn("scan_chain_count : 100", logic)
        self.assertIn("port_pin_name : si[0]", logic)
        self.assertIn("extract_icl", logic)
        self.assertIn("write_design_import_script", logic)
        self.assertNotIn("-replace", logic)
        self.assertNotIn("error {", logic)
        _, scan = out["scan.insert"]
        self.assertIn("read_design chip -design_id rtl1 -no_hdl", scan)
        self.assertIn("add_scan_mode core_edt -edt_instances", scan)
        self.assertIn("insert_test_logic", scan)
        self.assertIn("chip_synthesized.vg", scan)
        suffix, dc = out["synthesis"]
        self.assertEqual(suffix, "dc.tcl")
        self.assertIn("lib/ss.db", dc)
        self.assertIn("chip_synthesized.vg", dc)
        self.assertIn("constraints/chip.sdc", dc)

    def test_carry_first_pass_forward_and_check_repair(self):
        out = scripts(
            features=["mbist", "repair", "edt", "occ", "ssn"],
            memory_libraries=["mem/libA.tcd_memory", "mem/libB.tcd_memory"],
            ssn=dict(width=16),
        )
        _, first = out["rtl.access"]
        self.assertIn("set_design_sources -format tcd_memory -Y {mem} -extensions tcd_memory", first)
        self.assertIn("-memory_test on", first)
        self.assertIn("-memory_bisr_chains on", first)
        self.assertIn("error {", first)
        self.assertLess(first.index("error {"), first.index("set_context"))
        _, second = out["rtl.logic"]
        self.assertIn("read_design chip -design_id rtl1", second)
        self.assertIn("-design_id rtl2", second)
        self.assertIn("output_bus_width : 16", second)
        self.assertNotIn("EdtChannelsIn", second)
        self.assertNotIn("scan_en -source_nodes", second)
        self.assertIn("check_testbench_simulations", out["access.verify"][1])
        self.assertNotIn("signoff", out)
        self.assertNotIn("repair.verify", out)

    def test_patterns_and_independent_simulation(self):
        out = scripts()
        _, sa = out["atpg.stuck"]
        _, tr = out["atpg.transition"]
        self.assertIn("import_scan_mode core_edt -fast_capture_mode off", sa)
        self.assertIn("set_fault_type stuck", sa)
        self.assertIn("set_current_mode edt_sa", sa)
        self.assertIn("check_design_rules", sa)
        self.assertIn("create_patterns", sa)
        self.assertIn("chip_stuck_parallel.v", sa)
        self.assertIn("chip_stuck_serial.v", sa)
        self.assertIn("SIM_COMPARE_SUMMARY 1", sa)
        self.assertIn("set_fault_type transition", tr)
        self.assertIn("error {", tr)
        self.assertNotIn("set_capture_timing_options", tr)
        ssn = scripts(features=["edt", "ssn", "occ"], level="physical_block", ssn={"width": 8})
        self.assertIn("-capture_clock_period 8ns", ssn["atpg.transition"][1])
        direct = scripts(level="physical_block")
        self.assertNotIn("set_capture_timing_options", direct["atpg.transition"][1])
        self.assertNotIn("chip_stuck", tr)
        self.assertEqual(out["sim.stuck"][0], "questa.do")
        self.assertIn("tb_pa", out["sim.stuck"][1])
        self.assertIn("tb_se", out["sim.stuck"][1])
        self.assertNotIn("\nerror {", out["sim.stuck"][1])
        self.assertIn("\nerror {", out["sim.transition"][1])

    def test_scanned_input_and_partial_briefs(self):
        partial = scripts(input="scanned", netlist=["gate.v"], tsdb="baseline/tsdb", design_id="gate")
        self.assertIn("open_tsdb {baseline/tsdb}", partial["atpg.stuck"][1])
        self.assertIn("read_verilog {gate.v}", partial["atpg.stuck"][1])
        self.assertNotIn("insert_test_logic", str(partial))
        spec, arch = propose({}, "MBIST、EDT、OCC、SSN、ATPG、BISR")
        for row in derive(spec, arch):
            script = emit(row, spec)
            if script:
                self.assertIn("error {", script[1])
        with self.assertRaises(ValueError):
            scripts(bench_tops={"stuck": dict(parallel="test ; quit", serial="tb")})

    def test_drc_omits_unmapped_dynamic_signals(self):
        _, body = scripts(signals={})["rtl.drc"]
        self.assertNotIn("-create_from_other_signals", body)

    def test_real_tcl_parser_when_available(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("run with Python/Tk for Tcl parser checks")
        cases = [
            scripts(),
            scripts(features=["mbist", "repair", "ssn", "edt", "occ"], ssn=dict(width=16)),
            scripts(input="scanned", netlist=["gate.v"], tsdb="baseline/tsdb", design_id="gate"),
        ]
        count = 0
        for case in cases:
            for name, (file, body) in case.items():
                with self.subTest(name=name):
                    interpreter = tkinter.Tcl()
                    self.assertEqual(interpreter.call("info", "complete", body), 1)
                    # A safe child can only record commands. There is no filesystem bridge.
                    interpreter.eval("interp create -safe child")
                    interpreter.call(
                        "interp",
                        "eval",
                        "child",
                        """
                       proc unknown {name args} {
                           global calls
                           lappend calls [list $name {*}$args]
                           return spec
                       }
                       proc onerror {args} {}
                       proc source {args} {}
                       proc file {args} {return 1}
                       proc exit {args} {}
                       proc sizeof_collection {args} {return 1}
                       proc collection_length {args} {return 1}
                       set calls {}
                    """,
                    )
                    if "\nerror {" in body:
                        with self.assertRaises(tkinter.TclError):
                            interpreter.call("interp", "eval", "child", body)
                        self.assertEqual(interpreter.call("interp", "eval", "child", "llength $calls"), 0)
                        body = "\n".join(x for x in body.splitlines() if not x.startswith("error {"))
                    interpreter.call("interp", "eval", "child", body)
                    trace = str(interpreter.call("interp", "eval", "child", "join $calls \n"))
                    self.assertTrue(trace)
                    self.assertNotIn("invalid command", trace)
                    if name == "rtl.drc":
                        self.assertIn("{rtl/SOC top.sv}", trace)
                    count += 1
        self.assertGreater(count, 20)

    def test_each_pass_has_a_distinct_database_and_all_inputs_are_explicit(self):
        for opts in ({}, {"features": ["edt", "mbist", "occ"], "memory_libraries": ["mem/a.tcd_memory"]}):
            spec, arch = propose({**FULL, **opts})
            stages = derive(spec, arch)
            writers = {}
            reads = {}
            for s in stages:
                pair = emit(s, spec)
                if not pair:
                    continue
                file, body = pair
                sid = s["id"]
                reads[sid] = s["tsdb_reads"]
                for db in s["tsdb_reads"]:
                    self.assertIn(db, writers)
                    self.assertIn(db, body)
                if file == "tessent.do":
                    self.assertIn("file mkdir tsdb", body)
                    db = s["tsdb_output"]
                    self.assertIn("set_tsdb_output_directory " + db, body)
                    self.assertNotIn(db, writers)
                    writers[db] = sid
                    if s["task"] in ("logic", "access"):
                        self.assertIn("-use_relative_path_to .", body)
            upstream = (["tsdb/chip.rtl2.tsdb"] if opts else []) + ["tsdb/chip.rtl1.tsdb"]
            self.assertEqual(reads["atpg.stuck"], ["tsdb/chip.gate.tsdb", *upstream])
            self.assertEqual(reads["atpg.stuck"], reads["atpg.transition"])
            self.assertEqual(reads["sim.stuck"], ["tsdb/chip.gate.tsdb"])
            self.assertEqual(reads["logic.verify"], upstream)
            self.assertEqual(reads["scan.insert"], upstream)
            self.assertEqual(reads["synthesis"], upstream)
            if opts:
                self.assertEqual(reads["rtl.logic"], ["tsdb/chip.rtl1.tsdb"])
            else:
                self.assertEqual(reads["rtl.logic"], [])
