import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.project.access import trace
from dft_agent.project.engineering import review
from dft_agent.project.intent import normalize
from dft_agent.project.observations import read_export


class Access(unittest.TestCase):
    def setUp(self):
        self.base = Path(__file__).resolve().parents[2] / "examples"

    def load(self, name, index=0):
        data = json.loads((self.base / (name + ".json")).read_text())
        self.model = normalize(self.base, data, {})
        self.goal = self.model["goals"][index]
        self.route = self.model["paths"][index]
        self.obs = self.model["observations"]
        self.state = self.obs["paths"][self.goal["path"]]
        if name == "chiplet":
            src = self.model["sources"][1]
            self.obs["links"] = read_export(self.base / src["path"], src)

    def result(self):
        return trace(self.model, self.goal, self.obs)

    def check(self, key):
        family, _, case = key.partition("/")
        if family in ("hybrid", "stack"):
            self.load("hybrid")
            if case == "no-return":
                self.route["edges"].pop()
            elif case.startswith("wrong-"):
                self.state[case[6:]] = "other"
        elif family in ("bond", "scan_capture"):
            self.load("chiplet", 1)
            if case == "external":
                self.route["view"] = self.state["view"] = "external"
            elif case == "no-enable":
                del self.state["enable"]
            elif family == "scan_capture":
                self.route.update(method="scan_capture")
                for row in self.route, self.state:
                    del row["view"], row["enable"]
                self.state["capture"] = self.state["visible"]
        else:
            self.load("tam", int(case == "FIR_2"))
            if case == "no-isolation":
                del self.state["isolation"]
            if family == "ssn":
                self.ssn()
                if case == "wrong-mux":
                    self.obs["ssn_access"]["continuity"]["verify"]["selections"][0] = ("mux_inst.setup", "0")
                else:
                    del self.obs["ssn_access"]
        return self.result()

    def test_instance_and_return(self):
        self.assertTrue(self.check("tam/FIR_1")["reachable"])
        self.assertFalse(self.check("tam/FIR_2")["reachable"])
        self.assertTrue(self.check("hybrid/loop")["reachable"])
        self.assertIn("return", self.check("hybrid/no-return")["missing"])

    def test_views_and_selection(self):
        for key in ("bond/all_ports-enabled", "scan_capture", "stack/full"):
            self.assertTrue(self.check(key)["reachable"], key)
        del self.state["clock"]
        self.assertFalse(self.result()["reachable"])
        for key in ("bond/external", "bond/no-enable", "stack/wrong-graybox",
                    "stack/wrong-dwr", "ssn/wrong-mux", "ssn/no-pdl", "tam/no-isolation"):
            self.assertFalse(self.check(key)["reachable"], key)

    def ssn(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "top.v").write_text("FIR FIR_1();")
        (base / "setup.pdl").write_text("iProc select {} { iCall mux_inst.setup select_secondary_bus 1 }")
        (base / "verify.tcl").write_text("Multiplexer(mux){DesignInstance(FIR_1)}\n"
                                         "source setup.pdl\nSSNContinuityVerify(x){ iCall(select) }")
        report = review(base, dict(name="test", top="top.v", instances={"FIR_1": "FIR"},
                                   stages=[dict(id="verify", script="verify.tcl", tool="tessent")]))
        self.obs["ssn_access"] = report["ssn_access"]
        self.route.update(method="ssn", pdl="select", pdl_mux="mux_inst.setup", mux="mux", selection="1")
        self.state.update(mux="mux", selection="1")

    def test_pdl_is_static(self):
        self.load("tam")
        self.ssn()
        self.assertTrue(self.result()["reachable"])
        self.assertIsNone(self.obs["ssn_access"]["measured_continuity"])

    def test_endpoint_evidence(self):
        self.load("chiplet", 1)
        self.obs["links"][1]["to"] = "B[0]"
        self.assertFalse(self.result()["reachable"])
        self.load("chiplet", 1)
        self.state["visible"].pop()
        self.assertFalse(self.result()["reachable"])
        self.check("scan_capture")
        del self.state["capture"]
        self.assertFalse(self.result()["reachable"])

    def test_direct_and_scope(self):
        self.load("flat")
        self.assertTrue(self.result()["reachable"])
        self.assertFalse(trace(self.model, self.goal, {})["reachable"])
        self.model["instances"][0].update(black_box=True, visible=["scan_in"])
        self.assertFalse(self.result()["reachable"])
        self.assertEqual(self.result()["visible"], ["scan_in"])
        self.load("tam")
        self.goal["instance"] = "top/FIR_2"
        self.assertFalse(self.result()["reachable"])
        self.load("hybrid")
        self.model["assembly"]["id"] = "partial"
        self.assertFalse(self.result()["reachable"])

    def test_mode_revisit_and_conditions(self):
        self.load("hybrid")
        edges = self.route["edges"]
        # First arrival cannot return. A mode transition around the loop can.
        edges.insert(0, {"from": self.route["entry"], "to": "pkg/io"})
        self.assertTrue(self.result()["reachable"])
        self.state["bypass"] = True
        self.assertIn("bypass", self.result()["missing"])
        self.state["bypass"] = False
        self.model["manufacture"] = "partial"
        self.assertFalse(self.result()["reachable"])

    def test_synthetic_and_single_link_scope(self):
        self.load("chiplet", 1)
        self.goal["link"] = "lane0"
        self.obs["links"].pop()
        self.assertTrue(self.result()["reachable"])
        self.model["synthetic"] = False
        self.assertFalse(self.result()["reachable"])
        self.obs["synthetic"] = False
        self.assertFalse(self.result()["reachable"])

    def test_intermediate_visibility(self):
        self.load("hybrid")
        base = next(row for row in self.model["instances"] if row["path"] == "pkg/base")
        base.update(black_box=True, visible=[])
        self.assertFalse(self.result()["reachable"])
        for edge in self.route["edges"]:
            for side in ("from", "to"):
                if edge[side] == "pkg/base":
                    edge[side] = "pkg/base/TAP"
        self.assertFalse(self.result()["reachable"])
        base["visible"] = ["TAP"]
        self.assertTrue(self.result()["reachable"])

    def test_reset_requires_integer_observations(self):
        self.load("tam")
        for value in (False, 0.0):
            self.state["reset"] = {"rst": value}
            self.assertIn("reset", self.result()["missing"])
