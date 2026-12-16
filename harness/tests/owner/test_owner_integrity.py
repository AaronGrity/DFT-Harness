"""Regression cases for inconsistent or incomplete submissions."""

import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from dft_agent.core import resources

from tests import samples
from tests.owner.test_delivery import digest, evaluate, item, record, sample
from tests.owner.test_owner_changes import baseline_for_review, reviewed


def native_bundle():
    b = sample(
        item("parent", stage="A", scope=dict(object="unit"), criteria={}, stage_sha256=digest("A")),
        item(
            "child",
            stage="B",
            depends=["parent"],
            scope=dict(object="unit"),
            criteria={},
            stage_sha256=digest("B"),
        ),
    )
    b["origin"] = "field"
    base = b["baseline"]
    base["project_scope_sha256"] = digest("scope")
    base["inputs"] = {"net": digest("net")}
    records = {}
    for name, run in (("parent", "A"), ("child", "B")):
        r = record(b, key=name, rid=run, upstream={} if run == "A" else {"parent": digest(records["A"])})
        r["source"] = dict(
            kind="native", run_id=run, plan_sha256=digest(run + "plan"), published_sha256=digest(run + "pub")
        )
        records[run] = r
    return b


def mock_native(sid, parent_stamp, **changes):
    stage = dict(
        id=sid,
        stage_sha256=digest(sid),
        context=dict(design="unit"),
        configuration="die",
        checks={},
        reads=["net"],
        script=sid + ".do",
        script_sha256=digest(sid + "do"),
        needs=[] if sid == "A" else ["A"],
    )
    plan = dict(
        project_scope=dict(defined=True, unmatched=[], goals=[], blockers=[]),
        stages=[stage],
        input_manifest=dict(net=digest("net")),
    )
    plan.update(changes)
    row = dict(
        id=sid,
        status="PASS",
        exit=0,
        attempt=1,
        inputs={"net": digest("net"), sid + ".do": digest(sid + "do")},
        script_sha256=digest(sid + "do"),
        manifest_sha256=digest(sid + "manifest"),
        upstream={} if sid == "A" else {"A": parent_stamp},
    )
    return plan, dict(attempts=[row], stages=[row])


class Integrity(unittest.TestCase):
    def test_waiver_cannot_erase_an_older_blocker(self):
        from tests.owner.test_owner_changes import exception_case

        b = exception_case()
        blocked = deepcopy(b["records"][0])
        blocked["id"] = "first"
        blocked["source"].update(
            status="BLOCKED", run_id="another", exit=None, coverage_pct={"test_coverage": {"total": 95}}
        )
        b["records"].insert(0, blocked)
        self.assertEqual(evaluate(b)["core"]["state"], "HOLD")

    def test_unconfirmed_gate_is_not_an_approved_coverage_conclusion(self):
        b = sample()
        record(b)
        b.pop("confirmation")
        report = evaluate(b)
        self.assertEqual(report["items"][0]["coverage_decision"], "UNCONFIRMED")
        self.assertEqual(report["items"][0]["attempts"][0]["measurements"]["faults"]["total"], 200)

    def test_a_new_unmapped_project_scope_needs_revalidation(self):
        from dft_agent.owner.delivery import impact

        a = sample()
        a["baseline"]["project_scope_sha256"] = digest("old")
        b = deepcopy(a)
        b["baseline"].update(project_scope_sha256=digest("new"), revision="B2")
        self.assertEqual(impact(a, b)["recheck"], ["sa"])

    def test_no_cross_run_lineage_splice(self):
        b = native_bundle()
        rows = [mock_native("A", None), mock_native("B", digest("Amanifest"))]
        with patch("dft_agent.owner.evidence._checked_run", side_effect=rows):
            self.assertEqual(evaluate(b)["items"][1]["state"], "PASS")
        rows[1] = mock_native("B", digest("old-parent"))
        with patch("dft_agent.owner.evidence._checked_run", side_effect=rows):
            report = evaluate(b)["items"][1]
            self.assertNotEqual(report["state"], "PASS")
            self.assertIn("upstream", str(report["issues"]))

    def test_unmatched_wrong_configuration_or_script_cannot_pass(self):
        for kind in (
            "unmatched",
            "configuration",
            "script",
            "unsupported-mode",
            "missing-parent",
            "missing-dependency",
            "unbound-input",
            "wrong-instance",
            "wrong-path",
            "missing-design",
            "wrong-definition",
            "conflicting-design",
        ):
            with self.subTest(kind=kind):
                b = native_bundle()
                rows = [mock_native("A", None), mock_native("B", digest("Amanifest"))]
                base = b["baseline"]
                req = base["requirements"][1]
                if kind == "unmatched":
                    rows[1][0]["project_scope"]["unmatched"] = ["B"]
                if kind == "configuration":
                    req["scope"]["configuration"] = "package"
                if kind == "script":
                    req["inputs"].append("B.do")
                    base["inputs"]["B.do"] = digest("not-used")
                if kind == "unsupported-mode":
                    req["scope"]["fault_model"] = "transition"
                if kind == "missing-parent":
                    rows[1][1]["stages"][0]["upstream"] = {}
                stage = rows[1][0]["stages"][0]
                if kind == "missing-dependency":
                    stage["needs"] = []
                    rows[1][1]["stages"][0]["upstream"] = {}
                if kind == "unbound-input":
                    rows[1][0]["input_manifest"] = {}
                if kind in ("wrong-path", "wrong-instance", "wrong-definition"):
                    field = kind.removeprefix("wrong-")
                    req["scope"][field] = "expected"
                    stage["context"][field] = "foreign"
                if kind == "missing-design":
                    stage["context"] = {}
                if kind == "conflicting-design":
                    stage["checks"]["design"] = "wrong"
                parent, child = b["records"]
                parent["baseline_sha256"] = digest(base)
                child.update(
                    scope=deepcopy(req["scope"]),
                    baseline_sha256=digest(base),
                    upstream={"parent": digest(parent)},
                )
                with patch("dft_agent.owner.evidence._checked_run", side_effect=rows):
                    self.assertNotEqual(evaluate(b)["items"][1]["state"], "PASS")

    def test_unresolved_blocker_is_not_a_missing_measurement(self):
        b = sample()
        record(b, status="BLOCKED", exit=None)
        record(b, rid="repeat")
        self.assertEqual(evaluate(b)["core"]["state"], "HOLD")

    def test_missing_previously_accepted_receipt_needs_disposition(self):
        b = native_bundle()
        parent = mock_native("A", None)
        row = parent[1]["stages"][0]
        parent[1]["attempts"] = [
            dict(row, status="INCOMPLETE", recorded="PASS", attempt=1),
            dict(row, attempt=2),
        ]
        row["attempt"] = 2
        with patch(
            "dft_agent.owner.evidence._checked_run", side_effect=[parent, mock_native("B", digest("Amanifest"))]
        ):
            rep = evaluate(b)
        self.assertEqual([i["state"] for i in rep["items"]], ["BLOCKED", "BLOCKED"])
        self.assertFalse(rep["items"][0]["attempts"][0]["closed"])

    def test_historical_dependencies_and_explicit_failure_disposition(self):
        for original in ("PASS", "FAIL"):
            b = sample(item(), item("sim", depends=["sa"]))
            first = record(b, rid="p1")
            record(b, "sim", "q1", upstream={"sa": digest(first)}, status=original)
            second = record(b, rid="p2")
            self.assertFalse(evaluate(b)["core"]["ready_for_review"])
            last = record(b, "sim", "q2", upstream={"sa": digest(second)})
            rep = evaluate(b)
            child = rep["items"][1]
            self.assertEqual([a["record"] for a in child["attempts"]], ["q1", "q2"])
            self.assertFalse(child["issues"])
            if original == "FAIL":
                self.assertEqual(rep["core"]["state"], "HOLD")
                old, new = child["attempts"]
                b["closures"] = [
                    dict(
                        by="dft",
                        requirement="sim",
                        baseline_sha256=digest(b["baseline"]),
                        prior=old["attempt_sha256"],
                        replacement=new["attempt_sha256"],
                        cause="superseded parent",
                        action="repeat all simulations",
                        downstream=[],
                    )
                ]
            self.assertTrue(evaluate(b)["core"]["ready_for_review"])
            last["upstream"]["sa"] = digest(first)
            self.assertFalse(evaluate(b)["core"]["ready_for_review"])

    def test_native_replays_keep_the_consumed_historical_manifest(self):
        b = native_bundle()
        parent, child = deepcopy(b["records"])
        parent["id"] = parent["source"]["run_id"] = "parent2"
        child["id"] = child["source"]["run_id"] = "child2"
        child["upstream"] = {"parent": digest(parent)}
        b["records"].extend([parent, child])
        rows = [
            mock_native("A", None),
            mock_native("A", None),
            mock_native("B", digest("Amanifest")),
            mock_native("B", digest("A2")),
        ]
        rows[1][1]["stages"][0]["manifest_sha256"] = digest("A2")
        with patch("dft_agent.owner.evidence._checked_run", side_effect=rows):
            report = evaluate(b)["items"][1]
        self.assertEqual(report["state"], "PASS", report["issues"])
        self.assertEqual(len(report["attempts"]), 2)
        rows[-1][1]["stages"][0]["upstream"] = {"A": digest("Amanifest")}
        with patch("dft_agent.owner.evidence._checked_run", side_effect=rows):
            self.assertNotEqual(evaluate(b)["items"][1]["state"], "PASS")

    def test_other_engineering_owner_cannot_substitute_for_an_independent_reviewer(self):
        b = baseline_for_review()
        b["baseline"]["approvers"].append("dft")
        b["confirmation"]["baseline_sha256"] = digest(b["baseline"])
        record(b)
        b["signoff"] = reviewed(b, "signoff", evaluate(b)["delivery_sha256"])
        b["signoff"]["review"]["by"] = "dft"
        self.assertEqual(evaluate(b)["core"]["state"], "REVIEW")

    def test_missing_facts_cannot_complete_a_dual_review(self):
        from dft_agent.owner.decision import compare

        from tests.owner.test_owner_decision import answer, packet

        q = packet()
        for row in q["evidence"]:
            row["critical"] = False
        result = compare(
            dict(
                start=q,
                first=dict(answer=answer(views={"E1": "unknown"}), independent=True),
                agent=dict(answer=answer(), visible=["E1"], origin="api"),
            )
        )
        self.assertFalse(result["dual_complete"])

    def test_review_uses_owner_facts_without_author_decisions(self):
        from dft_agent.owner.decision import prepare

        b = sample(item(applicable=False, reason="not included at wafer"))
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "bundle"
            f.write_text(json.dumps(b))
            case = prepare(f, None)
        self.assertEqual(case["origin"], "exercise")
        view = json.loads(case["evidence"][0]["text"])
        self.assertFalse(view["applicable"])
        self.assertIn("snapshot", view)
        self.assertIn("waivable", view)
        self.assertNotIn("owner", view)

    def test_demo_does_not_depend_on_site_inputs(self):
        from unittest.mock import patch
        from dft_agent.owner.demo import demo

        with patch.dict(os.environ, DFT_TEST_SITE="/unavailable"), patch(
            "dft_agent.owner.evidence.snapshot", side_effect=AssertionError("unexpected run read")
        ):
            result = demo()
        self.assertEqual(result["origin"], "exercise")
        self.assertTrue(result["complete"])
        self.assertFalse(result["execution_authorized"])
