"""Offline regression selection and CLI previews."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from dft_agent.flow.planner import plan
from dft_agent.project import handoff
from dft_agent.project.intent import normalize

from tests import samples

HERE = Path(__file__).resolve().parents[2]


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.required = dict(schema=1, definition="core", version="v1", instance="top/core",
                             design_id="gate", view="full", scan_mode="scan", atpg_mode="int",
                             configuration="full", variant="a", fault_model="stuck",
                             source="reviewed-export", netlist_sha256="a"*64, library_sha256="b"*64,
                             tsdb_sha256="c"*64, patdb_sha256="d"*64, icl_sha256="e"*64,
                             tcd_sha256="1"*64, pdl_sha256="2"*64, sdc_sha256="3"*64)
        self.proven = dict(self.required, verified=True, independent=True)
        edges = {"access.0": [], "d2d.0": ["access.0"], "sim.0": ["d2d.0"],
                 "fir.insert": [], "fir.dc": ["fir.insert"], "fir.scan": ["fir.dc"],
                 "fir.icl": ["fir.scan"], "fir.stuck": ["fir.icl"], "fir.sim": ["fir.stuck"],
                 "ctrl.sim": [], "top.bscan": ["fir.sim", "ctrl.sim"], "10": [], "11": ["10"]}
        self.model = dict(schema=1, stages=[dict(id=k, needs=v, handoff=self.required)
                                            for k, v in edges.items()])
        self.model["stages"][0]["link"] = "link0"
        self.model["assembly"] = dict(links=[dict(id="link0", pin="A[0]")])
        self.inventory = [dict(self.proven, stage=k, stage_sha256=v)
                          for k, v in plan(self.model, {}, [])["stage_sha256"].items()]
        self.inventory[0]["link"] = "link0"

    def changed(self, key):
        model = deepcopy(self.model)
        if key == "link0":
            model["assembly"]["links"][0]["pin"] = "A[1]"
        for row in model["stages"]:
            if key == row["id"]:
                row["revision"] = "new"
        return set(plan(model, {}, self.inventory)["invalidated"])

    def test_revision_and_scope(self):
        self.assertTrue(handoff.matches(self.required, self.proven))
        for key in self.required:
            self.assertFalse(handoff.matches(self.required, dict(self.proven, **{key: None})), key)
        self.assertEqual(self.changed("link0"), {"access.0", "d2d.0", "sim.0"})
        self.assertEqual(self.changed("fir.scan"),
                         {"fir.scan", "fir.icl", "fir.stuck", "fir.sim", "top.bscan"})
        only11 = plan(dict(self.model, target="11"), {}, self.inventory[:-1])
        self.assertEqual(only11["run"], ["11"])
        self.assertEqual(only11["passed"], [])
        self.assertEqual(only11["reuse"], ["10"])
        scan = plan(dict(self.model, target="fir.scan"), {},
                    [r for r in self.inventory if r["stage"] != "fir.dc"])
        self.assertEqual(scan["needs_approval"], ["fir.dc"])
        self.assertEqual(scan["run"], ["fir.dc", "fir.scan"])
        self.assertEqual(scan["requested"], ["fir.scan"])

    def test_stage_supplies_instance_scope(self):
        req = dict(self.required)
        del req["instance"]
        stages = [dict(id=k, instance="top/" + k, handoff=req, needs=[])
                  for k in ("core", "sibling")]
        model = dict(schema=1, stages=stages)
        keys = plan(model, {}, [])["stage_sha256"]
        rows = [dict(self.proven, stage=k, stage_sha256=v) for k, v in keys.items()]
        result = plan(model, {}, rows)
        self.assertEqual(result["reuse"], ["core"])
        self.assertEqual(result["unverified"], ["sibling"])
        stages[0]["handoff"] = dict(req, instance="top/sibling")
        rows[0]["stage_sha256"] = plan(model, {}, [])["stage_sha256"]["core"]
        self.assertEqual(plan(model, {}, rows)["reuse"], [])

    def test_unproven_or_ambiguous(self):
        for change in (dict(independent=False), dict(verified=1), dict(schema=True),
                       dict(source=""), dict(instance="top/other")):
            self.assertFalse(handoff.matches(self.required, dict(self.proven, **change)))
        self.assertFalse(handoff.matches({}, self.proven))
        self.assertFalse(handoff.matches(dict(self.required, tsdb_sha256="bad"),
                                         dict(self.proven, tsdb_sha256="bad")))
        result = plan(dict(self.model, target="11"), {}, self.inventory + self.inventory[-2:-1])
        self.assertIn("10", result["unverified"])
        self.assertEqual(result["run"], ["10", "11"])

    def test_definition_does_not_cover_instance(self):
        data = json.loads((HERE / "examples/tam.json").read_text())
        req = dict(schema=1, definition="FIR", input="scanned", manufacture="wafer",
                   scan_mode="internal", atpg_mode="internal_stuck", fault_model="stuck_at",
                   version="v1", source="ip", patdb_sha256="a"*64)
        data["stages"] = [dict(id="core.patterns", handoff=req)]
        model = normalize(self.base, data, {})
        obs = data["observations"]
        key = plan(model, obs, [])["stage_sha256"]["core.patterns"]
        inventory = [dict(req, stage="core.patterns", stage_sha256=key, independent=True,
                          verified=True, synthetic=True)]
        result = plan(model, obs, inventory)
        self.assertEqual(result["reuse"], ["core.patterns"])
        self.assertIn("retarget.FIR_2", result["blockers"])
        self.assertNotIn("retarget.FIR_2", result["run"])

    def cli(self, project, *args):
        raw = subprocess.check_output([sys.executable, "-B", HERE / "agent.py", "plan",
                                       "-p", project, *args], cwd=self.base)
        return json.loads(raw)

    def test_external_access_and_hierarchy(self):
        data = json.loads((HERE / "examples/flat.json").read_text())
        states = data["observations"]["paths"]
        states["direct"].update(mux="m", selection="1")
        data["paths"][0].update(method="ssn", mux="m", selection="1", pdl="select",
                                edges=[{"from":"scan_in", "to":"logic_shell"},
                                       {"from":"logic_shell", "to":"scan_out"}])
        data["capabilities"].append("ssn")
        evidence = dict(schema=1, paths=states, ssn_access=dict(
            muxes=[dict(mux="m", instances=["logic_shell"])],
            continuity=dict(check=dict(procedure="select", selections=[["m", "1"]]))))
        data.update(synthetic=False, observations=dict(schema=1, declaration="spec",
                                                       source="access", verify_instances=True))
        spec = dict(id="spec", schema=1, reviewed=True, version="v1", ancestors=[])
        access = dict(spec, id="access", path="access.json")
        hierarchy = dict(spec, id="netlist", path="hierarchy.csv")
        data["sources"] = [spec, access, hierarchy]
        data["definitions"][0]["source"] = "spec"
        profile = self.base / "project.json"

        def preview(definition="cpu"):
            for source, content in [(access, json.dumps(evidence)),
                                    (hierarchy, "configuration,path,definition\nwafer,logic_shell," + definition)]:
                raw = content.encode()
                (self.base / source["path"]).write_bytes(raw)
                source["sha256"] = hashlib.sha256(raw).hexdigest()
            profile.write_text(json.dumps(data))
            return self.cli(profile)

        result = preview()
        self.assertFalse(result["blockers"])
        self.assertEqual(result["hierarchy"]["state"], "VERIFIED")
        self.assertIn("project", preview("wrong")["blockers"])
        duplicate = preview("cpu\nwafer,logic_shell,cpu")
        self.assertTrue(duplicate["hierarchy"]["duplicates"])
        self.assertFalse(duplicate["run"])
        data["sources"].pop()
        self.assertEqual(preview()["hierarchy"]["state"], "NOT_VERIFIED")
        data["observations"]["verify_instances"] = False
        self.assertFalse(preview()["blockers"])
        ssn = evidence.pop("ssn_access")
        self.assertIn("pdl", preview()["blockers"]["ssn.continuity"])
        evidence["ssn_access"] = ssn
        access["ancestors"] = ["spec"]
        self.assertTrue(preview()["blockers"])
        access["ancestors"] = []
        evidence["synthetic"] = True
        self.assertTrue(preview()["blockers"])
        evidence["synthetic"] = False
        access["synthetic"] = True
        self.assertTrue(preview()["blockers"])
        access["synthetic"] = False
        preview()
        (self.base / access["path"]).write_text("{}")
        self.assertIn("access: missing or mismatched access digest",
                      self.cli(profile)["blockers"]["project"])

    def test_bit_provenance_and_locations(self):
        project = self.base / "chiplet.json"
        data = json.loads((HERE / "examples/chiplet.json").read_text())
        spec, net = data["sources"]
        csv = self.base / net["path"]
        original = (HERE / "examples" / net["path"]).read_text()

        def preview(text=original):
            csv.write_text(text)
            net["sha256"] = hashlib.sha256(csv.read_bytes()).hexdigest()
            project.write_text(json.dumps(data))
            return self.cli(project, "--stage", "d2d.sim")

        spec["ancestors"] = ["net"]
        shared = preview()
        self.assertIn("links", shared["blockers"].get("d2d.generate", []))
        comparison = shared["link_comparisons"]["d2d"]
        self.assertEqual(comparison["state"], "NOT_VERIFIED")
        self.assertIn("net", comparison["shared_sources"])
        self.assertIn("ancestors", str(comparison["contradictions"]))
        spec["ancestors"] = []
        for field, value in (("reviewed", False), ("version", "v0"), ("schema", True)):
            original_value = spec[field]
            spec[field] = value
            self.assertIn("links", preview()["blockers"]["d2d.generate"])
            spec[field] = original_value
        for link in data["assembly"]["links"]:
            for key in ("ancestors", "reviewed", "version", "schema"):
                del link[key]
        clean = preview()
        self.assertFalse(clean["blockers"])
        self.assertEqual(clean["link_comparisons"]["d2d"]["matched"], 2)
        swapped = preview(original.replace("B[0]", "B[1]"))
        comparison = swapped["link_comparisons"]["d2d"]
        self.assertEqual(comparison["state"], "MISMATCH")
        self.assertEqual(comparison["diff"][0]["key"], ["bit", "full", "data", "pkg/cpu", "A[0]"])
        self.assertEqual(comparison["diff"][0]["actual"], ["forward", "pkg/io", "B[1]"])
        self.assertEqual(comparison["expected"][0]["id"], "lane0")
        self.assertEqual(comparison["expected"][0]["file"], "chiplet.json")
        self.assertEqual(comparison["actual"][0]["file"], csv.name)
        self.assertEqual(comparison["actual"][0]["line"], 2)
        self.assertEqual(comparison["actual"][0]["source"], "net")
        self.assertEqual(comparison["actual"][0]["sha256"], net["sha256"])
        self.assertNotEqual(swapped["stage_sha256"]["d2d.generate"],
                            clean["stage_sha256"]["d2d.generate"])
        absent = preview(original.splitlines()[0] + "\n" + original.splitlines()[1])
        diagnosis = absent["link_comparisons"]["d2d"]
        self.assertEqual(diagnosis["missing_keys"], [["bit", "full", "data", "pkg/cpu", "A[1]"]])

    def test_legacy_targets(self):
        for project, target in (("stack", "11"), ("ssn", "fir.scan")):
            result = self.cli(project, "--root", samples.design(self, project), "--stage", target)
            self.assertEqual(result["requested"], [target])
            self.assertEqual(result["run"][-1], target)
            self.assertEqual(result["needs_approval"], result["run"][:-1])

    def test_offline_preview(self):
        for name in ("chiplet", "flat", "tam"):
            result = self.cli(HERE / f"examples/{name}.json")
            self.assertTrue(result["synthetic"])
            self.assertIn("未完成真实 EDA 验证", result["notice"])
            self.assertFalse(result["executable"])
            self.assertEqual(len(result["goals"]), 1 if name == "flat" else 2)
            self.assertEqual(list(result["blockers"]), ["retarget.FIR_2"] if name == "tam" else [])
        profile = self.base / "local.json"
        data = json.loads((HERE / "examples/flat.json").read_text())
        profile.write_text(json.dumps(dict(data, synthetic=False)))
        self.assertTrue(self.cli(profile)["blockers"])
        intent = self.base / "intent.json"
        intent.write_text(json.dumps(dict(schema=1, approved_stages=["prep"])))
        out = self.base / "preview.json"
        (self.base / "tool").write_text("never run")
        profile.write_text(json.dumps(dict(name="local", root=".", stages=[
            dict(id="prep", needs=[], script="tool", tool="dc", outputs=["out"]),
            dict(id="check", needs=["prep"], script="tool", tool="dc", outputs=["out"])])))
        result = self.cli(profile, "--stage", "check", "--intent", intent, "--out", out)
        self.assertEqual(json.loads(out.read_text()), result)
        self.assertEqual(result["run"], ["prep", "check"])
        self.assertEqual(result["needs_approval"], [])
        (self.base / "tool").write_text("different script")
        revised = self.cli(profile, "--stage", "check")
        self.assertNotEqual(result["stage_sha256"]["check"], revised["stage_sha256"]["check"])
        self.assertEqual(revised["needs_approval"], ["prep"])
