"""Graph contracts for different entry points and genuinely independent handoffs."""

import unittest

from dft_agent.flow.graph import closure, derive
from dft_agent.flow.spec import propose

FACTS = dict(
    top="chip",
    input="rtl",
    version="r1",
    level="chip",
    manufacture="wafer",
    topology="flat",
    release="2026.1",
)


def plan(**overrides):
    data, arch = propose({**FACTS, **overrides})
    return derive(data, arch)


def by_id(graph):
    return {row["id"]: row for row in graph}


class FlowGraph(unittest.TestCase):
    def test_two_pass_logic_handoff_and_no_serialization_of_faults(self):
        stages = plan(
            features=["scan", "edt", "occ", "mbist", "ijtag", "repair", "boundary_scan"],
            faults=["stuck", "transition"],
        )
        d = by_id(stages)
        self.assertEqual(d["rtl.access"]["design_id"], "rtl1")
        self.assertEqual(d["rtl.logic"]["design_id"], "rtl2")
        self.assertEqual(d["rtl.logic"]["previous_id"], "rtl1")
        self.assertEqual(d["synthesis"]["previous_id"], "rtl2")
        self.assertIn("scan.insert", d["gate.verify"]["needs"])
        self.assertEqual(d["scan.insert"]["previous_id"], "rtl2")
        self.assertIn("repair_mode", d["rtl.access"]["missing"])
        self.assertIn("memory_libraries", d["rtl.drc"]["missing"])
        self.assertIn("edt.chains", d["rtl.logic"]["missing"])
        self.assertEqual(d["atpg.stuck"]["needs"], d["atpg.transition"]["needs"])
        self.assertEqual(d["sim.stuck"]["needs"], ["atpg.stuck"])
        self.assertEqual(d["sim.transition"]["needs"], ["atpg.transition"])
        sub = closure(stages, "sim.stuck")
        self.assertNotIn("atpg.transition", by_id(sub))
        self.assertNotIn("signoff", by_id(sub))
        self.assertIn("sim.transition", d["signoff"]["needs"])
        self.assertTrue(all(s["blocked_by"] or s["missing"] for s in stages))
        self.assertFalse(any(s["id"].endswith(".occ") for s in stages))
        self.assertTrue(all(s["deliverables"] and s["verify"] for s in stages))
        with self.assertRaises(ValueError):
            closure(stages, "other")

    def test_access_review_matches_only_requested_instruments(self):
        for features, expected in [
            (["ijtag"], "IJTAG"),
            (["boundary_scan"], "边界扫描"),
            (["mbist"], "MBIST"),
        ]:
            stage = by_id(plan(features=features))["rtl.access"]
            self.assertIn(expected, stage["title"])
            if "mbist" not in features:
                self.assertNotIn("memory", stage["verify"])
                self.assertNotIn("存储器", stage["title"])

    def test_one_pass_logic_and_memory_only(self):
        d = by_id(plan(features=["scan", "edt", "occ"], faults=["stuck"]))
        self.assertEqual(d["rtl.logic"]["design_id"], "rtl1")
        self.assertNotIn("rtl.access", d)
        d = by_id(plan(features=["mbist"]))
        self.assertIn("rtl.access", d)
        self.assertIn("access.verify", d)
        self.assertNotIn("scan.insert", d)
        self.assertNotIn("atpg.stuck", d)
        self.assertNotIn("rtl.logic", d)

    def test_no_unasked_reinsertion(self):
        for i, verify in [("scanned", "gate.verify"), ("post_layout", "layout.verify")]:
            stages = plan(input=i, features=["edt", "occ", "scan"], faults=["stuck"])
            self.assertEqual(list(by_id(stages)), [verify, "atpg.stuck", "sim.stuck", "signoff"])
            self.assertIn("tsdb", stages[0]["missing"])
            self.assertIn("netlist", stages[0]["missing"])
        d = by_id(plan(input="synthesized", features=["edt", "scan", "mbist"], faults=["stuck"]))
        self.assertIn("gate.access", d)
        self.assertIn("gate.logic", d)
        self.assertIn("gate.access.map", d["gate.logic"]["needs"])
        self.assertIn("gate.logic.map", d["scan.insert"]["needs"])
        self.assertNotIn("rtl.drc", d)

    def test_hierarchy_shared_patterns_independent_instances(self):
        block = dict(
            name="cpu",
            instances=["i0", "i1"],
            version="v2",
            input="scanned",
            features=["scan"],
            faults=["stuck"],
        )
        stages = plan(
            topology="hierarchical", blocks=[block], features=["edt", "occ", "ssn"], faults=["stuck"]
        )
        d = by_id(stages)
        self.assertEqual(sum(r["id"] == "cpu.atpg.stuck" for r in stages), 1)
        for child in ("i0", "i1"):
            row = d["retarget." + child + ".stuck"]
            self.assertEqual(row["instance"], "chip/" + child)
            self.assertIn("cpu.handoff", row["needs"])
            self.assertIn("ssn.continuity", row["needs"])
        self.assertIn("cpu.handoff", by_id(closure(stages, "rtl.logic")))
        self.assertNotIn("retarget.i1.stuck", by_id(closure(stages, "retarget.i0.stuck")))
        self.assertIn("sim.retarget.i1.stuck", d["signoff"]["needs"])
        self.assertNotIn("retarget.i0.transition", d)

    def test_assembly_separates_internal_external_and_passive(self):
        cpu = dict(
            name="cpu", instances=["a", "b"], role="die", input="scanned", features=["scan"], faults=["stuck"]
        )
        for topology in ("2.5d", "3d", "hybrid"):
            rows = plan(
                topology=topology,
                active=False,
                manufacture="full",
                blocks=[cpu],
                links=[dict(id="lane", **{"from": "a", "to": "b"})],
                features=["scan", "mbist"],
            )
            d = by_id(rows)
            self.assertIn("cpu.handoff", d["assembly.verify"]["needs"])
            self.assertIn("assembly.verify", d["d2d.lane"]["needs"])
            self.assertIn("d2d.lane", d["sim.d2d.lane"]["needs"])
            self.assertIn("retarget.a.stuck", d)
            self.assertIn("retarget.b.stuck", d)
            self.assertIn("link_map", d["d2d.lane"]["missing"])
            self.assertFalse({"rtl.logic", "rtl.access", "scan.insert", "atpg.stuck", "synthesis"} & d.keys())
        rows = plan(
            topology="2.5d",
            active=True,
            manufacture="full",
            blocks=[cpu],
            features=["scan"],
            faults=["stuck"],
        )
        self.assertIn("scan.insert", by_id(rows))
        self.assertIn("links", by_id(rows)["assembly.verify"]["missing"])

    def test_no_fake_instances_and_no_default_fault(self):
        rows = plan(topology="hierarchical", counts={"repeated_cores": 4}, features=["edt", "ssn"])
        self.assertIn("blocks", by_id(rows)["hierarchy.review"]["missing"])
        self.assertFalse(any("retarget" in r["id"] for r in rows))
        self.assertIn("faults", by_id(rows)["atpg.review"]["missing"])
        self.assertNotIn("atpg.stuck", by_id(rows))
        rows = plan(
            features=["occ"],
            clocks={"clk": 10},
            occ={"clk0": "clk"},
            rtl=["chip.v"],
            libraries=["lib.tcelllib"],
        )
        self.assertFalse(by_id(rows)["rtl.drc"]["missing"])
