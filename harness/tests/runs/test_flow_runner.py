"""Synthetic dofile adapter, isolated debug supervisor and a real stdio client."""

import json
import os
import select
import socket
import subprocess
import time
import unittest

from dft_agent.core.records import compact
from tests.advice.test_host_setup import read_value
from tests.architecture.test_codex_setup import server
from tests.flow.test_prepare import design
from tests.runs.test_supervision import BINARY, LocalPilot, sha


@unittest.skipUnless(BINARY.exists(), "build the debug supervisor first")
class FlowRunner(LocalPilot):
    def job(self, extra="", version="2026.1", method=False, insertion=False, omit_export=False):
        self.review = self.base / "review"
        self.dest = self.base / "job"
        self.plan = self.base / "run1"
        self.policy = self.base / "policy"
        self.adapter = self.base / "site-tessent"
        self.target = "rtl.access" if insertion else "rtl.drc"
        self.adapter.write_text(f"""#!/bin/sh
set -eu
test "$#" = 3
test "$1" = "-shell"
test "$2" = "-dofile"
test "$3" = "./rtl.drc.do" || test "$3" = "./rtl.access.do"
test -s chip.sv
test -s sites.tcelllib
test ! -e unrelated.sv
grep -q '^check_design_rules$' "$3"
grep -q '^set_current_design chip$' "$3"
echo "$@" >> {self.trace}
echo '// Tessent Shell {version}'
echo '// command: set_current_design chip'
echo '// command: check_design_rules'
{extra}
if test "$3" = "./rtl.access.do"; then
    test -s macro.tcd_memory
    grep -q '^process_dft_specification$' "$3"
    db=tsdb/chip.rtl1.tsdb
    top=$db/dft_inserted_designs/chip_rtl1.dft_inserted_design
    mkdir -p "$top" results
    echo sdc > "$top/chip.sdc"
    echo metadata > "$db/.tsdb_info"
    {"true" if omit_export else "echo import > results/chip_rtl1_import.tcl"}
fi
echo '// command: exit'
""")
        self.adapter.chmod(0o700)
        limits = dict(
            queue_seconds=0,
            run_seconds=15,
            total_seconds=30,
            concurrency=1,
            max_attempts=1,
            candidate_retries=0,
            license_features=["tessent"],
        )
        self.common = dict(
            schema=1,
            host=socket.gethostname(),
            limits=limits,
            allowed_changes=[],
            tools=dict(dofile=dict(path=str(self.adapter), sha256=sha(self.adapter))),
        )
        stages = ["rtl.drc", "rtl.access"] if insertion else ["rtl.drc"]
        self.policy.write_bytes(compact(dict(self.common, project_id="chip", stages=stages)))
        args = design(self.root / "src")
        if insertion:
            (self.root / "src/macro.tcd_memory").write_text("// fixture\n")
            args[-3:] = ["mbist", "--stage", self.target, "--memory-lib", "macro.tcd_memory"]
        if method:
            from tests.flow.test_discovery import METHOD

            card = self.base / "method.md"
            card.write_text(METHOD.replace("required_signals: reset\n", ""))
            args.extend(["--method-card", card])
        doc = self.invoke("flow", "build", *args, "--out", self.review, "--format", "json")
        bindings = []
        if insertion:
            form = json.loads((self.review / "config/bindings.json").read_bytes())
            form["stages"][-1]["writes"].append("tsdb/chip.rtl1.tsdb/.tsdb_info")
            path = self.base / "reviewed-outputs.json"
            path.write_bytes(compact(form))
            bindings = ["--bindings", path]
        bound = self.invoke(
            "flow",
            "prepare",
            self.review,
            "--out",
            self.dest,
            "--root",
            self.root / "src",
            "--manifest-sha256",
            doc["manifest_sha256"],
            "--stage",
            self.target,
            *bindings,
            "--format",
            "json",
        )
        self.freeze_args = [
            "flow",
            "freeze",
            self.dest,
            "--policy",
            self.policy,
            "--run-id",
            "run1",
            "--out",
            self.plan,
            "--profile-sha256",
            bound["profile_sha256"],
        ]

    def frozen(self, **params):
        self.job(**params)
        result = self.invoke(*self.freeze_args)
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(result["plan_sha256"], sha(self.plan))
        self.assertFalse(self.trace.exists())
        self.assertFalse((self.control / "site.json").exists())
        expected = {"chip.sv", "sites.tcelllib"}
        if params.get("insertion"):
            expected.add("macro.tcd_memory")
        self.assertEqual(set(json.loads(self.plan.read_bytes())["input_manifest"]), expected)
        site = dict(
            self.common,
            compute=True,
            isolated_account=True,
            private_storage=True,
            principal=f"uid:{os.getuid()}",
            baseline_sha256=result["baseline_sha256"],
            policy_sha256=result["policy_sha256"],
        )
        p = self.control / "site.json"
        p.write_bytes(compact(site))
        p.chmod(0o600)

    def start(self):
        self.proc = subprocess.Popen(
            [*self.cli, "flow", "runner", "--plan", self.plan, "--plan-sha256", sha(self.plan)],
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        def cleanup():
            if self.proc.poll() is None:
                self.proc.terminate()
            self.proc.communicate(timeout=10)

        self.addCleanup(cleanup)
        self.message("initialize")
        self.message("notifications/initialized", notify=True)
        tools = self.message("tools/list")["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"dft_flow_job", "dft_flow_run", "dft_flow_result"})
        for t in tools:
            self.assertEqual(t["annotations"]["readOnlyHint"], t["name"] != "dft_flow_run")

    def message(self, method, notify=False, **params):
        req = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            req["id"] = 1
        self.proc.stdin.write(compact(req) + b"\n")
        self.proc.stdin.flush()
        if not notify:
            self.assertTrue(select.select([self.proc.stdout], [], [], 15)[0])
            line = self.proc.stdout.readline()
            self.assertTrue(line, self.proc.stderr.read() if not line else "")
            self.assertNotIn(b"project-secret", line)
            self.assertNotIn(str(self.root).encode(), line)
            return json.loads(line)

    def call(self, tool, **params):
        return read_value(self.message("tools/call", name=tool, arguments=params))

    def launch_runner(self):
        self.start()
        job = self.call("dft_flow_job")
        self.assertEqual(job["target"], self.target)
        self.assertEqual(job["plan_sha256"], sha(self.plan))
        self.assertFalse(job["signoff_granted"])
        self.assertIn("error", self.message("tools/call", name="dft_flow_run", arguments={"path": "/tmp"}))
        self.assertIn("error", self.message("tools/call", name="dft_approve"))
        self.assertEqual(self.call("dft_flow_run", plan_sha256="0" * 64)["state"], "REJECTED")
        self.assertFalse(self.trace.exists())
        value = self.call("dft_flow_run", plan_sha256=sha(self.plan))
        deadline = time.monotonic() + 15
        while value["state"] == "RUNNING" and time.monotonic() < deadline:
            time.sleep(0.05)
            value = self.call("dft_flow_result")
        return value

    def test_two_steps_use_reviewed_inputs_and_verify_the_inserted_handoff(self):
        self.frozen(insertion=True)
        self.approve(self.plan)
        result = self.launch_runner()
        self.assertEqual(result["state"], "PASS", result)
        self.assertEqual([s["status"] for s in result["stages"]], ["PASS", "PASS"])
        self.assertEqual(result["stages"][-1]["artifact_count"], 3)
        self.assertEqual(result["stages"][-1]["evidence_gaps"], [])
        self.assertEqual(
            self.trace.read_text().splitlines(),
            ["-shell -dofile ./rtl.drc.do", "-shell -dofile ./rtl.access.do"],
        )

    def test_blocking_rule_after_preview_is_still_a_failure(self):
        extra = "\n".join(
            ["echo '// Warning: Rule C2 violation occurs 1 time'"] * 12
            + ["echo '// Warning: Rule C4 violation occurs 1 time'"]
        )
        self.frozen(extra=extra, method=True)
        self.approve(self.plan)
        result = self.launch_runner()
        self.assertTrue(result["verified"])
        self.assertEqual(result["state"], "FAIL")
        stage = result["stages"][0]
        self.assertTrue(stage["rule_window"]["truncated"])
        self.assertIn("C4", stage["blocking_rules"])
        self.assertEqual(stage["exit"], 0)

    def test_failed_initial_drc_stops_insertion(self):
        self.frozen(insertion=True, extra="echo '// Error: first stage failed'\nexit 1")
        self.approve(self.plan)
        result = self.launch_runner()
        self.assertEqual(result["state"], "FAIL", result)
        self.assertEqual(result["next"]["stage"], "rtl.drc")
        self.assertEqual(self.trace.read_text().splitlines(), ["-shell -dofile ./rtl.drc.do"])

    def test_missing_artifact_does_not_pass_on_zero_or_suggest_a_rule_waiver(self):
        self.frozen(insertion=True, omit_export=True)
        self.approve(self.plan)
        result = self.launch_runner()
        self.assertEqual(result["state"], "INCOMPLETE", result)
        self.assertEqual(result["next"]["stage"], "rtl.access")
        self.assertEqual(result["next"]["lookup"], "handoff.block.delivery")
        self.assertEqual(result["stages"][-1]["exit"], 0)
        self.assertIn("output_inventory", result["stages"][-1]["evidence_gaps"])

    def test_input_change_prevents_start_even_with_operator_grant(self):
        self.frozen()
        self.approve(self.plan)
        self.start()
        ready = self.call("dft_flow_job")
        self.assertTrue(ready["can_start"])
        for item in ("chip.sv", "sites.tcelllib", "rtl.drc.do"):
            path = self.dest / item
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            reply = self.call("dft_flow_run", plan_sha256=ready["plan_sha256"])
            self.assertEqual((reply["state"], reply.get("gate")), ("BLOCKED", "INPUT"))
            self.assertFalse(self.trace.exists())
            self.assertFalse(self.run_dir.exists())
            path.write_bytes(original)

    def test_verified_pass_only_with_grant_and_matching_plan(self):
        self.frozen()
        self.approve(self.plan)
        self.invoke("run", "--plan", self.plan, "--plan-sha256", "1" * 64, rc=1)
        self.assertFalse(self.trace.exists())
        result = self.launch_runner()
        self.assertEqual(result["state"], "PASS", result)
        self.assertTrue(result["verified"])
        self.assertTrue(result["stages"][0]["checked_drc"])
        self.assertEqual(result["stages"][0]["release"], "2026.1")
        self.assertRegex(result["stages"][0]["log_sha256"], "^[0-9a-f]{64}$")
        self.assertFalse(result["signoff_granted"])
        self.assertEqual(self.call("dft_flow_run", plan_sha256=sha(self.plan)), result)
        self.assertEqual(self.trace.read_text().splitlines(), ["-shell -dofile ./rtl.drc.do"])
        (self.run_dir / "published.json").write_text("{}")
        self.assertNotEqual(self.call("dft_flow_result")["state"], "PASS")

    def test_pinned_plan_replaced_with_alias_is_not_dispatched(self):
        self.frozen()
        self.approve(self.plan)
        self.start()
        job = self.call("dft_flow_job")
        self.assertTrue(job["can_start"])
        moved = self.plan.rename(self.base / "moved")
        self.plan.symlink_to(moved)
        self.assertEqual(self.call("dft_flow_job")["gate"], "PLAN")
        self.invoke("run", "--plan", self.plan, "--plan-sha256", job["plan_sha256"], rc=1)
        self.plan.unlink()
        os.link(moved, self.plan)
        self.assertEqual(self.call("dft_flow_job")["gate"], "PLAN")
        self.plan.unlink()
        os.mkfifo(self.plan)
        self.assertEqual(self.call("dft_flow_job")["gate"], "PLAN")
        self.assertFalse(self.trace.exists())

    def test_no_implicit_grant_or_site(self):
        self.frozen()
        value = self.launch_runner()
        self.assertEqual((value["state"], value["gate"]), ("BLOCKED", "GRANT"))
        self.assertFalse(self.trace.exists())
        self.assertFalse((self.control / "run1.grant.json").exists())

    def test_live_operator_preflight_changes_without_registering_or_editing_a_grant(self):
        self.frozen()
        site = self.control / "site.json"
        site.rename(self.control / "site.bak")
        self.start()
        job = self.call("dft_flow_job")
        self.assertEqual((job["can_start"], job["gate"]), (False, "SITE"))
        self.assertFalse((self.control / "runs").exists())
        (self.control / "site.bak").rename(site)
        self.assertEqual(self.call("dft_flow_job")["gate"], "GRANT")
        self.approve(self.plan)
        ready = self.call("dft_flow_job")
        self.assertEqual((ready["can_start"], ready["gate"]), (True, "READY"))
        old = self.plan.read_bytes()
        self.plan.write_bytes(old + b"\n")
        self.assertEqual(self.call("dft_flow_run", plan_sha256=ready["plan_sha256"])["gate"], "PLAN")
        self.assertFalse(self.trace.exists())
        self.plan.write_bytes(old)
        grant = self.control / "run1.grant.json"
        grant.write_bytes(compact(dict(json.loads(grant.read_bytes()), expires_at=1)))
        self.assertEqual(self.call("dft_flow_job")["gate"], "EXPIRED")
        self.assertFalse(self.trace.exists())

    def test_opt_in_runner_registration_is_local_and_plan_pinned(self):
        self.frozen()
        cmd = [*self.cli, "setup", "codex"]
        env = dict(self.env, HOME=str(self.base))
        opts = ["--runner-plan", str(self.plan), "--runner-sha256", sha(self.plan)]

        def setup(*args, rc=0):
            proc = subprocess.run([*cmd, *args], env=env, cwd=self.root, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, rc, proc.stderr)
            if rc == 0:
                return json.loads(proc.stdout)

        setup("--global", *opts, rc=1)
        setup("--project", *opts[:-1], "1" * 64, rc=1)
        self.assertFalse((self.root / ".codex/config.toml").exists())
        result = setup("--project", *opts)
        actual = server(self.root / ".codex/config.toml", "dft_runner")
        self.assertEqual(set(actual["enabled_tools"]), {"dft_flow_job", "dft_flow_run", "dft_flow_result"})
        self.assertIn(sha(self.plan), actual["args"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(self.trace.exists())
        self.assertFalse((self.control / "run1.grant.json").exists())
        setup("--project", "--remove")

    def test_stale_job_policy_and_engine_fail_before_publishing_plan(self):
        self.job()
        self.invoke(*self.freeze_args[:-1], "0" * 64, rc=1)
        self.assertFalse(self.plan.exists())
        self.adapter.write_text("#!/bin/sh\nexit 0\n")
        self.invoke(*self.freeze_args, rc=1)
        self.assertFalse(self.plan.exists())

    def test_tool_drift_is_a_failed_check(self):
        self.frozen(version="2025.4")
        self.approve(self.plan)
        result = self.launch_runner()
        self.assertEqual(result["state"], "FAIL", result)
        self.assertIn("tessent", result["stages"][0]["mismatches"])
        self.assertEqual(result["next"]["lookup"], "tessent.shell.session-basics")

    def test_reviewed_site_gate_rejects_warning_even_with_zero_exit(self):
        self.frozen(extra="echo '// Warning: Rule C4 violation occurs 1 time'", method=True)
        self.approve(self.plan)
        value = self.launch_runner()
        self.assertEqual(value["state"], "FAIL")
        self.assertEqual(value["stages"][0]["exit"], 0)
        self.assertEqual(value["stages"][0]["blocking_rules"], ["C4"])

    def test_verified_failure_returns_rule_and_line_without_raw_log(self):
        self.frozen(
            extra="echo '// Warning: Rule C4 violation occurs 2 times'\n"
            "echo '// Error: project-secret'\nexit 1"
        )
        self.approve(self.plan)
        result = self.launch_runner()
        self.assertEqual(result["state"], "FAIL", result)
        self.assertTrue(result["verified"])
        self.assertIn(dict(rule="C4", line=4, occurrences=2), result["stages"][0]["rules"])
        self.assertIn("debug.drc.playbook", result["next"]["lookup"])
        self.assertEqual(result["next"]["stage"], "rtl.drc")
        self.assertEqual(result["stages"][0]["exit"], 1)
        self.assertFalse(result["signoff_granted"])
