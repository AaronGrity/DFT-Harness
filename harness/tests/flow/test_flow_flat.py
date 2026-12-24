"""Exercise the two RTL passes without depending on a particular SoC or on a license."""

import unittest

from dft_agent.flow.graph import derive
from dft_agent.flow.spec import propose
from dft_agent.flow.tcl import emit

from tests.flow.test_flow_tcl import FULL

TWO_PASS = {
    **FULL,
    "features": ["mbist", "boundary_scan", "occ", "edt"],
    "release": "2025.4",
    "site": dict(
        pad_setup="site/pads.tcl",
        logic_setup="site/logic.tcl",
        pattern_setup="site/static.do",
        capture_analysis="site/transition.tcl",
    ),
    "memory_libraries": ["ram/type.tcd_memory"],
    "access_clocks": ["clk1"],
    "boundary_segment_length": 17,
    "signals": {**FULL["signals"], **{k: "pad_" + k for k in ("trst", "tdi", "tdo", "tms", "tck")}},
    "edt": {**FULL["edt"], "use_auxiliary_pins": True},
}


def compile_flow(**edits):
    spec, arch = propose({**TWO_PASS, **edits})
    graph = {s["id"]: s for s in derive(spec, arch)}
    files = {k: emit(v, spec)[1] for k, v in graph.items() if emit(v, spec)}
    return arch, graph, files


class FlatTwoPass(unittest.TestCase):
    def test_2025_4_basic_scan_enables_only_the_flat_rtl_check(self):
        request = {**FULL, "release": "2025.4", "features": ["scan"]}
        for faults in ([], ["stuck"], ["stuck", "transition"]):
            spec, arch = propose({**request, "faults": faults})
            graph = {s["id"]: s for s in derive(spec, arch)}
            self.assertFalse(graph["rtl.drc"]["missing"])
            script = emit(graph["rtl.drc"], spec)[1]
            self.assertIn("check_design_rules", script)
            self.assertNotIn("process_dft_specification", script)
            self.assertIn("tool_release", graph["synthesis"]["missing"])
            self.assertTrue(all(s["missing"] or s["blocked_by"]
                                for sid, s in graph.items() if sid != "rtl.drc"))
        for edit in (dict(topology="hierarchical"), dict(release="2025.4-preview"),
                     dict(level="physical_block"), dict(features=["scan", "edt"]),
                     dict(topology=None), dict(features=["scan", "occ"])):
            with self.subTest(edit=edit):
                spec, arch = propose({**request, **edit})
                drc = next(s for s in derive(spec, arch) if s["id"] == "rtl.drc")
                self.assertIn("tool_release", drc["missing"])

    def test_release_is_scoped(self):
        arch, graph, out = compile_flow()
        self.assertNotIn("tool_release", arch["risks"])
        self.assertTrue(any("2025.4" in msg for msg in arch["assumptions"]))
        self.assertNotIn("Incomplete stage", out["atpg.transition"])
        self.assertIn("bench_scope", graph["sim.transition"]["missing"])
        self.assertTrue(graph["signoff"]["missing"])
        for edit in (
            dict(release="2025.3"),
            dict(release="2025.4-preview"),
            dict(topology="hierarchical"),
            dict(input="synthesized"),
            dict(level="physical_block"),
            dict(features=[*TWO_PASS["features"], "repair"]),
        ):
            with self.subTest(edit=edit):
                arch, _, out = compile_flow(**edit)
                self.assertIn("tool_release", arch["risks"])
                self.assertIn("Incomplete stage", out["rtl.drc" if "rtl.drc" in out else "gate.access"])
        small, arch = propose({**FULL, "release": "2025.4"})
        self.assertIn("tool_release", arch["risks"])
        self.assertIn("tool_release", derive(small, arch)[0]["missing"])

    def test_auxiliary_channels_and_pass_specific_clocks(self):
        _, graph, out = compile_flow()
        for key in ("rtl.drc", "rtl.access"):
            self.assertIn("add_clocks {clk1} -period 6.25ns", out[key])
            self.assertNotIn("add_clocks {clk0}", out[key])
        self.assertNotIn("AuxiliaryInputOutputPorts", out["rtl.drc"])
        setup = out["rtl.access"]
        self.assertIn("max_segment_length_for_logictest 17", setup)
        self.assertIn("auxiliary_input_ports : si[0], si[1], clk_test, load, SE", setup)
        self.assertIn("auxiliary_output_ports : so[0], so[1]", setup)
        self.assertLess(setup.index("AuxiliaryInputOutputPorts"), setup.index("process_dft_specification"))
        logic = out["rtl.logic"]
        self.assertNotIn("add_clocks {clk1}", logic)
        self.assertIn("add_clocks {clk0} -period 5ns", logic)
        self.assertIn("get_auxiliary_pins {so[0]} -direction output", logic)
        self.assertIn("get_auxiliary_pins {si[1]} -enable -direction input", logic)
        self.assertNotIn("port_pin_name : si[0]", logic)
        self.assertIn("EdtChannelsIn(2)", logic)
        self.assertIn("source {site/logic.tcl}", logic)
        self.assertLess(logic.index("source {site/logic.tcl}"), logic.index("check_design_rules"))
        self.assertIn("logic_setup", graph["rtl.logic"]["site"])
        self.assertNotIn("logic_setup", graph["rtl.drc"]["site"])

    def test_static_settings_and_capture_order(self):
        _, graph, out = compile_flow()
        for k in ("gate.verify", "atpg.stuck", "atpg.transition"):
            with self.subTest(k=k):
                body = out[k]
                self.assertIn("pattern_setup", graph[k]["site"])
                self.assertLess(body.index("import_scan_mode"), body.index("source {site/static.do}"))
                self.assertLess(body.index("source {site/static.do}"), body.index("check_design_rules"))
                self.assertEqual("source {site/transition.tcl}" in body, k == "atpg.transition")
        self.assertNotIn("pattern_setup", graph["scan.insert"]["site"])
        tr = out["atpg.transition"]
        self.assertLess(tr.index("set_fault_type transition"), tr.index("source {site/transition.tcl}"))
        self.assertNotIn("sample_per_type", tr)
        self.assertIn("set_size_only", out["synthesis"])
        self.assertIn("set compile_seqmap_propagate_high_effort false", out["synthesis"])

    def test_reject_unknown_clock_ambiguous_channel_and_missing_pass(self):
        for edit in (
            {"access_clocks": ["missing"]},
            {"access_clocks": ["clk1", "clk1"]},
            {"access_clocks": []},
            {"boundary_segment_length": 0},
            {"boundary_segment_length": True},
            {"edt": {**TWO_PASS["edt"], "use_auxiliary_pins": "yes"}},
            {"signals": {**TWO_PASS["signals"], "test_clock": "so[1]"}},
            {"signals": {**TWO_PASS["signals"], "edt_update": "SE"}},
            {"features": ["mbist", "edt", "occ"]},
            {"features": ["mbist", "boundary_scan", "occ"]},
            {"features": [*TWO_PASS["features"], "ssn"]},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compile_flow(**edit)

    def test_missing_auxiliary_facts_block_first_writer(self):
        _, graph, out = compile_flow(signals={k: v for k, v in TWO_PASS["signals"].items() if k != "scan_en"})
        self.assertIn("signals.scan_en", graph["rtl.access"]["missing"])
        self.assertIn("Incomplete stage", out["rtl.access"])
        self.assertNotIn("Incomplete stage", out["rtl.drc"])
        _, graph, out = compile_flow(edt={k: v for k, v in TWO_PASS["edt"].items() if k != "input_pins"})
        self.assertIn("edt.input_pins", graph["rtl.access"]["missing"])
        self.assertIn("Incomplete stage", out["rtl.logic"])

    def test_read_design_declares_transitive_tsdb_and_dc_checks_before_import(self):
        _, rows, files = compile_flow()
        upstream = ["tsdb/chip.rtl2.tsdb", "tsdb/chip.rtl1.tsdb"]
        for key in ("logic.verify", "scan.insert", "gate.verify", "atpg.stuck", "atpg.transition"):
            script = files[key]
            for db in upstream:
                self.assertIn(db, rows[key]["tsdb_reads"])
                self.assertLess(script.index(f"open_tsdb {{{db}}}"), script.index("read_design "))
        dc = files["synthesis"]
        for db in upstream:
            self.assertLess(dc.index(db), dc.index("source results/"))
        self.assertIn("file isdirectory", dc)
        self.assertNotIn("verify_rtl", dc)
        self.assertEqual(rows["sim.stuck"]["tsdb_reads"], ["tsdb/chip.gate.tsdb"])

    def test_blocked_dc_and_questa_have_hard_stop_for_continuing_shells(self):
        _, _, files = compile_flow(sdc=[])
        dc = files["synthesis"]
        self.assertLess(dc.index("exit 2"), dc.index("file mkdir"))
        sim = files["sim.stuck"]
        self.assertLess(sim.index("quit -code 2 -force"), sim.index("error {Incomplete"))

    def test_optional_gate_instruments_are_an_independent_run(self):
        _, rows, files = compile_flow(verify_gate_instruments=True)
        step = rows["gate.instruments"]
        self.assertEqual(step["needs"], ["gate.verify"])
        self.assertEqual(step["design_id"], "gate")
        self.assertEqual(step["tsdb_output"], "tsdb/chip.verify_gate.tsdb")
        self.assertEqual(step["tsdb_reads"], rows["gate.verify"]["tsdb_reads"])
        self.assertEqual(rows["atpg.stuck"]["needs"], ["gate.instruments"])
        commands = files["gate.instruments"]
        self.assertIn("set_context patterns -ijtag -no_rtl", commands)
        self.assertIn("read_design chip -design_id gate", commands)
        self.assertIn("check_testbench_simulations -report_status", commands)
        self.assertNotIn("gate.instruments", compile_flow()[1])
        for edit in (dict(verify_gate_instruments=1), dict(verify_gate_instruments=True, input="scanned")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compile_flow(**edit)
        with self.assertRaises(ValueError):
            propose({**FULL, "features": ["scan"], "verify_gate_instruments": True})

    def test_bench_vector_and_transcript_contract(self):
        from dft_agent.flow.binding import template

        _, rows, files = compile_flow()
        selected = []
        for key in ("atpg.stuck", "sim.stuck"):
            selected.append(dict(rows[key], status="draft", source_inputs=[], script=key))
        spec, _ = propose(TWO_PASS)
        form = template(dict(inputs=[], stages=selected), spec, {"flow.json": b"{}", "atpg.stuck": b"test"})
        atpg, sim = form["stages"]
        self.assertEqual(atpg["checks"]["vector_format"], "cfg")
        self.assertEqual(len(atpg["checks"]["benches"]), 2)
        for kind in ("parallel", "serial"):
            name = f"results/chip_stuck_{kind}.v"
            self.assertIn(name, atpg["checks"]["benches"])
            for suffix in (".cfg", ".0.vec", ".po.name"):
                self.assertIn(name + suffix, atpg["writes"])
                self.assertIn(name + suffix, sim["reads"])
            transcript = f"results/sim.stuck.{kind}.log"
            self.assertIn(transcript, sim["checks"]["transcripts"])
            self.assertIn(transcript, files["sim.stuck"])
            self.assertIn(transcript, rows["sim.stuck"]["write_artifacts"])
        self.assertIn("results/chip_stuck_parallel.v.chain.name", sim["reads"])
        self.assertNotIn("results/chip_stuck_serial.v.chain.name", sim["reads"])
        self.assertNotIn("source ", files["sim.stuck"])
        # -onfinish stop fires onbreak on both a normal $finish and a user $stop.
        sim = files["sim.stuck"]
        self.assertIn("runStatus -full", sim)
        self.assertIn("{$finish}", sim)
        self.assertIn("resume", sim)
        self.assertNotIn("onbreak {quit -code 1 -force}", sim)
        self.assertEqual(sim.count("run -all"), 2)

    def test_edt_collection_names_do_not_trigger_set_edt_parser(self):
        _, _, generated = compile_flow()
        body = generated["scan.insert"]
        self.assertNotIn("\nset edt ", body)
        self.assertIn("set dft_edt_icl [get_icl_instances * -filter", body)
        self.assertIn("set dft_edt_instances [get_instances -of_icl_instances $dft_edt_icl]", body)
        self.assertIn("sizeof_collection $dft_edt_instances", body)
        self.assertIn("add_scan_mode core_edt -edt_instances $dft_edt_instances", body)

    def test_insert_creates_gate_tsdb_even_when_output_did_not_exist(self):
        _, rows, files = compile_flow()
        script = files["scan.insert"]
        gate = rows["scan.insert"]["write_artifacts"][0]
        self.assertIn("insert_test_logic -write_in_tsdb on", script)
        self.assertIn("file isfile {" + gate + "}", script)
        self.assertLess(script.index("insert_test_logic"), script.index("file isfile"))
        self.assertNotIn("-replace", script)

    def test_serial_chain_is_opt_in_declared_and_required(self):
        from dft_agent.checks.acceptance import simulation_gate
        from dft_agent.flow.contracts import required_checks

        _, graph, out = compile_flow(serial_chain_test=True)
        writes = [line for line in out["atpg.stuck"].splitlines() if line.startswith("write_patterns")]
        self.assertTrue(writes[0].endswith("-pattern_set scan"))
        self.assertTrue(writes[1].endswith("-pattern_sets chain scan"))
        self.assertNotIn("chain scan", out["atpg.transition"])
        self.assertEqual(out["sim.stuck"].count("+CHAINTEST=1 +STARTPAT=0"), 1)
        self.assertNotIn("+ENDPAT", out["sim.stuck"])
        self.assertNotIn("+CHAINTEST", out["sim.transition"])
        self.assertNotIn("chain scan", compile_flow()[2]["atpg.stuck"])
        spec, _ = propose(dict(TWO_PASS, serial_chain_test=True))
        s = graph["sim.stuck"]
        checks = required_checks(s, spec)
        self.assertEqual(checks["chain_transcript"], s["write_artifacts"][1])
        self.assertNotIn("chain_transcript", required_checks(graph["sim.transition"], spec))
        checks.update(transcripts=s["write_artifacts"])
        self.assertTrue(simulation_gate("questa", checks))
        self.assertFalse(simulation_gate("questa", dict(checks, chain_transcript="unrelated.log")))
        self.assertFalse(simulation_gate("tessent", checks))
        for edit in (dict(serial_chain_test=1), dict(serial_chain_test=True, faults=["transition"])):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compile_flow(**edit)
