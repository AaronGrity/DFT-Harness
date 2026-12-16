"""Join one verified snapshot to one live engineering plan for read-only clients.

history.read_run remains a historical check. Only this join opens current project
inputs. Never use a saved root, or treat an upstream artifact as a live input.
"""

from functools import lru_cache
from pathlib import Path

from dft_agent.checks.freeze import stage_inputs
from dft_agent.core import resources
from dft_agent.core.errors import require
from dft_agent.project.profiles import local
from dft_agent.runs import history
from dft_agent.runs.history import run_project


def _drift(plan, records, manifest, native):
    root = Path(plan["root"])

    @lru_cache(maxsize=None)
    def current(name):
        try:
            file = local(root, name)
            return resources.digest(file) if file.is_file() else None
        except (OSError, RuntimeError, ValueError):
            return None

    scripts, inputs = [], []
    mapped = set()
    for stage, external, _ in stage_inputs(plan["stages"]):
        sid, script = stage["id"], stage.get("script")
        mapped.add(script)
        mapped.update(external)
        if sid not in records:
            continue
        row = records[sid]
        if not script or not row.get("script_sha256") or current(script) != row["script_sha256"]:
            scripts.append(sid)
        for name in external:
            # A verified retry can consume different bytes from the original plan.
            consumed = row.get("inputs", {}).get(name) if native else manifest.get(name)
            if not consumed or name not in manifest or consumed != current(name):
                inputs.append(sid)
                break

    # Old profiles can pin files without attributing them to consumers. In that
    # case no recorded pass is safe to reuse if one of those files has drifted.
    if not native and any(current(name) != stamp for name, stamp in manifest.items() if name not in mapped):
        inputs = list(records)

    affected = set(scripts + inputs)
    for stage in plan["stages"]:  # Dependency order, including any unrecorded intermediates.
        if affected.intersection(stage["needs"]):
            affected.add(stage["id"])
    return scripts, inputs, affected


def _applicable(result, affected):
    """Withhold stale aggregates and attempts. Retain raw history only in verify/brief."""
    if not affected:
        return result
    rows = []
    for original in result["stages"]:
        row = original
        if row["id"] in affected and row["status"] == "PASS":
            row = dict(
                id=row["id"],
                status="UNVERIFIED",
                attempt=row.get("attempt"),
                errors=["inputs differ from the current project"],
            )
        rows.append(row)
    passed = {r["id"] for r in rows if r["status"] == "PASS"}

    def scope(group):
        ids = set(group["stages"])
        return dict(
            group,
            passed=len(passed & ids),
            complete=group["complete"] and not (affected & ids),
            missing=[i for i in group["stages"] if i in affected or i in group["missing"]],
        )

    full = scope(result["full_flow"])
    current = {
        k: result[k]
        for k in (
            "schema",
            "profile",
            "format",
            "project_id",
            "run_id",
            "revision",
            "plan_sha256",
            "job_state",
        )
        if k in result
    }
    current.update(
        stages=rows,
        request=scope(result["request"]),
        full_flow=full,
        passed=len(passed),
        complete=full["complete"],
        missing=full["missing"],
        coverage={k: v for k, v in result["coverage"].items() if k not in affected},
    )
    return current


def bind_run(directory, profile, project, plan):
    """Return the applicable report, the historical count and any invalidated stages."""
    result = history.read_run(directory, profile, include_inputs=True)
    require(run_project(directory, result) == project, "run belongs to another project")
    native = "plan_sha256" in result
    if native:
        scope = result.get("project_scope", {})
        require(
            scope.get("sha256") == plan["project_scope"]["sha256"], "run belongs to another project scope"
        )
        require(
            not scope.get("unmatched"),
            "stage binding differs from the project, inspect the run separately with verify",
        )
    elif result.get("format") in ("stack", "archive"):
        require(profile == "stack", "unbound stack archive")
    require(not plan.get("synthetic"), "synthetic planning examples cannot receive native evidence")
    records = {s["id"]: s for s in result["stages"]}
    require(records.keys() <= {s["id"] for s in plan["stages"]}, "stage absent from current project")
    scripts, inputs, affected = _drift(plan, records, result.pop("input_manifest", {}), native)
    before = dict(passed=result["full_flow"]["passed"], script_mismatches=scripts)
    if inputs:
        before["input_mismatches"] = inputs
    return _applicable(result, affected), before, affected
