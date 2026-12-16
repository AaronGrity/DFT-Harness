import json
import shutil
import tempfile
import unittest
from pathlib import Path

from dft_agent.flow.planner import expand
from dft_agent.project import profiles as projects
from dft_agent.project.intent import normalize
from dft_agent.project.observations import read_export

from tests import samples


class Planner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "examples"
        shutil.copytree(Path(__file__).resolve().parents[2] / "examples", self.base)

    def fixture(self, name="flat"):
        return json.loads((self.base / (name + ".json")).read_text())

    def build(self, data, intent=None):
        model = normalize(self.base, data, intent or {})
        obs = model["observations"]
        if data["name"] == "chiplet":
            source = model["sources"][1]
            obs["links"] = read_export(self.base / source["path"], source)
        return expand(model, obs)

    def plan(self, key):
        if key in ("stack", "ssn"):
            return expand(projects.profile(key, samples.design(self, key))[1], {})
        data = self.fixture({"tam": "tam", "active": "hybrid", "chiplet": "chiplet"}.get(key, "flat"))
        if key == "no-mode":
            del data["intent"]["goals"][0]["atpg_mode"]
        if key == "active":
            data["instances"][-1]["input"] = "synthesized"
            data["intent"]["goals"].append(dict(id="interposer", instance="pkg/interposer", kind="scan"))
        if key == "cycle":
            data["stages"] = [dict(id="gate.verify", needs=["logic.sim"])]
        return self.build(data)

    def ids(self, key):
        return [s["id"] for s in self.plan(key)["stages"]]

    def needs(self, key, sid):
        return next(s["needs"] for s in self.plan(key)["stages"] if s["id"] == sid)

    def test_entry_and_targets(self):
        self.assertEqual(self.ids("scanned"), ["gate.verify", "logic.atpg", "logic.sim"])
        self.assertFalse(self.plan("scanned")["blockers"])
        self.assertIn("atpg_mode", self.plan("no-mode")["blockers"]["logic.atpg"])
        self.assertEqual(self.ids("tam"), ["core.patterns", "top.atpg", "retarget.FIR_1", "retarget.FIR_2"])
        self.assertEqual(list(self.plan("tam")["blockers"]), ["retarget.FIR_2"])
        self.assertEqual(self.ids("chiplet")[-2:], ["d2d.generate", "d2d.sim"])
        self.assertFalse(self.plan("chiplet")["blockers"])
        self.assertIn("interposer.scan", self.ids("active"))
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.plan("cycle")

    def test_preserve_profiles(self):
        self.assertEqual(len(self.ids("ssn")), 15)
        self.assertEqual(self.needs("ssn", "top.bscan"), ["fir.sim", "ctrl.sim"])
        self.assertEqual(self.ids("stack"), [f"{n:02d}" for n in range(1, 13)])
        self.assertEqual(self.plan("stack")["stages"][4]["mode"], "hub_internal")
        self.assertEqual(self.plan("stack")["stages"][7]["mode"], "leaf_internal")

    def test_scoped_deliveries(self):
        data = self.fixture("tam")
        goals = data["intent"]["goals"]
        goals.append(dict(goals[0], id="other", fault_model="transition"))
        plan = self.build(data)
        self.assertEqual(len(plan["stages"]), 7)
        self.assertEqual(len({g["stage"] for g in plan["goals"]}), 3)
        one = self.build(data, dict(schema=1, goals=[goals[1]]))
        self.assertEqual(len(one["stages"]), 3)
        self.assertEqual(one["stages"][-1]["instance"], "top/FIR_2")

    def test_entry_and_capabilities(self):
        data = self.fixture()
        data.update(input="rtl", capabilities=["mbist", "scan", "ssn"])
        data["intent"]["goals"][0]["capabilities"] = ["mbist", "scan"]
        stages = self.build(data)["stages"]
        self.assertEqual([s["id"] for s in stages[:-2]],
                         ["logic.mbist", "logic.synthesis", "logic.scan", "gate.verify"])
        data.update(input="post_layout")
        self.assertEqual(self.build(data)["stages"][0]["id"], "layout.verify")
        data["observations"] = {}
        self.assertIn("observations", self.build(data)["blockers"]["logic.atpg"])

    def test_custom_slice_and_exclusion(self):
        data = self.fixture()
        data["stages"] = [dict(id="unused"), dict(id="sim", needs=["prepare"]),
                          dict(id="prepare", checks=["chain"])]
        goals = [dict(id="a", kind="custom", instance="logic_shell", stage="sim"),
                 dict(id="b", kind="ssn", instance="logic_shell", applicable=False)]
        plan = self.build(data, dict(schema=1, goals=goals))
        self.assertEqual([s["id"] for s in plan["stages"]], ["prepare", "sim"])
        self.assertEqual(plan["stages"][0]["checks"], ["chain"])
        self.assertIn("b", plan["excluded"])

    def test_wiring_and_ssn(self):
        data = self.fixture("hybrid")
        data["intent"]["goals"].append(dict(id="stack", kind="scan", instance="pkg"))
        plan = self.build(data)
        self.assertIn("stack", plan["excluded"])
        self.assertNotIn("top.atpg", [s["id"] for s in plan["stages"]])
        data = self.fixture("tam")
        data["capabilities"].append("ssn")
        data["paths"][0]["method"] = "ssn"
        plan = self.build(data)
        self.assertIn("ssn.continuity", plan["blockers"])
        self.assertIn("retarget.FIR_1", plan["blockers"])

    def test_instance_definition_conflict(self):
        data = self.fixture("tam")
        data["intent"]["goals"][0]["definition"] = "soc"
        self.assertIn("definition", self.build(data)["blockers"]["retarget.FIR_1"])
        data["instances"][1].update(input="rtl", capabilities=["scan"])
        stages = self.build(data)["stages"]
        self.assertEqual([s["task"] for s in stages[:3]], ["synthesis", "scan", "verify"])

    def test_parent_has_own_entry(self):
        data = self.fixture("tam")
        data["instances"][0].update(input="rtl", capabilities=["mbist", "scan"])
        stages = {s["id"]: s for s in self.build(data)["stages"]}
        parent = stages["top.atpg"]
        self.assertEqual(parent["input"], "rtl")
        self.assertEqual(parent["capabilities"], ["mbist", "scan"])
        self.assertIn("core.patterns", parent["needs"])
        self.assertIn("gate.verify", parent["needs"])
        self.assertEqual(stages["gate.verify"]["needs"], ["top.scan"])
        self.assertEqual(stages["top.scan"]["needs"], ["top.synthesis"])
        self.assertEqual(stages["top.synthesis"]["needs"], ["top.mbist"])
        self.assertEqual(stages["top.mbist"]["needs"], ["core.patterns"])

    def test_shared_rtl_core(self):
        data = self.fixture("tam")
        for instance in data["instances"][1:]:
            instance.update(input="rtl", capabilities=["scan"])
        plan = self.build(data)
        self.assertEqual([s["task"] for s in plan["stages"]],
                         ["synthesis", "scan", "verify", "patterns", "residual_atpg",
                          "retarget", "retarget"])
        self.assertEqual(list(plan["blockers"]), ["retarget.FIR_2"])

    def test_unavailable_core_feature(self):
        data = self.fixture("tam")
        data["intent"]["goals"][0]["capabilities"] = ["edt"]
        plan = self.build(data)
        self.assertIn("edt", plan["blockers"]["core.patterns"])
        self.assertNotIn("edt", plan["stages"][0]["capabilities"])
        self.assertIn("retarget.FIR_2", plan["blockers"])
        data["instances"][1]["input"] = "rtl"
        self.assertIn("edt", self.build(data)["blockers"]["core.synthesis"])

    def test_two_rtl_levels_two_fault_models(self):
        data = self.fixture("tam")
        data["input"] = "rtl"
        data["intent"]["goals"][1]["fault_model"] = "transition"
        stages = self.build(data)["stages"]
        checks = {s["id"]: (s["definition"], s["fault_model"])
                  for s in stages if s["task"] == "verify"}
        self.assertEqual(set(checks.values()), {(d, f) for d in ("FIR", "soc")
                                               for f in ("stuck_at", "transition")})
        for stage in stages:
            if stage["task"] in ("patterns", "residual_atpg"):
                self.assertEqual(checks[stage["needs"][-1]],
                                 (stage["definition"], stage["fault_model"]))
