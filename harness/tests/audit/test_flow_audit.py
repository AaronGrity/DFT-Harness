"""An observation from one job must never masquerade as a supervisor decision."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from dft_agent.flow.draft import compile_design
from dft_agent.flow.publish import publish
from dft_agent.flow.report import bundle
from dft_agent.flow.spec import FILES

from tests.console.test_console import cli
from tests.flow.test_flow_tcl import FULL


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.review = self.root / "review"
        self.job = self.root / "job"
        self.job.mkdir()
        for key in FILES:
            for f in FULL.get(key, []):
                self.write(f)
        doc, spec, scripts = compile_design(self.job, FULL)
        self.pin = publish(self.review, bundle(doc, spec, scripts))
        self.stages = {s["id"]: s for s in doc["stages"]}
        self.log = self.root / "batch.log"
        self.log.with_suffix(".exit").write_text("0\n")
        self.log.write_text(
            "//  Tessent Shell  2026.1\n//  command: set_current_design chip\n"
            "//  command: check_design_rules\n//  command: exit\n"
        )

    def write(self, name, text="data"):
        p = self.job / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def stage(self, sid):
        self.sid = sid
        s = self.stages[sid]
        for db in s["tsdb_reads"]:
            (self.job / db).mkdir(parents=True, exist_ok=True)
            for prior in self.stages.values():
                for name in prior["write_artifacts"]:
                    if name.startswith(db + "/"):
                        self.write(name)
        for f in s["read_artifacts"]:
            self.write(f)
        dest = self.write(s["script"])
        shutil.copyfile(self.review / s["script"], dest)
        return dest

    def cmd(self, *extra, rc=0, fmt="json"):
        return cli(
            "flow",
            "audit",
            self.review,
            "--stage",
            self.sid,
            "--log",
            self.log,
            "--job-root",
            self.job,
            "--format",
            fmt,
            *extra,
            status=rc,
        )

    def report(self, *extra, rc=0):
        d = json.loads(self.cmd(*extra, rc=rc).stdout)
        self.assertFalse(d["signoff_granted"])
        self.assertFalse(d["execution_authorized"])
        self.assertFalse(d["site_verified"])
        self.assertNotIn("PASS", d["status"])
        return d

    def test_current_staged_bytes_and_native_exit(self):
        script = self.stage("rtl.drc")
        before = set(self.root.rglob("*"))
        d = self.report("--manifest-sha256", self.pin)
        self.assertEqual(d["status"], "REVIEW")
        self.assertTrue(d["manifest_pinned"])
        self.assertEqual(before, set(self.root.rglob("*")))
        self.assertIn("未签核", self.cmd(fmt="text").stdout)
        self.log.with_suffix(".exit").unlink()
        self.assertIn("exit", str(self.report(rc=2)["missing"]))
        self.log.with_suffix(".exit").write_text("139")
        self.assertEqual(self.report(rc=1)["status"], "FAIL")
        self.log.with_suffix(".exit").write_text("0")
        script.write_text("exit\n")
        self.assertIn("script", str(self.report(rc=1)["failed"]))

    def test_changed_source_and_missing_or_redirected_outputs(self):
        self.stage("scan.insert")
        self.log.write_text(
            self.log.read_text().replace(
                "//  command: exit", "Scan mode 'core_edt' has 100 scan chains:\n//  command: exit"
            )
        )
        netlist = self.stages[self.sid]["write_artifacts"][0]
        d = self.report(rc=2)
        self.assertIn(netlist, str(d["missing"]))
        f = self.write(netlist)
        self.assertEqual(self.report()["status"], "REVIEW")
        f.unlink()
        f.symlink_to(self.log)
        self.assertTrue(self.cmd(rc=1).stderr)
        f.unlink()
        self.write(netlist)
        self.write(FULL["libraries"][0], "other")
        self.assertIn("changed", str(self.report(rc=1)["failed"]))

    def test_never_promote_blank_or_mismatched_context(self):
        self.stage("rtl.drc")
        self.log.write_text(self.log.read_text().replace("design chip", "design other"))
        self.assertIn("design", str(self.report(rc=1)["failed"]))
        self.log.write_text("")
        self.assertEqual(self.report(rc=2)["status"], "INCOMPLETE")
        self.assertTrue(self.cmd("--manifest-sha256", "0" * 64, rc=1).stderr)
        self.sid = "signoff"
        self.assertTrue(self.cmd(rc=1).stderr)

    def test_version_and_dc_design_identity(self):
        self.stage("rtl.drc")
        self.log.write_text(self.log.read_text().split("\n", 1)[1])
        self.assertIn("Tessent", str(self.report(rc=2)["missing"]))
        self.stage("synthesis")
        s = self.stages[self.sid]
        for p in self.stages["rtl.logic"]["write_artifacts"] + s["write_artifacts"]:
            self.write(p)
        log = f"Current design is 'chip'.\nwrite -format verilog -hierarchy -output {s['write_artifacts'][0]}\nThank you...\n"
        self.log.write_text(log)
        self.assertEqual(self.report()["status"], "REVIEW")
        self.log.write_text(log.replace("'chip'", "'other'"))
        self.assertIn("design", str(self.report(rc=1)["failed"]))

    def prepare_benches(self, sid="sim.stuck"):
        self.stage(sid)
        self.log.write_text("# simulation job\n# Errors: 0, Warnings: 0\n")
        s = self.stages[self.sid]
        self.write(self.stages["scan.insert"]["write_artifacts"][0])
        if sid.startswith("atpg"):
            (self.job / s["tsdb_output"]).mkdir(exist_ok=True, parents=True)
        for index, kind in enumerate(("parallel", "serial")):
            bench = f"results/chip_stuck_{kind}.v"
            self.assertIn(bench, s["read_artifacts"] + s["write_artifacts"])
            top = FULL["bench_tops"]["stuck"][kind]
            header = f"// Scan operation : {kind.upper()}\n// Idstamp : 2026.1:aa:003:bb\n// Fault : STUCK\n"
            self.write(bench, header + f"module {top};\nendmodule\n")
            self.write(bench + ".cfg", Path(bench).name + ".0.vec 90 4\n")
            self.write(bench + ".0.vec", header + "data\n")
            self.write(bench + ".po.name")
            if kind == "parallel":
                self.write(bench + ".chain.name")
            if sid.startswith("sim."):
                lib = "work_chip_stuck_" + kind
                self.write(
                    s["write_artifacts"][index],
                    f"# vsim -L {lib} {lib}.{top} -onfinish stop\n# Loading {Path(bench).name}.0.vec\n"
                    f"# Simulated 3 scan patterns\n# Number of 0/1 compares = {15 + index}\n"
                    + (
                        "# Number of scan cell miscompares = 0\n# Number of scan chain compares = 42\n"
                        if not index
                        else ""
                    )
                    + "# Number of miscompares = 0\n# No error between simulated and expected patterns\n"
                    f"# ** Note: $finish    : {bench}(97)\n",
                )
        source = self.root / "atpg.log" if sid.startswith("sim.") else self.log
        source.write_text(
            "//  Tessent Shell  2026.1\n"
            "//  command: set_current_design chip\n//  command: set_current_mode edt_sa\n"
            "//  command: import_scan_mode core_edt -fast_capture_mode off\n"
            "//  command: check_design_rules\n//  command: set_fault_type stuck\n"
            " test_coverage 90%\n#test_patterns 3\n//  command: exit\n"
        )
        source.with_suffix(".exit").write_text("0")
        return s, ("--patterns-log", source)

    def indexed_prompt(self, sha=None):
        from dft_agent.console.prompt import Conversation
        from dft_agent.console.workspace import Source, Workspace

        row = {
            "root": "job",
            "log": self.log.name,
            "log_sha256": sha or hashlib.sha256(self.log.read_bytes()).hexdigest(),
        }
        index = self.root / "index.json"
        index.write_text(json.dumps({"schema": 1, "manifest_sha256": self.pin, "jobs": {self.sid: row}}))
        source = Source(project=str(self.review / "dft.project.json"), index=index)
        c = Conversation(Workspace(source, check_files=True))
        self.addCleanup(c.close)
        c.start()
        return c

    def coverage_fixture(self):
        self.prepare_benches("atpg.stuck")
        self.log.write_text(
            self.log.read_text().replace(
                " test_coverage 90%",
                (
                    "(total) (total relevant)\nFU (full) 120 111\n AU (atpg_untestable) 29 (24.17%) 20 (18.02%)\n"
                    "Fault Sub-classes\n AU (atpg_untestable)\n Unclassified 12 (10.00%) same (10.81%)\n"
                    "test_coverage 92.96% 94.21%\nfault_coverage 91.63% 93.00%"
                ),
            )
        )

    def test_unbound_job_details_never_appear_as_stage_measurements(self):
        from dft_agent.audit.metrics import render_index

        self.coverage_fixture()
        good = self.log.read_text()
        for before, after, reason in (
            ("fault_type stuck", "fault_type transition", "transition"),
            ("design chip", "design another", "another"),
            ("mode edt_sa", "mode edt_bad", "edt_bad"),
            ("mode core_edt", "mode another_scan", "another_scan"),
            ("", "", "log_sha256"),
        ):
            with self.subTest(reason=reason):
                self.log.write_text(good.replace(before, after))
                self.log.with_suffix(".exit").write_text("1")
                c = self.indexed_prompt(None if before else "a" * 64)
                record = c.board.local["jobs"][self.sid]
                self.assertEqual(record["status"], "FAIL")
                self.assertEqual(record["logs"]["job"]["fault_subclasses"]["AU"]["Unclassified"]["total"], 12)
                answer = " ".join(c.submit("Stuck-at 覆盖率"))
                self.assertIn("exit 1", answer)
                self.assertIn(reason, answer)
                indexed = dict(stages=[record], status="FAIL", compared_artifacts=0, excluded=[])
                for page in (
                    answer,
                    " ".join(c.submit("看依据")),
                    " ".join(c.submit("total")),
                    render_index(indexed),
                    str(c.board.scene["stages"]),
                ):
                    self.assertNotIn("92.96", page)
                    self.assertNotIn("94.21", page)
                    self.assertNotIn("未分类 AU", page)
                    self.assertNotIn("FC(", page)

    def test_named_design_mode_and_extra_stage_must_all_match(self):
        self.coverage_fixture()
        c = self.indexed_prompt()
        for query in (
            "设计 bad stuck 覆盖率", "裸片 other stuck 覆盖率", "设计名=other stuck 覆盖率",
            "design other stuck coverage", "design=chip design=other stuck coverage",
            "模式=bad stuck 覆盖率", "模式 bad stuck 覆盖率", "atpg_mode=core_edt stuck 覆盖率",
            "scan_mode=edt_sa stuck 覆盖率", "stage=9 stuck 覆盖率", "stage:9 stuck 覆盖率",
            "atpg.stuck unknown.atpg.stuck", "atpg.stuck other.sim.stuck", "atpg.stuck 设计 bad",
            "atpg.stuck other.rtl.drc", "job=unknown stuck 覆盖率", "设计=chip 模式=unknown atpg.stuck",
            "instance=9 stuck 覆盖率", "设计=chip$bad stuck 覆盖率",
        ):
            with self.subTest(query=query):
                for key in (query, "看依据", "relevant"):
                    answer = " ".join(c.submit(key))
                    self.assertNotIn("92.96%", answer)
                    self.assertNotIn("94.21%", answer)
                    self.assertNotIn("未分类 AU", answer)
        for query in (
            "设计 chip stuck 覆盖率", "模式 edt_sa stuck 覆盖率", "atpg.stuck 设计=chip",
            "scan_mode=core_edt atpg_mode=edt_sa stuck coverage", "stage=atpg.stuck",
        ):
            with self.subTest(query=query):
                page = " ".join(c.submit(query))
                self.assertTrue(page.startswith("atpg.stuck"), page)
                self.assertIn("92.96%", page)
                self.assertIn("94.21%", " ".join(c.submit("看依据")))

    def test_job_proof_has_same_denominator_and_original_lines(self):
        self.coverage_fixture()
        c = self.indexed_prompt()
        answer = " ".join(c.submit("Stuck-at 覆盖率"))
        for expected in ("chip", "atpg.stuck", "92.96%", "94.21%", "12 个未分类 AU"):
            self.assertIn(expected, answer)
        for key in ("relevant", "看依据", "返回", "1"):
            page = " ".join(c.submit(key))
            self.assertIn("94.21%", page)
            self.assertNotIn("92.96%", page)
            if key in ("看依据", "1"):
                self.assertIn("L13", page)
                self.assertIn("L14", page)
        self.assertIn("atpg.stuck", " ".join(c.submit("total")))

    def test_explicit_zero_denominator_is_not_a_measured_percentage(self):
        from dft_agent.audit.metrics import render_index

        self.coverage_fixture()
        self.log.write_text(self.log.read_text().replace("FU (full) 120 111", "FU (full) 120 0"))
        c = self.indexed_prompt()
        record = c.board.local["jobs"][self.sid]
        self.assertEqual(record["logs"]["job"]["coverage_pct"]["test_coverage"]["relevant"], 94.21)
        brief = " ".join(c.submit("stuck 覆盖率"))
        report = render_index(dict(stages=[record], status="REVIEW", compared_artifacts=0, excluded=[]))
        for text in (brief, report, str(c.board.scene["stages"])):
            self.assertIn("92.96%", text)
            self.assertIn("relevant 故障数为 0", text)
            self.assertNotIn("94.21%", text)
            self.assertNotIn("93.00%", text)
            self.assertNotIn("未分类 AU", text)
        for key in ("relevant", "看依据", "返回"):
            text = " ".join(c.submit(key))
            self.assertIn("relevant 故障数为 0", text)
            self.assertNotIn("%", text)
            if key == "看依据":
                self.assertIn("FU L", text)
        total = " ".join(c.submit("total"))
        self.assertIn("92.96%", total)
        self.assertNotIn("故障数为 0", total)

    def test_out_of_range_indexed_value_is_not_reported_in_stage_facts(self):
        self.coverage_fixture()
        self.log.write_text(self.log.read_text().replace("92.96%", "114.04%"))
        c = self.indexed_prompt()
        for text in (
            " ".join(c.submit("atpg.stuck")),
            " ".join(c.submit("看依据")),
            str(c.board.scene["stages"]),
        ):
            self.assertNotIn("114.04%", text)
            self.assertIn("超出", text)

    def test_two_transcripts_cfg_and_actual_pattern_count(self):
        s, args = self.prepare_benches()
        self.assertEqual(self.report(rc=2)["status"], "INCOMPLETE")
        result = self.report(*args)
        self.assertEqual(result["status"], "REVIEW")
        self.assertEqual(result["bench_tops"], FULL["bench_tops"])
        self.assertFalse(result["producer_files_compared"])
        source = self.root / "upstream"
        shutil.copytree(self.job, source)
        self.assertTrue(self.report(*args, "--patterns-root", source)["producer_files_compared"])
        (source / (s["read_artifacts"][0] + ".0.vec")).write_text("different")
        self.assertIn("upstream", str(self.report(*args, "--patterns-root", source, rc=1)["failed"]))
        log = self.job / s["write_artifacts"][0]
        original = log.read_text()
        log.write_text(original.replace("Simulated 3", "Simulated 1"))
        self.assertIn("pattern count", str(self.report(*args, rc=1)["failed"]))
        log.write_text(original.replace("tb_pa", "tb_se"))
        self.assertIn("top", str(self.report(*args, rc=1)["failed"]))
        log.write_text(original.split("# ** Note:")[0])
        self.assertIn("finish", str(self.report(*args, rc=2)["missing"]))
        log.write_text(original)
        (self.job / self.stages["scan.insert"]["write_artifacts"][0]).unlink()
        self.assertIn(".vg", str(self.report(*args, rc=2)["missing"]))
        self.write(s["read_artifacts"][0] + ".cfg", "../../accidental.vec 999\n")
        self.assertTrue(self.cmd(*args, rc=1).stderr)

    def test_scan_cell_and_port_counters_are_not_interchangeable(self):
        from dft_agent.audit.metrics import job_facts

        s, args = self.prepare_benches()
        path = self.job / s["write_artifacts"][0]
        clean = path.read_text()
        facts = " ".join(job_facts(self.report(*args)))
        self.assertIn("端口错配 0", facts)
        self.assertIn("扫描单元错配 0", facts)
        for absent in (
            "# Number of scan cell miscompares = 0\n",
            "# Number of scan chain compares = 42\n",
            "# Number of 0/1 compares = 15\n",
            "# Number of miscompares = 0\n",
        ):
            with self.subTest(absent=absent):
                path.write_text(clean.replace(absent, ""))
                self.assertIn("compare", str(self.report(*args, rc=2)["missing"]))
        path.write_text(clean.replace("scan chain compares = 42", "scan chain compares = 0"))
        self.assertIn("compare", str(self.report(*args, rc=2)["missing"]))
        path.write_text(clean.replace("scan cell miscompares = 0", "scan cell miscompares = 12"))
        self.assertIn("errors", str(self.report(*args, rc=1)["failed"]))
        path.write_text(clean.replace("3 scan patterns", "3 scan patterns out of 12"))
        self.assertIn("pattern count", str(self.report(*args, rc=2)["missing"]))

    def test_fast_capture_import_must_match_generated_fault_mode(self):
        self.prepare_benches("atpg.stuck")
        original = self.log.read_text()
        self.log.write_text(original.replace("-fast_capture_mode off", "-fast_capture_mode on"))
        self.assertIn("fast_capture", str(self.report(rc=1)["failed"]))
        self.log.write_text(original.replace("-fast_capture_mode off", ""))
        self.assertIn("fast_capture", str(self.report(rc=2)["missing"]))

    def test_bench_vector_and_mode_identity(self):
        s, _ = self.prepare_benches("atpg.stuck")
        self.assertEqual(self.report()["bench_tops"], FULL["bench_tops"])
        bench = self.job / s["write_artifacts"][1]
        vector = Path(str(bench) + ".0.vec")
        original = vector.read_text()
        vector.write_text(original.replace("2026.1:aa", "2026.1:ab"))
        self.assertIn("Idstamp", str(self.report(rc=1)["failed"]))
        vector.write_text(original.replace("STUCK", "TRANSITION"))
        self.assertIn("fault", str(self.report(rc=1)["failed"]))
        vector.write_text(original)
        bench.write_text(bench.read_text() + "module second;\nendmodule\n")
        self.assertIn("top", str(self.report(rc=2)["missing"]))

    def test_chain_serial_must_agree_with_saved_count(self):
        self.review = self.root / "chain"
        doc, spec, scripts = compile_design(self.job, dict(FULL, serial_chain_test=True))
        self.pin = publish(self.review, bundle(doc, spec, scripts))
        self.stages = {s["id"]: s for s in doc["stages"]}
        s, args = self.prepare_benches()
        source = args[1]
        source.write_text(
            source.read_text().replace(
                "//  command: exit", "//  Note: Number of chain test patterns saved = 32.\n//  command: exit"
            )
        )
        bench = self.job / s["read_artifacts"][1]
        bench.write_text("//   test_set_type = EDT_ALL_TEST\n" + bench.read_text())
        self.assertIn("chain", str(self.report(*args, rc=2)["missing"]))
        serial = self.job / s["write_artifacts"][1]
        text = serial.read_text().replace(
            "# Simulated 3 scan", "# Simulated 2 chain test patterns\n# Simulated 3 scan"
        )
        serial.write_text(text)
        self.assertIn("chain", str(self.report(*args, rc=1)["failed"]))
        serial.write_text(text.replace("2 chain test", "32 chain test"))
        result = self.report(*args)
        self.assertEqual(result["logs"][s["write_artifacts"][1]]["simulated_chain_patterns"], [32])
        summary = serial.read_text()
        quoted = summary.replace("-onfinish stop", '-onfinish stop "+CHAINTEST=1" "+STARTPAT=0"')
        numbered = "# Begin chain test\n" + "".join(f"# Simulated chain pattern {n}\n" for n in range(32))
        numbered += "# End chain test\n" + "".join(f"# Simulated pattern {n}\n" for n in range(3))
        observed = quoted.replace("# Simulated 32 chain test patterns\n", numbered)
        serial.write_text(observed)
        self.assertEqual(self.report(*args)["status"], "REVIEW")
        serial.write_text(observed.replace("Simulated pattern 1\n", "Simulated pattern 0\n"))
        self.assertIn("sequence", str(self.report(*args, rc=1)["failed"]))
