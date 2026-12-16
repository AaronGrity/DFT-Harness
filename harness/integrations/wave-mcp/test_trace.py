"""Exercise the packaged debug command with independent log and HDL inputs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
DATA = HERE / "reset"
HARNESS = HERE.parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TraceCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.app = Path(cls.folder.name) / "dft.pyz"
        subprocess.run([sys.executable, "-IB", HARNESS / "build.py", "--out", cls.app],
                       stdout=subprocess.DEVNULL, check=True)

    def run_case(self, *, config="trace", hdl=None, case_update=None, rc=0, extra=()):
        with tempfile.TemporaryDirectory() as tmp:
            config = json.loads((DATA / (config + ".json")).read_text())
            netlist = DATA / "chip.sv"
            if hdl is not None:
                netlist = Path(tmp) / "net.sv"
                netlist.write_text(hdl)
                config["netlist_sha256"] = digest(netlist)
            config.update(case_update or {})
            manifest = Path(tmp) / "case.json"
            manifest.write_text(json.dumps(config))
            proc = subprocess.run([sys.executable, "-IB", self.app, "debug", DATA / "synthetic.log",
                                   "--case", manifest, "--netlist", netlist, *extra],
                                  capture_output=True, text=True, timeout=65)
            self.assertEqual(proc.returncode, rc, proc.stderr + proc.stdout[-750:])
            return json.loads(proc.stdout)["investigation"]

    def test_traces_both_branches_and_sees_the_primitive_cone(self):
        case = self.run_case()
        self.assertEqual(case["disposition"], "OPEN")
        trace, = case["traces"]
        self.assertEqual(trace["matched_loads"], 2)
        self.assertEqual(trace["source"]["net"], "suspect")
        self.assertEqual([g["kind"] for g in trace["source"]["primitives"]], ["nor", "and"])
        self.assertEqual([p["path"] for p in trace["paths"]], ["/left/state/", "/right/state/"])
        right = trace["paths"][1]
        self.assertEqual([s["kind"] for s in right["steps"]], ["buf", "port", "not"])
        self.assertEqual(right["control"], "/right/state/R")
        self.assertEqual(right["source_active_level"], "0")
        self.assertEqual(right["inversions"], 1)

    def test_scalar_q_on_vector_bit_does_not_block_control_path(self):
        hdl = (DATA / "chip.sv").read_text().replace("wire reset;", "wire reset; wire [2:0] bus;")
        hdl = hdl.replace(".Q(q)", ".Q(bus[2])")
        trace, = self.run_case(hdl=hdl)["traces"]
        self.assertEqual(trace["matched_loads"], 2)
        self.assertEqual(trace["paths"][0]["q"], "/left/state/Q")

    def test_dual_readers_show_reset_and_q_between_identical_edge_samples(self):
        result = self.run_case(config="overlap", extra=("--wave", DATA / "overlap.vcd"))
        wave = result["window"]
        self.assertTrue(wave["readers_agree"])
        self.assertEqual(wave["observation"], "CONTROL_PULSE_WITH_Q_TRANSITION")
        self.assertEqual(wave["rising_samples_ps"]["source"], [[500, "1"], [1500, "1"]])
        self.assertEqual(wave["pulses_ps"]["source"], [[1030, 1150]])
        self.assertEqual(wave["pulses_ps"]["control"], [[1045, 1165]])
        self.assertEqual(wave["q_transition_ps"], 1053)
        self.assertEqual(wave["marker"], {"time_ps": 1200, "source": "1", "control": "0", "q": "0", "clock": "0"})
        self.assertEqual(result["disposition"], "OPEN")

    def test_control_stays_high_and_one_reader_does_not_count_as_two(self):
        result = self.run_case(config="control", extra=("--wave", DATA / "control.vcd",
                                                        "--backend", "wellen"))
        window = result["window"]
        self.assertIsNone(window["readers_agree"])
        self.assertEqual(window["marker"]["q"], "1")
        self.assertEqual(window["observation"], "NO_ACTIVE_PULSE_IN_WINDOW")
        self.assertEqual(result["disposition"], "OPEN")

    def test_rejects_other_mode_or_artifact(self):
        for patch in ({"log_sha256": "0"*64}, {"netlist_sha256": "f"*64},
                      {"targets": [dict(id="C27@7", pin="/gate/Y", mode="other")]},
                      {"library_sha256": ["0"*64]}, {"sequential": {}}):
            with self.subTest(patch=patch):
                result = self.run_case(case_update=patch, rc=2)
                self.assertEqual(result["status"], "INCONCLUSIVE")
                self.assertEqual(result["disposition"], "OPEN")
        result = self.run_case(config="overlap", extra=("--wave", DATA / "control.vcd"), rc=2)
        self.assertEqual(result["reason"], "wave digest")

    def test_missing_or_duplicate_driver_is_unresolved(self):
        for new in ("", "buf extra(branch, a); buf fanout(branch, suspect);",
                    "and fanout(branch, suspect, a);"):
            hdl = (DATA / "chip.sv").read_text().replace("buf #10 fanout(branch, suspect);", new)
            case = self.run_case(hdl=hdl, rc=2)
            trace, = case["traces"]
            self.assertEqual(len(trace["unresolved"]), 2)
            self.assertEqual(trace["matched_loads"], 0)
            self.assertNotIn("undriven_signal", str(trace))

    def test_x_clock_overlap_or_partial_interval_keeps_evidence_inconclusive(self):
        for old, new in (("1+", "x+"), ("#1045", "#1045\n1%"), ("0+\n#1500", "1+\n#1500")):
            raw = (DATA / "overlap.vcd").read_text()
            path = Path(self.folder.name) / "changed.vcd"
            path.write_text(raw.replace(old, new))
            window = json.loads((DATA / "overlap.json").read_text())["window"]
            result = self.run_case(case_update=dict(window=dict(window, wave_sha256=digest(path))),
                                   extra=("--wave", path, "--backend", "wellen"), rc=2)
            self.assertEqual(result["window"]["observation"], "INCONCLUSIVE")
            self.assertEqual(result["disposition"], "OPEN")
            self.assertNotIn("q_transition_ps", result["window"])

    def test_mcp_uses_only_bound_findings_and_authorized_fields(self):
        import time
        prefix = [sys.executable, "-IB", self.app, "mcp", "-p", HARNESS / "examples/flat.json",
                  "--log", DATA / "synthetic.log", "--case", DATA / "overlap.json",
                  "--netlist", DATA / "chip.sv", "--wave", DATA / "overlap.vcd", "--backend", "wellen"]
        grants = ["dft_explain_rule.rule", "dft_explain_rule.line", "dft_trace_path.matched_loads",
                  "dft_inspect_window.observation", "dft_inspect_window.origin",
                  "dft_inspect_window.disposition"]
        grant = dict(recipient="stdio", purpose="query", model="", fields=grants)
        rules = dict(schema=1, version=1, project_id="flat", expires_at=int(time.time())+300,
                     site=dict(mcp=dict(grant, fields=grants+["dft_inspect_window.q_transition_ps"])),
                     project=dict(mcp=grant))
        file = Path(self.folder.name) / "disclosure.json"
        file.write_text(json.dumps(rules))
        def request(i, method, **params):
            return dict(id=i, method=method, jsonrpc="2.0", params=params)
        def call(i, name, finding="C27@7", **extra):
            return request(i, "tools/call", name=name, arguments=dict(finding_id=finding, **extra))
        calls = [request(1, "initialize"), dict(jsonrpc="2.0", method="notifications/initialized"),
                 request(2,"tools/list"), call(3,"dft_explain_rule"), call(4,"dft_trace_path"),
                 call(5,"dft_inspect_window"), call(6,"dft_inspect_window", path="/tmp/secret"),
                 call(7,"dft_trace_path", "C27@8")]
        result = subprocess.run([*prefix, "--disclosure", file], text=True, capture_output=True,
                                input="".join(json.dumps(c)+"\n" for c in calls), timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertNotIn("tb.dut", result.stdout)
        self.assertNotIn("right/state", result.stdout)
        def read(index):
            return json.loads(replies[index]["result"]["content"][0]["text"])
        self.assertEqual(read(2), {"rule": "C27", "line": 7})
        self.assertEqual(read(3), {"matched_loads": 2})
        self.assertEqual(read(4), {"observation": "CONTROL_PULSE_WITH_Q_TRANSITION",
                                   "origin": "synthetic", "disposition": "OPEN"})
        self.assertEqual(replies[5]["error"]["code"], -32602)
        self.assertTrue(replies[6]["result"]["isError"])

    def test_missing_internal_drive_or_hidden_extra_driver_prevents_path_claim(self):
        for old, new in [("nor g2(Y, both_high, mask);", ""),
                         ("wire both_high;", "wire both_high; assign Y = B;"),
                         ("buf #10 fanout", "if (1) begin : extra buf b0(branch, clk); end\n  buf #10 fanout")]:
            with self.subTest(change=new):
                hdl = (DATA / "chip.sv").read_text().replace(old, new)
                case = self.run_case(hdl=hdl, rc=2)
                self.assertEqual(case["status"], "INCONCLUSIVE")
                self.assertEqual(case["disposition"], "OPEN")

    def test_cell_polarity_disagreement_is_not_trusted(self):
        hdl = (DATA / "chip.sv").read_text()
        hdl = "`timescale 1ps/1ps\nmodule reverse(output wire Y, input wire A); not n(Y,A); endmodule\n" + hdl
        hdl = hdl.replace("buf #10 fanout", "reverse fanout")
        link = dict(input="A", output="Y", invert=False)
        result = self.run_case(hdl=hdl, case_update=dict(through=dict(reverse=link)), rc=2)
        self.assertEqual(result["status"], "INCONCLUSIVE")

    def test_transition_opposite_to_expected_reset_value_stays_open(self):
        wave = Path(self.folder.name) / "opposite.vcd"
        text = (DATA / "overlap.vcd").read_text()
        wave.write_text(text.replace("1!", "x!").replace("0!", "1!").replace("x!", "0!"))
        window = json.loads((DATA / "overlap.json").read_text())["window"]
        result = self.run_case(case_update=dict(window=dict(window, wave_sha256=digest(wave))),
                               extra=("--wave", wave, "--backend", "wellen"), rc=2)
        self.assertEqual(result["window"]["observation"], "INCONCLUSIVE")
        self.assertIn("polarity", result["reason"])


if __name__ == "__main__":
    unittest.main()
