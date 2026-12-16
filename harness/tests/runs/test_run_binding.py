"""Compare immutable run verification with applicability to the live project and MCP."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dft_agent.checks.freeze import encode
from dft_agent.cli import main as agent
from dft_agent.core import resources
from dft_agent.core.records import compact, sha
from dft_agent.core.resources import digest
from dft_agent.flow.planning import plan_view
from dft_agent.inspection.scene import project_scene
from dft_agent.owner.evidence import snapshot
from dft_agent.project.profiles import fingerprint
from dft_agent.runs.history import read_run

from tests.advice.test_host_setup import call, config, grant, messages, read_value
from tests.runs import test_history as hist


def write(path, data):
    path.write_bytes(compact(data))
    return digest(path)


def fixture(root, register_script):
    profile = root / "profile.json"
    script = root / "inspect.do"
    script.write_text("set_current_design core\nexit\n", encoding="utf-8")
    netlist = root / "core.v"
    netlist.write_text("module core; endmodule\n", encoding="utf-8")
    config = {
        "schema": 2,
        "name": "demo",
        "root": ".",
        "top": "top",
        "input": "scanned",
        "manufacture": "wafer",
        "definitions": [{"id": "core", "version": "V1"}],
        "instances": [{"path": "top", "definition": "core"}],
        "stages": [
            {
                "id": "inspect",
                "tool": "tessent",
                "script": script.name,
                "design": "core",
                "needs": [],
                "reads": [netlist.name],
                "outputs": ["report.txt"],
            }
        ],
        "intent": {
            "schema": 1,
            "goals": [{"id": "check", "kind": "custom", "stage": "inspect", "instance": "top"}],
        },
    }
    if register_script:
        config["scripts"] = [{"id": "inspect", "tool": "tessent", "path": script.name}]
    write(profile, config)
    description = plan_view(root, config, stage="inspect")
    description["run_id"] = "fixture"
    baseline = {
        "schema": 1,
        "root": str(root),
        "revision": "V1",
        "checker_sha256": sha("offline"),
        "scripts": {script.name: digest(script)},
    }
    declaration = {
        "schema": 1,
        "project_id": "demo",
        "host": "none",
        "stages": ["inspect"],
        "tools": {"tessent": {}},
        "limits": {},
    }
    run = root / "runs" / "fixture"
    attempt = run / "attempts" / "inspect" / "1-t"
    case = attempt / "case"
    case.mkdir(parents=True)
    plan = run / "plan.json"
    plan.write_bytes(encode(description, baseline, declaration))
    pin = digest(plan)
    common = {
        "schema": 1,
        "run_id": "fixture",
        "stage_id": "inspect",
        "attempt": 1,
        "token": "t",
        "plan_sha256": pin,
    }
    inputs = {}
    for file in (script, netlist):
        (case / file.name).write_bytes(file.read_bytes())
        inputs[file.name] = digest(file)
    log = attempt / "tool.log"
    log.write_text("// command: set_current_design core\n// command: exit\n", encoding="utf-8")
    output = case / "report.txt"
    output.write_text("offline synthetic output\n", encoding="utf-8")
    receipt = dict(
        common,
        native_exit=0,
        signal=None,
        log_sha256=digest(log),
        finished_at=int(output.stat().st_mtime) + 1,
    )
    write(attempt / "receipt.json", receipt)
    manifest = dict(common, started_ns=1, files={output.name: digest(output)}, inputs=inputs, upstream={})
    stamp = write(attempt / "manifest.json", manifest)
    record = dict(
        common,
        id="inspect",
        job_state="finished",
        rule_version=1,
        receipt=receipt,
        manifest_sha256=stamp,
        inputs=inputs,
        upstream={},
        status="PASS",
    )
    write(
        run / "published.json",
        {
            "schema": 1,
            "run_id": "fixture",
            "plan_sha256": pin,
            "job_state": "finished",
            "stages": [record],
        },
    )
    return str(profile), run, script, netlist


class RunBinding(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def check_current_project(self, profile, run, changed_path, new_content):
        before = project_scene(profile, run_dir=run)
        self.assertTrue(before["counts"]["full_flow"])
        self.assertEqual(before["stages"][0]["state"], "PASS")
        changed_path.write_text(new_content, encoding="utf-8")
        self.assertNotEqual(
            digest(changed_path), digest(run / "attempts/inspect/1-t/case" / changed_path.name)
        )
        # The untouched historical snapshot should still verify on its own.
        self.assertTrue(read_run(run)["full_flow"]["complete"])
        after = project_scene(profile, run_dir=run)
        self.assertEqual(after["stages"][0]["state"], "UNVERIFIED")
        self.assertFalse(after["counts"]["full_flow"])
        self.assertFalse(after["counts"]["request"])
        self.assertEqual(after["counts"]["passed"], 0)
        self.assertIsNone(after["project_scope_sha256"])
        self.assertNotIn(changed_path.name, str(after["facts"]))
        self.assertIn("inspect", str(after["facts"]))
        review = self.stdio("demo", profile, run, self.root)["run"]
        self.assertEqual(review["stages"], [dict(id="inspect", status="UNVERIFIED")])
        self.assertFalse(review["full_flow"]["complete"])

    def test_owner_draft_tracks_custom_script_and_external_reads(self):
        from tests.owner.test_owner_release import get

        profile, _, script, netlist = fixture(self.root, register_script=False)
        out = self.root / "owner"
        get("init", "--project", profile, "--out", out)
        baseline = json.loads((out / "bundle.json").read_bytes())["baseline"]
        self.assertEqual(baseline["inputs"], {script.name: digest(script), netlist.name: digest(netlist)})
        self.assertEqual(baseline["requirements"][0]["inputs"], [script.name, netlist.name])

    def test_owner_draft_separates_generated_reads_and_unknown_inputs(self):
        from tests.owner.test_owner_release import get

        source, _, script, _ = fixture(self.root, register_script=False)
        project = Path(source)
        data = json.loads(project.read_bytes())
        first = data["stages"][0]
        (self.root / "report.txt").write_text("left over from a previous job")
        middle = dict(first, id="middle", needs=["inspect"], reads=[], outputs=["summary.txt"])
        last = dict(first, id="last", needs=["middle"], reads=["report.txt", "absent.v"], outputs=["out.txt"])
        data["stages"].extend([middle, last])
        data["intent"]["goals"][0]["stage"] = "last"
        write(project, data)
        out = self.root / "owner"
        get("init", "--project", project, "--out", out)
        baseline = json.loads((out / "bundle.json").read_bytes())["baseline"]
        scope = json.loads((out / "scope.json").read_bytes())
        self.assertNotIn("report.txt", baseline["inputs"])
        self.assertNotIn("report.txt", str(scope["missing_inputs"]))
        self.assertIn(dict(stage="last", field="reads", file="absent.v"), scope["missing_inputs"])
        self.assertEqual(baseline["requirements"][2]["inputs"], [script.name])

    def test_native_custom_stage_script_drift(self):
        profile, run, script, _ = fixture(self.root, register_script=False)
        # Direct custom stage bindings work without a duplicate top-level scripts entry.
        self.check_current_project(
            profile, run, script, "set_current_design core\ncheck_design_rules\nexit\n"
        )

    def test_native_external_input_drift(self):
        profile, run, _, netlist = fixture(self.root, register_script=True)
        self.check_current_project(profile, run, netlist, "module core(input wire clk); endmodule\n")

    def test_native_brief_identifies_project(self):
        _, run, _, _ = fixture(self.root, register_script=True)
        expected = json.loads((run / "plan.json").read_bytes())["project_id"]
        brief = snapshot(run)
        self.assertEqual(brief["origin"], "native")
        self.assertEqual(brief["run_id"], "fixture")
        self.assertEqual(brief["project_id"], expected)

    def stdio(self, name, profile, run, root):
        rule = root / "rules.json"
        lab = root / "mcp"
        write(
            rule,
            grant(
                name,
                [
                    "dft_review.run.full_flow.complete",
                    "dft_review.run.full_flow.total",
                    "dft_review.run.full_flow.passed",
                    "dft_review.run.request.complete",
                    "dft_review.run.stages.id",
                    "dft_review.run.stages.status",
                    "dft_recommend.evidence.detail",
                ],
            ),
        )
        call(
            [sys.executable, "-B", resources.HOME / "agent.py"],
            root,
            "connect",
            "-p",
            profile,
            "--root",
            root,
            "--run-dir",
            run,
            "--disclosure",
            rule,
            "--out",
            lab,
        )
        _, rs = messages(config(lab), root, ("dft_review", {}), ("dft_recommend", {"query": "回执"}))
        return {**read_value(rs[0]), "advice": read_value(rs[1])}

    def test_manual_query_rejects_different_scope_with_same_project_name(self):
        profile, run, _, _ = fixture(self.root, True)
        project = json.loads(Path(profile).read_text())
        project["definitions"][0]["version"] = "V2"
        write(Path(profile), project)
        with self.assertRaisesRegex(ValueError, "another project scope"):
            project_scene(profile, self.root, run)
        rule = self.root / "rules.json"
        write(rule, grant("demo", ["dft_review.run.full_flow.complete"]))
        args = [
            "query",
            "-p",
            profile,
            "--root",
            str(self.root),
            "--run-dir",
            str(run),
            "--disclosure",
            str(rule),
            "dft_review",
        ]
        with self.assertRaises((ValueError, PermissionError)):
            agent.run(agent.parser().parse_args(args))

    def legacy(self, change):
        t = hist.History("test_snapshot")
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.project()
        profile = t.run_dir / "profile.json"
        (t.root / "run.do").write_text(t.script.read_text() + ("# v2\n" if change == "script" else ""))
        if change in ("input", "missing", "unmapped"):
            design = t.case / "design.v"
            design.write_text("module core; endmodule\n")
            if change != "missing":
                (t.root / "design.v").write_text("module core(input clk); endmodule\n")
            data = json.loads(profile.read_text())
            if change != "unmapped":
                data["stages"][0]["reads"] = ["design.v"]
            write(profile, data)
            state = t.run_dir / "project-state.json"
            record = json.loads(state.read_text())
            record["profile"] = fingerprint(data)
            record["inputs"]["design.v"] = digest(design)
            write(state, record)
        return project_scene(str(profile), t.root, t.run_dir), self.stdio(
            "fixture", profile, t.run_dir, t.root
        )

    def test_legacy_mismatch_is_consistent_across_mcp_tools(self):
        for change in ("script", "input", "unmapped", "missing"):
            with self.subTest(change=change):
                scene, answer = self.legacy(change)
                self.assertEqual(scene["archive"]["passed"], 1)
                self.assertFalse(scene["counts"]["full_flow"])
                self.assertEqual(scene["stages"][0]["state"], "UNVERIFIED")
                run = answer["run"]
                self.assertFalse(run["full_flow"]["complete"])
                self.assertFalse(run["request"]["complete"])
                self.assertEqual(run["full_flow"]["passed"], 0)
                self.assertEqual(run["stages"], [dict(id="a", status="UNVERIFIED")])
                self.assertIn("脚本" if change == "script" else "输入", str(answer["advice"]))

    def test_unchanged_legacy_exposes_authorized_denominator(self):
        scene, answer = self.legacy(None)
        self.assertEqual(scene["stages"][0]["state"], "PASS")
        self.assertEqual(answer["run"]["full_flow"], dict(passed=1, complete=True, total=1))
