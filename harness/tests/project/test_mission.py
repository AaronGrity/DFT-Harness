"""Independent Flat planning and schema 2 normalization without EDA tools."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dft_agent.project import profiles as projects
from dft_agent.project import stack as dft


class MissionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.flat = self.base / "flat.json"
        self.src = Path(__file__).resolve().parents[2]
        shutil.copyfile(self.src / "examples" / "flat.json", self.flat)

    def test_flat_alone(self):
        shutil.copytree(self.src / "dft_agent", self.base / "dft_agent",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(self.src / "agent.py", self.base / "agent.py")
        probe = subprocess.run(
            [sys.executable, "-I", "-B", "-c", """
import sys, json
sys.path.insert(0, '.')
import agent
from dft_agent.diagnostics import logs as diagnostics
from dft_agent.project import intent as mission, profiles as projects
base, data = projects.profile('flat.json')
model = mission.normalize(base, data, {})
assert diagnostics.analyze('Error: bad input', 0)['log_status'] == 'FAIL'
print(json.dumps(model))
"""],
            cwd=self.base, capture_output=True, text=True,
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)
        model = json.loads(probe.stdout)
        self.assertEqual((model["root"], model["assembly"], model["capabilities"]),
                         ("logic_shell", None, ["scan"]))
        self.assertEqual((model["input"], model["manufacture"]), ("scanned", "wafer"))
        self.assertEqual(model["goals"][0]["instance"], "logic_shell")
        self.assertEqual(model["missing"], [])

    def test_legacy_stack(self):
        self.assertEqual([s["id"] for s in dft.stack_flow()], [f"{i:02}" for i in range(1, 13)])
        self.assertEqual(dft.FLOW, dft.stack_flow())

    def model(self, data, intent=None):
        from dft_agent.project.intent import normalize
        return normalize(self.base, data, intent or {})

    def test_hierarchy_links_and_intent(self):
        base, data = projects.profile(str(self.flat))
        self.assertEqual(base, self.base)
        data["definitions"].append(dict(id="fir", version="v2"))
        for i in (1, 2):
            data["instances"].append(dict(path=f"logic_shell/u{i}", definition="fir"))
        link = dict(id="d0", from_instance="logic_shell/u1", to_instance="logic_shell/u2",
                    **{"from": "A[0]", "to": "B[0]"})
        data["assembly"] = dict(id="full", links=[link])
        intent = dict(schema=1, manufacture="full", goals=[dict(id="d2d", link="d0")])
        m = self.model(data, intent)
        self.assertEqual(m["assembly"]["links"], [link])
        self.assertEqual(m["instances"][-1]["definition"], "fir")
        self.assertEqual(m["definitions"][-1]["version"], "v2")
        self.assertEqual(m["goals"], intent["goals"])
        self.assertEqual(m["manufacture"], "full")
        self.assertEqual(m["missing"], [])
        self.assertEqual(data["manufacture"], "wafer")
        link["to_instance"] = "logic_shell/missing"
        with self.assertRaisesRegex(ValueError, "logic_shell/missing"):
            self.model(data, intent)

    def test_missing_records_name_owner_reason(self):
        _, data = projects.profile(str(self.flat))
        del data["definitions"][0]["version"]
        data["owners"] = {"version": "IP", "manufacture": "assembly team"}
        del data["manufacture"]
        data["scripts"] = [dict(id="verify", path="verify.do", tool="dofile", owner="DFT")]
        missing = self.model(data)["missing"]
        self.assertEqual({item["owner"] for item in missing}, {"IP", "assembly team", "DFT"})
        self.assertTrue(all(item["field"] and item["reason"] for item in missing))
        (self.base / "verify.do").write_text("exit\n")
        self.assertEqual(self.model(data)["scripts"], data["scripts"])
        self.assertEqual(len(self.model(data)["missing"]), 2)

    def test_empty_required_references_keep_blocker_details(self):
        _, data = projects.profile(str(self.flat))
        instance = data["instances"][0]
        instance.update(definition=None, owner="IP")
        link = {"id": "d0", "from_instance": "", "from": "A[0]",
                "to_instance": "logic_shell", "to": "B[0]", "owner": "package"}
        data["assembly"] = dict(id="full", links=[link])
        missing = self.model(data)["missing"]
        self.assertEqual({r["field"]: r["owner"] for r in missing},
                         {"instances.logic_shell.definition": "IP", "links.d0.from_instance": "package"})
        self.assertTrue(all(r["reason"] for r in missing))
        del instance["definition"], link["from_instance"]
        self.assertEqual(self.model(data)["missing"], missing)
        link["from_instance"] = "unknown_die"
        with self.assertRaisesRegex(ValueError, "unknown_die"):
            self.model(data)

    def test_optional_goal_reference_must_be_scalar(self):
        _, data = projects.profile(str(self.flat))
        for malformed in ([], {}, ["direct"], {"id": "direct"}):
            data["intent"]["goals"][0]["path"] = malformed
            with self.subTest(path=malformed), self.assertRaisesRegex(ValueError, "path"):
                self.model(data)

    def test_invalid_top_types_cannot_bypass_hierarchy(self):
        _, data = projects.profile(str(self.flat))
        data["instances"].append(dict(path="unrelated", definition="cpu"))
        for top in (False, 0):
            with self.subTest(top=top), self.assertRaisesRegex(ValueError, "invalid top"):
                self.model(dict(data, top=top))

    def test_explicit_intent_never_implicitly_adds_default_goals(self):
        _, data = projects.profile(str(self.flat))
        m = self.model(data, dict(schema=1, manufacture="bare_die"))
        self.assertEqual(m["goals"], [])
        self.assertEqual([r["field"] for r in m["missing"]], ["goals"])

    def test_required_inputs_and_independent_states(self):
        _, data = projects.profile(str(self.flat))
        data["intent"]["goals"][0]["required"] = ["atpg_mode"]
        del data["intent"]["goals"][0]["atpg_mode"]
        for design in ("rtl", "synthesized", "scanned", "post_layout"):
            for manufacturing in ("wafer", "bare_die", "partial", "full"):
                m = self.model(data, dict(data["intent"], input=design, manufacture=manufacturing))
                self.assertEqual((m["input"], m["manufacture"]), (design, manufacturing))
                self.assertEqual([r["field"] for r in m["missing"]], ["goals.logic.atpg_mode"])
                self.assertEqual(m["missing"][0]["owner"], "DFT")

    def test_bad_references_or_paths(self):
        _, data = projects.profile(str(self.flat))
        root = data["instances"][0]
        for change, message in (
            (dict(instances=[root, root]), "duplicate"),
            (dict(instances=[dict(root, definition="OTHER")]), "OTHER"),
            (dict(instances=[root, dict(root, path="logic_shell/no_parent/u")]), "no_parent"),
            (dict(instances=[root, dict(root, path="logic_shell/../u")]), "path"),
            (dict(paths=[dict(id="loop", instance="typo")]), "typo"),
            (dict(scripts=[dict(id="test", path="../run.do", tool="dofile")]), "outside"),
            (dict(paths=[dict(id="p"), dict(id="p")]), "duplicate"),
            (dict(capabilities="scan"), "capabilities"),
            (dict(input="wafer"), "input"),
            (dict(manufacture="rtl"), "manufacture"),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                self.model(dict(data, **change))
        for key in ("instance", "link", "path", "script", "source"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unknown_id"):
                self.model(data, dict(schema=1, goals=[{"id": "logic", key: "unknown_id"}]))

    def test_v2_does_not_enter_legacy_runner(self):
        base, data = projects.profile(str(self.flat))
        with self.assertRaisesRegex(ValueError, "schema 2"):
            projects.dispatch(str(self.flat), base, data, self.base / "run", "logic")
        self.assertFalse((self.base / "run").exists())
