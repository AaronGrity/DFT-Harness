"""Encode one requested closure. No dispatch, reuse, approval or mutable input paths.

Schema 1 baseline: revision, absolute root, checker_sha256, scripts {path: sha256}.
Optional baseline.tsdb_roots lists disjoint case-relative directory names.
Declare every TSDB explicitly. A missing list means no databases.
Schema 1 policy: project_id, host, stages [ids], tools {name: {path, sha256}},
allowed_changes and limits (see supervisor/src/contract.rs). Site pins the raw
UTF-8 baseline and policy objects in plan.json, encoded by core.records.compact().
For CLI freezes run_id is supplied explicitly. All file names are case-relative.
"""

import hashlib
import json
from pathlib import Path

from dft_agent.checks.acceptance import CHECKS, simulation_gate, simulation_targets
from dft_agent.core.records import compact, unique_pairs, valid_sha
from dft_agent.core.resources import digest


def load(path):
    return json.loads(path.read_bytes().decode(), object_pairs_hook=unique_pairs)


def input_digest(root, name):
    path = root / name
    if (Path(name).is_absolute() or str(Path(name)) != name or ".." in Path(name).parts
            or path.resolve(strict=True) != path or not path.is_file()
            or not path.stat().st_size or path.stat().st_nlink != 1):
        raise ValueError("unsafe source file")
    return digest(path)


def stage_inputs(stages):
    """Classify declared reads in dependency order, independent of leftover files."""
    produced = {}
    for row in stages:
        parents = set().union(*(produced[k] for k in row["needs"]))
        writes = row.get("writes", row.get("outputs", row.get("checks", {}).get("outputs", [])))
        produced[row["id"]] = parents.union(writes)
        external = [name for name in dict.fromkeys(row.get("reads", []))
                    if name not in parents and name != row.get("script")]
        yield row, external, writes


def encode(plan: dict, baseline: dict, policy: dict) -> bytes:
    if any(type(d.get("schema")) is not int or d["schema"] != 1
           for d in (plan, baseline, policy)):
        raise ValueError("expected schema 1")
    if plan.get("draft_only"):
        raise ValueError("flow review has no approved job bindings")
    if (not plan.get("target") or plan["synthetic"] is not False or plan["blockers"]
            or plan["missing_inputs"] or plan["reuse"] or plan["unverified"]
            or plan["run"] != [s["id"] for s in plan["stages"]]):
        raise ValueError("freeze requires a resolved, non-synthetic stage without reuse")
    root = Path(plan["root"])
    if (not root.is_absolute() or root.resolve() != root or str(root) != baseline["root"]
            or plan["project"] != policy["project_id"]):
        raise ValueError("project or root mismatch")
    databases = baseline.get("tsdb_roots", [])
    if not isinstance(databases, list):
        raise ValueError("expected a TSDB root list")
    if "flow_binding" in plan and set(plan["flow_binding"]["tsdb_roots"])!=set(databases):
        raise ValueError("TSDB roots differ from reviewed flow")
    seen = set()
    for name in databases:
        if (not isinstance(name, str) or "\\" in name
                or any(part in ("", ".", "..") for part in name.split("/"))
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)
                or any(name == old or name.startswith(old + "/")
                       or old.startswith(name + "/") for old in seen)):
            raise ValueError("invalid or overlapping TSDB roots")
        seen.add(name)
    stages, inputs = [], {}
    simulations = simulation_targets(plan)
    for row, external, writes in stage_inputs(plan["stages"]):
        sid, script = row["id"], row["script"]
        if sid in simulations and row.get("task") != "simulation":
            raise ValueError("missing simulation task")
        observed = input_digest(root, script)
        binding=row.get("binding") if "flow_binding" in plan else None
        if "flow_binding" in plan and (not binding or binding["script_sha256"]!=observed
                                      or set(binding["inputs"])!=set(external)):
            raise ValueError("flow script or requested reads changed after binding")
        if (observed != baseline["scripts"][script]
                or observed != row.get("observed_sha256", observed)
                or sid not in policy["stages"] or row["tool"] not in policy["tools"]):
            raise ValueError("unapproved script, tool or stage")
        context = {k: row[k] for k in ("design", "definition", "instance", "path", "mode",
                                       "scan_mode", "atpg_mode", "fault_model")
                   if isinstance(row.get(k), str) and row[k].strip()}
        checks = {k: row[k] for k in CHECKS if k in row}
        if row["tool"] in ("dc", "questa"):
            checks.pop("design", None)
        if row.get("task") not in ("logic", "interconnect", "patterns", "residual_atpg", "retarget"):
            for key in ("scan_mode", "atpg_mode", "fault_model"):
                if key in row.get("inherited_modes", []):
                    checks.pop(key, None)
        for key, value in row.get("checks", {}).items():
            if key not in CHECKS or key in checks and value != checks[key]:
                raise ValueError("unknown or conflicting check")
            checks[key] = value
        if (row.get("task") == "simulation" or row["tool"] == "questa") and not simulation_gate(
                row["tool"], checks):
            raise ValueError("simulation requires a positive gate and native results")
        if row.get("patterns") and not checks.get("benches"):
            raise ValueError("pattern verification needs explicit frozen benches")
        reads = row.get("reads", [])
        for name in external:
            current = input_digest(root, name)
            if (binding and current != binding["inputs"][name]) or current != inputs.get(name,current):
                raise ValueError("flow input changed after binding")
            inputs[name] = current
        if not set(checks.get("transcripts", [])) <= set(writes):
            raise ValueError("transcripts must be frozen outputs")
        stage = dict(id=sid, needs=row["needs"], tool=row["tool"], script=script,
                     script_sha256=observed, args=row.get("args", []), reads=reads,
                     writes=writes, location=row.get("location", policy["host"]),
                     limits=row.get("limits", policy["limits"]), checks=checks,
                     stage_sha256=plan["stage_sha256"][sid])
        if context:
            stage["context"] = context
        if "task" in row:
            stage["task"] = row["task"]
        if row.get("configuration"):
            stage["configuration"] = row["configuration"]
        stages.append(stage)
    result = dict(schema=1, run_id=plan["run_id"], project_id=plan["project"],
                  target=plan["target"], goals=plan["goals"], requested=plan["requested"],
                  full_flow=plan.get("full_flow", plan["run"]), stages=stages,
                  baseline=baseline, policy=policy, inventory=[], input_manifest=inputs,
                  rule_version=1, checker_sha256=baseline["checker_sha256"],
                  revision=baseline["revision"], synthetic=False)
    if "debug_case_sha256" in plan:
        if not valid_sha(plan["debug_case_sha256"]):
            raise ValueError("invalid debug case digest")
        result["debug_case_sha256"] = plan["debug_case_sha256"]
    if "project_scope" in plan:
        result["project_scope"] = plan["project_scope"]
    for key in ("policy", "baseline"):
        result[key + "_sha256"] = hashlib.sha256(compact(result[key])).hexdigest()
    return compact(result) + b"\n"
