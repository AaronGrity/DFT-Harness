"""Only local shell fixtures, an isolated debug control root and a private pair."""
import hashlib
import json
import os
import pty
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from dft_agent.checks import freeze
from dft_agent.core import resources
from dft_agent.project import profiles as projects
from dft_agent.project import stack as dft

BINARY = resources.HOME.parent / "supervisor/target/debug/dft-supervisor"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LocalPilot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.control = self.base / "control"
        self.control.mkdir(mode=0o700)
        self.root = self.base / "project"
        self.root.mkdir()
        self.env = dict(PATH="/usr/bin:/bin", DFT_TEST_CONTROL=str(self.control))
        self.engine = self.base / "dft-supervisor"
        self.app = self.base / "dft.pyz"
        shutil.copyfile(BINARY, self.engine)
        self.engine.chmod(0o700)
        self.engine.with_suffix(".sha256").write_text(sha(self.engine) + "  dft-supervisor\n")
        self.engine.with_suffix(".sha256").chmod(0o600)
        self.trace = self.base / "trace"
        self.gate = self.base / "release"
        self.cli = [sys.executable, "-I", "-B", str(self.app)]
        subprocess.run([sys.executable, "-B", resources.HOME / "build.py", "--out", self.app],
                       check=True, stdout=subprocess.DEVNULL)
        self.run_dir = self.control / "runs/run1"

    def invoke(self, *args, rc=0):
        p = subprocess.run([*self.cli, *args], env=self.env, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, rc, (p.stderr, p.stdout))
        return json.loads(p.stdout) if p.stdout else None

    def freeze_plan(self, stages, run="run1", seconds=20, total=45, context=None):
        scripts, rows = {}, []
        for sid, needs, action in stages:
            path = self.root / (sid + ".sh")
            path.write_text(f"""#!/bin/sh
# fixture
: <<'END'
set_current_design core
END
echo start-{sid} >> {self.trace}
{action}
echo built > {sid}.v
echo '// command: set_current_design core'
{("echo '// command: set_current_mode stuck'" if context and context.get("mode") == "stuck" else "")}
echo '// command: exit'
echo end-{sid} >> {self.trace}
""")
            scripts[path.name] = sha(path)
            rows.append(dict(context or {}, id=sid, needs=needs, design="core", script=path.name,
                             reads=[dep + ".v" for dep in needs], outputs=[sid + ".v"]))
        project = dict(name="pilot", root=str(self.root), stages=rows)
        baseline = dict(schema=1, revision="one", root=str(self.root),
                        checker_sha256=sha(self.app), scripts=scripts)
        limits = dict(queue_seconds=0, run_seconds=seconds, total_seconds=total, concurrency=1,
                      max_attempts=2, candidate_retries=1, license_features=["scan"])
        tool = Path("/bin/sh").resolve()
        policy = dict(schema=1, project_id="pilot", host=socket.gethostname(),
                      stages=[s["id"] for s in rows], allowed_changes=[], limits=limits,
                      tools=dict(tessent=dict(path=str(tool), sha256=sha(tool))))
        site = dict(schema=1, host=policy["host"], compute=True, isolated_account=True,
                    private_storage=True, principal=f"uid:{os.getuid()}", limits=limits,
                    tools=policy["tools"], allowed_changes=[])
        for name, value in [("project", project), ("baseline", baseline), ("policy", policy)]:
            p = self.control / name
            p.write_bytes(freeze.compact(value))
            if name != "project":
                site[name + "_sha256"] = sha(p)
        p = self.control / "site.json"
        p.write_bytes(freeze.compact(site))
        p.chmod(0o600)
        out = self.base / run
        self.invoke("plan", "-p", self.control / "project", "--stage", rows[-1]["id"],
                    "--baseline", self.control / "baseline", "--policy", self.control / "policy",
                    "--run-id", run, "--out", out)
        return out

    def approve(self, path):
        pid, fd = pty.fork()
        if not pid:
            os.execve(sys.executable, [*self.cli, "approve", "--plan", str(path)], self.env)
        os.write(fd, f"{int(time.time())+3600}\nAPPROVE {path.name}\n".encode())
        data = b""
        try:
            while True:
                row = os.read(fd, 4096)
                if not row:
                    break
                data += row
        except OSError:
            pass
        finally:
            os.close(fd)
        self.assertEqual(os.waitpid(pid, 0)[1], 0, data)

    def launch(self, plan):
        p = subprocess.Popen([*self.cli, "run", "--plan", plan], env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def cleanup():
            self.gate.touch()
            if p.poll() is None:
                p.kill()
            p.communicate(timeout=5)
        self.addCleanup(cleanup)
        for _ in range(500):
            if self.trace.exists():
                return p
            if p.poll() is not None:
                self.fail(p.communicate())
            time.sleep(.01)
        self.fail("no launch")

    def slow(self):
        return [("one", [], f"while ! test -f {self.gate}; do sleep .02; done")]


@unittest.skipUnless(BINARY.exists(), "build the debug supervisor first")
class Supervision(LocalPilot):
    def test_preserve_instance_context_for_delivery(self):
        context = dict(instance="top/a", path="bus", definition="ip", mode="stuck")
        plan = self.freeze_plan([("one", [], ":")], context=context)
        stage = json.loads(plan.read_bytes())["stages"][0]
        self.assertEqual(stage["context"], dict(context, design="core"))
        self.approve(plan)
        self.assertTrue(self.invoke("run", "--plan", plan)["complete"])

    def test_serial_and_fail_closed(self):
        path = self.freeze_plan([("fir.dc", [], "echo crash; exit 139"), ("ctrl.insert", [], ":"),
                                 ("fir.scan", ["fir.dc", "ctrl.insert"], ":")])
        self.invoke("run", "--plan", path, rc=1)
        self.assertFalse(self.trace.exists())
        self.approve(path)
        result = self.invoke("run", "--plan", path, self.run_dir, rc=1)
        self.assertEqual({r["id"]: r["status"] for r in result["stages"]},
                         {"fir.dc": "FAIL", "ctrl.insert": "PASS", "fir.scan": "BLOCKED"})
        self.assertEqual(self.trace.read_text().splitlines(), ["start-fir.dc", "start-ctrl.insert", "end-ctrl.insert"])
        self.assertFalse(self.invoke("verify", self.run_dir, rc=1)["differences"])

    def test_denied(self):
        plan = self.freeze_plan([("one", [], ":")])
        self.approve(plan)
        self.invoke("run", "--plan", plan, self.root, rc=1)
        site = self.control / "site.json"
        raw = site.read_bytes()
        site.write_bytes(freeze.compact(dict(json.loads(raw), host="wrong-queue")))
        self.invoke("run", "--plan", plan, rc=1)
        site.write_bytes(raw)
        grant = self.control / "run1.grant.json"
        grant.write_bytes(freeze.compact(dict(json.loads(grant.read_bytes()), expires_at=1)))
        self.invoke("run", "--plan", plan, rc=1)
        self.invoke("run", "-p", self.control / "project", "--stage", "one", self.root, rc=2)
        self.engine.unlink()
        self.invoke("run", "--plan", plan, rc=1)
        self.assertFalse(self.trace.exists())
        self.assertFalse(hasattr(dft, "drive") or hasattr(dft, "execute"))
        with self.assertRaises(ValueError):
            projects.dispatch(None, None, {}, self.root, "one")

    def test_recover_once(self):
        path = self.freeze_plan(self.slow() + [("two", ["one"], "test -s one.v || exit 5")])
        self.approve(path)
        p = self.launch(path)
        self.assertEqual(self.invoke("status", "run1")["job_state"], "running")
        p.kill()
        p.communicate(timeout=5)
        path.unlink()
        self.gate.touch()
        self.assertTrue(self.invoke("resume", self.run_dir)["complete"])
        self.assertTrue(self.invoke("verify", self.run_dir)["complete"])
        self.assertTrue(self.invoke("verify", "run1")["complete"])
        self.invoke("cancel", "run1", rc=1)
        self.assertTrue(self.invoke("status", "run1")["complete"])
        (self.run_dir / "published.json").unlink()
        self.assertTrue(self.invoke("resume", "run1")["complete"])
        self.assertEqual(self.trace.read_text().splitlines(), ["start-one", "end-one", "start-two", "end-two"])
        output = next(self.run_dir.glob("attempts/one/*/case/one.v"))
        output.write_text("changed")
        self.assertFalse(self.invoke("verify", self.run_dir, rc=1)["complete"])
        self.invoke("resume", "run1", rc=1)
        self.assertEqual(len(self.trace.read_text().splitlines()), 4)

    def test_cancel_and_busy(self):
        plan = self.freeze_plan(self.slow())
        self.approve(plan)
        other = self.freeze_plan(self.slow(), "other")
        self.approve(other)
        p = self.launch(plan)
        self.invoke("run", "--plan", other, rc=2)
        self.invoke("cancel", "run1")
        p.communicate(timeout=6)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.trace.read_text().splitlines(), ["start-one"])
        self.assertFalse(self.invoke("status", "run1")["complete"])
        stopped = {p: sha(p) for p in self.run_dir.glob("attempts/one/*/*") if p.is_file()}
        time.sleep(.1)
        self.assertEqual(stopped, {p: sha(p) for p in self.run_dir.glob("attempts/one/*/*") if p.is_file()})

    def test_stopped_output_changed_before_resume(self):
        plan = self.freeze_plan(self.slow())
        self.approve(plan)
        p = self.launch(plan)
        p.kill()
        p.communicate(timeout=5)
        self.gate.touch()
        for _ in range(500):
            if list(self.run_dir.glob("attempts/one/*/completion.json")):
                break
            time.sleep(.01)
        else:
            self.fail("missing completion")
        output = next(self.run_dir.glob("attempts/one/*/case/one.v"))
        stamp = output.stat().st_mtime_ns
        output.write_text("replacement")
        os.utime(output, ns=(stamp, stamp))
        self.assertFalse(self.invoke("resume", "run1", rc=1)["complete"])
        self.assertEqual(self.trace.read_text().splitlines(), ["start-one", "end-one"])

    def orphan(self, seconds, total):
        plan = self.freeze_plan([("one", [], "trap '' TERM; sleep 3")],
                                seconds=seconds, total=total)
        self.approve(plan)
        p = self.launch(plan)
        p.kill()
        p.communicate(timeout=5)
        time.sleep(3.3)  # No resume until after the delayed write.
        self.assertEqual(self.trace.read_text().splitlines(), ["start-one"])
        self.assertTrue(list(self.run_dir.glob("*.timeout")))
        result = self.invoke("resume", "run1", rc=1)
        self.assertEqual(result["job_state"], "cancelled")
        self.assertEqual(result["stages"][0]["receipt"]["signal"], 9)
        self.assertIn("budget timeout", result["stages"][0]["reasons"])

    def test_controller_loss_run_deadline(self):
        self.orphan(1, 45)

    def test_controller_loss_total_deadline(self):
        self.orphan(20, 1)

    def test_timely_completion_late_resume(self):
        plan = self.freeze_plan(self.slow(), seconds=1)
        self.approve(plan)
        p = self.launch(plan)
        p.kill()
        p.communicate(timeout=5)
        self.gate.touch()
        time.sleep(1.2)
        result = self.invoke("resume", "run1")
        self.assertTrue(result["complete"])
        self.assertLess(result["stages"][0]["elapsed_ms"], 1000)
        self.assertEqual(self.trace.read_text().splitlines(), ["start-one", "end-one"])

    def test_status_rejects_forged_rows(self):
        plan = self.freeze_plan([("one", [], "exit 139")])
        self.approve(plan)
        self.invoke("run", "--plan", plan, rc=1)
        path = self.run_dir / "published.json"
        original = path.read_bytes()
        self.assertEqual(self.invoke("status", "run1")["stages"][0]["status"], "FAIL")
        for key, value in [("token", "a"*64), ("status", "PASS"), ("receipt", {}), ("id", "other")]:
            with self.subTest(key=key):
                altered = json.loads(original)
                altered["stages"][0][key] = value
                path.write_bytes(freeze.compact(altered))
                self.invoke("status", "run1", rc=1)
        self.assertEqual(self.invoke("resume", "run1", rc=1)["stages"][0]["status"], "FAIL")

    def test_expired_stage_budget(self):
        plan = self.freeze_plan(self.slow() + [("top", ["one"], ":")], seconds=1)
        self.approve(plan)
        result = self.invoke("run", "--plan", plan, rc=1)
        self.assertEqual(result["job_state"], "cancelled")
        self.assertEqual(self.trace.read_text().splitlines(), ["start-one"])
        self.assertFalse(self.invoke("resume", "run1", rc=1)["complete"])

    def test_checker_died(self):
        # Pin this deliberately broken checker as the approved package.
        with zipfile.ZipFile(self.app) as z:
            modules = {k: z.read(k) for k in z.namelist()}
        worker = "dft_agent/checks/worker.py"
        self.assertIn(worker, modules)
        modules[worker] = b"raise SystemExit(77)"
        with zipfile.ZipFile(self.app, "w") as z:
            for name, data in modules.items():
                z.writestr(name, data)
        # Confirm the injection actually hits this zipapp's --worker entry.
        probe = subprocess.run([*self.cli, "--worker"], env=self.env, input=b"{}", capture_output=True, timeout=15)
        self.assertEqual(probe.returncode, 77, probe.stderr)
        path = self.freeze_plan([("one", [], ":")])
        self.approve(path)
        row = self.invoke("run", "--plan", path, rc=2)["stages"][0]
        self.assertEqual(row["status"], "INCOMPLETE")


@unittest.skipUnless(BINARY.exists(), "build the debug supervisor first")
class MixedFlow(LocalPilot):
    """Temporary shell fixtures reproducing DC, Tessent and Questa log formats."""
    def project(self, simulation):
        ids = ["logic.synthesis", "logic.scan", "gate.verify", "logic.atpg", "logic.sim"]
        output = self.freeze_plan([(sid, [], ":") for sid in ids])
        output.unlink()
        project, baseline, policy, site = [freeze.load(self.control / name)
                                          for name in ("project", "baseline", "policy", "site.json")]
        base = freeze.load(resources.HOME / "examples/flat.json")
        config = self.root / "access.json"
        config.write_bytes(freeze.compact(dict(schema=1, paths=base["observations"]["paths"])))
        src = dict(schema=1, reviewed=True, ancestors=[], version="1")
        base.update(name="pilot", root=str(self.root), input="rtl", synthetic=False,
                    sources=[dict(src, id="cpu_handoff"),
                             dict(src, id="access", path=config.name, sha256=sha(config))],
                    observations=dict(schema=1, declaration="cpu_handoff", source="access"),
                    stages=project["stages"])
        rows = base["stages"]
        rows[0].update(tool="dc", outputs=["db/one"])
        rows[1].update(reads=["db/one"])
        rows[-1].update(simulation)
        baseline["tsdb_roots"] = ["db"]
        for row in rows:
            row.setdefault("tool", "tessent")
            path = self.root / row["script"]
            text = "echo '// command: set_current_design core'\n"
            if row["tool"] == "dc":
                text = "mkdir -p db; echo 'Thank you...'\n"
            elif row["tool"] == "questa":
                text = "echo 'Finished'\necho '# Number of miscompares = 0' > transcript\n"
            else:
                if row["id"] == "logic.atpg":
                    text += ("echo '// command: set_current_mode internal_stuck'\n"
                             "echo '// command: import_scan_mode internal'\n"
                             "echo '// command: set_fault_type stuck_at'\n")
                text += "echo '// command: exit'\n"
            path.write_text(text + "echo built > " + row["outputs"][0] + "\n")
            baseline["scripts"][path.name] = sha(path)
        bash = Path("/bin/bash").resolve()
        site["tools"] = policy["tools"] = dict.fromkeys(
            ("dc", "tessent", "questa"), dict(path=str(bash), sha256=sha(bash)))
        for name, doc in (("project", base), ("baseline", baseline), ("policy", policy)):
            file = self.control / name
            file.write_bytes(freeze.compact(doc))
            if name != "project":
                site[name + "_sha256"] = sha(file)
        (self.control / "site.json").write_bytes(freeze.compact(site))
        self.args = ("plan", "-p", self.control / "project", "--stage", "logic.sim",
                     "--baseline", self.control / "baseline", "--policy", self.control / "policy",
                     "--run-id", "run1", "--out", output)
        return output

    def test_native_log_gates(self):
        path = self.project(dict(tool="questa", sims=1, transcripts=["transcript"],
                                 writes=["logic.sim.v", "transcript"]))
        plan = self.invoke(*self.args)
        self.approve(path)
        self.assertTrue(self.invoke("run", "--plan", path)["complete"])
        self.assertTrue(self.invoke("verify", "run1")["complete"])
        for row in plan["stages"]:
            if row["tool"] != "tessent":
                self.assertEqual(row["context"]["design"], "core")
                self.assertNotIn("design", row["checks"])
            self.assertEqual(row["context"]["scan_mode"], "internal")
            self.assertEqual("scan_mode" in row["checks"], row["id"] == "logic.atpg")
        self.assertEqual(plan["stages"][-1]["task"], "simulation")
        for stage in ("logic.synthesis", "logic.scan"):
            case = next(self.run_dir.glob(f"attempts/{stage}/*/case"))
            extra = case / "db" / "extra"
            for kind in ("file", "link"):
                with self.subTest(stage=stage, kind=kind):
                    if kind == "link":
                        extra.symlink_to("absent")
                    else:
                        extra.write_text("late")
                    try:
                        self.invoke("status", "run1", rc=1)
                        replay = self.invoke("verify", self.run_dir, rc=1)
                        self.assertFalse(replay["complete"])
                        self.assertIn("TSDB", str(replay["differences"]))
                    finally:
                        extra.unlink()
            self.assertTrue(self.invoke("verify", self.run_dir)["complete"])

    def test_empty_marker_documented_and_rejected(self):
        marker = self.root / "done"
        marker.touch()
        with self.assertRaisesRegex(ValueError, "unsafe source file"):
            freeze.input_digest(self.root, marker.name)
        self.assertIn("零字节标记文件", (resources.HOME / "QUICKSTART.md").read_text())

    def test_missing_simulation_gate(self):
        path = self.project(dict(tool="tessent"))
        self.invoke(*self.args, rc=1)
        self.assertFalse(path.exists())

    def test_transcript_must_be_a_frozen_output(self):
        path = self.project(dict(tool="questa", sims=1, transcripts=["absent"]))
        self.invoke(*self.args, rc=1)
        self.assertFalse(path.exists())

    def test_positive_simulation_required(self):
        path = self.project(dict(tool="tessent", sims=1))
        self.invoke(*self.args)
        self.approve(path)
        result = self.invoke("run", "--plan", path, rc=2)
        self.assertEqual([row["status"] for row in result["stages"]], ["PASS"] * 4 + ["INCOMPLETE"])
        self.assertIn("simulation counts", result["stages"][-1]["reasons"])

    def test_explicit_requirements(self):
        self.project(dict(tool="tessent", sims="reported", checks=dict(scan_mode="internal")))
        sim = self.invoke(*self.args)["stages"][-1]
        self.assertEqual(sim["checks"]["scan_mode"], "internal")
