"""Four-state propagation tested through the packaged, offline debug interface."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
DATA = HERE / "xtrace"
HARNESS = HERE.parents[1]


class XTrace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.app = Path(tmp.name) / "dft.pyz"
        subprocess.run([sys.executable, "-IB", HARNESS / "build.py", "--out", cls.app],
                       check=True, stdout=subprocess.DEVNULL)

    def run_case(self, variant="single", backend="wellen", wave=None, hdl=None, rc=0, **updates):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            case = json.loads((DATA / (variant + ".json")).read_text())
            source = DATA / ("select.sv" if variant == "select" else "chip.sv")
            dump = DATA / (variant + ".vcd")
            if wave is not None:
                dump = root / "input.vcd"
                dump.write_text(wave)
                case["wave_sha256"] = sha256(dump.read_bytes()).hexdigest()
            if hdl is not None:
                source = root / "input.sv"
                source.write_text(hdl)
                case["netlist_sha256"] = sha256(source.read_bytes()).hexdigest()
            config = root / "case.json"
            config.write_text(json.dumps(dict(case, **updates)))
            proc = subprocess.run([sys.executable, "-IB", self.app, "trace-x", "--case", config,
                                   "--netlist", source, "--wave", dump, "--backend", backend],
                                  text=True, capture_output=True, timeout=60)
            self.assertEqual(proc.returncode, rc, proc.stderr + proc.stdout[-550:])
            return json.loads(proc.stdout)

    def test_masked_earlier_x_is_not_the_source_of_the_first_output_x(self):
        result = self.run_case(backend="both")
        self.assertEqual(result["observation"], "SINGLE_CANDIDATE")
        self.assertTrue(result["readers_agree"])
        self.assertEqual(result["x_onset_ps"], 515)
        self.assertEqual(result["x_end_ps"], 815)
        self.assertEqual(result["x_at_rising_edges_ps"], [600])
        src, = result["candidates"]
        self.assertEqual((src["path"], src["onset_ps"], src["level"]), ("/scan_b", 350, "x"))
        self.assertEqual([step["kind"] for step in result["steps"]], ["port", "xor", "and", "port"])
        self.assertEqual([(s["output"], s["input_ps"]) for s in result["steps"] if s["delay_ps"]],
                         [("/u_compact/y", 510), ("/u_compact/right", 500)])
        self.assertIn("/u_compact/a", [x["input"] for x in result["masked"]])
        self.assertEqual(result["opened_by"][0]["path"], "/u_compact/pass_b")
        self.assertEqual(result["disposition"], "OPEN")

    def test_all_masked_does_not_prove_clean_inputs(self):
        out = self.run_case("masked")
        self.assertEqual(out["observation"], "NO_X_IN_WINDOW")
        self.assertIsNone(out["x_onset_ps"])
        self.assertEqual(out["candidates"], [])
        self.assertEqual({x["input"] for x in out["masked"]}, {"/u_compact/a", "/u_compact/b"})
        self.assertEqual(out["disposition"], "OPEN")

    def test_ambiguous_and_high_impedance_sources_stay_distinct(self):
        multiple = self.run_case("multi")
        self.assertEqual(multiple["observation"], "MULTIPLE_CANDIDATES")
        self.assertEqual({c["path"] for c in multiple["candidates"]}, {"/scan_a", "/scan_b"})
        highz = self.run_case("highz")
        self.assertEqual(highz["observation"], "HIGH_IMPEDANCE_CANDIDATE")
        self.assertEqual(highz["candidates"][0]["level"], "z")
        self.assertEqual(highz["x_onset_ps"], 515)
        self.assertIsNone(highz["readers_agree"])

    def test_bad_timing_overrides_an_apparent_logic_match(self):
        wave = (DATA / "single.vcd").read_text().replace("#515", "#517")
        result = self.run_case(wave=wave, rc=2)
        self.assertEqual(result["observation"], "INCONCLUSIVE")
        self.assertEqual(result["x_onset_ps"], 517)
        self.assertIn("timing", result["reason"])
        self.assertNotIn("candidates", result)

    def test_window_clipping_does_not_invent_onset(self):
        target = self.run_case(start_ps=550, rc=2)
        self.assertEqual(target["first_observed_x_ps"], 550)
        self.assertIsNone(target["x_onset_ps"])
        self.assertNotIn("candidates", target)
        source = self.run_case(start_ps=400)
        self.assertIsNone(source["candidates"][0]["onset_ps"])
        self.assertEqual(source["candidates"][0]["observed_since_ps"], 400)

    def test_no_reported_candidate_for_missing_dump_or_wrong_design_snapshot(self):
        wave = (DATA / "single.vcd").read_text().replace(" right $end", " other $end")
        for args in (dict(wave=wave), dict(wave_sha256="0"*64), dict(netlist_sha256="1"*64),
                     dict(clock="/scan_out"), dict(dut="tb.other"), dict(target="/bogus")):
            with self.subTest(fields=list(args)):
                case = self.run_case(rc=2, **args)
                self.assertEqual(case["observation"], "INCONCLUSIVE")
                self.assertNotIn("candidates", case)
                self.assertEqual(case["disposition"], "OPEN")

    def test_selector_reaches_only_the_selected_register_boundary(self):
        result = self.run_case("select")
        self.assertEqual(result["observation"], "BOUNDARY_CANDIDATE")
        self.assertEqual(result["x_onset_ps"], 200)
        self.assertEqual(result["x_end_ps"], 400)
        candidate, = result["candidates"]
        self.assertEqual((candidate["path"], candidate["kind"]), ("/u_state/Q", "register_output"))
        self.assertIsNone(candidate["onset_ps"])
        self.assertEqual(result["masked"][0]["input"], "/bypass")
        self.assertEqual(result["opened_by"][0]["path"], "/sel")
        self.assertIn("unsupported", self.run_case("select", rc=2, boundaries={})["reason"])

    def test_one_prebound_mcp_view_denies_new_paths_and_only_shares_joint_fields(self):
        import time
        with tempfile.TemporaryDirectory() as name:
            rules = Path(name) / "rules.json"
            allowed = ["dft_trace_x.observation", "dft_trace_x.candidates.kind",
                       "dft_trace_x.candidates.evidence_id", "dft_trace_x.disposition"]
            extra = ["dft_trace_x.candidates.path", "dft_trace_x.target"]
            grant = dict(recipient="stdio", purpose="query", model="", fields=allowed + extra)
            cfg = dict(schema=1, version=1, project_id="flat", expires_at=int(time.time())+120,
                       site=dict(mcp=dict(grant, fields=allowed+extra+["dft_trace_x.x_onset_ps"])),
                       project=dict(mcp=grant))
            rules.write_text(json.dumps(cfg))
            def request(i, method, **params):
                return dict(id=i, jsonrpc="2.0", method=method, params=params)
            calls = [request(1,"initialize"),dict(jsonrpc="2.0", method="notifications/initialized"),
                     request(2,"tools/list"),request(3,"tools/call",name="dft_trace_x",arguments={}),
                     request(4,"tools/call",name="dft_trace_x",arguments={"path":"/private.vcd"})]
            args = [sys.executable, "-IB", self.app, "mcp", "-p", HARNESS / "examples/flat.json",
                    "--disclosure", rules, "--x-case", DATA / "single.json", "--netlist", DATA / "chip.sv",
                    "--wave", DATA / "single.vcd", "--backend", "wellen"]
            result = subprocess.run(args, input="".join(json.dumps(c)+"\n" for c in calls),
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            responses = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertIn("dft_trace_x", [t["name"] for t in responses[1]["result"]["tools"]])
            public = json.loads(responses[2]["result"]["content"][0]["text"])
            self.assertEqual(public, {"observation":"SINGLE_CANDIDATE", "disposition":"OPEN",
                                      "candidates":[{"kind":"primary_input", "evidence_id":"X1"}]})
            self.assertEqual(responses[3]["error"]["code"], -32602)
            self.assertNotIn("scan_b", result.stdout)
            self.assertNotIn("tb.dut", result.stdout)
            wrong = Path(name) / "wrong.json"
            wrong.write_text(json.dumps(dict(json.loads((DATA/"single.json").read_text()), project_id="else")))
            args[args.index("--x-case")+1] = wrong
            blocked = subprocess.run(args, input="", text=True, capture_output=True)
            self.assertNotEqual(blocked.returncode, 0)

    def test_mask_witness_names_the_controlling_value(self):
        report = self.run_case()
        self.assertEqual(report["masked"][0].get("blockers"), {"/u_compact/pass_a": "0"})
        self.assertEqual(report["masked"][0]["output_ps"], 510)
        mux, = self.run_case("select")["masked"]
        self.assertEqual(mux["blockers"], {"/sel": "1"})

    def test_unsupported_or_cyclic_cone_never_claims_a_source(self):
        original = (DATA / "chip.sv").read_text()
        for before, after in (("wire left, right;", "wire left, right; assign right = a;"),
                              ("right, b, pass_b", "right, y, pass_b"),
                              ("#10 mask_b", "#(10,15) mask_b")):
            with self.subTest(change=after):
                out = self.run_case(hdl=original.replace(before, after), rc=2)
                self.assertEqual(out["observation"], "INCONCLUSIVE")
                self.assertNotIn("candidates", out)

    def test_literal_x_is_reported_at_its_use_without_inventing_a_dump_signal(self):
        hdl = (DATA / "select.sv").read_text().replace("sel ? from_cell", "sel ? 1'bx")
        result = self.run_case("select", hdl=hdl, boundaries={})
        self.assertEqual(result["observation"], "LITERAL_X_CANDIDATE")
        literal, = result["candidates"]
        self.assertEqual((literal["kind"], literal["level"], literal["line"]), ("constant", "x", 9))
        self.assertIsNone(literal["onset_ps"])
        self.assertEqual(result["x_onset_ps"], 200)

    def test_reference_clock_must_exist_in_both_artifacts(self):
        wave = (DATA / "single.vcd").read_text().replace(" clk $end", " other $end")
        out = self.run_case(wave=wave, clock="/other", rc=2)
        self.assertIn("clock", out["reason"])

    def test_stale_source_episode_does_not_replace_the_current_onset(self):
        wave = (DATA / "single.vcd").read_text().replace("#500", "#380\n0&\n#460\nx&\n#500")
        result = self.run_case(wave=wave)
        self.assertEqual(result["x_onset_ps"], 515)
        self.assertEqual(result["candidates"][0]["onset_ps"], 460)


if __name__ == "__main__":
    unittest.main()
