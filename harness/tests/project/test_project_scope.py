"""Prove that restricting execution never subtracts project obligations."""

import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from dft_agent.core import resources
from dft_agent.flow.planner import plan
from dft_agent.project.intent import normalize
from dft_agent.runs.summary import summarize

from tests.runs.test_supervision import BINARY, LocalPilot


class ProjectScope(unittest.TestCase):
    base = resources.HOME / "examples"

    def preview(self, name, mutate=None, remove_default=False):
        data = json.loads((self.base / (name + ".json")).read_text())
        intent = deepcopy(data["intent"])
        intent["goals"] = intent["goals"][:1]
        if mutate:
            mutate(intent)
        if remove_default:
            data.pop("intent")
        result = plan(normalize(self.base, data, intent), data["observations"], [])
        return result, summarize(result, [dict(id=s["id"], status="PASS") for s in result["stages"]])

    def test_selected_tam(self):
        p, r = self.preview("tam")
        self.assertEqual(p["run"], ["core.patterns", "top.atpg", "retarget.FIR_1"])
        self.assertFalse(p["blockers"])
        self.assertTrue(r["request"]["complete"])
        self.assertFalse(r["full_flow"]["complete"])
        self.assertEqual(r["full_flow"]["missing"], ["retarget.FIR_2"])
        self.assertFalse(r["configurations"]["unknown"]["complete"])
        missing = r["project_scope"]["goals"][1]
        self.assertEqual(missing["id"], "fir2")
        self.assertIn("selection", str(missing["blockers"]))
        self.assertEqual(r["project_scope"]["sha256"], p["project_scope"]["sha256"])

    def test_changed_scope(self):
        for change in [
            lambda i: i["goals"][0].update(fault_model="transition"),
            lambda i: i.update(manufacture="bare_die"),
            lambda i: i.update(input="post_layout"),
        ]:
            with self.subTest(change=change):
                p, r = self.preview("flat", change)
                self.assertTrue(r["request"]["complete"])
                self.assertFalse(r["complete"])
                self.assertIn("logic.sim", r["project_scope"]["unmatched"])
                self.assertFalse(r["configurations"]["unknown"]["complete"])

    def test_missing_baseline(self):
        _, r = self.preview("flat", remove_default=True)
        self.assertTrue(r["request"]["complete"])
        self.assertFalse(r["full_flow"]["complete"])
        self.assertFalse(r["project_scope"]["defined"])

    def test_different_stage_binding_never_populates_workbench(self):
        from dft_agent.inspection.evidence import add_run
        from dft_agent.inspection.scene import project_scene

        # A local request may be valid on its own but use a different fault model.
        p, r = self.preview("flat", lambda i: i["goals"][0].update(fault_model="transition"))
        scene = project_scene(str(self.base / "flat.json"))
        self.assertEqual(scene["project_scope_sha256"], p["project_scope"]["sha256"])
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "plan.json"
            source.write_text(json.dumps({"project_id": scene["project_id"]}))
            r["plan_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
            with patch("dft_agent.runs.history.read_run", return_value=r), self.assertRaisesRegex(ValueError, "binding"):
                add_run(scene, "flat", source.parent, p)

    def test_same_goal_name_cannot_substitute_different_instance(self):
        data = json.loads((self.base / "tam.json").read_text())
        data["observations"]["paths"]["p2"]["selection"] = "2"
        intent = deepcopy(data["intent"])
        intent["goals"] = [intent["goals"][1]]
        intent["goals"][0]["id"] = "fir1"
        p = plan(normalize(self.base, data, intent), data["observations"], [])
        self.assertIn("retarget.FIR_2", p.get("project_scope", {}).get("unmatched", []))

    def test_baseline_digest_preserves_full_context(self):
        full = json.loads((self.base / "tam.json").read_text())

        def baseline():
            p = plan(normalize(self.base, full, {}), full["observations"], [])
            return p.get("project_scope", {}).get("sha256")

        before = baseline()
        self.assertIsNotNone(before)
        self.assertEqual(self.preview("tam")[0]["project_scope"]["sha256"], before)
        full["observations"]["paths"]["p2"]["selection"] = "2"
        self.assertNotEqual(before, baseline())

    def test_legacy_terminal_includes_valid_prerequisites(self):
        p = plan(
            dict(stages=[dict(id="load", needs=[]), dict(id="check", needs=["load"])], target="check"), {}, []
        )
        r = summarize(p, [dict(id=s, status="PASS") for s in ("load", "check")])
        self.assertTrue(r["complete"])


@unittest.skipUnless(BINARY.exists(), "requires debug supervisor")
class ScopePublication(LocalPilot):
    def test_partial_native_run(self):
        out = self.freeze_plan([("other", [], ":"), ("selected", [], ":")])
        self.approve(out)
        result = self.invoke("run", "--plan", out)
        self.assertTrue(result["request"]["complete"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["full_flow"].get("total"), 2)
        self.assertEqual(result["request"].get("total"), 1)
        self.assertFalse(result["configurations"]["unknown"]["complete"])
        self.assertEqual(result["configurations"]["unknown"]["goals"], ["other", "selected"])
        self.assertEqual(self.trace.read_text().splitlines(), ["start-selected", "end-selected"])
        replay = self.invoke("verify", self.run_dir)
        for key in ("request", "full_flow", "configurations", "project_scope"):
            self.assertEqual(replay[key], result[key], key)
