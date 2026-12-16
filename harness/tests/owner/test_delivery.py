"""Offline acceptance tests. Synthetic checks never confer any site privilege."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from dft_agent.core import resources

from tests import samples
from tests.runs.test_supervision import BINARY, LocalPilot, sha


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def item(name="sa", **overrides):
    base = dict(
        id=name,
        owner="dft",
        domain="atpg",
        kind="run",
        stage="fir." + name,
        scope=dict(object="fir", mode="internal", fault_model="stuck_at" if name == "sa" else "transition"),
        depends=[],
        inputs=["net"],
        criteria={"coverage": {"test_coverage.total": 90}},
    )
    return dict(base, **overrides)


def sample(*items):
    baseline = dict(
        project_id="demo",
        block="fir",
        revision="B1",
        snapshot="V1",
        approvers=["lead"],
        inputs={"net": "b" * 64},
        requirements=list(items or [item()]),
        targets=[dict(id="fir1", instance="top/fir_1", configuration="wafer", path="tam")],
    )
    return dict(
        schema=1,
        origin="exercise",
        baseline=baseline,
        confirmation=dict(by="lead", baseline_sha256=digest(baseline)),
        records=[],
    )


def record(bundle, key="sa", rid="rec1", upstream=None, **facts):
    b = bundle["baseline"]
    req = next(x for x in b["requirements"] if x["id"] == key)
    values = dict(
        kind="exercise",
        run_id="run-" + rid,
        attempt=1,
        status="PASS",
        exit=0,
        report_sha256=digest(rid),
        coverage_pct=dict(test_coverage=dict(total=91, relevant=97)),
        faults=dict(total=200, relevant=110),
    )
    rec = dict(
        id=rid,
        requirement=key,
        baseline_sha256=digest(b),
        scope=deepcopy(req["scope"]),
        upstream=upstream or {},
        source=dict(values, **facts),
    )
    bundle["records"].append(rec)
    return rec


def evaluate(bundle):
    from dft_agent.owner.delivery import evaluate as check

    return check(bundle, 100)


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", resources.HOME / "agent.py", "owner", *args], capture_output=True, timeout=45
    )


class Delivery(unittest.TestCase):
    def test_separate_modes(self):
        b = sample(item(), item("tdf"))
        record(b)
        orig = deepcopy(b)
        r = evaluate(b)
        self.assertEqual(b, orig)
        self.assertEqual([x["state"] for x in r["items"]], ["PASS", "INCOMPLETE"])
        self.assertEqual(r["core"]["state"], "NEED_EVIDENCE")
        record(b, "tdf", "rec2")
        r = evaluate(b)
        self.assertTrue(r["core"]["ready_for_review"])
        self.assertEqual(r["core"]["state"], "REVIEW")
        self.assertFalse(r["top"]["complete"])
        self.assertNotIn("competency", r)
        self.assertFalse(r["execution_authorized"])
        self.assertFalse(r["signoff_granted"])
        self.assertEqual(r["origin"], "exercise")
        self.assertEqual(r["baseline_sha256"], digest(b["baseline"]))

    def test_unconfirmed_baseline(self):
        b = sample()
        record(b)
        for approval in (
            None,
            dict(by="lead", baseline_sha256="d" * 64),
            dict(by="dft", baseline_sha256=digest(b["baseline"])),
        ):
            b["confirmation"] = approval
            self.assertEqual(evaluate(b)["core"]["state"], "UNCONFIRMED")
        b["origin"] = "field"
        self.assertFalse(evaluate(b)["site_verified"])
        self.assertFalse(evaluate(b)["core"]["ready_for_review"])

    def test_no_evidence_splice(self):
        b = sample()
        rec = record(b, exit=None)
        record(b, rid="second", report_sha256=None)
        self.assertEqual(evaluate(b)["items"][0]["state"], "INCOMPLETE")
        for change in [
            dict(scope=dict(object="fir2")),
            dict(baseline_sha256="d" * 64),
            dict(upstream=dict(stale="1" * 64)),
        ]:
            old = deepcopy(rec)
            rec.update(change)
            self.assertFalse(evaluate(b)["core"]["ready_for_review"])
            rec.update(old)
        rec["source"]["exit"] = 5
        self.assertEqual(evaluate(b)["core"]["state"], "HOLD")

    def test_same_attempt_or_mode_not_counted_twice(self):
        b = sample()
        record(b)
        record(b, rid="clone", run_id="run-rec1")
        with self.assertRaises(ValueError):
            evaluate(b)

    def test_retry_needs_resolution(self):
        b = sample()
        record(b, status="FAIL", exit=2)
        record(b, rid="good")
        r = evaluate(b)
        self.assertEqual(r["core"]["state"], "HOLD")
        self.assertEqual([x["status"] for x in r["items"][0]["attempts"]], ["FAIL", "PASS"])

    def test_coverage_denominator_and_sample_population(self):
        b = sample()
        x = record(
            b,
            coverage_pct={
                "test_coverage": {"total": 87.5, "relevant": 96.0},
                "atpg_effectiveness": {"total": 98.0},
            },
        )
        self.assertEqual(evaluate(b)["items"][0]["state"], "FAIL")
        del x["source"]["coverage_pct"]["test_coverage"]["total"]
        self.assertEqual(evaluate(b)["items"][0]["state"], "INCOMPLETE")
        x["source"].update(coverage_pct={"test_coverage": {"total": 100}}, faults={"total": 0})
        self.assertEqual(evaluate(b)["items"][0]["state"], "INCOMPLETE")
        b = sample(item(criteria={"compares": {"parallel": 96, "serial": 96}}))
        record(b, compares=dict(parallel=96, serial=4))
        self.assertEqual(evaluate(b)["items"][0]["state"], "FAIL")

    def test_dag_and_actual_parent(self):
        b = sample(item(), item("sim", domain="debug", depends=["sa"], criteria={"simulations": 2}))
        x = record(b)
        y = record(b, "sim", "rec2", upstream={"sa": "0" * 64}, simulations=2)
        self.assertFalse(evaluate(b)["core"]["ready_for_review"])
        y["upstream"]["sa"] = digest(x)
        self.assertTrue(evaluate(b)["core"]["ready_for_review"])
        x["source"].update(exit=1)
        self.assertEqual([r["state"] for r in evaluate(b)["items"]], ["FAIL", "BLOCKED"])
        b["baseline"]["requirements"][0]["depends"] = ["sim"]
        with self.assertRaises(ValueError):
            evaluate(b)

    def test_strict_review_file(self):
        with tempfile.TemporaryDirectory() as directory:
            name = Path(directory) / "test.json"
            name.write_text('{"schema":1,"schema":1}')
            self.assertEqual(cli("review", "--bundle", name).returncode, 1)
            b = sample()
            b["records"].append(dict(status="PASS"))
            name.write_text(json.dumps(b))
            self.assertEqual(cli("review", "--bundle", name).returncode, 1)
            b = sample()
            record(b)
            name.write_text(json.dumps(b))
            p = cli("review", "--bundle", name)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout), evaluate(b))

    def test_checklist_distinguishes_measurement_and_gate(self):
        b = sample(item(criteria={}))
        record(b)
        self.assertEqual(evaluate(b)["items"][0].get("coverage_decision"), "UNSPECIFIED")
        b = sample()
        record(b, risks=["fault_injection"])
        self.assertFalse(evaluate(b)["core"]["ready_for_review"])

    def test_document_requires_independent_review_and_intact_file(self):
        from dft_agent.owner.delivery import evaluate as check

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            doc = base / "protocol.md"
            doc.write_text("shift protocol rev1")
            b = sample(item(domain="architecture", kind="document", criteria={}))
            x = record(b)
            x["source"] = dict(
                kind="document",
                file="protocol.md",
                sha256=sha(doc),
                by="lead",
                reason="reviewed spec D1",
                verdict="PASS",
            )

            def result():
                return check(b, 100, base=base)["items"][0]

            self.assertEqual(result()["state"], "PASS")
            x["source"]["by"] = "dft"
            self.assertEqual(result()["state"], "INCOMPLETE")
            x["source"]["by"] = "lead"
            doc.write_text("shift protocol rev2")
            self.assertEqual(result()["state"], "INCOMPLETE")

    def test_unexplained_exclusions_and_unknown_keys_fail_closed(self):
        for bad in (
            item(applicable=False),
            item(criteria={"coverage": {"atpg_effectiveness.total": 98}}),
            item(criteria={"simulations": True}),
            item(inputs=["absent"]),
            item(owner=""),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate(sample(bad))
        self.assertFalse(
            evaluate(sample(item(applicable=False, reason="missing feature")))["core"]["ready_for_review"]
        )

    def test_integrity_alert_cannot_be_hidden_by_exclusion(self):
        b = sample(item(), item("tdf", applicable=False, reason="wafer only"))
        record(b)
        record(b, "tdf", "bad", exit=1)
        self.assertEqual(evaluate(b)["core"]["state"], "HOLD")

    def test_brief_never_turns_a_missing_exit_into_a_pass(self):
        from tests.runs.test_history import History

        history = History()
        history.setUp()
        self.addCleanup(history.doCleanups)
        history.project()
        (history.run_dir / "a.exit").unlink()
        response = cli("brief", "--run-dir", history.run_dir)
        self.assertEqual(response.returncode, 0, response.stderr)
        brief = json.loads(response.stdout)
        self.assertFalse(brief["full_flow"]["complete"])
        self.assertFalse(brief["signoff_granted"])
        self.assertIsNone(brief["tasks"][0]["exit"])


@unittest.skipUnless(BINARY.exists(), "debug supervisor required")
class NativeDelivery(LocalPilot):
    def test_reverified_from_attempt_not_summary(self):
        path = self.freeze_plan([("sa", [], ":")])
        self.approve(path)
        self.invoke("run", "--plan", path)
        plan = json.loads(path.read_bytes())
        expected = plan["stages"][0]["stage_sha256"]
        b = sample(
            item(
                kind="run",
                stage="sa",
                stage_sha256=expected,
                criteria={},
                domain="scan",
                scope={"object": "core"},
            )
        )
        b["origin"] = "field"
        b["baseline"].update(
            project_id="pilot",
            block="core",
            snapshot="one",
            project_scope_sha256=plan["project_scope"]["sha256"],
        )
        b["confirmation"]["baseline_sha256"] = digest(b["baseline"])
        x = record(b)
        x["source"] = dict(
            kind="native",
            run_id="run1",
            plan_sha256=sha(path),
            published_sha256=sha(self.run_dir / "published.json"),
        )
        target = self.control / "delivery.json"

        def review():
            target.write_text(json.dumps(b))
            return self.invoke("owner", "review", "--bundle", target)

        # The sample's default "net" was never an input to this native job.
        self.assertEqual(review()["items"][0]["state"], "INCOMPLETE")
        b["baseline"]["inputs"] = {"sa.sh": plan["stages"][0]["script_sha256"]}
        b["baseline"]["requirements"][0]["inputs"] = ["sa.sh"]
        b["confirmation"]["baseline_sha256"] = x["baseline_sha256"] = digest(b["baseline"])
        result = review()
        self.assertEqual(result["items"][0]["state"], "PASS")
        self.assertFalse(result["site_verified"])
        self.assertFalse(result["core"]["ready_for_review"])
        x["source"]["plan_sha256"] = "0" * 64
        self.assertNotEqual(review()["items"][0]["state"], "PASS")
        x["source"]["plan_sha256"] = sha(path)
        next(self.run_dir.glob("attempts/sa/*/case/sa.v")).write_text("different")
        self.assertNotEqual(review()["items"][0]["state"], "PASS")
