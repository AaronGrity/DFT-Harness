import json
import os
import tempfile
import unittest
from pathlib import Path

from dft_agent.cli import main as agent
from dft_agent.core import resources
from dft_agent.project import stack as dft
from dft_agent.project.profiles import fingerprint
from dft_agent.runs.history import _check_dependencies, read_run
from dft_agent.runs.summary import summarize

from tests import samples


def save(path, data):
    path.write_text(json.dumps(data))


LOG = "// command: set_current_design core\n// command: exit\n"


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run_dir = self.root / "saved"
        self.case = self.run_dir / "case"
        self.case.mkdir(parents=True)
        self.script = self.case / "run.do"
        self.script.write_text("set_current_design core\n")
        self.sha = resources.digest(self.script)

    def project(self):
        config = dict(name="fixture", root=".", stages=[
            dict(id="a", needs=[], script="run.do", design="core", tool="dofile", outputs=["db"])])
        save(self.run_dir / "profile.json", config)
        log = self.run_dir / "a.log"
        log.write_text(LOG)
        (self.run_dir / "a.exit").write_text("0")
        (self.case / "db").write_text("data")
        old = dict(id="a", start_ns=1, sha256=self.sha, log_sha256=resources.digest(log),
                   artifacts=dict(db=resources.digest(self.case / "db")), status="PASS", exit=0)
        save(self.run_dir / "project-state.json", dict(profile=fingerprint(config),
             inputs={"run.do": self.sha}, results=dict(a=old)))

    def test_snapshot(self):
        self.project()
        def tree():
            return {p: resources.digest(p) for p in self.run_dir.rglob("*") if p.is_file()}
        before = tree()
        absolute = read_run(self.run_dir)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        Path("run.do").write_text("new")
        self.assertEqual(absolute, read_run(Path("saved")))
        self.assertEqual(absolute["revision"], "unknown")
        self.assertTrue(absolute["complete"])
        cmd = ["ask", "--run-dir", "saved", "--stage", "a", "why?"]
        ask = agent.run(agent.parser().parse_args(cmd))
        self.assertEqual(json.loads(ask["messages"][1]["content"])["evidence"]["E1"]["script_sha256"], self.sha)
        with self.assertRaises(ValueError):
            agent.run(agent.parser().parse_args(cmd + ["--log", "run.do"]))
        self.assertEqual(before, tree())
        (self.case / "db").write_text("changed")
        self.assertEqual(read_run(self.run_dir)["differences"][0]["status"], "FAIL")

    def test_unsafe_and_missing_profile(self):
        self.project()
        (self.run_dir / "profile.json").unlink()
        self.assertFalse(read_run(self.run_dir)["complete"])
        outside = self.root / "source"
        self.script.rename(outside)
        self.script.symlink_to(outside)
        with self.assertRaises(ValueError):
            read_run(self.run_dir)

    def test_stack_and_archive(self):
        pkg = self.case / dft.PKG
        stage = dft.stack_flow()[0]
        for p in dft.outputs(pkg, stage):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("data")
        script = pkg / "RUNME01_test"
        script.write_text("historical")
        log = self.run_dir / "stage01.log"
        log.write_text(LOG.replace("core", stage["design"]) +
                       "unscheduled 0 queued 0 running 0 pass 2 fail 0\n")
        (self.run_dir / "stage01.exit").write_text("0")
        artifacts = {str(p.relative_to(pkg)): resources.digest(p) for p in dft.outputs(pkg, stage)}
        old = dict(id="01", status="PASS", exit=0, sha256=resources.digest(script),
                   log_sha256=resources.digest(log), artifacts=artifacts)
        state = self.run_dir / "state.json"
        save(state, dict(profile=resources.digest(dft.FLOW_FILE), inputs={}, start=1, stages=[old]))
        result = read_run(self.run_dir)
        self.assertEqual((result["passed"], result["complete"]), (1, False))
        self.assertTrue(result["request"]["complete"])
        state.unlink()
        log.rename(self.run_dir / "stage01.stdout.log")
        self.assertEqual(read_run(self.run_dir)["passed"], 1)
        (self.run_dir / "stage01.exit").unlink()
        self.assertEqual(read_run(self.run_dir)["stages"][0]["status"], "INCOMPLETE")

    def publish(self, exits=(139, 0), **goal):
        plan = self.run_dir / "plan.json"
        stage = dict(id="sim", script="run.do", script_sha256=self.sha, tool="tessent",
                     reads=[], writes=["test.v", "test.v.0.vec"], needs=[],
                     checks=dict(design="core", benches=["test.v"], vector_format="single"))
        save(plan, dict(schema=1, run_id="r", stages=[stage], goals=[
            dict(id="route", stage="sim", configuration="cfg", link="L", **goal)]))
        digest = resources.digest(plan)
        records = []
        for n, code in enumerate(exits, 1):
            common = dict(schema=1, run_id="r", plan_sha256=digest, stage_id="sim", attempt=n, token="t")
            attempt = self.run_dir / "attempts" / "sim" / f"{n}-t"
            (attempt / "case").mkdir(parents=True)
            (attempt / "case/run.do").write_bytes(self.script.read_bytes())
            log = attempt / "tool.log"
            log.write_text(LOG)
            receipt = dict(common, native_exit=code, signal=None,
                           finished_at=int(log.stat().st_mtime)+1, log_sha256=resources.digest(log))
            save(attempt / "receipt.json", receipt)
            files = {}
            for name in stage["writes"]:
                path = attempt / "case" / name
                path.write_text("test data")
                files[name] = resources.digest(path)
            save(attempt / "manifest.json", dict(common, started_ns=1, files=files, inputs={}, upstream={}))
            records.append(dict(common, id="sim", job_state="finished", rule_version=1,
                                receipt=receipt, manifest_sha256=resources.digest(attempt / "manifest.json"),
                                status="FAIL" if code else "PASS"))
        published = self.run_dir / "published.json"
        save(published, dict(schema=1, run_id="r", plan_sha256=digest, job_state="finished", stages=records))
        return plan, published, digest, records, log

    def test_archive_cannot_certify_a_changed_live_script(self):
        from dft_agent.inspection.scene import project_scene

        self.project()
        (self.root / "run.do").write_text("set_current_design core\n# version 2\n")
        s = project_scene(str(self.run_dir / "profile.json"), self.root, self.run_dir)
        self.assertFalse(s["counts"]["full_flow"])
        self.assertEqual(s["counts"]["passed"], 0)
        self.assertEqual(s["archive"]["passed"], 1)
        self.assertEqual(s["archive"]["script_mismatches"], ["a"])
        self.assertIsNone(s["project_scope_sha256"])
        self.assertNotEqual(s["stages"][0]["state"], "PASS")
        self.assertIn("脚本", str(s["facts"]))

    def test_lost_native_failure_cannot_be_healed_by_a_pass(self):
        from unittest.mock import patch

        from tests.owner.test_delivery import digest, evaluate, item, record, sample

        # First pass had a tool error despite an exit value of zero.
        plan, pub, stamp, rows, _ = self.publish((0, 0))
        attempt = self.run_dir / "attempts/sim/1-t"
        log = attempt / "tool.log"
        log.write_text(LOG + "// Error: rejected design\n")
        rows[0]["status"] = "FAIL"
        rows[0]["receipt"].update(log_sha256=resources.digest(log), finished_at=int(log.stat().st_mtime) + 1)
        save(attempt / "receipt.json", rows[0]["receipt"])
        save(pub, dict(schema=1, run_id="r", plan_sha256=stamp, job_state="finished", stages=rows))
        frozen = json.loads(plan.read_bytes())
        frozen.update(input_manifest={}, project_scope=dict(unmatched=[], goals=[], blockers=[]))
        frozen["stages"][0]["stage_sha256"] = digest("sim")
        b = sample(
            item(stage="sim", scope={"object": "core"}, inputs=[], criteria={}, stage_sha256=digest("sim"))
        )
        b["origin"] = "field"
        rec = record(b)
        rec["source"] = dict(kind="native", run_id="r", plan_sha256=stamp, published_sha256=resources.digest(pub))

        def check():
            verified = read_run(self.run_dir)
            with patch("dft_agent.owner.evidence._checked_run", return_value=(frozen, verified)):
                return evaluate(b)["items"][0]

        self.assertEqual(check()["state"], "FAIL")
        log.unlink()
        self.assertEqual(read_run(self.run_dir)["attempts"][0]["status"], "INCOMPLETE")
        after = check()
        self.assertEqual(after["state"], "FAIL")
        self.assertEqual(after["attempts"][0]["recorded_status"], "FAIL")
        self.assertEqual(after["attempts"][0]["raw_status"], "INCOMPLETE")
        self.assertFalse(after["attempts"][0]["closed"])

    def test_archive_version_change_invalidates_downstream_only(self):
        from dft_agent.inspection.scene import project_scene

        self.project()
        state = json.loads((self.run_dir / "project-state.json").read_bytes())
        model = json.loads((self.run_dir / "profile.json").read_bytes())
        for sid, needs in (("b", ["a"]), ("c", ["b"]), ("d", [])):
            script, db = sid + ".do", sid + ".db"
            (self.root / script).write_bytes(self.script.read_bytes())
            (self.case / script).write_bytes(self.script.read_bytes())
            (self.case / db).write_bytes((self.case / "db").read_bytes())
            (self.run_dir / (sid + ".log")).write_text(LOG)
            (self.run_dir / (sid + ".exit")).write_text("0")
            model["stages"].append(dict(model["stages"][0], id=sid, script=script, needs=needs, outputs=[db]))
            state["inputs"][script] = self.sha
            state["results"][sid] = dict(
                state["results"]["a"], id=sid, artifacts={db: resources.digest(self.case / db)}
            )
        profile = self.run_dir / "profile.json"
        save(profile, model)
        save(self.run_dir / "project-state.json", dict(state, profile=fingerprint(model)))
        (self.root / "run.do").write_text("set_current_design core\n# rebuilt\n")
        view = project_scene(str(profile), self.root, self.run_dir)
        self.assertEqual(view["archive"], dict(passed=4, script_mismatches=["a"]))
        self.assertEqual(view["counts"]["passed"], 1)
        self.assertEqual([s["id"] for s in view["stages"] if s["state"] == "PASS"], ["d"])

    def test_old_logic_goal_without_simulation_evidence(self):
        self.publish((0,), kind="logic")
        result = read_run(self.run_dir)
        self.assertFalse(result["complete"])
        self.assertEqual(result["differences"][0]["status"], "INCOMPLETE")

    def test_stale_after_blocked(self):
        _, published, digest, records, _ = self.publish((0, 139))
        blocked = dict(id="sim", job_state="blocked", status="BLOCKED")
        save(published, dict(schema=1, run_id="r", plan_sha256=digest, job_state="finished",
                             stages=[records[1], blocked, records[0]]))
        with self.assertRaisesRegex(ValueError, "unordered"):
            read_run(self.run_dir)

    def test_vector_provenance(self):
        *_, log = self.publish((0,))
        self.assertEqual(read_run(self.run_dir)["vector_hash_origin"], "generation")
        for filename in ("manifest.json", "case/test.v.0.vec"):
            with self.subTest(filename=filename):
                path = log.parent / filename
                original = path.read_bytes()
                path.unlink()
                result = read_run(self.run_dir)
                path.write_bytes(original)
                self.assertNotEqual(result.get("vector_hash_origin"), "generation")
                self.assertNotEqual(result["stages"][0].get("vector_hash_origin"), "generation")

    def test_published(self):
        plan, published, digest, records, log = self.publish()
        result = read_run(self.run_dir)
        self.assertTrue(result["complete"])
        self.assertEqual([r["status"] for r in result["attempts"]], ["FAIL", "PASS"])
        save(published, dict(schema=1, run_id="r", plan_sha256=digest, job_state="uncertain", stages=records))
        uncertain = read_run(self.run_dir)
        self.assertFalse(uncertain["complete"])
        self.assertFalse(uncertain["request"]["complete"])
        self.assertFalse(uncertain["configurations"]["cfg"]["complete"])
        self.assertNotEqual(uncertain["goals"][0]["status"], "PASS")
        self.assertNotEqual(uncertain["links"][0]["status"], "PASS")
        self.assertEqual(uncertain["attempts"][-1]["status"], "PASS")
        save(published, dict(schema=1, run_id="r", plan_sha256=digest, job_state="finished", stages=records))
        log.write_text("tampered")
        self.assertFalse(read_run(self.run_dir)["complete"])
        plan.write_text(plan.read_text() + " ")
        with self.assertRaises(ValueError):
            read_run(self.run_dir)

    def test_current_lineage(self):
        stages = dict(a=dict(needs=[]), b=dict(needs=["a"]), c=dict(needs=["b"]))
        for parent in (None, dict(status="FAIL"), dict(status="PASS", manifest_sha256="new")):
            latest = dict(b=dict(status="PASS", upstream=dict(a="old") if parent else {},
                                 manifest_sha256="b"),
                          c=dict(status="PASS", upstream=dict(b="b")))
            if parent:
                latest["a"] = parent
            _check_dependencies(latest, stages)
            self.assertEqual(latest["b"]["status"], "INCOMPLETE")
            self.assertEqual(latest["c"]["status"], "INCOMPLETE")

    def test_scope(self):
        goal = dict(id="wire", stage="a", configuration="pkg", link="L", direction="out",
                    stimulus="x", observation="y", path="p", pattern_source="core")
        plan = dict(schema=1, requested=["a"], stages=[dict(id="a"), dict(id="b")], goals=[goal])
        result = summarize(plan, [dict(id="a", status="PASS", coverage_pct=dict(total=91, relevant=97))])
        self.assertTrue(result["request"]["complete"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["links"][0]["stimulus"], "x")
        self.assertEqual(result["coverage"]["a"], dict(total=91, relevant=97))
        self.assertEqual(result["missing"], ["b"])
        goal["access"] = dict(reachable=False, missing=["visibility"])
        blocked = summarize(plan, [dict(id="a", status="PASS"), dict(id="b", status="PASS")])
        self.assertFalse(blocked["complete"])
        self.assertFalse(blocked["request"]["complete"])
        self.assertFalse(blocked["configurations"]["pkg"]["complete"])

    def test_archive_retry(self):
        pkg = self.case / dft.PKG
        script = pkg / "RUNME12_fixture"
        script.parent.mkdir(parents=True)
        script.write_text("trial")
        for p in dft.outputs(pkg, dft.stack_flow()[-1]):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("output")
        (self.run_dir / "stage12-retry.stdout.log").write_text(
            LOG.replace("core", "tower") + "unscheduled 0 queued 0 running 0 pass 12 fail 0\n")
        prior = self.run_dir / "stage12-attempts/previous"
        prior.mkdir(parents=True)
        (prior / "stage12.stdout.log").write_text("timeout")
        (prior / "stage12.exit").write_text("124")
        data = dict(stages=[dict(stage=12, script_sha256=resources.digest(script), exit=None,
                                 **{"pass": False})])
        save(self.run_dir / "stage-verification.json", data)
        result = read_run(self.run_dir)
        last = result["stages"][-1]
        self.assertEqual((last["exit"], last["simulations"], last["status"]),
                         (None, [[0, 0, 0, 12, 0]], "INCOMPLETE"))
        self.assertEqual(result["attempts"][0]["exit"], 124)
        script.write_text("changed")
        self.assertEqual(read_run(self.run_dir)["stages"][-1]["status"], "FAIL")
