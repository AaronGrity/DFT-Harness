"""Block delivery evidence, separate from running jobs and model advice."""

import time
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.records import (
    fields,
    load,
    names,
    number,
    schema,
    sha,
    text,
    valid_sha,
)
from dft_agent.owner import evidence as owner_evidence
from dft_agent.owner import review as owner_review
from dft_agent.owner.review import DOMAINS
from dft_agent.owner.site import attested

METRICS = {k + "." + d for k in ("test_coverage", "fault_coverage") for d in ("total", "relevant")}


def _criteria(criteria):
    fields(criteria, (), ("coverage", "compares", "scan_chains", "simulations"))
    for key, expected in criteria.items():
        if key == "simulations":
            require(type(expected) is int and expected > 0, "invalid simulation count")
            continue
        require(type(expected) is dict and expected, "missing gate values")
        for label, value in expected.items():
            if key == "coverage":
                require(label in METRICS and number(value) and 0 <= value <= 100, "invalid coverage gate")
            else:
                require(text(label) and type(value) is int and value > 0, "invalid count gate")


def _requirements(b):
    fields(
        b,
        ("project_id", "block", "revision", "snapshot", "inputs", "approvers", "requirements", "targets"),
        ("project_scope_sha256", "manual_fallback"),
    )
    require(
        all(text(b[k]) for k in ("project_id", "block", "revision", "snapshot"))
        and names(b["approvers"], empty=False)
        and type(b["inputs"]) is dict
        and all(text(k) and valid_sha(v) for k, v in b["inputs"].items()),
        "invalid baseline",
    )
    require(isinstance(b["requirements"], list) and b["requirements"], "empty baseline")
    index = {}
    for req in b["requirements"]:
        fields(
            req,
            ("id", "kind", "domain", "scope", "inputs", "depends", "owner", "criteria"),
            ("stage", "stage_sha256", "applicable", "reason", "waivable"),
        )
        key = req["id"]
        require(
            text(key)
            and key not in index
            and text(req["owner"])
            and req["domain"] in DOMAINS
            and req["kind"] in ("run", "document")
            and names(req["depends"])
            and names(req["inputs"])
            and set(req["inputs"]) <= b["inputs"].keys()
            and type(req["scope"]) is dict
            and text(req["scope"].get("object"))
            and all(text(k) and text(v) for k, v in req["scope"].items()),
            "invalid requirement",
        )
        require(
            type(req.get("applicable", True)) is bool
            and (req.get("applicable", True) or text(req.get("reason"))),
            "unexplained exclusion",
        )
        if req["kind"] == "run":
            require(text(req.get("stage")), "required stage id")
        else:
            require(not req["criteria"], "document cannot satisfy measurement gates")
        _criteria(req["criteria"])
        allowed = req.get("waivable", [])
        require(
            names(allowed) and set(allowed) <= req["criteria"].get("coverage", {}).keys(),
            "only explicit coverage gates may be waived",
        )
        index[key] = req
    ordered, active = [], set()
    seen = set()

    def visit(key):
        require(key in index and key not in active, "cycle or unknown prerequisite")
        if key not in seen:
            active.add(key)
            for parent in index[key]["depends"]:
                visit(parent)
            active.remove(key)
            seen.add(key)
            ordered.append(index[key])

    for key in index:
        visit(key)
    return ordered


def _check(req, facts):
    """Preserve raw outcomes. Assess only metrics defined by this delivery baseline."""
    raw = facts["status"]
    failed = list(facts.get("scope_conflicts", ()))
    missing = list(facts.get("unverified", ()))
    code = facts.get("exit")
    if req["kind"] == "run":
        if type(code) is not int:
            missing.append("native_exit")
        elif code != 0:
            failed.append("native_exit")
    if not valid_sha(facts.get("report_sha256")):
        missing.append("report_sha256")
    criteria = req["criteria"]
    for metric, limit in criteria.get("coverage", {}).items():
        name, column = metric.split(".")
        value = facts.get("coverage_pct", {}).get(name, {}).get(column)
        count = facts.get("faults", {}).get(column)
        if not number(value) or not 0 <= value <= 100 or type(count) is not int or count <= 0:
            missing.append(metric)
        elif value < limit:
            failed.append(metric)
    for key in ("scan_chains", "compares"):
        for name, required in criteria.get(key, {}).items():
            count = facts.get(key, {}).get(name)
            if type(count) is not int or count < 0:
                missing.append(key + "." + name)
            elif count != required:
                failed.append(key + "." + name)
    if "simulations" in criteria:
        if type(facts.get("simulations")) is not int:
            missing.append("simulations")
        elif facts["simulations"] != criteria["simulations"]:
            failed.append("simulations")
    if raw == "FAIL":
        failed.append("stage_failure")
    recorded = facts.get("recorded_status")
    if recorded == "FAIL" and raw != "FAIL":
        failed.append("recorded_failure")
    if recorded == "BLOCKED" and raw != "BLOCKED":
        missing.append("recorded_blocker")
    if "fault_injection" in facts.get("risks", []):
        missing.append("non_injected_attempt")
    if raw not in ("PASS", "FAIL", "BLOCKED"):
        missing.append("stage_completion")
    state = "FAIL" if failed else "BLOCKED" if raw == "BLOCKED" else "INCOMPLETE" if missing else "PASS"
    return dict(
        raw_status=raw,
        **({"observed_scope": facts["observed_scope"]} if "observed_scope" in facts else {}),
        **({"recorded_status": recorded} if recorded else {}),
        status=state,
        failed=failed,
        missing=missing,
        exit=code,
        report_sha256=facts.get("report_sha256"),
        risks=facts.get("risks", []),
        evidence_ids=facts.get("evidence_ids", []),
        reasons=facts.get("reasons", []),
        measurements={
            k: facts[k]
            for k in ("coverage_pct", "faults", "scan_chains", "compares", "simulations")
            if k in facts
        },
    )


def binding(bundle):
    schema(bundle)
    fields(
        bundle,
        ("schema", "origin", "baseline", "records"),
        ("confirmation", "closures", "waivers", "receipts", "signoff"),
    )
    require(bundle["origin"] in ("exercise", "field"), "invalid origin")
    baseline = bundle["baseline"]
    requirements = _requirements(baseline)
    for key in ("waivers", "closures", "receipts"):
        require(
            isinstance(bundle.get(key, []), list) and all(isinstance(r, dict) for r in bundle.get(key, [])),
            "invalid review records",
        )
    grouped = {r["id"]: [] for r in requirements}
    require(isinstance(bundle["records"], list), "invalid records")
    seen = set()
    for record in bundle["records"]:
        fields(record, ("id", "requirement", "baseline_sha256", "scope", "upstream", "source"))
        key = record["id"]
        require(
            text(key)
            and key not in seen
            and record["requirement"] in grouped
            and type(record["source"]) is dict
            and type(record["upstream"]) is dict,
            "invalid record",
        )
        seen.add(key)
        grouped[record["requirement"]].append(record)
    return baseline, requirements, grouped


def _attempts(bundle, base, cache, seen, req, records, baseline_sha, upstream, history, stages):
    attempts, issues = [], []
    latest_matches = False
    for record in records:
        parents = record["upstream"]
        if (
            record["baseline_sha256"] != baseline_sha
            or record["scope"] != req["scope"]
            or parents.keys() != upstream.keys()
            or any(not valid_sha(v) or v not in history[k] for k, v in parents.items())
        ):
            issues.append(dict(id=record["id"], reason="different baseline, object, or upstream evidence"))
            continue
        try:
            observations = owner_evidence.observe(base, bundle, req, record, cache)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            StopIteration,
            AttributeError,
            RuntimeError,
        ):
            issues.append(dict(id=record["id"], reason="missing, changed or unverified source"))
            continue
        # Keep the dependency actually consumed by each record. Only the latest
        # attempt must use the latest accepted parent and its precise manifest.
        for facts in observations:
            latest_matches = parents == upstream
            if "upstream_manifests" in facts:
                actual = facts["upstream_manifests"]
                for key, digest in parents.items():
                    if key not in stages:
                        continue
                    stamp = actual.get(stages[key])
                    manifests = history[key][digest]
                    if not valid_sha(stamp) or stamp not in manifests:
                        issues.append(dict(id=record["id"], reason="different native upstream manifest"))
                    if stamp != manifests[-1]:
                        latest_matches = False
            source_id = (
                (facts["run_id"], req.get("stage"), facts.get("attempt"))
                if facts.get("run_id")
                else ("document", facts.get("report_sha256"))
            )
            require(source_id not in seen, "repeated source attempt")
            seen.add(source_id)
            attempt = _check(req, facts)
            attempt.update(
                record=record["id"],
                evidence_sha256=sha(record),
                run_id=facts.get("run_id"),
                attempt=facts.get("attempt"),
            )
            attempt["attempt_sha256"] = sha(attempt)
            attempts.append(attempt)
    if attempts and not latest_matches and not issues and all(upstream.values()):
        issues.append(dict(id=attempts[-1]["record"], reason="latest attempt uses stale upstream evidence"))
    return attempts, issues


def _item(bundle, req, attempts, issues, blocked, now, consumers):
    state = owner_review.dispose(req, bundle, attempts, issues, blocked, now, consumers)
    gates = req["criteria"].get("coverage", {})
    coverage_decision = "UNSPECIFIED"
    if gates:
        coverage_decision = (
            "BELOW_GATE"
            if attempts and set(attempts[-1]["failed"]).intersection(gates)
            else "MEETS_GATE"
            if state == "PASS"
            else "UNVERIFIED"
        )
    result = dict(
        id=req["id"],
        owner=req["owner"],
        domain=req["domain"],
        scope=req["scope"],
        criteria=req["criteria"],
        state=state,
        attempts=attempts,
        issues=issues,
        coverage_decision=coverage_decision,
        blocked_by=blocked,
        reason=req.get("reason"),
        evidence_sha256=None,
    )
    if state in ("PASS", "EXCEPTION"):
        result["evidence_sha256"] = attempts[-1]["evidence_sha256"]
    return result


def evaluate(bundle: dict, now: int, *, base=None) -> dict:
    """Assessment only. No dispatch, site qualification, personnel or signoff rights."""
    baseline, requirements, grouped = binding(bundle)
    project = baseline["project_id"]
    pin = sha(baseline)
    site = bundle["origin"] == "field" and attested("delivery", project, bundle, now)
    confirmation = bundle.get("confirmation") or {}
    confirmed = (
        confirmation.get("by") in baseline["approvers"]
        and confirmation.get("baseline_sha256") == pin
        and (site or bundle["origin"] == "exercise")
    )
    cache, seen, items, history = {}, set(), {}, {}
    consumers = owner_review.downstream(requirements)
    stages = {r["id"]: r["stage"] for r in requirements if r["kind"] == "run"}
    for req in requirements:
        parents = {k: items[k]["evidence_sha256"] for k in req["depends"]}
        blocked = [k for k, v in parents.items() if not v]
        attempts, issues = _attempts(
            bundle, base, cache, seen, req, grouped[req["id"]], pin, parents, history, stages
        )
        manifests = history[req["id"]] = {}
        for attempt in attempts:
            manifests.setdefault(attempt["evidence_sha256"], []).append(attempt["report_sha256"])
        items[req["id"]] = _item(bundle, req, attempts, issues, blocked, now, consumers[req["id"]])
    states = {i["state"] for i in items.values()}
    state = (
        "UNCONFIRMED"
        if not confirmed
        else "HOLD"
        if states.intersection({"FAIL", "BLOCKED"})
        else "NEED_EVIDENCE"
        if "INCOMPLETE" in states or states == {"NOT_APPLICABLE"}
        else "REVIEW"
    )
    ready = state == "REVIEW"
    subject = sha(
        dict(
            baseline_sha256=pin,
            origin=bundle["origin"],
            items=list(items.values()),
            waivers=bundle.get("waivers", []),
            closures=bundle.get("closures", []),
        )
    )
    if not confirmed:
        for item in items.values():
            if item["criteria"].get("coverage"):
                item["coverage_decision"] = "UNCONFIRMED"
    approval = bundle.get("signoff")
    owners = {r["owner"] for r in requirements}
    if (
        ready
        and owner_review.reviewed(baseline, approval, "signoff", subject, now)
        and approval["by"] not in owners
    ):
        state = "RECOMMEND_WITH_EXCEPTION" if "EXCEPTION" in states else "RECOMMEND_SUBMIT"
    return dict(
        schema=1,
        origin=bundle["origin"],
        project_id=project,
        block=baseline["block"],
        snapshot=baseline["snapshot"],
        revision=baseline["revision"],
        baseline_sha256=pin,
        bundle_sha256=sha(bundle),
        site_verified=site,
        items=list(items.values()),
        core=dict(state=state, ready_for_review=ready, confirmed=confirmed),
        top=owner_review.acceptance(bundle, pin, subject, ready, base),
        delivery_sha256=subject,
        signoff_granted=False,
        execution_authorized=False,
    )


def review(path: Path, now: int):
    return evaluate(load(path), now, base=path.resolve().parent)


def _dispositions(bundle, key):
    return [
        (kind, row)
        for kind in ("waivers", "closures")
        for row in bundle.get(kind, [])
        if row.get("requirement") == key
    ]


def impact(before: dict, after: dict, *, before_base=None, after_base=None, now=None) -> dict:
    """Compare both deliveries at one instant, resolving each bundle's own evidence."""
    old, previous, old_records = binding(before)
    new, current, new_records = binding(after)
    require(all(old[k] == new[k] for k in ("project_id", "block")), "different block")
    when = int(time.time()) if now is None else now
    left = evaluate(before, when, base=before_base)
    right = evaluate(after, when, base=after_base)
    original = {i["id"]: i for i in left["items"]}
    revised = {i["id"]: i for i in right["items"]}
    # Both sides can reference the same lost file. Identical re-read results
    # alone do not prove that the original evidence is still available.
    unverified = {
        item["id"]
        for result in (left, right)
        for item in result["items"]
        if item["issues"]
        or (item["attempts"] and item["state"] == "INCOMPLETE")
        or any(
            a.get("recorded_status") == "PASS" and a["raw_status"] != "PASS" and not a.get("closed")
            for a in item["attempts"]
        )
    }
    changed = sorted(
        k for k in old["inputs"].keys() | new["inputs"].keys() if old["inputs"].get(k) != new["inputs"].get(k)
    )
    prior = {r["id"]: r for r in previous}
    unbound = set(changed) - {name for req in current for name in req["inputs"]}
    unidentified = (
        bool(unbound)
        or (old["snapshot"] != new["snapshot"] and not changed)
        or old.get("project_scope_sha256") != new.get("project_scope_sha256")
    )
    reasons, review = {}, []
    for req in current:
        key = req["id"]
        causes = []
        if key not in prior or req != prior[key]:
            causes.append("new or changed requirement")
        if key in unverified:
            causes.append("unverified source")
        if old_records.get(key, []) != new_records[key] or (
            key in original and original[key]["attempts"] != revised[key]["attempts"]
        ):
            causes.append("changed evidence")
        if _dispositions(before, key) != _dispositions(after, key):
            causes.append("changed disposition")
        causes.extend("input " + k for k in req["inputs"] if k in changed)
        causes.extend("dependency " + k for k in req["depends"] if k in reasons)
        if unidentified or (changed and not req["inputs"] and not req["depends"]):
            causes.append("unproven input equivalence")
        if causes:
            reasons[key] = causes
        else:
            review.append(key)
    targets = [{t["id"]: t for t in b["targets"]} for b in (old, new)]
    targets_changed = sorted(
        t for t in targets[0].keys() | targets[1].keys() if targets[0].get(t) != targets[1].get(t)
    )
    return dict(
        schema=1,
        before_sha256=sha(old),
        after_sha256=sha(new),
        before_delivery_sha256=left["delivery_sha256"],
        after_delivery_sha256=right["delivery_sha256"],
        version_conflict=old != new and old["revision"] == new["revision"],
        changed_inputs=changed,
        unmapped=sorted(unbound),
        recheck=list(reasons),
        reasons=reasons,
        review_reuse=review,
        removed=sorted(set(prior) - {r["id"] for r in current}),
        changed_targets=targets_changed,
        unverified=sorted(unverified),
        renew_receipts=bool(unverified)
        or left["delivery_sha256"] != right["delivery_sha256"]
        or any(r.get("delivery_sha256") != right["delivery_sha256"] for r in after.get("receipts", [])),
        execution_authorized=False,
    )


def bind_project(scene, bundle):
    """Only join a delivery to the same engineering scope and, if bound, native revision."""
    baseline = bundle["baseline"]
    require(baseline["project_id"] == scene["project_id"], "foreign delivery")
    if "project" in scene["sources"]:
        require(
            valid_sha(scene["project_scope_sha256"])
            and baseline.get("project_scope_sha256") == scene["project_scope_sha256"],
            "bundle belongs to a different or undefined scope",
        )
    if "run" in scene["sources"]:
        require(
            scene["origin"] == "native"
            and bundle["origin"] == "field"
            and scene["revision"] not in (None, "unknown")
            and scene["revision"] == baseline["snapshot"],
            "cannot bind delivery to a different or unknown revision",
        )
