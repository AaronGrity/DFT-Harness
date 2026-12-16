"""Real supervised trials using a temporary, explicitly approved data template."""
import json
import subprocess
import unittest

from dft_agent.advice import changes
from dft_agent.checks import freeze

from tests.runs.test_supervision import BINARY, LocalPilot, sha


@unittest.skipUnless(BINARY.exists(), "build the debug supervisor first")
class Changes(LocalPilot):
    def start(self, retries=1, failure="input_path", action=None, size=4):
        config = dict(schema=1, target="core", input_path="old.dat",
                      mode_mapping="old", chain_count=50)
        for name in ("old.dat", "new.dat"):
            (self.root / name).write_text("core".ljust(size) if name == "old.dat" else "core")
        (self.root / "trial.json").write_bytes(freeze.compact(config))
        if action is None:
            action = f"""grep -Eq 'new.dat|new_mode|:60' trial.json || echo 'Error: DFT_TEMPLATE {failure}'"""
        path = self.freeze_plan([("one", [], action), ("two", ["one"], "test -s one.v || exit 1")])
        project, baseline, policy, site = [
            json.loads((self.control / n).read_bytes()) for n in ("project", "baseline", "policy", "site.json")]
        project["stages"][0]["reads"] = ["trial.json", "new.dat", "old.dat"]
        baseline["trial"] = dict(template="fix", stage="one", file="trial.json", original=config,
                                 input_paths=["old.dat", "new.dat"], modes=["old", "new_mode"],
                                 chain_range=[40, 60])
        for obj in (policy, site):
            obj["allowed_changes"] = ["input_path", "mode_mapping", "chain_count"]
            obj["limits"]["candidate_retries"] = retries
        for name, obj in (("project", project), ("baseline", baseline), ("policy", policy)):
            file = self.control / name
            file.write_bytes(freeze.compact(obj))
            if name != "project":
                site[name + "_sha256"] = sha(file)
        (self.control / "site.json").write_bytes(freeze.compact(site))
        path.unlink()
        self.invoke("plan", "-p", self.control / "project", "--stage", "two",
                    "--baseline", self.control / "baseline", "--policy", self.control / "policy",
                    "--run-id", "run1", "--out", path)
        self.approve(path)
        self.original = self.hashes()
        self.first = self.invoke("run", "--plan", path, rc=1)
        self.assertEqual(self.first["stages"][0]["status"], "FAIL")
        self.file = self.base / "candidate"
        self.candidate = dict(schema=1, run_id="run1", stage_id="one", template="fix",
                              field=failure, value="new.dat")
        self.cmd = ["trial", "run1", "--candidate", self.file]

    def hashes(self):
        return {p.name: sha(p) for p in self.root.iterdir()}

    def deny(self, **changes):
        trace = self.trace.read_bytes()
        before = list(self.run_dir.glob("attempts/*/*"))
        self.file.write_bytes(freeze.compact(dict(self.candidate, **changes)))
        out = subprocess.run([self.engine, *self.cmd], env=self.env, capture_output=True, timeout=10)
        self.assertNotEqual(out.returncode, 0, changes)
        self.assertEqual(self.trace.read_bytes(), trace)
        self.assertEqual(list(self.run_dir.glob("attempts/*/*")), before)
        self.assertEqual(self.hashes(), self.original)

    def test_bounded_repair(self):
        self.start()
        advice = dict(schema=1, evidence={"E1": "fixture"},
                      suggestion=dict(evidence=["E1"], hypothesis="old path", recheck_targets=["E1"],
                                      candidate=dict(template="fix", field="input_path", value="new.dat")))
        data = self.base / "advice"
        data.write_bytes(freeze.compact(advice))
        proposal = self.invoke("propose", "--plan", self.base / "run1", "--advice", data)
        self.assertEqual(proposal, self.candidate)
        plan = freeze.load(self.base / "run1")
        bare = dict(advice["suggestion"], evidence=["E999"], recheck_targets=["E999"])
        data.write_bytes(freeze.compact(bare))
        self.assertEqual(self.invoke("propose", "--plan", self.base / "run1",
                                     "--advice", data)["status"], "DRAFT")
        self.assertEqual(changes.propose(advice["suggestion"], plan)["status"], "DRAFT")
        with self.assertRaisesRegex(ValueError, "citation"):
            changes.propose(dict(advice, suggestion=bare), plan)
        for field, value in (("chain_count", 61), ("mode_mapping", "foreign"), ("raw-tcl", "unknown")):
            advice["suggestion"]["candidate"].update(field=field, value=value)
            self.assertEqual(changes.propose(advice, plan)["status"], "DRAFT")
        self.file.write_bytes(freeze.compact(proposal))
        result = self.invoke(*self.cmd)
        self.assertEqual([r["status"] for r in result["stages"]], ["FAIL", "PASS", "PASS"])
        self.assertTrue(result["request"]["complete"])
        self.assertEqual(result["jobs"], 3)
        self.assertEqual(self.invoke("resume", "run1"), result)
        self.assertEqual(self.invoke("status", "run1"), result)
        for location in ("run1", self.run_dir):
            replay = self.invoke("verify", location)
            self.assertFalse(replay["differences"])
            self.assertEqual([r["status"] for r in replay["attempts"]], ["FAIL", "PASS", "PASS"])
            self.assertEqual(replay["attempts"][1]["patch"], result["stages"][1]["patch"])
            self.assertTrue(replay["attempts"][0]["evidence_ids"])
        self.deny()
        diff = self.invoke("export", "run1")
        self.assertEqual(diff["after"]["input_path"], "new.dat")
        self.assertEqual(diff["rechecked"], ["one", "two"])
        self.assertEqual(self.hashes(), self.original)
        (self.root / "old.dat").write_text("changed")
        self.assertEqual(self.invoke("export", "run1", rc=1)["status"], "BLOCKED")

    def test_denied(self):
        self.start()
        for field in ("clock", "reset", "isolation", "constraint", "ignore", "rtl", "mapping",
                      "fault-exclusion", "raw-tcl", "weaker-baseline"):
            self.deny(field=field)
        self.deny(field="mode_mapping", value="other-mode-target")
        self.deny(field="chain_count", value=61)
        self.deny(stage_id="two")
        self.deny(value="old.dat")
        self.deny(value="one.sh")
        self.deny(template="unknown")
        self.deny(extra=True)
        grant = self.control / "run1.grant.json"
        grant.write_bytes(freeze.compact(dict(json.loads(grant.read_bytes()), expires_at=1)))
        self.deny()

    def test_corrupt_first_attempt(self):
        self.start()
        self.file.write_bytes(freeze.compact(self.candidate))
        self.invoke(*self.cmd)
        old = next(self.run_dir.glob("attempts/one/1-*/tool.log"))
        old.write_text("changed")
        self.invoke("status", "run1", rc=1)
        self.assertEqual(self.invoke("export", "run1", rc=1)["status"], "BLOCKED")
        self.assertFalse(self.invoke("verify", self.run_dir, rc=2)["complete"])
        self.assertFalse(self.invoke("resume", "run1", rc=1)["complete"])

    def test_no_retries(self):
        self.start(retries=0)
        self.deny()

    def test_crash(self):
        self.start(action="exit 139")
        self.deny()

    def test_unknown(self):
        self.start(action="echo 'Error: unrelated'")
        self.deny()

    def test_no_progress(self):
        self.start(action="echo 'Error: DFT_TEMPLATE input_path'")
        self.file.write_bytes(freeze.compact(self.candidate))
        self.assertEqual(self.invoke(*self.cmd, rc=1)["jobs"], 2)
        self.deny()
        self.assertEqual(self.invoke("resume", "run1", rc=1)["jobs"], 2)
        self.assertEqual(self.invoke("export", "run1", rc=1)["status"], "BLOCKED")

    def test_chain(self):
        self.start(failure="chain_count")
        self.deny(value=61)
        self.file.write_bytes(freeze.compact(dict(self.candidate, value=60)))
        self.assertTrue(self.invoke(*self.cmd)["complete"])

    def test_mode(self):
        self.start(failure="mode_mapping")
        self.deny(value="other-mode-target")
        self.file.write_bytes(freeze.compact(dict(self.candidate, value="new_mode")))
        self.assertTrue(self.invoke(*self.cmd)["complete"])

    def alter_decision(self):
        token = self.first["stages"][0]["token"]
        decision = self.run_dir / (token + ".result")
        decision.write_bytes(freeze.compact(dict(freeze.load(decision), evidence_ids=["forged"])))

    def test_changed_before_trial(self):
        self.start()
        self.alter_decision()
        self.deny()

    def test_changed_before_resume(self):
        self.start()
        self.file.write_bytes(freeze.compact(self.candidate))
        self.invoke(*self.cmd)
        published = self.run_dir / "published.json"
        original = published.read_bytes()
        self.alter_decision()
        self.invoke("resume", "run1", rc=1)
        self.assertEqual(published.read_bytes(), original)
        self.assertEqual(self.invoke("export", "run1", rc=1)["status"], "BLOCKED")
        published.unlink()
        self.invoke("resume", "run1", rc=1)
        self.assertFalse(published.exists())

    def test_revoke_during_export(self):
        import ctypes
        import os
        import select
        self.start(size=2**21)
        self.file.write_bytes(freeze.compact(self.candidate))
        self.invoke(*self.cmd)
        # Source data is opened only at the final baseline check. Revoke
        # while the supervisor is hashing it, after the initial grant check.
        libc = ctypes.CDLL(None)
        fd = libc.inotify_init()
        self.assertGreaterEqual(fd, 0)
        self.addCleanup(os.close, fd)
        self.assertGreaterEqual(libc.inotify_add_watch(fd, os.fsencode(self.root / "old.dat"), 32), 0)
        with subprocess.Popen([self.engine, "export", "run1"], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            self.assertTrue(select.select([fd], [], [], 10)[0])
            (self.control / "site.json").rename(self.control / "revoked")
            output, _ = process.communicate(timeout=10)
        self.assertEqual(json.loads(output)["status"], "BLOCKED")
        self.assertEqual(process.returncode, 1)
