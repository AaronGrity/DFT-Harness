"""A read-only audit of multiple independent stages must expose missing prerequisites."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from dft_agent.flow.draft import compile_design
from dft_agent.flow.publish import publish
from dft_agent.flow.report import bundle

from tests.console.test_console import cli
from tests.flow.test_flow_tcl import FULL


class Index(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.review = self.root / "review"
        self.index = self.root / "index.json"
        for key in ("rtl", "libraries", "sdc", "timing_libraries", "simulation_libraries"):
            for p in FULL[key]:
                file = self.root / p
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("source")
        plan, spec, scripts = compile_design(self.root, FULL, target="synthesis")
        pin = publish(self.review, bundle(plan, spec, scripts))
        self.jobs = {}
        self.config = dict(schema=1, manifest_sha256=pin, jobs=self.jobs)
        self.stages = {s["id"]: s for s in plan["stages"]}
        for sid, stage in self.stages.items():
            job = self.root / "jobs" / sid
            job.mkdir(parents=True)
            for name in stage["source_inputs"] + [stage["script"]]:
                dest = job / name
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile((self.review if name == stage["script"] else self.root) / name, dest)
            for db in stage["tsdb_reads"]:
                (job / db).mkdir(parents=True, exist_ok=True)
                for prev in self.stages.values():
                    for p in prev["write_artifacts"]:
                        if p.startswith(db + "/"):
                            (job / p).parent.mkdir(parents=True, exist_ok=True)
                            (job / p).write_text("artifact")
            if stage.get("tsdb_output"):
                (job / stage["tsdb_output"]).mkdir(parents=True, exist_ok=True)
            for p in stage["write_artifacts"] + stage["read_artifacts"]:
                (job / p).parent.mkdir(parents=True, exist_ok=True)
                (job / p).write_text("artifact")
            log = job / "native.log"
            if stage["task"] == "synthesis":
                log.write_text(
                    "Current design is 'chip'.\nwrite -format verilog -hierarchy -output results/chip_synthesized.vg\nThank you...\n"
                )
            else:
                verify = (
                    "Starting 1 simulation\nunscheduled 0 queued 0 running 0 pass 1 fail 0\n"
                    if stage["task"] == "access_sim"
                    else ""
                )
                log.write_text(
                    "//  Tessent Shell  2026.1\n//  command: set_current_design chip\n"
                    "//  command: check_design_rules\n" + verify + "//  command: exit\n"
                )
            log.with_suffix(".exit").write_text("0")
            self.jobs[sid] = dict(
                root="jobs/" + sid,
                log=f"jobs/{sid}/native.log",
                log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),
            )

    def cmd(self, *extra, rc=0, fmt="json"):
        self.index.write_text(json.dumps(self.config))
        return cli("flow", "audit", self.review, "--index", self.index, "--format", fmt, *extra, status=rc)

    def test_light_prompt_rechecks_all_audited_job_material(self):
        from dft_agent.console.prompt import Conversation
        from dft_agent.console.workspace import Source, Workspace

        self.index.write_text(json.dumps(self.config))
        src = Source(project=str(self.review / "dft.project.json"), index=self.index)
        job = self.root / "jobs" / "synthesis"
        for file in (
            job / "native.exit",
            job / "native.log",
            job / self.stages["synthesis"]["read_artifacts"][0],
            self.review / self.stages["synthesis"]["script"],
        ):
            with self.subTest(item=file.name):
                c = Conversation(Workspace(src, "synthesis"))
                c.start()
                self.assertIn("原生退出 0", " ".join(c.submit("看依据")))
                old = file.read_bytes()
                try:
                    file.write_text("139")
                    self.assertIn("变更", " ".join(c.submit("synthesis")))
                    self.assertNotIn("原生退出 0", " ".join(c.submit("看依据")))
                    if file.suffix == ".exit":
                        c.submit("刷新")
                        c.submit("synthesis")
                        self.assertIn("139", " ".join(c.submit("看依据")))
                finally:
                    file.write_bytes(old)
                    c.close()

    def test_verified_directories_include_empty_subfolders_and_all_names(self):
        from dft_agent.console.prompt import Conversation
        from dft_agent.console.workspace import Source, Workspace

        self.index.write_text(json.dumps(self.config))
        src = Source(project=str(self.review / "dft.project.json"), index=self.index)
        nested = next(folder for folder in (self.review / "scripts").iterdir() if folder.is_dir())
        for folder in (self.review, self.review / "reports", nested):
            with self.subTest(folder=folder.name):
                c = Conversation(Workspace(src, "synthesis", check_files=True))
                self.addCleanup(c.close)
                c.start()
                self.assertIn("原生退出 0", " ".join(c.submit("看依据")))
                extra = folder / "new-file"
                extra.write_text("undeclared")
                try:
                    self.assertIn("变更", " ".join(c.submit("返回")))
                    self.assertIn("刷新失败", " ".join(c.submit("刷新")))
                    self.assertNotIn("原生退出 0", " ".join(c.submit("看依据")))
                finally:
                    extra.unlink()
                c.submit("刷新")
                self.assertIn("原生退出 0", " ".join(c.submit("看依据")))
        empty = self.review / "debug"
        empty.rename(self.root / "old-debug")
        empty.mkdir()
        self.assertIn("变更", " ".join(c.submit("返回")))

    def test_unrelated_job_scratch_does_not_invalidate_an_index(self):
        from dft_agent.console.prompt import Conversation
        from dft_agent.console.workspace import Source, Workspace

        self.index.write_text(json.dumps(self.config))
        src = Source(project=str(self.review / "dft.project.json"), index=self.index)
        c = Conversation(Workspace(src, "synthesis", check_files=True))
        self.addCleanup(c.close)
        c.start()
        (self.root / "scratch.log").write_text("other job")
        (self.root / "jobs" / "synthesis" / "scratch").mkdir()
        db = next(
            (self.root / "jobs" / sid / row["tsdb_output"])
            for sid, row in self.stages.items()
            if row.get("tsdb_output")
        )
        (db / "unrelated.tmp").write_text("other DB data")
        self.assertIn("原生退出 0", " ".join(c.submit("看依据")))

    def test_review_names_sha_and_cross_job_copy(self):
        d = json.loads(self.cmd().stdout)
        self.assertFalse(d["signoff_granted"] or d["execution_authorized"] or d["site_verified"])
        self.assertEqual(d["status"], "REVIEW")
        self.assertGreaterEqual(d["compared_artifacts"], 2)
        self.assertEqual([r["stage"] for r in d["stages"]], list(self.stages))
        self.assertIn("未签核", self.cmd(fmt="text").stdout)
        copied = self.root / "jobs/synthesis" / self.stages["synthesis"]["read_artifacts"][0]
        copied.write_text("replacement")
        self.assertIn("upstream", self.cmd(rc=1).stdout)
        self.assertEqual(len(json.loads(self.cmd("--stage", "rtl.drc").stdout)["stages"]), 1)
        copied.write_text("artifact")
        self.jobs["rtl.drc"]["log_sha256"] = "a" * 64
        self.assertIn("log_sha256", self.cmd(rc=1).stdout)

    def test_missing_job_unrelated_paths_and_duplicate_log(self):
        item = self.jobs.pop("rtl.drc")
        self.assertEqual(json.loads(self.cmd(rc=2).stdout)["status"], "INCOMPLETE")
        self.jobs["rtl.drc"] = item
        for key, value in (
            ("log", self.jobs["synthesis"]["log"]),
            ("root", "../outside"),
            ("root", "badlink"),
            ("log", "/abs"),
            ("extra", True),
        ):
            with self.subTest(key=key, value=value):
                if value == "badlink":
                    (self.root / "badlink").symlink_to(self.root / "jobs/rtl.drc")
                self.jobs["rtl.drc"] = {**item, key: value}
                self.assertTrue(self.cmd(rc=1).stderr)
        self.jobs["rtl.drc"] = item
        self.assertTrue(self.cmd("--job-root", self.root, rc=1).stderr)
        self.config["manifest_sha256"] = "0" * 64
        self.assertTrue(self.cmd(rc=1).stderr)

    def test_create_snapshot_from_explicit_jobs_then_check_again(self):
        jobs = []
        for sid, row in self.jobs.items():
            jobs.extend(["--job", sid, row["root"], row["log"]])
        args = ["flow", "index", self.review, *jobs, "--out", self.index]
        self.assertIn("未签核", cli(*args).stdout)
        original = self.index.read_bytes()
        observed = json.loads(original)
        self.assertEqual(set(observed["jobs"]), set(self.jobs))
        self.assertEqual(observed["manifest_sha256"], self.config["manifest_sha256"])
        self.assertEqual(observed["jobs"]["rtl.drc"]["log_sha256"], self.jobs["rtl.drc"]["log_sha256"])
        stage = self.stages["synthesis"]
        net = stage["write_artifacts"][0]
        self.assertEqual(
            observed["jobs"]["synthesis"]["outputs"][net], hashlib.sha256(b"artifact").hexdigest()
        )
        self.assertTrue(cli(*args, status=1).stderr)
        self.assertEqual(self.index.read_bytes(), original)
        audit = ["flow", "audit", self.review, "--index", self.index]
        self.assertIn("待复核", cli(*audit).stdout)
        (self.root / "jobs/synthesis" / net).write_text("changed")
        self.assertIn("changed output", cli(*audit, status=1).stdout)

    def test_index_first_job_only_and_no_invalid_or_ambiguous_capture(self):
        args = ["flow", "index", self.review, "--out", self.index]
        first = ["--job", "rtl.drc", "jobs/rtl.drc", "jobs/rtl.drc/native.log"]
        for bad in (
            first + first,
            [*first[:2], "../bad", first[3]],
            first + ["--manifest-sha256", "0" * 64],
            ["--job", "bad", *first[2:]],
        ):
            self.assertTrue(cli(*args, *bad, status=1).stderr)
            self.assertFalse(self.index.exists())
        self.assertTrue(cli(*args[:-1], self.review / "unexpected.json", *first, status=1).stderr)
        self.assertFalse((self.review / "unexpected.json").exists())
        self.assertTrue(cli(*args, *first).stdout)
        audit = ["flow", "audit", self.review, "--index", self.index]
        self.assertIn("缺件", cli(*audit, status=2).stdout)
        self.assertIn("待复核", cli(*audit, "--stage", "rtl.drc").stdout)

    def test_timing_violation_stays_visible_away_from_synthesis(self):
        log = self.root / self.jobs["synthesis"]["log"]
        log.write_text(
            log.read_text().replace("Thank you...", "  slack (VIOLATED)       -1.22\nThank you...")
        )
        self.jobs["synthesis"]["log_sha256"] = hashlib.sha256(log.read_bytes()).hexdigest()
        self.index.write_text(json.dumps(self.config))
        txt = cli(
            "--plain", "-p", self.review / "dft.project.json", "--index", self.index, "--select", "rtl.drc"
        ).stdout
        self.assertIn("时序违例", txt)
        self.assertNotIn("0 项异常", txt)

    def test_index_is_explicit_local_overlay_in_native_and_terminal_views(self):
        from dft_agent.console.present import plain
        from dft_agent.console.workspace import Source, Workspace

        self.index.write_text(json.dumps(self.config))
        p = self.review / "dft.project.json"
        w = Workspace(Source(project=str(p), index=self.index), select="synthesis")
        d = plain(w)
        self.assertIn("本地作业", d)
        self.assertIn("原生退出 0", d)
        self.assertIn("未签核", d)
        self.assertNotIn("PASS", d)
        self.assertFalse(w.review()["signoff_granted"])
        self.assertNotIn("本地作业", plain(Workspace(Source(project=str(p)), select="synthesis")))
        self.assertIn(
            "原生退出 0", cli("--plain", "-p", p, "--index", self.index, "--select", "synthesis").stdout
        )
        self.assertTrue(cli("--plain", "--index", self.index, status=1).stderr)
        self.assertTrue(
            cli(
                "--plain",
                "-p",
                p,
                "--index",
                self.index,
                "--log",
                self.root / "jobs/synthesis/native.log",
                status=1,
            ).stderr
        )
        (self.root / "jobs/synthesis/native.exit").write_text("139")
        changed = w.refresh()
        self.assertTrue(w.stale)
        self.assertIn("不一致", plain(changed))
        self.assertIn("原生退出 139", plain(changed))
        self.assertNotEqual(changed.row()["state"], "PASS")
