import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.checks import acceptance, evidence


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Acceptance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.common = dict(run_id="r", stage_id="sim", attempt=1, token="t", plan_sha256="a"*64)

    def result(self, key):
        root = self.root / key
        case = root / "case"
        case.mkdir(parents=True)
        (case / "run").write_text("script")
        (case / "a.v").write_text("bench")
        (case / "a.v.cfg").write_text("a.v.0.vec")
        vec = case / "a.v.0.vec"
        vec.write_text("original")
        (case / "db").write_text("upstream")
        (case / "transcript").write_text({
            "chain-ok": "# Simulated 3 chain test patterns\n# Simulated 4 scan patterns\n# Number of miscompares = 0",
            "chain-only": "# Simulated 3 chain test patterns\n# Number of miscompares = 0",
            "chain-empty": "# Simulated 0 chain test patterns\n# Simulated 4 scan patterns\n# Number of miscompares = 0",
            "unfinished": "Starting 2 simulations\n# Number of miscompares = 0",
            "no-summary": "started", "miscompare": "# Number of miscompares = 1"
        }.get(key, "# Number of miscompares = 0"))
        log = root / "tool.log"
        log.write_text("// command: set_current_design core\n// command: set_current_mode stuck\n"
                       "// Warning: There was 1 C27 violation (potential glitches on set/reset).\n"
                       "// command: exit\n")
        receipt = dict(self.common, schema=1, signal=None, native_exit=139 if key.startswith("lc139") else 0,
                       log_sha256=sha(log), finished_at=int(log.stat().st_mtime)+1)
        writes = ["a.v", "a.v.cfg", "a.v.0.vec", "transcript"]
        manifest = dict(self.common, schema=1, started_ns=1, upstream={"gen": "b"*64},
                        inputs={"db": sha(case / "db")}, files={p: sha(case / p) for p in writes})
        checks = dict(benches=["a.v"], vector_format="cfg", transcripts=["transcript"], sims=1,
                      mode="wrong" if key == "wrong-mode" else "stuck", design="core",
                      fail_on_rules=["C27"] if key == "blocking-C27" else [], sampled=key == "sampled")
        if key.startswith("chain-"):
            checks["chain_transcript"] = "transcript"
        if key == "stale-only":
            manifest["started_ns"] = log.stat().st_mtime_ns+1
        if key == "wrong-token":
            receipt["token"] = "foreign"
        if key == "omitted":
            del manifest["files"]["a.v.0.vec"]
        if key == "bool-exit":
            receipt["native_exit"] = False
        ((self.root if key == "other-exit" else root) / "receipt.json").write_text(json.dumps(receipt))
        path = root / "manifest.json"
        path.write_text(json.dumps(manifest))
        stage = dict(self.common, id="sim", needs=["gen"], upstream={"gen": "b"*64},
                     inputs=manifest["inputs"], tool="questa", checks=checks, script="run",
                     script_sha256=sha(case / "run"), writes=writes, job_state="finished",
                     rule_version=1, receipt=receipt, manifest_sha256=sha(path))
        if key in ("tampered", "forged"):
            vec.write_text("replacement")
            manifest["files"]["a.v.0.vec"] = sha(vec)
            if key == "forged":
                path.write_text(json.dumps(manifest))
        if key == "bad-script":
            (case / "run").write_text("replacement")
        if key == "wrong-upstream":
            stage["upstream"]["gen"] = "c"*64
        if key == "no-checker":
            del stage["rule_version"]
        if key == "queued":
            stage["job_state"] = "queued"
        if key == "upstream-failed":
            stage["job_state"] = "blocked"
        if key == "lc139-no-manifest":
            path.unlink()
        if key == "lc139-no-copy":
            (root / "receipt.json").unlink()
        if key == "missing-checks":
            stage["checks"] = {}
        if key == "symlink":
            vec.unlink()
            vec.symlink_to(case / "db")
        if key == "tampered-input":
            (case / "db").write_text("changed")
        if key == "tampered-log":
            log.write_text("changed")
        if key == "no-format":
            del checks["vector_format"]
        if key == "corrupt":
            path.write_text("{")
        if key == "truncated":
            path.write_bytes(b"")
        if key == "deleted-field":
            del manifest["files"]
            path.write_text(json.dumps(manifest))
        if key == "ungated":
            stage.update(task="simulation", tool="tessent", checks=dict(design="core"))
        proof = evidence.collect(root, stage)
        self.stage, self.proof = stage, proof
        if key == "changed-checks":
            checks["mode"] = "different"
        return acceptance.decide(stage, proof)

    def test_requested_serial_chain_must_also_run_scan(self):
        self.assertEqual(self.result("chain-ok")["status"], "PASS")
        for key in ("chain-only", "chain-empty", "chain-unobserved"):
            with self.subTest(key=key):
                self.assertEqual(self.result(key)["status"], "INCOMPLETE")

    def test_ungated_simulation(self):
        self.assertEqual(self.result("ungated")["status"], "INCOMPLETE")

    def test_owner_counts_verified_questa_transcripts(self):
        from dft_agent.core.records import sha as stamp
        from dft_agent.owner.delivery import _check
        from dft_agent.owner.evidence import _native

        decision = self.result("one-bench")
        self.assertEqual(decision["status"], "PASS")
        row = dict(
            self.proof["facts"],
            **decision,
            id="sim",
            attempt=1,
            manifest_sha256=self.stage["manifest_sha256"],
            transcripts=self.proof["transcripts"],
            upstream=self.stage["upstream"],
        )
        plan = dict(
            stages=[dict(self.stage, stage_sha256=stamp("stage"))],
            input_manifest={},
            project_scope=dict(unmatched=[], goals=[], blockers=[]),
        )
        req = dict(
            stage="sim",
            kind="run",
            inputs=[],
            criteria=dict(simulations=1),
            scope=dict(object="core"),
            stage_sha256=stamp("stage"),
        )
        src = dict(kind="native", run_id="r")
        cache = {stamp(src): (plan, dict(stages=[row], attempts=[row]))}

        def observed():
            return _check(req, next(_native(self.root, src, {}, req, cache)))

        self.assertEqual(observed()["status"], "PASS")
        self.assertEqual(observed()["measurements"]["simulations"], 1)
        row["transcripts"]["extra"] = row["transcripts"].pop("transcript")
        self.assertNotEqual(observed()["status"], "PASS")

    def test_lost_records_and_changed_inputs(self):
        for key in ("lc139-no-manifest", "lc139-no-copy", "tampered-input", "tampered-log"):
            self.assertEqual(self.result(key)["status"], "FAIL", key)
        for key in ("symlink", "changed-checks", "missing-checks"):
            self.assertEqual(self.result(key)["status"], "INCOMPLETE", key)


    def test_invalid_proof(self):
        for key in ("corrupt", "truncated", "deleted-field", "unfinished", "no-format"):
            with self.subTest(key=key):
                expected = "INCOMPLETE" if key in ("unfinished", "no-format") else "FAIL"
                self.assertEqual(self.result(key)["status"], expected)

    def test_decision_priority(self):
        for key in ("lc139-with-db", "miscompare", "tampered", "wrong-mode", "blocking-C27",
                    "forged", "bad-script", "wrong-upstream"):
            self.assertEqual(self.result(key)["status"], "FAIL", key)
        for key in ("other-exit", "no-checker", "no-summary", "stale-only", "omitted",
                    "wrong-token", "bool-exit"):
            self.assertEqual(self.result(key)["status"], "INCOMPLETE", key)
        self.assertEqual(self.result("one-bench")["status"], "PASS")
        self.assertIn("sampled", self.result("sampled")["risks"])
        self.assertIsNone(self.result("queued")["status"])
        self.assertEqual(self.result("upstream-failed")["status"], "BLOCKED")
