"""Project a bound delivery for read-only host requests."""

from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.records import load
from dft_agent.owner.delivery import bind_project, binding, evaluate


def public_view(path: Path, bound: dict, now: int) -> dict:
    """Operator-bound engineering facts only. Never accept an arbitrary session."""
    from dft_agent.inspection.scene import from_profile

    bundle = load(path)
    require(bundle["baseline"]["project_id"] == bound["data"]["name"], "foreign delivery")
    if "project_scope_sha256" not in bundle["baseline"] and not bound.get("run_dir"):
        _, requirements, _ = binding(bundle)
        return dict(
            core=dict(state="UNCONFIRMED", confirmed=False, ready_for_review=False),
            items=[dict(id=r["id"]) for r in requirements],
            site_verified=False,
            top=dict(complete=False),
        )
    scene = from_profile(bound["base"], bound["data"], bound.get("profile"), bound.get("run_dir"))
    bind_project(scene, bundle)
    result = evaluate(bundle, now, base=path.resolve().parent)
    facts = {
        k: result[k]
        for k in (
            "project_id",
            "block",
            "snapshot",
            "revision",
            "origin",
            "core",
            "baseline_sha256",
            "delivery_sha256",
            "site_verified",
        )
    }
    facts["items"] = [
        {k: item[k] for k in ("id", "domain", "state", "coverage_decision", "blocked_by")}
        for item in result["items"]
    ]
    facts["top"] = dict(
        complete=result["top"]["complete"],
        accepted=result["top"]["accepted"],
        pending=[t["id"] for t in result["top"]["pending"]],
    )
    return facts
