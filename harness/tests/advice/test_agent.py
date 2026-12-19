"""Regression fixtures run without an EDA license or external model."""

import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from dft_agent.advice import advisor, benchmark
from dft_agent.core import resources
from dft_agent.advice.reference import lookup
from dft_agent.diagnostics.logs import analyze, read_log
from dft_agent.mcp.stdio import serve
from dft_agent.project.engineering import draft, review, rtl_drc
from dft_agent.project.profiles import assess, ordered, profile

from tests import samples
from tests.advice.test_policy import rules_for


class Case(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class Engineering(Case):
    def test_mux_setup_and_occomp(self):
        src, data = profile("ssn", samples.design(self, "ssn"))
        base = self.root / "ssn"
        shutil.copytree(src, base)
        report = review(base, data)
        access = report["ssn_access"]
        self.assertEqual(access["muxes"][0]["mux"], "fir_router")
        self.assertEqual(access["continuity"]["top.icl"]["selections"][0][1], "0b1")
        self.assertEqual(sum(r["on_chip_compare"] for r in access["retarget"]), 2)
        self.assertNotIn("MUX_SETUP", {f["code"] for f in report["findings"]})
        for sid, old, new in [
            ("top.retarget.fir.stuck", "set_test_setup_icall", "# set_test_setup_icall"),
            ("fir.insert", "OnChipCompareMode", "NoCompare"),
        ]:
            script = base / ordered(data, sid)[-1]["script"]
            script.write_text(script.read_text().replace(old, new))
        codes = {f["code"] for f in review(base, data)["findings"]}
        self.assertTrue({"MUX_SETUP", "OCCOMP_HOST"} <= codes)

    def test_profiles(self):
        b, proj = profile("ssn", samples.design(self, "ssn"))
        self.assertEqual(len(proj["stages"]), 15)
        self.assertEqual([s["id"] for s in ordered(proj, "ctrl.insert")], ["ctrl.mbist", "ctrl.insert"])
        self.assertEqual(ordered(proj, "top.bscan")[-1]["needs"], ["fir.sim", "ctrl.sim"])
        r = review(b, proj)
        self.assertEqual(r["repeated"], {"filter_unit": 2})
        self.assertEqual(r["ssn_widths"]["top.insert"], [2])
        self.assertEqual(len(review(*profile("stack", samples.design(self, "stack")))["instances"]), 3)
        self.assertIn("NET_WIDTH", {f["code"] for f in review(*profile("stack", samples.design(self, "stack")))["findings"]})
        proj["stages"][0]["needs"] = ["fir.scan"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            ordered(proj)

    def test_draft(self):
        b, proj = profile("ssn", samples.design(self, "ssn"))
        text = draft(b, proj, "fir.insert", True, "4.5")
        self.assertNotIn("exec tessent", text)
        self.assertNotIn("process_dft_specification", text)
        self.assertIn("clk -period 4.5ns", text)
        self.assertTrue(text.endswith("check_design_rules\nexit\n"))
        with self.assertRaises(ValueError):
            draft(b, proj, "fir.insert", True, "1; exit")
        with self.assertRaises(ValueError):
            draft(b, proj, "fir.dc")
        spec = dict(
            design="core",
            level="physical_block",
            libraries=["lib.tcelllib"],
            rtl=["a.v"],
            clocks={"clk": 5},
        )
        self.assertIn("add_clocks clk -period 5ns", rtl_drc(spec))
        spec["rtl"] = ["x.v};exit"]
        with self.assertRaises(ValueError):
            rtl_drc(spec)

    def test_drc_report(self):
        base, data = profile("ssn", samples.design(self, "ssn"))
        text = draft(base, data, "fir.stuck", rule="C27")
        self.assertTrue(text.endswith("check_design_rules\nreport_drc_rules C27 -verbose\nexit\n"))
        self.assertNotIn("create_patterns", text)
        for invalid in ("C27;exit", "bad", "C27\nexit"):
            with self.assertRaises(ValueError):
                draft(base, data, "fir.stuck", rule=invalid)
        self.assertIn("2050", lookup("C27")[0]["text"])

    def test_rule_modes_and_blocking(self):
        stage = dict(id="scan", tool="tessent", design="core", script="run", require_drc=True)
        log = """// command: set_current_design core
// command: check_design_rules
// Warning: There were 1 clock rule C2 fails (reachability check).
// There were 3 clock rule C3 fails (clock may capture data affected by its captured data).
// sub-command: import_scan_mode int
// Warning: There was 1 C27 violation (potential glitches on set/reset).
// sub-command: import_scan_mode ext
// Warning: There was 1 C27 violation (potential glitches on set/reset).
// command: set_drc_handling ICL132 ignore
// command: exit
"""
        result = assess(self.root, stage, log, 0, 0)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["warning_rules"], {"C2": 1, "C27": 2})
        self.assertEqual(result["other_rule_reports"], {"C3": 3})
        self.assertEqual([e["mode"] for e in result["rule_events"]], [None, None, "int", "ext"])
        for rule in ("C2", "C3", "C27", "ICL132"):
            stage["fail_on_rules"] = [rule]
            self.assertEqual(assess(self.root, stage, log, 0, 0)["status"], "FAIL")

    def test_glitch_privacy(self):
        path = self.root / "check.log"
        path.write_text(
            "// Warning: Internal pin '/private_pin' (12) may generate a glitch that propagates to reset ports of 3 sequential elements causing simulation mismatches\n"
        )
        risk = read_log(path)["potential_glitches"][0]
        self.assertEqual(risk["pin"], "/private_pin")
        context = advisor.pack("C27", log=path)
        self.assertNotIn("private_pin", str(context))
        self.assertEqual(context["evidence"]["E1"]["potential_glitches"][0]["affected_elements"], 3)

    def test_reference(self):
        self.assertIn("963", lookup("extract_icl")[0]["text"])
        self.assertIn("Continuity", lookup("ICLNetwork 和 SSN")[0]["title"])
        (self.root / "manual.txt").write_text("Title\fsecond\ncustom_procedure options")
        hit = lookup("custom_procedure", self.root)[0]
        self.assertEqual((hit["page"], hit["line"]), (2, 2))
        self.assertFalse(lookup("ZZZZ9999"))

    def test_evidence(self):
        log = self.root / "stage08.stdout.log"
        log.write_text("  test_coverage 82.5% 87.5%\n")
        (self.root / "stage08.exit").write_text("0")
        self.assertEqual(read_log(log)["exit"], 0)
        self.assertEqual(read_log(log)["coverage_pct"]["test_coverage"], dict(total=82.5, relevant=87.5))
        retry = self.root / "stage08-retry.stdout.log"
        retry.write_text("unscheduled 0 queued 0 running 0 pass 12 fail 0")
        self.assertEqual(read_log(retry)["log_status"], "INCOMPLETE")
        for msg in (
            "** Error: license",
            "# Number of scan cell miscompares = 4",
            "Fatal: Internal system error",
            "// ICLNetwork pass 1 0 289",
            "unscheduled 0 queued 0 running 0 pass 3 fail 1",
        ):
            self.assertEqual(analyze(msg, 0)["log_status"], "FAIL", msg)
        self.assertEqual(analyze("Starting 2 simulations for ...", 0)["log_status"], "INCOMPLETE")

    def test_questa_transcript(self):
        stage = dict(id="sim", script="run_sims", tool="questa", sims=1)
        (self.root / "run_sims").write_text("vsim -c design -l logfiles/test.log -do ...\n")
        (self.root / "logfiles").mkdir()
        f = self.root / "logfiles/test.log"
        f.write_text("# Simulated 64 scan patterns\n# Number of miscompares = 0\n")
        good = assess(self.root, stage, "", 0, 0)
        self.assertEqual(good["status"], "PASS")
        self.assertEqual(good["questa_compares"][0]["simulated_scan_patterns"], [64])
        self.assertEqual(analyze("#test_patterns    96\n", 0)["atpg_test_patterns"], 96)
        for invalid in (
            "# Number of miscompares = 2\n",
            "# Starting simulation",
            "# Number of scan cell miscompares = 0",
            "# Number of miscompares = 0\n# Number of scan cell miscompares = 3",
            "# Number of miscompares = 0\nErrors: 1",
        ):
            f.write_text(invalid)
            self.assertEqual(assess(self.root, stage, "", 0, 0)["status"], "FAIL")

    def test_coverage_columns(self):
        stage = dict(
            id="s",
            tool="dofile",
            design="core",
            script="stage.do",
            min_coverage={"test_coverage.relevant": 90},
        )
        log = "// command: set_current_design core\n  test_coverage 5.00% 93.75%\n// command: exit\n"
        self.assertEqual(assess(self.root, stage, log, 0, 0)["status"], "PASS")
        self.assertEqual(assess(self.root, stage, log.replace("93.75%", ""), 0, 0)["status"], "FAIL")
        stage["min_coverage"] = {"test_coverage.total": 90}
        self.assertEqual(assess(self.root, stage, log, 0, 0)["status"], "FAIL")

    def test_final_chain_counts(self):
        stage = dict(
            id="scan", tool="tessent", design="core", script="run", scan_chains={"int": 60, "ext": 6}
        )
        lines = [
            "// command: set_current_design core",
            "Scan mode 'int' has 60 scan chains:",
            "Scan mode 'ext' has 6 scan chains:",
            "// command: exit",
        ]
        self.assertEqual(assess(self.root, stage, "\n".join(lines), 0, 0)["status"], "PASS")
        lines.insert(-1, "Scan mode 'ext' has 5 scan chains:")
        self.assertEqual(assess(self.root, stage, "\n".join(lines), 0, 0)["status"], "FAIL")

    def test_plain_tcl_requires_drc(self):
        stage = dict(id="s", tool="dofile", design="core", script="stage.do", require_drc=True)
        log = "// command: set_current_design core\n// command: exit\n"
        self.assertEqual(assess(self.root, stage, log, 0, 0)["status"], "FAIL")
        self.assertEqual(
            assess(self.root, stage, "// command: check_design_rules\n" + log, 0, 0)["status"], "PASS"
        )

    def test_stage_script_must_stay_inside_the_project(self):
        root = self.root / "design"
        root.mkdir()
        outside = self.root / "run.sh"
        outside.write_text("set_current_design core")
        (root / "link.sh").symlink_to(outside)
        config = self.root / "project.json"
        for script in ("../run.sh", "link.sh"):
            with self.subTest(script=script):
                stage = dict(id="a", design="core", script=script)
                config.write_text(json.dumps(dict(name="test", root="design", stages=[stage])))
                with self.assertRaisesRegex(ValueError, "outside project"):
                    profile(str(config))

    def test_single_file_reads_the_same_dft_resources_outside_the_checkout(self):
        app = self.root / "test.pyz"
        subprocess.run([sys.executable, "-IB", resources.HOME / "build.py", "--cli-only", "--out", app],
                       capture_output=True, check=True, timeout=20)
        design = samples.synthetic(self.root, "ssn")
        for command in (["lookup", "extract_icl"], ["review", "-p", "ssn", "--root", str(design)]):
            with self.subTest(command=command[0]):
                def invoke(*prefix):
                    return json.loads(subprocess.check_output(
                        [sys.executable, *prefix, *command], cwd=self.root, timeout=20
                    ))
                expected = invoke("-EsB", resources.HOME / "agent.py")
                self.assertTrue(expected)
                self.assertEqual(invoke("-IB", app), expected)


class Interfaces(Case):
    def test_log_drives_retrieval(self):
        log = self.root / "synthesis.log"
        log.write_text(
            "lc_shell> Wrote the 'sensitive' library to '/private/db'\n"
            "Segmentation fault encountered.\nProgram = 'Library Compiler'\n"
        )
        log.with_suffix(".exit").write_text("139")
        context = advisor.pack("为什么？", log=log)
        refs = context["evidence"]
        self.assertEqual(
            refs["E1"]["tool_event_lines"], dict(lc_reported_library_write=1, lc_failure_report=3)
        )
        self.assertIn("Library Compiler", refs["E2"]["title"])
        self.assertNotIn("sensitive", str(context))
        self.assertNotIn("/private/db", str(context))

    def test_verified_context(self):
        project = profile("ssn", samples.design(self, "ssn"))
        data = dict(
            complete=False,
            passed=1,
            stages=[
                dict(id="fir.insert", status="PASS", exit=0, artifacts={"secret-path": "sha"}, errors=[]),
                dict(id="fir.dc", status="FAIL", exit=139, errors=["sensitive-name"]),
            ],
        )
        failure = advisor.pack("原因", project, verified=data)
        self.assertEqual(failure["evidence"]["E2"]["stage_status"], "FAIL")
        self.assertNotIn("sensitive-name", json.dumps(failure))
        success = advisor.pack("原因", project, stage="fir.insert", verified=data)
        self.assertEqual(success["evidence"]["E3"]["stage_status"], "PASS")
        self.assertFalse(success["evidence"]["E3"]["complete"])
        self.assertNotIn("secret-path", json.dumps(success))
        with self.assertRaisesRegex(ValueError, "no recorded"):
            advisor.pack("原因", project, stage="fir.scan", verified=data)

    def test_benchmark_pairing_and_invalid(self):
        calls = []

        def fake(ticket, rules, proof):
            messages = json.loads(ticket["body"])["messages"]
            data = json.loads(messages[-1]["content"])
            self.assertLessEqual(set(data), {"question", "choices", "notes"})
            calls.append(data)
            return "A" if "notes" in data else "unknown"

        with (
            patch.dict(os.environ, DFT_API_MODEL="fixture", DFT_API_URL="http://127.0.0.1/test"),
            patch.object(advisor, "post", side_effect=fake),
        ):
            self.assertTrue(benchmark.benchmark()["preview"])
            self.assertFalse(calls)
            rules = rules_for("model", ["question", "choices.A", "choices.B", "choices.C", "notes"],
                              "benchmark", "benchmark")
            view = benchmark.benchmark(rules=rules)
            result = benchmark.benchmark(True, rules, view["preview_sha256"])
        self.assertEqual(len(calls), 12)
        self.assertEqual(result["plain"]["invalid"], 6)
        self.assertEqual(result["guided"]["correct"], 2)
        for a, b in zip(calls[::2], calls[1::2]):
            self.assertEqual(a["question"], b["question"])
            self.assertEqual(a["choices"], b["choices"])
            self.assertNotEqual("notes" in a, "notes" in b)

    def test_context_boundary(self):
        log = self.root / "case_secret.log"
        log.write_text("// Error: secret_design.top/path\n")
        local = self.root / "private.txt"
        local.write_text("ICLNetwork secret_note")
        ctxt = advisor.pack("ICLNetwork", profile("ssn", samples.design(self, "ssn")), "fir.insert", log)
        with patch.object(advisor, "post", side_effect=AssertionError("unexpected API call")):
            preview = json.dumps(advisor.advise(ctxt))
        for hidden in (
            "secret_design",
            "secret_note",
            "case_secret",
            "filter_unit",
            "fir.insert",
            "control_unit",
        ):
            self.assertNotIn(hidden, preview)
        self.assertIn("FAIL", preview)
        self.assertIn("secret_note", json.dumps(advisor.pack("ICLNetwork", docs=local)))

    @patch.dict(os.environ, DFT_API_MODEL="fixture", DFT_API_URL="http://127.0.0.1/test")
    def test_bad_citations_or_model_commands(self):
        ctxt = advisor.pack("extract_icl")
        rules = rules_for("model", ["evidence.line"])
        view = advisor.advise(ctxt, rules=rules)
        for ans in (
            dict(analysis="x", evidence=["E999"], next_checks=["x"]),
            dict(analysis="x", evidence=["E1"], next_checks=["x"], execute="ls"),
            dict(analysis="x", evidence=["E1"], next_checks=["x"], status="PASS"),
        ):
            with patch.object(advisor, "post", return_value=json.dumps(ans)) as post:
                with self.assertRaisesRegex(ValueError, "invalid response"):
                    advisor.advise(ctxt, True, rules, view["preview_sha256"])
                self.assertEqual(post.call_count, 2)

    def test_transport(self):
        calls = []

        class MockModel(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, self.headers.get("Authorization"), body))
                if self.path == "/redirect":
                    self.send_response(307)
                    self.send_header("Location", "/v1/chat/completions")
                    self.end_headers()
                    return
                answer = json.dumps(
                    dict(analysis="review only", evidence=["E1"], next_checks=["check ICL"])
                )
                message = dict(content="bad" if len(calls) == 1 else "```json\n" + answer + "\n```")
                payload = json.dumps(dict(choices=[dict(message=message)])).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        with HTTPServer(("127.0.0.1", 0), MockModel) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = "http://127.0.0.1:" + str(server.server_port)
            try:
                with patch.dict(
                    os.environ,
                    DFT_API_URL=base + "/v1/chat/completions",
                    DFT_API_MODEL="local-llm",
                    DFT_API_KEY="local-test",
                ):
                    ctxt = advisor.pack("SSN")
                    rules = rules_for("model", ["question", "evidence.origin", "evidence.line",
                                                "evidence.text", "evidence.title"])
                    view = advisor.advise(ctxt, rules=rules)
                    result = advisor.advise(ctxt, True, rules, view["preview_sha256"])
                    self.assertEqual(result["attempts"], 2)
                    self.assertTrue(result["advisory_only"])
                    self.assertEqual(calls[0][:2], ("/v1/chat/completions", "Bearer local-test"))
                    self.assertEqual(calls[0][2]["model"], "local-llm")
                    self.assertEqual(calls[0][2], json.loads(view["requests"][0]))
                    self.assertEqual(calls[1][2], json.loads(view["requests"][1]))
                    os.environ["DFT_API_URL"] = base + "/redirect"
                    rules = rules_for("model", ["evidence.line"])
                    view = advisor.advise(ctxt, rules=rules)
                    with self.assertRaisesRegex(ValueError, "307"):
                        advisor.advise(ctxt, True, rules, view["preview_sha256"])
                    self.assertEqual(len(calls), 3)
            finally:
                server.shutdown()
                thread.join()

    def test_mcp(self):
        def req(i, method, **params):
            return dict(id=i, jsonrpc="2.0", method=method, params=params)

        calls = [
            req(1, "initialize", protocolVersion="2025-06-18"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            req(2, "tools/list"),
            req(3, "tools/call", name="dft_stage", arguments={"stage": "ctrl.insert"}),
            req(4, "tools/call", name="run", arguments={"stage": "fir.insert"}),
            req(5, "tools/call", name="dft_debug", arguments={"path": "/etc/passwd"}),
            req(6, "tools/call", name="dft_debug", arguments={}),
            req(7, "tools/call", name="dft_lookup", arguments={"query": "check_design_rules"}),
            req(8, "tools/call", name="dft_lookup", arguments={"query": "drc-playbook"}),
        ]
        log = self.root / "test.log"
        log.write_text("Error: proprietary_instance\n")
        output = io.StringIO()
        rules = rules_for("mcp", ["dft_stage.order", "dft_debug.log_status",
                                  "dft_lookup.hits.line", "dft_lookup.hits.text",
                                  "dft_lookup.hits.id", "dft_lookup.knowledge_gap"], "filter_fabric")
        serve(*profile("ssn", samples.design(self, "ssn")), log=log, rules=rules, stdin=io.StringIO("\n".join(map(json.dumps, calls))), stdout=output)
        self.assertNotIn("proprietary_instance", output.getvalue())
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(results), 8)
        self.assertEqual(len(results[1]["result"]["tools"]), 6)
        self.assertIn("ctrl.mbist", results[2]["result"]["content"][0]["text"])
        for reply in results[3:5]:
            self.assertEqual(reply["error"]["code"], -32602)
        self.assertIn("FAIL", results[5]["result"]["content"][0]["text"])
        self.assertIn("542", results[6]["result"]["content"][0]["text"])
        lookup_result = json.loads(results[6]["result"]["content"][0]["text"])
        self.assertFalse(lookup_result["knowledge_gap"])
        card_result = json.loads(results[7]["result"]["content"][0]["text"])
        self.assertIn("id", card_result["hits"][0])

        miss = req(9, "tools/call", name="dft_lookup", arguments={"query": "qzv-987654321"})
        out = io.StringIO()
        serve(*profile("ssn", samples.design(self, "ssn")), log=log, rules=rules,
              stdin=io.StringIO("\n".join(map(json.dumps, [dict(jsonrpc="2.0", method="initialize", id=1),
                  dict(jsonrpc="2.0", method="notifications/initialized"), miss]))), stdout=out)
        miss_result = [json.loads(line) for line in out.getvalue().splitlines()][-1]
        self.assertTrue(json.loads(miss_result["result"]["content"][0]["text"])["knowledge_gap"])


if __name__ == "__main__":
    unittest.main()
