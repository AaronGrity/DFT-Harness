"""Preserve the profile's obligations independently of the requested closure.

The scope is read-only metadata. Neither the planner nor the supervisor may
expand the approved stage list from it. Scope identity deliberately excludes
the current request, its run id and the machine-specific project root.
"""

import hashlib
import json


def attach(result: dict, full: dict) -> None:
    stages = {s["id"]: s for s in full["stages"]}
    required = full["stage_sha256"]
    selected = result["stage_sha256"]
    baseline = {g["id"]: g for g in full["goals"]}
    observed = {g["id"]: g for g in result.pop("_declared_goals", result["goals"])}
    different = {sid for sid, sig in selected.items() if required.get(sid) != sig}
    goals = []
    for goal in baseline.values():
        sid = goal["stage"]
        name = goal["id"]
        if sid in selected and observed.get(name) != goal:
            # A local request may use the very same stage name for another
            # binding, e.g. a custom step shared by multiple instances.
            different.add(sid)
        goals.append(
            dict(
                id=name,
                stage=sid,
                owner=goal.get("owner") or "unassigned",
                configuration=goal.get("configuration") or stages[sid].get("configuration") or "unknown",
                blockers=full["blockers"].get(sid, []),
            )
        )
    basis = dict(
        goals=full["goals"],
        stages=required,
        excluded=full["excluded"],
        missing=full["missing_inputs"],
        blockers=full["blockers"],
    )
    raw = json.dumps(basis, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    issues = list(full["blockers"].get("project", []))
    issues.extend(v["field"] for v in full["missing_inputs"])
    result["full_flow"] = list(dict.fromkeys([*stages, *selected]))
    result["project_scope"] = dict(
        schema=1,
        sha256=hashlib.sha256(raw).hexdigest(),
        defined=bool(goals),
        goals=goals,
        blockers=list(dict.fromkeys(issues)),
        excluded=full["excluded"],
        unmatched=sorted(different),
    )


def configurations(scope: dict, passed: set) -> dict:
    """A selected closure can pass while an entire configuration is outstanding."""
    result = {}
    eligible = passed.difference(scope["unmatched"])
    for g in scope["goals"]:
        group = result.setdefault(
            g["configuration"], dict(goals=[], complete=scope["defined"] and not scope["blockers"])
        )
        group["goals"].append(g["id"])
        if g["stage"] not in eligible or g["blockers"]:
            group["complete"] = False
    return result
