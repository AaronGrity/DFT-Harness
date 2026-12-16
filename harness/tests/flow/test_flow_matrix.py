"""Regression across each supported entry and feature set. No EDA or site assets."""

import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.flow.draft import compile_design, review_profile
from dft_agent.flow.planning import plan_view
from dft_agent.flow.report import bundle
from dft_agent.flow.spec import FEATURES
from dft_agent.project.intent import INPUTS

from tests.flow.test_flow_graph import FACTS


class FlowMatrix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def inspect(self, req, roundtrip=False):
        doc, spec, files = compile_design(self.root, req)
        plan = plan_view(self.root, review_profile(doc, spec))
        self.assertTrue(plan["draft_only"])
        self.assertFalse(plan["run"])
        self.assertEqual(plan["blockers"], doc["blockers"])
        self.assertEqual([r["id"] for r in doc["stages"]], [r["id"] for r in plan["stages"]])
        self.assertTrue(all("\nerror {" in body for body in files.values()))
        if roundtrip:
            payload = bundle(doc, spec, files)
            rebuilt = compile_design(self.root, json.loads(payload["config/design.json"]))
            self.assertEqual(payload, bundle(*rebuilt))
        return doc["stages"]

    def test_entries_and_feature_subsets_without_design_sources(self):
        for entry in INPUTS:
            for mask in range(1 << len(FEATURES)):
                features = [v for i, v in enumerate(FEATURES) if mask & (1 << i)]
                with self.subTest(entry=entry, features=features):
                    rows = self.inspect(
                        dict(
                            FACTS,
                            input=entry,
                            features=features,
                            faults=["stuck", "transition"] if "scan" in features else [],
                        ),
                        roundtrip=mask % 25 == 0,
                    )
                    if entry in ("scanned", "post_layout"):
                        self.assertFalse(
                            any(r["task"] in ("logic", "scan", "access", "synthesis") for r in rows)
                        )

    def test_instances_and_links_survive_reopened_assembly(self):
        for kind in ("2.5d", "3d", "hybrid"):
            for active in (True, False):
                for n in (1, 4, 16, 32, 50):
                    with self.subTest(kind=kind, active=active, instances=n):
                        blocks = [
                            dict(
                                name="chiplet",
                                role="die",
                                input="scanned",
                                instances=[f"cpu_{j}" for j in range(n)],
                                faults=["stuck", "transition"],
                            ),
                            dict(
                                name="io", role="bridge", input="rtl", instances=["io_a"], features=["mbist"]
                            ),
                        ]
                        links = [{"id": "pair" + str(j), "from": "io_a", "to": f"cpu_{j}"} for j in range(n)]
                        rows = self.inspect(
                            dict(top="pkg", topology=kind, blocks=blocks, active=active, links=links),
                            roundtrip=n == 4,
                        )
                        self.assertEqual(sum(r["task"] == "retarget" for r in rows), n * 2)
                        self.assertEqual(sum(r["task"] == "interconnect" for r in rows), n)
                        self.assertEqual(any(r["id"] == "rtl.drc" for r in rows), active)
