"""Public flow entry points. Use only disposable trees and read-only project inputs."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from dft_agent.flow.spec import FILES

from tests.console.test_console import LAUNCH
from tests.flow.test_flow_tcl import FULL


class FlowCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "项目 1"
        self.root.mkdir()
        self.out = self.root / "review flow"
        self.profile = self.out / "dft.project.json"
        self.spec = self.root / "design.json"
        self.spec.write_text(json.dumps(FULL))
        for k in FILES:
            for path in FULL.get(k, []):
                target = self.root / path
                target.parent.mkdir(exist_ok=True)
                target.write_text("TEST_ONLY_DO_NOT_COPY_CONTENT\n")

    def invoke(self, *args, rc=0, cmd=None):
        p = subprocess.run(
            [*(cmd or [LAUNCH]), *args],
            cwd=self.root,
            text=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=25,
            env={**os.environ, "DISPLAY": "", "DFT_PYTHON": sys.executable},
        )
        self.assertEqual(p.returncode, rc, (p.stderr[:200], p.stdout[:250], args))
        self.assertNotIn("Traceback", p.stderr)
        return p.stderr if rc else p.stdout

    def build(self, *args, **kw):
        return json.loads(self.invoke("flow", "build", *args, "--out", self.out, "--format", "json", **kw))

    def test_architect_read_only_proposal_and_fresh_build(self):
        brief = "5M gates，8 个时钟域、120 个 SRAM、4 个复用核，需要 MBIST、Repair、EDT、OCC、IJTAG、SSN"
        query = ["--top", "nova", "--input", "rtl", "-q", brief]
        before = list(self.root.iterdir())
        text = self.invoke("architect", *query)
        self.assertIn("hierarchical", text)
        self.assertIn("120", text)
        self.assertIn("复用", text)
        plan = json.loads(self.invoke("flow", "plan", *query, "--format", "json"))
        self.assertEqual(before, list(self.root.iterdir()))
        self.assertEqual(plan["architecture"]["counts"]["gates"], 5000000)
        self.assertFalse(plan["executable"])
        built = self.build(*query)
        for key in ("architecture", "stages", "inputs", "blockers"):
            self.assertEqual(built[key], plan[key])
        self.assertTrue(built["blockers"])
        self.assertFalse(built["signoff_granted"])
        self.assertFalse(built["execution_authorized"])
        self.assertNotIn("FIR_", str(built))
        self.assertEqual(json.loads(self.invoke("plan", "-p", self.profile))["run"], [])
        self.assertIn("rtl.logic", self.invoke("--plain", "-p", self.profile, "--view", "stages"))
        self.assertTrue(self.profile.is_file())
        self.assertEqual(0o700, stat.S_IMODE(self.out.stat().st_mode))
        for expected in (
            "Makefile",
            "README.md",
            "config/design.json",
            "config/clocks.json",
            "config/architecture.json",
            "flow.json",
            "reports/architecture.md",
            "reports/flow.dot",
            "SHA256SUMS",
            "constraints",
            "debug",
            "tsdb",
            "logs",
            "results",
        ):
            self.assertTrue((self.out / expected).exists(), expected)
        for file in self.out.rglob("*"):
            if file.is_file():
                self.assertEqual(0o600, stat.S_IMODE(file.stat().st_mode), file)
                self.assertNotIn(brief, file.read_text())
                self.assertNotIn(str(self.root), file.read_text())
        self.assertNotIn("tessent -", (self.out / "Makefile").read_text().lower())

    def test_drafts_and_dependency_closure_reopen_and_verify(self):
        report = self.build("--spec", self.spec, "--stage", "sim.stuck")
        sid = [r["id"] for r in report["stages"]]
        self.assertNotIn("atpg.transition", sid)
        self.assertNotIn("signoff", sid)
        self.assertFalse(report["blockers"])
        self.assertFalse(report["executable"])
        self.assertEqual(report["origin"], "requirements")
        for s in report["stages"]:
            self.assertEqual(s["status"], "draft")
            self.assertTrue((self.out / s["script"]).is_file())
        entry = json.loads(self.invoke("plan", "-p", self.profile))
        self.assertEqual([r["id"] for r in entry["stages"]], sid)
        self.assertTrue(entry["draft_only"])
        self.assertFalse(entry["executable"])
        self.assertFalse(entry["run"])
        self.assertIn(
            "sim.stuck",
            self.invoke("--plain", "-p", self.profile, "--view", "stages", "--select", "sim.stuck"),
        )
        self.assertNotIn(
            "TEST_ONLY_DO_NOT_COPY_CONTENT",
            "".join(p.read_text() for p in self.out.rglob("*") if p.is_file()),
        )
        check = json.loads(self.invoke("flow", "check", self.out, "--root", self.root, "--format", "json"))
        self.assertTrue(check["intact"])
        self.assertGreater(check["verified_inputs"], 4)
        self.assertFalse(check["execution_authorized"])
        self.assertNotIn("TEST_ONLY", str(check))
        (self.root / "lib/standard.tcelllib").write_text("CHANGED\n")
        self.assertIn("输入", self.invoke("flow", "check", self.out, "--root", self.root, rc=1))

    def test_init_to_builder_and_source_drift(self):
        self.invoke("init", "--top", "x", "--input", "rtl", "--version", "r5", "--manufacture", "wafer")
        profile = self.root / "dft.project.json"
        before = profile.read_bytes()
        p = self.build(
            "-p",
            profile,
            "--features",
            "edt,occ",
            "--clock",
            "clk=2",
            "--lib",
            "missing.tcelllib",
            "--rtl",
            "rtl/stage.v",
            "--topology",
            "flat",
            "--level",
            "chip",
            "--release",
            "2026.1",
        )
        self.assertEqual(before, profile.read_bytes())
        self.assertEqual(p["name"], "x")
        self.assertEqual(p["stages"][0]["status"], "blocked")
        self.assertIn("libraries", p["blockers"]["rtl.drc"])
        self.assertEqual(json.loads((self.out / "config/clocks.json").read_text())["x"], {"clk": 2})
        script = self.out / p["stages"][0]["script"]
        self.assertIn("\nerror {", script.read_text())
        self.invoke("flow", "check", self.out, "--root", self.root)
        (self.root / "missing.tcelllib").write_text("present\n")
        self.invoke("flow", "check", self.out, "--root", self.root, rc=1)
        self.invoke("flow", "check", self.out)
        script.write_text("exit\n")
        self.invoke("flow", "check", self.out, rc=1)

    def test_does_not_overwrite_or_import_untrusted_lines(self):
        for opts in (
            ["--top", "bad;exit"],
            ["--top", "foo", "--rtl", "../escape"],
            ["--clock", "clk=1", "--clock", "clk=2"],
            ["--clock", "clk=nan"],
            ["--features", "edtt"],
            ["--stage", "no-such-stage"],
            ["--features", "ssn", "--features", "edt"],
        ):
            with self.subTest(args=opts):
                self.invoke("flow", "build", *opts, "--out", self.out, rc=1)
                self.assertFalse(self.out.exists())
        self.spec.write_text('{"top":"test","top":"untrusted"}')
        self.invoke("flow", "build", "--spec", self.spec, "--out", self.out, rc=1)
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        (self.out / "mine").write_text("existing")
        self.invoke("flow", "build", "--top", "chip", "--out", self.out, rc=1)
        self.assertEqual(["mine"], [f.name for f in self.out.iterdir()])
        self.assertEqual((self.out / "mine").read_text(), "existing")

    def test_existing_profile_preserves_scope_and_does_not_run_source(self):
        (self.root / "prior.do").write_text("set_current_design unit\nexec touch OWNED\n")
        profile = dict(
            name="prior",
            root=".",
            stages=[
                dict(id=s, tool="dofile", script="prior.do", needs=parents, require_drc=True, design="unit")
                for s, parents in (("prep", []), ("link", ["prep"]), ("unused", []))
            ],
        )
        self.spec.write_text(json.dumps(profile))
        doc = self.build("-p", self.spec, "--stage", "link")
        self.assertEqual(doc["origin"], "profile")
        self.assertEqual([s["id"] for s in doc["stages"]], ["prep", "link"])
        for stage in doc["stages"]:
            self.assertEqual(stage["status"], "reference")
            self.assertEqual(
                stage["reference"]["sha256"],
                hashlib.sha256((self.root / "prior.do").read_bytes()).hexdigest(),
            )
        self.assertFalse(list(self.out.rglob("*.do")))
        self.assertNotIn("exec touch", "".join(p.read_text() for p in self.out.rglob("*") if p.is_file()))
        self.assertFalse((self.root / "OWNED").exists())
        self.invoke("flow", "check", self.out, "--root", self.root)
        (self.root / "prior.do").write_text("new version\n")
        self.invoke("flow", "check", self.out, "--root", self.root, rc=1)
        plan = json.loads(self.invoke("plan", "-p", self.profile))
        self.assertEqual([s["id"] for s in plan["stages"]], ["prep", "link"])
        self.assertFalse(plan["executable"])
        self.assertEqual(plan["blockers"], {})
        self.assertTrue(any(k["field"] == "manufacture" for k in plan["missing_inputs"]))
        preview = self.invoke("--plain", "-p", self.profile, "--view", "stages")
        self.assertIn("原脚本引用", preview)
        self.assertIn("prior.do", preview)
        self.assertNotIn("exec touch", preview)

    def test_imported_stages_distinguish_insertion_verification_and_retargeting(self):
        (self.root / "prior.do").write_text("set_current_design unit\n")
        rows = [
            dict(id="blk.mbist"),
            dict(id="blk.bscan"),
            dict(id="blk.icl", sims="reported"),
            dict(id="pkg.retarget.blk.stuck", patterns=True, mode="rt_sa"),
            dict(id="pkg.retarget.blk.sim", tool="questa", sims=2),
            dict(id="a", task="retarget"),
            dict(id="b", task="verify", sims=16),
            dict(id="c", task="icl", sims=29),
            dict(id="d", task="writeback"),
            dict(id="e", task="verify"),
            dict(id="still.icl", task="scan"),
        ]
        for i, row in enumerate(rows):
            row.update(
                script="prior.do",
                design="unit",
                outputs=[row["id"] + ".out"],
                needs=[rows[i - 1]["id"]] if i else [],
            )
        self.spec.write_text(json.dumps(dict(name="prior", root=".", stages=rows)))
        doc = self.build("-p", self.spec)
        reopened = json.loads(self.invoke("plan", "-p", self.profile))
        expected = [
            "mbist",
            "boundary_scan",
            "icl_verify",
            "retarget",
            "retarget_sim",
            "retarget",
            "retarget_sim",
            "icl",
            "writeback",
            "verify",
            "scan",
        ]
        for flow in (doc, reopened):
            self.assertEqual([r["task"] for r in flow["stages"]], expected)
            self.assertEqual([r["needs"] for r in flow["stages"]], [r["needs"] for r in rows])
        self.assertIn("ICL 图样验证", doc["stages"][2]["title"])
        self.assertNotIn("存储器", doc["stages"][1]["verify"])
        self.assertIn("TSDB", doc["stages"][8]["title"])
        text = self.invoke("--plain", "-p", self.profile, "--select", "pkg.retarget.blk.stuck")
        self.assertIn("重定向", text)
        self.assertIn("rt_sa", text)

    def test_imported_atpg_scope_survives_reopen_without_inventing_insertion(self):
        base = Path(__file__).resolve().parents[2] / "examples"
        doc = self.build("-p", base / "chiplet.json", "--root", base)
        row = next(s for s in doc["stages"] if s["id"] == "logic.atpg")
        self.assertEqual(row["task"], "patterns")
        self.assertEqual(row["atpg_mode"], "internal_stuck")
        text = self.invoke("--plain", "-p", self.profile, "--select", "logic.atpg")
        for token in ("ATPG", "internal_stuck", "stuck_at", "pkg/cpu"):
            self.assertIn(token, text)
            self.assertIn(token, (self.out / "reports/architecture.md").read_text())
        self.assertNotIn("逻辑测试插入", text)

    def test_generated_mode_names_match_each_branch_in_review(self):
        doc = self.build("--spec", self.spec)
        by_id = {s["id"]: s for s in doc["stages"]}
        self.assertEqual(by_id["gate.verify"]["scan_mode"], FULL["scan_mode"])
        for fault, name in FULL["modes"].items():
            sid = "atpg." + fault
            self.assertEqual(by_id[sid]["atpg_mode"], name)
            self.assertEqual(by_id[sid]["scan_mode"], FULL["scan_mode"])
            text = self.invoke("--plain", "-p", self.profile, "--select", sid)
            for token in ("故障模型", "Scan 模式", "ATPG 模式", name, FULL["scan_mode"]):
                self.assertIn(token, text)
            self.assertNotIn(FULL["modes"]["stuck" if fault == "transition" else "transition"], text)
        self.assertNotIn("atpg_mode", by_id["rtl.logic"])

    def test_stage_view_and_target_scope(self):
        self.build("--spec", self.spec)
        text = self.invoke("--plain", "-p", self.profile, "--select", "rtl.logic")
        for snippet in ("流程草稿", "逻辑测试插入", "TSDB", "交付", "rtl.drc", "logic.verify", "tessent.do"):
            self.assertIn(snippet, text)
        self.assertNotIn("0/", text)
        blocked = self.invoke(
            "--plain", "-p", self.profile, "--view", "stages", "--select", "atpg.transition"
        )
        self.assertIn("捕获时序", blocked)
        self.assertIn("前置依赖", blocked)
        self.assertNotIn("已签核", blocked)
        target = json.loads(self.invoke("plan", "-p", self.profile, "--stage", "atpg.stuck"))
        self.assertNotIn("atpg.transition", [s["id"] for s in target["stages"]])
        self.assertIn("atpg.transition", target["full_flow"])
        self.assertFalse(target["run"])

    def test_symlink_unsafe_input_is_rejected_without_reading(self):
        (self.root / "secret.v").symlink_to("/etc/passwd")
        self.invoke("flow", "build", "--top", "soc", "--rtl", "secret.v", "--out", self.out, rc=1)
        self.assertFalse(self.out.exists())
        os.mkfifo(self.root / "pipe")
        self.invoke("flow", "build", "--top", "soc", "--rtl", "pipe", "--out", self.out, rc=1)
        self.assertFalse(self.out.exists())
        self.out.symlink_to(self.root / "elsewhere")
        self.invoke("flow", "build", "--top", "soc", "--out", self.out, rc=1)
        self.assertFalse((self.root / "elsewhere").exists())

    def test_reproducible_no_eda_default_and_unique_edit_cycle(self):
        self.build("--spec", self.spec)
        other = self.root / "another"
        self.invoke(
            "flow", "build", "--spec", self.out / "config/design.json", "--out", other, "--root", self.root
        )

        def snapshot(d):
            return {str(f.relative_to(d)): f.read_bytes() for f in d.rglob("*") if f.is_file()}

        self.assertEqual(snapshot(self.out), snapshot(other))
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=other, capture_output=True, check=True)
        if shutil.which("make"):
            before = snapshot(other)
            result = subprocess.run(
                ["make", "--no-print-directory"], cwd=other, capture_output=True, text=True, timeout=8
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("rtl.drc", result.stdout)
            self.assertEqual(before, snapshot(other))
        (other / "unexpected.tcl").write_text("exit")
        self.invoke("flow", "check", other, rc=1)

    def test_select_early_drc_does_not_open_downstream_files(self):
        spec = {**FULL, "edt": {**FULL["edt"], "scan_cells": 20000}, "budget": {"test_pins": 1}}
        self.spec.write_text(json.dumps(spec))
        plan = json.loads(self.invoke("flow", "plan", "--spec", self.spec, "--format", "json"))
        self.assertEqual(plan["stages"][0]["status"], "draft")
        self.assertEqual(set(plan["blockers"]["rtl.logic"]), {"edt.capacity", "budget.test_pins"})
        (self.root / "lib/ss.db").unlink()
        os.mkfifo(self.root / "lib/ss.db")
        doc = self.build("--spec", self.spec, "--stage", "rtl.drc")
        paths = sorted(FULL["rtl"] + FULL["libraries"])
        self.assertEqual([i["path"] for i in doc["inputs"]], paths)
        self.assertEqual(doc["stages"][0]["source_inputs"], paths)
        self.assertFalse(doc["blockers"])
        self.assertIn("edt.capacity", doc["architecture"]["risks"])
        self.invoke("flow", "check", self.out, "--root", self.root)
        self.invoke("flow", "plan", "--spec", self.spec, rc=1)

    def test_check_separates_missing_sources_from_verified(self):
        doc = self.build("--spec", self.spec, "--memory-lib", "not_relevant.tcd_memory", "--stage", "rtl.drc")
        self.assertNotIn("not_relevant.tcd_memory", str(doc["inputs"]))
        other = self.root / "missing"
        self.invoke("flow", "build", "--top", "chip", "--lib", "missing.tcl", "--out", other)
        check = json.loads(self.invoke("flow", "check", other, "--root", self.root, "--format", "json"))
        self.assertTrue(check["intact"])
        self.assertEqual((check["verified_inputs"], check["unresolved_inputs"]), (0, 1))
        self.assertIn("未就绪", self.invoke("flow", "check", other, "--root", self.root))

    def test_different_project_name_from_init_is_preserved(self):
        self.invoke(
            "init",
            "--top",
            "chip",
            "--name",
            "asic_a",
            "--input",
            "rtl",
            "--version",
            "r1",
            "--manufacture",
            "wafer",
        )
        doc = self.build("-p", self.root / "dft.project.json", "--features", "scan")
        self.assertEqual(doc["name"], "asic_a")
        self.assertEqual(doc["stages"][0]["design"], "chip")
        self.assertEqual(json.loads(self.profile.read_text())["name"], "asic_a")
        self.assertEqual(json.loads(self.profile.read_text())["top"], "chip")
        p = json.loads(
            self.invoke("architect", "--spec", self.out / "config/design.json", "--format", "json")
        )
        self.assertEqual(doc["stages"], p["stages"])
        self.assertEqual(p["name"], "asic_a")

    def test_draft_command_returns_the_checked_dofile_and_handles_site_review(self):
        doc = self.build("--spec", self.spec)
        script = self.out / doc["stages"][0]["script"]
        self.assertEqual(self.invoke("draft", "-p", self.profile, "--stage", "rtl.drc"), script.read_text())
        self.invoke("draft", "-p", self.profile, "--stage", "signoff", rc=1)
        self.invoke("draft", "-p", self.profile, "--stage", "rtl.drc", "--period-ns", "10", rc=1)
        script.write_text("dangerous\n")
        self.assertNotIn("dangerous", self.invoke("draft", "-p", self.profile, "--stage", "rtl.drc", rc=1))

    def test_source_tsdb_cannot_overlap_output_and_snapshot(self):
        for d in ("tsdb", "tsdb/chip.check.tsdb", "tsdb/chip.stuck.tsdb/folder"):
            self.spec.write_text(
                json.dumps(
                    {**FULL, "input": "scanned", "tsdb": d, "design_id": "gate", "netlist": ["rtl/stage.v"]}
                )
            )
            with self.subTest(tsdb=d):
                self.invoke("flow", "build", "--spec", self.spec, "--out", self.out, rc=1)
                self.assertFalse(self.out.exists())

    def test_transition_setup_is_scoped_hashed_and_never_interpreted(self):
        site = dict(capture_setup="site/setup.tcl", capture_analysis="site/capture.do")
        (self.root / "site").mkdir()
        for n in site.values():
            (self.root / n).write_text("exec touch UNREVIEWED\n")
        self.spec.write_text(json.dumps({**FULL, "site": site}))
        doc = self.build("--spec", self.spec)
        d = {s["id"]: s for s in doc["stages"]}
        self.assertEqual(d["atpg.transition"]["status"], "draft")
        for name in site.values():
            self.assertIn(name, d["atpg.transition"]["source_inputs"])
            self.assertNotIn(name, d["atpg.stuck"]["source_inputs"])
        t = self.invoke("draft", "-p", self.profile, "--stage", "atpg.transition")
        self.assertLess(t.index("source {site/setup.tcl}"), t.index("check_design_rules"))
        self.assertLess(t.index("set_fault_type transition"), t.index("source {site/capture.do}"))
        self.assertLess(t.index("source {site/capture.do}"), t.index("create_patterns"))
        self.assertNotIn("UNREVIEWED", t)
        self.assertFalse((self.root / "UNREVIEWED").exists())
        (self.root / site["capture_setup"]).unlink()
        self.invoke("flow", "check", self.out, "--root", self.root, rc=1)
        p = json.loads(self.invoke("architect", "--spec", self.spec, "--format", "json"))
        self.assertIn("site.capture_setup", p["blockers"]["atpg.transition"])
        self.assertNotIn("atpg.stuck", p["blockers"])

    def test_missing_specialized_site_methods_are_not_silently_ignored(self):
        obj = {
            **FULL,
            "features": ["boundary_scan", "mbist", "repair", "edt", "occ", "ssn"],
            "ssn": {"width": 8},
            "repair_mode": "soft",
            "memory_libraries": ["lib/ram.tcd_memory"],
            "signals": {k: k + "_p" for k in ("tdi", "tdo", "tck", "trst", "tms")},
        }
        (self.root / "lib/ram.tcd_memory").write_text("fixture")
        self.spec.write_text(json.dumps(obj))
        a = json.loads(self.invoke("architect", "--spec", self.spec, "--format", "json"))
        self.assertIn("pad_policy", a["blockers"]["rtl.drc"])
        self.assertIn("repair_map", a["blockers"]["rtl.access"])
        self.assertIn("ssn.datapath", a["blockers"]["rtl.logic"])
        obj["site"] = {k: "lib/" + k + ".tcl" for k in ("pad_setup", "repair_spec", "ssn_setup", "ssn_spec")}
        for n in obj["site"].values():
            (self.root / n).write_text("# site template only\n")
        self.spec.write_text(json.dumps(obj))
        doc = self.build("--spec", self.spec)
        self.assertNotIn("rtl.drc", doc["blockers"])
        self.assertNotIn("rtl.access", doc["blockers"])
        self.assertIn("repair.verify", doc["blockers"])
        self.assertIn("ssn.continuity", doc["blockers"])
        drc = self.invoke("draft", "-p", self.profile, "--stage", "rtl.drc")
        self.assertIn("source {lib/pad_setup.tcl}", drc)
        self.assertNotIn("source {lib/repair_spec.tcl}", drc)
        first = self.invoke("draft", "-p", self.profile, "--stage", "rtl.access")
        self.assertIn("source {lib/repair_spec.tcl}", first)
        second = self.invoke("draft", "-p", self.profile, "--stage", "rtl.logic")
        self.assertIn("source {lib/ssn_spec.tcl}", second)
        self.assertIn("source {lib/ssn_setup.tcl}", second)
        self.assertNotIn("ScanHost(1)", second)
        self.assertIn("error {", second)

    def test_draft_metadata_is_strict_even_without_opening_a_window(self):
        self.build("--spec", self.spec)
        data = json.loads(self.profile.read_text())
        for value in (
            {"status": "PASS"},
            {"status": "reference"},
            {"missing": ["untrusted path/file"]},
            {"features": ["not_in_catalog"]},
            {"directory": "../../private"},
            {"script": "readme.sh"},
        ):
            changed = json.loads(json.dumps(data))
            changed["stages"][0]["flow"].update(value)
            self.profile.write_text(json.dumps(changed))
            with self.subTest(value=value):
                self.invoke("plan", "-p", self.profile, rc=1)
                self.invoke("--plain", "-p", self.profile, rc=1)

    def test_scanned_cli_and_editable_skeleton(self):
        (self.root / "db").mkdir()
        doc = self.build(
            "--top",
            "dut",
            "--project-name",
            "product_a",
            "--input",
            "scanned",
            "--version",
            "v8",
            "--level",
            "chip",
            "--manufacture",
            "full",
            "--release",
            "2026.1",
            "--topology",
            "flat",
            "--lib",
            "lib/standard.tcelllib",
            "--tsdb",
            "db",
            "--netlist",
            "rtl/stage.v",
            "--design-id",
            "gate",
            "--scan-mode",
            "internal",
            "--faults",
            "stuck",
            "--mode",
            "stuck=core_sa",
            "--stage",
            "atpg.stuck",
        )
        self.assertFalse(doc["blockers"])
        self.assertEqual([s["id"] for s in doc["stages"]], ["gate.verify", "atpg.stuck"])
        self.assertEqual(doc["name"], "product_a")
        self.assertIn(
            "set_current_mode core_sa", self.invoke("draft", "-p", self.profile, "--stage", "atpg.stuck")
        )
        cfg = json.loads((self.out / "config/design.json").read_text())
        self.assertEqual(cfg["modes"], {"stuck": "core_sa"})
        self.assertIn("bench_tops", cfg)
        self.assertIn("site", cfg)
        a = self.invoke(
            "architect",
            "--spec",
            self.out / "config/design.json",
            "--mode",
            "transition=tr_mode",
            "--format",
            "json",
        )
        self.assertIn("gate.verify", a)
        self.invoke("architect", "--spec", self.out / "config/design.json", "--mode", "stuck=wrong", rc=1)
        self.invoke("architect", "--site", "typo=a.tcl", rc=1)

    def test_saved_brief_lists_editable_inputs_with_no_fictional_values(self):
        self.build("--input", "rtl", "-q", "EDT OCC MBIST SSN，4 个复用核")
        cfg = json.loads((self.out / "config/design.json").read_text())
        self.assertIsNone(cfg["top"])
        for key in (
            "libraries",
            "rtl",
            "blocks",
            "memory_libraries",
            "timing_libraries",
            "sdc",
            "simulation_libraries",
        ):
            self.assertEqual(cfg[key], [])
        for key in ("edt", "occ", "ssn", "clocks", "site", "signals"):
            self.assertEqual(cfg[key], {})
        for key in ("version", "manufacture", "topology", "release", "level"):
            self.assertIsNone(cfg[key])
        self.assertIn("config/bindings.json", (self.out / "README.md").read_text())
        self.assertIn("flow bind", (self.out / "README.md").read_text())
        self.assertIn("config/design.json", (self.out / "reports/architecture.md").read_text())

    def test_stage_action_points_to_the_engineering_check_for_the_selected_pass(self):
        from dft_agent.console.workspace import Source, Workspace

        self.build("--spec", self.spec)
        w = Workspace(Source(project=str(self.profile)))
        for sid, expected in (
            ("rtl.drc", "drc"),
            ("rtl.logic", "edt"),
            ("logic.verify", "simulation"),
            ("gate.verify", "scan"),
            ("atpg.transition", "atpg"),
            ("signoff", "handoff"),
        ):
            with self.subTest(sid=sid):
                w.go("stages", sid)
                self.assertEqual(w.current["primary"], expected)
                w.activate()
                self.assertEqual(w.view, "overview")
                self.assertEqual(w.current["primary"], expected)
                w.back()
                self.assertEqual(w.selected, sid)

    def test_every_json_example_in_the_guide_is_executable_as_a_plan(self):
        import re

        guide = (Path(__file__).resolve().parents[2] / "FLOW.md").read_text()
        examples = re.findall(r"```json\n(.*?)\n```", guide, re.S)
        self.assertEqual(len(examples), 2)
        for i, raw in enumerate(examples):
            self.spec.write_text(raw)
            result = json.loads(self.invoke("architect", "--spec", self.spec, "--format", "json"))
            if not i:
                self.assertEqual(
                    result["architecture"]["metrics"],
                    {
                        "min_chains": 96,
                        "min_longest_chain": 96,
                        "data_pins": 4,
                        "shift_lower_bound_ns": 1920000,
                    },
                )
            else:
                ids = [r["id"] for r in result["stages"]]
                self.assertEqual(ids.count("cpu_die.atpg.stuck"), 1)
                self.assertTrue({"retarget.cpu0.stuck", "retarget.cpu1.stuck", "d2d.data"} <= set(ids))
                self.assertNotIn("scan.insert", ids)
            self.assertFalse(result["execution_authorized"])
