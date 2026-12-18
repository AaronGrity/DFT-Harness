"""Read stopped snapshots. Never dispatch, lock, repair or follow saved source paths.

published.json schema 1 references sibling plan.json by raw plan_sha256 and
run_id. Its stages array holds attempts in publication order, each with id,
job_state, status, reasons and (for finished attempts) evidence.COMMON,
rule_version, receipt, manifest_sha256, inputs and upstream as in dft_agent.checks.evidence.
A blocked row only needs id, job_state, status and reasons. Derived summaries
are recomputed. Paths are attempts/<id>/<attempt>-<token>/, never supplied by
the publisher. Publication and the plan must live in trusted control storage.
"""

import hashlib
import json
from pathlib import Path

from dft_agent.checks import acceptance, evidence
from dft_agent.core import resources
from dft_agent.core.records import compact, same_json, unique_pairs
from dft_agent.core.watch import observe_path
from dft_agent.diagnostics.logs import analyze
from dft_agent.project import profiles as projects
from dft_agent.project import stack as stack_adapter
from dft_agent.runs.summary import summarize


def _path(root, name):
    path = root / name
    if not name or Path(name).is_absolute() or ".." in Path(name).parts or path.resolve() != path:
        raise ValueError("unsafe snapshot path")
    observe_path(path)
    return path


def _file(root, name):
    path = _path(root, name)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("unsafe snapshot file")
    return path


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)


def _id(name):
    if not projects.ID.fullmatch(name):
        raise ValueError("invalid stage or token")
    return name


def _finish(plan, rows, attempts, **metadata):
    result = summarize(plan, rows)
    differences = [dict(id=r["id"], recorded=r["recorded"], status=r["status"],
                        errors=r["errors"], attempt=r.get("attempt"))
                   for r in attempts if "recorded" in r and r["recorded"] != r["status"]]
    origins = {r["vector_hash_origin"] for r in rows if "vector_hash_origin" in r}
    if origins:
        result["vector_hash_origin"] = "verification_only" if "verification_only" in origins else "generation"
    result.update(revision=plan.get("revision", "unknown"), differences=differences, **metadata)
    if attempts is not rows:
        result["attempts"] = attempts
    return result


def _check_dependencies(latest, stages):
    """Recheck current lineage after retries without rewriting earlier decisions."""
    pending = list(latest)
    dependents = {}
    for sid, stage in stages.items():
        for parent in stage["needs"]:
            dependents.setdefault(parent, []).append(sid)
    while pending:
        sid = pending.pop()
        row = latest[sid]
        if row["status"] != "PASS":
            continue
        for dep in stages[sid]["needs"]:
            parent = latest.get(dep, {})
            expected = row["upstream"].get(dep)
            if (parent.get("status") != "PASS" or not expected
                    or parent.get("manifest_sha256") != expected):
                reasons = ["unverified upstream " + dep]
                latest[sid] = dict(row, status="INCOMPLETE", reasons=reasons, errors=reasons)
                pending.extend(k for k in dependents.get(sid, []) if k in latest)
                break


def _verified_trial(plan, previous, record):
    """Check the exact parent failure and data diff against trusted publication."""
    patch = record.get("patch") or {}
    trial = plan["baseline"]["trial"]
    before, name = trial["original"], trial["file"]
    candidate = patch.get("candidate", {})
    field = candidate.get("field")
    if (field not in ("input_path", "chain_count", "mode_mapping") or not previous
            or previous["reasons"] != ["tool or simulation failure"]
            or previous["recorded"] != "FAIL" or previous["status"] != "FAIL"
            or previous["attempt"] != 1 or record["attempt"] != 2):
        return False
    after = dict(before, **{field: candidate["value"]})
    digest = hashlib.sha256(compact(after)).hexdigest()
    return (patch["parent"] == previous["owner"] and patch["file"] == name
            and candidate["template"] == trial["template"] and trial["stage"] == record["id"]
            and candidate["stage_id"] == record["id"] and candidate["run_id"] == record["run_id"]
            and previous["inputs"][name] == hashlib.sha256(compact(before)).hexdigest()
            and record["inputs"] == {**previous["inputs"], name: digest}
            and previous["upstream"] == record["upstream"]
            and patch["before"] == before and patch["after"] == after
            and patch["patch_sha256"] == digest)


def _published(root, publication, include_inputs=False):
    path = _file(root, "plan.json")
    raw = path.read_bytes()
    plan = json.loads(raw.decode(), object_pairs_hook=unique_pairs)
    digest = hashlib.sha256(raw).hexdigest()
    if (not same_json(publication["schema"], 1) or digest != publication["plan_sha256"]
            or plan["run_id"] != publication["run_id"]):
        raise ValueError("wrong published plan")
    stages = {s["id"]: s for s in plan["stages"]}
    if len(stages) != len(plan["stages"]):
        raise ValueError("duplicate plan stage")
    latest, attempts, manifests = {}, [], {}
    highest_finished = {}
    simulations = acceptance.simulation_targets(plan)
    for record in publication["stages"]:
        sid = _id(record["id"])
        state = record["job_state"]
        frozen = stages[sid]
        stage = dict(frozen, job_state=state, reason=record.get("reason", state),
                     tsdb_roots=plan.get("baseline", {}).get("tsdb_roots", []))
        # Earlier snapshots dropped the task on generated simulation goals.
        if sid in simulations:
            stage["task"] = "simulation"
        attempt = root
        if state == "finished":
            if record["status"] not in ("PASS", "FAIL", "INCOMPLETE"):
                raise ValueError("invalid published decision")
            n = record["attempt"]
            if (type(n) != int or n < 1 or n <= highest_finished.get(sid, 0)
                    or record["stage_id"] != sid or record["run_id"] != plan["run_id"]
                    or record["plan_sha256"] != digest):
                raise ValueError("foreign or unordered attempt")
            highest_finished[sid] = n
            attempt = _path(root, f"attempts/{sid}/{n}-{_id(record['token'])}")
            for key in (*evidence.COMMON, "rule_version", "manifest_sha256", "receipt", "inputs", "upstream"):
                if key in record:
                    stage[key] = record[key]
        proof = evidence.collect(attempt, stage)
        decision = acceptance.decide(stage, proof)
        if state == "finished":
            if (plan.get("baseline", {}).get("trial") and n > 1
                    and not _verified_trial(plan, latest.get(sid), record)
                    and decision["status"] == "PASS"):
                decision.update(status="INCOMPLETE", reasons=["unverified trial or parent"])
            if any(not manifests.get(dep) or manifests[dep] != stage.get("upstream", {}).get(dep)
                   for dep in frozen["needs"]) and decision["status"] == "PASS":
                decision.update(status="INCOMPLETE", reasons=["unverified upstream"])
            if record["status"] in ("FAIL", "INCOMPLETE") and decision["status"] == "PASS":
                decision.update(status=record["status"], reasons=["original acceptance did not pass"])
        row = dict(proof["facts"], **decision)
        if (state == "blocked" and record.get("status") == "BLOCKED"
                and record.keys() <= {"id", "job_state", "status", "reason", "reasons"}):
            # Only the scheduler's explicit pre-launch marker has no consumed inputs.
            row["not_started"] = True
        if state == "blocked" and record.get("reasons"):
            decision["reasons"] = row["reasons"] = record["reasons"]
        row.update(id=sid, job_state=state, recorded=record.get("status"),
                   recorded_reasons=record.get("reasons", []),
                   errors=decision["reasons"], attempt=record.get("attempt", 0),
                   script_sha256=frozen["script_sha256"], transcripts=proof["transcripts"])
        if state == "finished":
            # Preserve the per-attempt inventory checked by evidence.collect, including
            # generated inputs and attempted trial edits. A plan-wide manifest cannot
            # identify what this particular consumer actually read.
            row["inputs"] = stage.get("inputs", {})
            if plan.get("baseline", {}).get("trial"):
                row.update(owner={k: record[k] for k in evidence.COMMON})
                if "patch" in record:
                    row["patch"] = record["patch"]
            row.update(manifest_sha256=stage.get("manifest_sha256"), upstream=stage.get("upstream", {}))
            row["artifacts"] = dict(item.rsplit("#", 1) for item in proof["evidence_ids"]
                                    if item.rsplit("#", 1)[0] in frozen["writes"])
            # collect validates all declared benches and their single/cfg vectors.
            checks = stage.get("checks") or {}
            if (checks.get("benches") and checks.get("vector_format") in ("single", "cfg")
                    and not proof["missing"] and not proof["failed"]
                    and f"manifest.json#{stage.get('manifest_sha256')}" in proof["evidence_ids"]):
                row["vector_hash_origin"] = "generation"
        attempts.append(row)
        latest[sid] = row
        manifests[sid] = stage.get("manifest_sha256") if row["status"] == "PASS" else None
    # With no narrower job identity, uncertainty applies to every current
    # pass. Keep the original attempt decisions available for audit.
    if publication["job_state"] == "uncertain":
        for sid, row in latest.items():
            if row["status"] == "PASS":
                latest[sid] = dict(row, status=None, job_state="uncertain",
                                   reasons=["uncertain job"], errors=["uncertain job"])
    _check_dependencies(latest, stages)
    result = _finish(plan, list(latest.values()), attempts, job_state=publication["job_state"],
                     run_id=plan["run_id"], project_id=plan.get("project_id"), plan_sha256=digest)
    if plan.get("debug_case_sha256"):
        result["debug_case_sha256"] = plan["debug_case_sha256"]
    if include_inputs:
        result["input_manifest"] = plan.get("input_manifest", {})
    result["risks"].extend(publication.get("risks", []))
    if publication["job_state"] != "finished":
        result["complete"] = result["full_flow"]["complete"] = result["request"]["complete"] = False
        for group in result["configurations"].values():
            group["complete"] = False
    return result


def _profile(root, state, project):
    # No profile() call here. It opens source files and validates today's tree.
    if project and project not in ("ssn", "stack"):
        candidates = [_load(Path(project))]
    else:
        candidates = [_load(resources.ASSETS / "profiles" / "ssn.json")]
        if not project:
            for name in ("profile.json", "project.json"):
                path = _file(root, name)
                if path.exists():
                    candidates.append(_load(path))
    for data in candidates:
        for s in data["stages"]:
            s.setdefault("tool", "tessent")
        data["stages"] = projects.ordered(data)
        if projects.fingerprint(data) == state["profile"]:
            return data
    if project:
        raise ValueError("project fingerprint mismatch")
    return None


def _compare(row, prior, log, script):
    row["log"] = log.name
    row["log_sha256"] = resources.digest(log)
    row["script_sha256"] = resources.digest(script) if script and script.is_file() else "unknown"
    row["risks"] = sorted(set(row.get("warning_rules", {})) | set(row.get("ignored_drc", [])))
    if row["status"] == "INCOMPLETE" and row.get("exit") is None:
        row["errors"].append("missing native exit")
    if not prior:
        return
    row["recorded"] = prior["status"]
    for key in ("log_sha256", "artifacts", "exit", "script_sha256", "vector_artifacts"):
        old = prior.get("sha256" if key == "script_sha256" else key)
        if key == "vector_artifacts" and old is None:
            if key in row:
                row["vector_hash_origin"] = "verification_only"
            continue
        if key == "exit" and row.get(key) is None:
            continue
        if row.get(key) != old:
            row["errors"].append("changed " + key)
            row["status"] = "FAIL"
    if prior["status"] != "PASS" and row["status"] == "PASS":
        row["status"] = prior["status"]
        row["errors"].append("original stage did not pass")


def _stack_check(pkg, stage, text, code):
    # stack_adapter.check opens fixed stack paths directly, including globbed benches.
    if stage["task"] == "retarget":
        _path(pkg, stage["design"] + "_retargeting.testbenches")
    for p in stack_adapter.outputs(pkg, stage):
        _file(pkg, p.relative_to(pkg))
        if p.suffix == ".v":
            _file(pkg, str(p.relative_to(pkg)) + ".0.vec")
    return stack_adapter.check(stage, text, code, pkg)


def _archive(root, rows):
    """Compare optional archive metadata, keeping the original timeout separate."""
    archive = _file(root, "stage-verification.json")
    records = {f"{r['stage']:02d}": r for r in _load(archive)["stages"]} if archive.exists() else {}
    attempts = []
    for row in rows:
        sid = row["id"]
        prior = records.get(sid)
        if prior:
            row["recorded"] = "PASS" if prior["pass"] else "FAIL"
            if prior["script_sha256"] != row["script_sha256"] or (
                    row["exit"] is not None and row["exit"] != prior["exit"]):
                row["status"] = "FAIL"
                row["errors"].append("archive script or exit changed")
        artifact = _file(root, f"stage{sid}.artifact.json")
        if artifact.exists() and _load(artifact)["sha256"] not in row["artifacts"].values():
            row["status"] = "FAIL"
            row["errors"].append("archive artifact changed")
        if row["log"] == f"stage{sid}-retry.stdout.log":
            path = _path(root, f"stage{sid}-attempts/previous")
            log, rc = _file(path, f"stage{sid}.stdout.log"), _file(path, f"stage{sid}.exit")
            if log.exists():
                code = int(rc.read_text()) if rc.exists() else None
                facts = analyze(log.read_text(errors="replace"), code)
                attempts.append(dict(facts, id=sid, log=str(log.relative_to(root)),
                                     status="FAIL" if facts["log_status"] == "FAIL" else "INCOMPLETE",
                                     errors=["earlier attempt, log evidence only"]))
        attempts.append(row)
    return attempts


def _legacy(root, state, stack, project, include_inputs=False):
    case = _path(root, "case")
    if not case.is_dir():
        raise ValueError("missing snapshot case")
    for name, expected in (state or {}).get("inputs", {}).items():
        if resources.digest(_file(case, name)) != expected:
            raise ValueError("snapshot input changed: " + name)
    archive = state is None
    state = state or {}
    if stack:
        pkg = _path(case, stack_adapter.PKG)
        if not archive and resources.digest(stack_adapter.FLOW_FILE) != state["profile"]:
            raise ValueError("stack flow digest mismatch")
        flow = stack_adapter.stack_flow()
        saved = {r["id"]: r for r in state.get("stages", [])}
        if not archive and list(saved) != [s["id"] for s in flow[state["start"]-1:][:len(saved)]]:
            raise ValueError("invalid stack sequence")
        profile = "stack"
    else:
        data = _profile(root, state, project)
        saved = state["results"]
        flow = data["stages"] if data else [dict(id=k) for k in saved]
        profile = data.get("name", "unknown") if data else "unknown"
    rows = []
    for stage in flow:
        sid = _id(stage["id"])
        old = saved.get(sid)
        if old and old["id"] != sid:
            raise ValueError("mismatched stage identity")
        stem = ("stage" if stack else "") + sid
        if archive and _file(root, stem + "-retry.stdout.log").exists():
            stem += "-retry"
        log = _file(root, stem + (".stdout.log" if archive else ".log"))
        if not old and not log.exists():
            continue
        if not log.exists() or (not archive and not old):
            rows.append(dict(id=sid, status="INCOMPLETE", recorded=old and old["status"],
                             errors=["missing log or final record"], exit=None))
            continue
        rc = _file(root, stem + ".exit")
        code = int(rc.read_text()) if rc.exists() else None
        text = log.read_text(errors="replace")
        if stack:
            script = _file(pkg, stack_adapter.script(pkg, stage).name)
            row = _stack_check(pkg, stage, text, code)
        elif data:
            script = _file(case, stage["script"])
            row = projects.assess(case, stage, text, code, old["start_ns"])
        else:
            paths = [p for p, sha in state["inputs"].items() if sha == old["sha256"]]
            script = _file(case, paths[0]) if len(paths) == 1 else None
            facts = analyze(text, code)
            artifacts = {p: resources.digest(_file(case, p)) for p in old["artifacts"]}
            row = dict(facts, id=sid, errors=["historical profile unavailable"], artifacts=artifacts,
                       status="FAIL" if facts["log_status"] == "FAIL" else "INCOMPLETE")
        _compare(row, old, log, script)
        rows.append(row)
    if not rows or not set(saved) <= {r["id"] for r in rows}:
        raise ValueError("missing or foreign stage records")
    plan = dict(schema=1, stages=flow, requested=[r["id"] for r in rows],
                revision=state.get("revision", "unknown"))
    attempts = _archive(root, rows) if archive else rows
    result = _finish(plan, rows, attempts, profile=profile, profile_sha256=state.get("profile", "unknown"),
                     format="archive" if archive else "stack" if stack else "project")
    if include_inputs:
        result["input_manifest"] = state.get("inputs", {})
    result["request"]["origin"] = "recorded_stages"
    if stack:
        result["unrecorded_log"] = any("missing log or final record" in r["errors"] for r in rows)
    for key in ("checkpoint", "start", "width_warnings"):
        if key in state:
            result[key] = state[key]
    return result


def read_run(directory: Path, project=None, *, include_inputs=False) -> dict:
    """Optional legacy -p is a digest-checked profile hint, never a source root."""
    root = directory.resolve(strict=True)
    files = [_file(root, name) for name in ("published.json", "state.json", "project-state.json")]
    present = [p for p in files if p.exists()]
    if len(present) > 1:
        raise ValueError("ambiguous snapshot")
    if files[0] in present:
        return _published(root, _load(files[0]), include_inputs)
    stack = files[2] not in present
    if project and (project == "stack") != stack:
        raise ValueError("project does not match run")
    return _legacy(root, _load(present[0]) if present else None, stack, project, include_inputs)


def run_project(directory, verified):
    if "plan_sha256" in verified:
        raw = (directory / "plan.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != verified["plan_sha256"]:
            raise PermissionError("run changed")
        return json.loads(raw)["project_id"]
    if verified.get("format") in ("stack", "archive"):
        return "demo_tower"
    if verified.get("profile") in (None, "unknown"):
        raise PermissionError("unidentified run")
    return verified["profile"]
