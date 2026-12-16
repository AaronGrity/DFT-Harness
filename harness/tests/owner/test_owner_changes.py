"""Review exceptions, failed retries, receipt scope and ECO dependencies."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from tests.owner.test_delivery import cli, digest, evaluate, item, record, sample


def baseline_for_review(*items):
    b = sample(*items)
    b["baseline"].update(manual_fallback=True, approvers=["lead", "peer"])
    b["baseline"]["targets"][0]["receiver"] = "integration"
    b["confirmation"]["baseline_sha256"] = digest(b["baseline"])
    return b


def reviewed(b, purpose, subject):
    return dict(
        by="lead",
        reason="replicated the measurement",
        expires_at=400,
        baseline_sha256=digest(b["baseline"]),
        purpose=purpose,
        subject_sha256=subject,
        review=dict(
            route="manual",
            by="peer",
            reason="model unavailable, independent STA review",
            evidence_sha256="c" * 64,
        ),
    )


def exception_case():
    b = baseline_for_review(item(waivable=["test_coverage.total"]))
    record(b, coverage_pct={"test_coverage": {"total": 87}})
    a = evaluate(b)["items"][0]["attempts"][0]
    waiver = reviewed(b, "waiver", a.get("attempt_sha256"))
    waiver.update(
        requirement="sa",
        metrics=["test_coverage.total"],
        risk="uncovered faults",
        invalid_if="any netlist change",
        expires_at=200,
    )
    b["waivers"] = [waiver]
    b["signoff"] = reviewed(b, "signoff", evaluate(b).get("delivery_sha256"))
    return b


def receipt(b, key="fir1"):
    target = next(t for t in b["baseline"]["targets"] if t["id"] == key)
    return dict(
        target=key,
        by=target["receiver"],
        baseline_sha256=digest(b["baseline"]),
        delivery_sha256=evaluate(b).get("delivery_sha256"),
        binding=deepcopy(target),
        loaded=True,
        replay="PASS",
        load_sha256=digest(["load", key]),
        replay_sha256=digest(["compare", key]),
    )


class Changes(unittest.TestCase):
    def test_shared_input_eco(self):
        b = sample(
            item(inputs=["mux"]),
            item("tdf", inputs=["mux"]),
            item("sim", depends=["sa", "tdf"]),
            item("unrelated", inputs=["net"]),
        )
        b["baseline"]["inputs"]["mux"] = "a" * 64
        updated = deepcopy(b)
        updated["baseline"].update(snapshot="V2", revision="B2")
        updated["baseline"]["inputs"]["mux"] = "c" * 64
        from dft_agent.owner.delivery import impact

        result = impact(b, updated)
        self.assertEqual(result["recheck"], ["sa", "tdf", "sim"])
        self.assertEqual(result["review_reuse"], ["unrelated"])
        self.assertEqual(result["changed_inputs"], ["mux"])
        self.assertFalse(result["execution_authorized"])
        with tempfile.TemporaryDirectory() as folder:
            previous, current = Path(folder) / "before", Path(folder) / "after"
            previous.write_text(json.dumps(b))
            current.write_text(json.dumps(updated))
            p = cli("impact", "--before", previous, "--after", current)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout), result)
        b["baseline"]["block"] = "unrelated"
        with self.assertRaises(ValueError):
            impact(b, updated)

    def test_same_baseline_retry_invalidates_downstream_and_receipts(self):
        from dft_agent.owner.delivery import impact

        b = baseline_for_review(item(), item("sim", depends=["sa"]), item("independent"))
        parent = record(b, rid="p1")
        record(b, "sim", "s1", upstream={"sa": digest(parent)})
        record(b, "independent", "i1")
        with_receipt = deepcopy(b)
        with_receipt["receipts"] = [receipt(b)]
        self.assertTrue(evaluate(with_receipt)["top"]["complete"])
        self.assertFalse(impact(b, with_receipt)["renew_receipts"])
        revised = deepcopy(with_receipt)
        parent = record(revised, rid="p2")
        self.assertFalse(evaluate(revised)["top"]["complete"])
        change = impact(with_receipt, revised)
        self.assertEqual(change["recheck"], ["sa", "sim"])
        self.assertEqual(change["review_reuse"], ["independent"])
        self.assertTrue(change["renew_receipts"])
        record(revised, "sim", "s2", upstream={"sa": digest(parent)})
        self.assertTrue(evaluate(revised)["core"]["ready_for_review"])
        self.assertTrue(impact(b, revised)["renew_receipts"])

    def test_disposition_and_unavailable_sources_need_review(self):
        from dft_agent.owner.delivery import impact

        b = exception_case()
        revised = deepcopy(b)
        revised["waivers"][0]["risk"] = "risk accepted for a different reason"
        self.assertEqual(impact(b, revised)["recheck"], ["sa"])
        self.assertTrue(impact(b, revised)["renew_receipts"])
        unavailable = sample()
        record(unavailable, kind="native", run="unavailable")
        result = impact(unavailable, unavailable)
        self.assertEqual(result["recheck"], ["sa"])
        self.assertEqual(result["unverified"], ["sa"])
        self.assertTrue(result["renew_receipts"])

    def test_baseline_and_top_changes(self):
        from dft_agent.owner.delivery import impact

        b = sample()
        revised = deepcopy(b)
        revised["baseline"]["requirements"][0]["criteria"]["coverage"]["test_coverage.total"] = 86
        self.assertTrue(impact(b, revised)["version_conflict"])
        revised["baseline"]["revision"] = "B2"
        self.assertEqual(impact(b, revised)["recheck"], ["sa"])
        revised = deepcopy(b)
        revised["baseline"]["targets"][0]["path"] = "ssn"
        self.assertEqual(impact(b, revised)["changed_targets"], ["fir1"])
        revised = deepcopy(b)
        revised["baseline"]["snapshot"] = "V2"
        self.assertEqual(impact(b, revised)["recheck"], ["sa"])

    def test_waiver_expiry(self):
        from dft_agent.owner.delivery import evaluate as check

        b = exception_case()
        r = check(b, 199)
        self.assertEqual(r["core"]["state"], "RECOMMEND_WITH_EXCEPTION")
        self.assertEqual(r["items"][0]["attempts"][0]["status"], "FAIL")
        self.assertFalse(r["signoff_granted"])
        self.assertEqual(check(b, 200)["core"]["state"], "HOLD")
        for change in [
            dict(by="outsider"),
            dict(metrics=["atpg_effectiveness.total"]),
            dict(baseline_sha256="e" * 64),
            dict(review={}),
            dict(expires_at=True),
            dict(risk=""),
            dict(purpose="signoff"),
        ]:
            other = deepcopy(b)
            other["waivers"][0].update(change)
            self.assertEqual(evaluate(other)["core"]["state"], "HOLD")

    def test_waiver_cannot_clear_hard_failures(self):
        for change in (dict(status="FAIL"), dict(exit=2), dict(exit=None), dict(report_sha256=None)):
            b = exception_case()
            b["records"][0]["source"].update(change)
            waiver = b.pop("waivers")[0]
            waiver["subject_sha256"] = evaluate(b)["items"][0]["attempts"][0].get("attempt_sha256")
            b["waivers"] = [waiver]
            self.assertEqual(evaluate(b)["core"]["state"], "HOLD")

    def test_same_attempt_approvals_expire_on_new_evidence(self):
        b = baseline_for_review()
        record(b)
        b["signoff"] = reviewed(b, "signoff", evaluate(b).get("delivery_sha256"))
        self.assertEqual(evaluate(b)["core"]["state"], "RECOMMEND_SUBMIT")
        b["records"][0]["source"]["report_sha256"] = "e" * 64
        self.assertEqual(evaluate(b)["core"]["state"], "REVIEW")

    def test_automatic_recovery_only_for_missing_then_complete_evidence(self):
        b = sample()
        record(b, exit=None)
        record(b, rid="repeat")
        self.assertTrue(evaluate(b)["core"]["ready_for_review"])
        record(b, rid="aborted", status="INCOMPLETE")
        self.assertFalse(evaluate(b)["core"]["ready_for_review"])

    def test_failure_closure_requires_explanation_and_downstream(self):
        b = sample(item(), item("sim", depends=["sa"]))
        record(b, exit=1)
        good = record(b, rid="retry")
        record(b, "sim", "down", upstream={"sa": digest(good)})
        old, new = evaluate(b)["items"][0]["attempts"]
        close = dict(
            by="dft",
            requirement="sa",
            baseline_sha256=digest(b["baseline"]),
            prior=old.get("attempt_sha256"),
            replacement=new.get("attempt_sha256"),
            cause="stale sim library",
            action="rebuild library and verify scope",
            downstream=[],
        )
        b["closures"] = [close]
        self.assertEqual(evaluate(b)["core"]["state"], "HOLD")
        close["downstream"].append("sim")
        result = evaluate(b)
        self.assertTrue(result["core"]["ready_for_review"])
        self.assertEqual(result["items"][0]["attempts"][0]["status"], "FAIL")
        close["by"] = "unassigned"
        self.assertFalse(evaluate(b)["core"]["ready_for_review"])

    def test_independent_receipt(self):
        b = baseline_for_review()
        t = b["baseline"]["targets"]
        t.append(dict(t[0], id="fir2", instance="top/fir_2"))
        b["confirmation"]["baseline_sha256"] = digest(b["baseline"])
        record(b)
        b["receipts"] = [receipt(b)]
        self.assertFalse(evaluate(b)["top"]["complete"])
        b["receipts"].append(receipt(b, "fir2"))
        self.assertTrue(evaluate(b)["top"]["complete"])
        for change in (
            dict(by="dft"),
            dict(replay="NOT_RUN"),
            dict(binding=t[0]),
            dict(delivery_sha256="e" * 64),
            dict(loaded=1),
            dict(replay_sha256=b["receipts"][0]["replay_sha256"]),
        ):
            other = deepcopy(b)
            other["receipts"][1].update(change)
            self.assertFalse(evaluate(other)["top"]["complete"], change)
            self.assertTrue(evaluate(other)["core"]["ready_for_review"])

    def test_text_recommendation_shows_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "delivery"
            p.write_text(json.dumps(sample()))
            r = cli("review", "--bundle", p, "--format", "text")
            self.assertEqual(r.returncode, 0, r.stderr)
            for tag in ["NEED_EVIDENCE", "dft", "sa", "fir1", "核级", "顶层"]:
                self.assertIn(tag, r.stdout.decode())

    def test_disclose_waiver_risk_and_expiry(self):
        from dft_agent.cli.owner import handoff
        from dft_agent.owner.delivery import evaluate as check

        b = exception_case()
        for part in ("uncovered faults", "lead", "200", "any netlist change"):
            self.assertIn(part, handoff(check(b, 100)))
        self.assertIn("expired", str(check(b, 301)["items"][0]["issues"]))

    def test_unmapped_change_needs_impact_review(self):
        from dft_agent.owner.delivery import impact

        before = sample()
        after = deepcopy(before)
        after["baseline"].update(snapshot="V2", revision="B2")
        after["baseline"]["inputs"]["new_lib"] = "d" * 64
        self.assertEqual(impact(before, after)["recheck"], ["sa"])

    def test_unconfirmed_exception_cannot_unlock_other_deliverables(self):
        b = exception_case()
        b["waivers"][0]["by"] = "dft"
        self.assertEqual(evaluate(b)["items"][0]["state"], "FAIL")
        self.assertTrue(evaluate(b)["items"][0]["issues"])
