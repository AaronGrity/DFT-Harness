"""Scope approvals and handoff receipts. These only affect recommendations."""

from dft_agent.core.errors import require
from dft_agent.core.files import local_file
from dft_agent.core.records import names, sha, text, valid_sha
from dft_agent.core.resources import digest
from dft_agent.core.watch import observe_expiry

DOMAINS = ("architecture", "scan", "edt", "occ", "mbist", "access", "atpg", "debug", "timing", "handoff")


def reviewed(baseline, approval, purpose, subject, now):
    """An authorized disposition follows independent review of a fixed subject."""
    if not isinstance(approval, dict):
        return False
    reviewer = approval.get("review")
    approvers = baseline["approvers"]
    if (
        approval.get("by") not in approvers
        or not text(approval.get("reason"))
        or not isinstance(reviewer, dict)
        or approval.get("baseline_sha256") != sha(baseline)
        or approval.get("purpose") != purpose
        or approval.get("subject_sha256") != subject
        or type(approval.get("expires_at")) is not int
        or approval["expires_at"] <= now
    ):
        return False
    observe_expiry(approval["expires_at"])
    if reviewer.get("route") == "dual":
        return (
            reviewer.get("decision") == "PROCEED"
            and reviewer.get("by") == approval["by"]
            and reviewer.get("subject_sha256") == subject
            and reviewer.get("purpose") == purpose
            and reviewer.get("baseline_sha256") == sha(baseline)
            and reviewer.get("project_id") == baseline["project_id"]
            and all(
                valid_sha(reviewer.get(k))
                for k in ("human_sha256", "agent_sha256", "case_sha256", "decision_sha256")
            )
            and reviewer["human_sha256"] != reviewer["agent_sha256"]
        )
    return (
        reviewer.get("route") == "manual"
        and baseline.get("manual_fallback") is True
        and reviewer.get("by") in approvers
        and reviewer["by"] != approval["by"]
        and all(reviewer["by"] != r["owner"] for r in baseline["requirements"])
        and text(reviewer.get("reason"))
        and valid_sha(reviewer.get("evidence_sha256"))
    )


def downstream(requirements):
    """Transitive consumers, including branches sharing one changed parent."""
    result = {r["id"]: set() for r in requirements}
    for r in reversed(requirements):
        for dep in r["depends"]:
            result[dep].update([r["id"], *result[r["id"]]])
    return result


def _closed(req, old, new, records, pin, consumers):
    if new["status"] != "PASS":
        return False
    return any(
        c.get("by") == req["owner"]
        and c.get("requirement") == req["id"]
        and c.get("prior") == old["attempt_sha256"]
        and c.get("replacement") == new["attempt_sha256"]
        and text(c.get("cause"))
        and text(c.get("action"))
        and c.get("baseline_sha256") == pin
        and names(c.get("downstream"))
        and set(c["downstream"]) == consumers
        for c in records
    )


def _waived(req, latest, bundle, now):
    failures = set(latest["failed"])
    if (
        not failures
        or not failures <= set(req.get("waivable", []))
        or latest["missing"]
        or latest["raw_status"] != "PASS"
    ):
        return False
    for w in bundle.get("waivers", []):
        if (
            w.get("requirement") == req["id"]
            and names(w.get("metrics"))
            and set(w["metrics"]) == failures
            and text(w.get("invalid_if"))
            and text(w.get("risk"))
            and w.get("by") != req["owner"]
            and reviewed(bundle["baseline"], w, "waiver", latest["attempt_sha256"], now)
        ):
            latest["waiver"] = {
                k: w[k] for k in ("by", "risk", "reason", "invalid_if", "expires_at", "metrics")
            }
            return True
    return False


def dispose(req, bundle, attempts, issues, blocked, now, consumers):
    """Preserve each raw attempt. Later complete proof may replace a missing receipt."""
    if not attempts:
        if not req.get("applicable", True) and not issues:
            return "NOT_APPLICABLE"
        return "BLOCKED" if blocked else "INCOMPLETE"
    latest = attempts[-1]
    pin = sha(bundle["baseline"])
    prior = [
        a
        for a in attempts[:-1]
        if a["status"] in ("FAIL", "BLOCKED")
        or a.get("recorded_status") == "BLOCKED"
        or (a.get("recorded_status") == "PASS" and a["status"] == "INCOMPLETE")
    ]
    for old in prior:
        old["closed"] = _closed(req, old, latest, bundle.get("closures", []), pin, consumers)
    if any(not a["closed"] and a["status"] == "FAIL" for a in prior):
        return "FAIL"
    if latest["status"] == "FAIL":
        if not issues and not blocked and not prior and _waived(req, latest, bundle, now):
            return "EXCEPTION"
        for approval in bundle.get("waivers", []):
            if approval.get("requirement") == req["id"]:
                expires = approval.get("expires_at")
                expired = type(expires) is int and expires <= now
                issues.append(
                    dict(
                        id=req["id"],
                        reason="waiver expired"
                        if expired
                        else "waiver outside baseline, incomplete review or hard failure",
                    )
                )
        return "FAIL"
    if blocked or any(not a["closed"] for a in prior):
        return "BLOCKED"
    if issues:
        return "INCOMPLETE"
    return latest["status"]


def _receipt(target, entry, owners, pin, subject, base, field):
    by = entry.get("by")
    if (
        by in owners
        or not text(by)
        or by != target.get("receiver")
        or entry.get("binding") != target
        or entry.get("baseline_sha256") != pin
        or entry.get("delivery_sha256") != subject
        or entry.get("loaded") is not True
        or entry.get("replay") != "PASS"
        or entry.get("load_sha256") == entry.get("replay_sha256")
    ):
        return False
    for key in ("load", "replay"):
        expected = entry.get(key + "_sha256")
        if not valid_sha(expected):
            return False
        if field:
            try:
                path = local_file(base, entry.get(key + "_file"))
                if not path.stat().st_size or digest(path) != expected:
                    return False
            except (ValueError, TypeError, OSError, RuntimeError):
                return False
    return True


def acceptance(bundle, pin, subject, ready, base):
    baseline = bundle["baseline"]
    targets = baseline["targets"]
    require(
        isinstance(targets, list)
        and names([t["id"] for t in targets])
        and all(all(text(t[k]) for k in ("instance", "configuration", "path")) for t in targets),
        "invalid receiving targets",
    )
    owners = {r["owner"] for r in baseline["requirements"]}
    entries = bundle.get("receipts", [])
    count = {}
    for r in entries:
        key = r.get("replay_sha256")
        count[key] = count.get(key, 0) + 1
    pending, accepted = [], []
    for t in targets:
        found = [r for r in entries if r.get("target") == t["id"]]
        if (
            ready
            and len(found) == 1
            and count[found[0].get("replay_sha256")] == 1
            and _receipt(t, found[0], owners, pin, subject, base, bundle["origin"] == "field")
        ):
            accepted.append(t["id"])
        else:
            pending.append(t)
    unknown = [r["target"] for r in entries if not any(t["id"] == r["target"] for t in targets)]
    return dict(
        complete=bool(accepted) and not pending and not unknown,
        accepted=accepted,
        pending=pending,
        unexpected=unknown,
    )
