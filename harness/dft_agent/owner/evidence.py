"""Read historical facts. Re-open each approved native run, never a supplied verdict."""

from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.files import local_file
from dft_agent.core.records import fields, load, sha, text, valid_sha
from dft_agent.core.resources import digest
from dft_agent.project.profiles import ID
from dft_agent.runs.history import read_run


def comparisons(row):
    for check in row.get("questa_compares", []):
        yield check["log"], check
    for name, data in row.get("transcripts", {}).items():
        yield name, data


def snapshot(directory: Path) -> dict:
    """Operator-facing brief. The archive alone has no approved delivery gates."""
    result = read_run(directory)
    rows, compares, steps = result["stages"], [], []
    for row in rows:
        for logfile, data in comparisons(row):
            counts = data.get("simulated_scan_patterns", [])
            compares.append(
                dict(
                    stage=row["id"],
                    log=logfile,
                    miscompares=data.get("miscompares", []),
                    patterns=counts[0] if len(counts) == 1 else None,
                    reported_counts=counts,
                )
            )
        steps.append(
            {
                k: row.get(k)
                for k in (
                    "id",
                    "status",
                    "errors",
                    "exit",
                    "attempt",
                    "design",
                    "scan_mode",
                    "atpg_mode",
                    "fault_model",
                    "faults",
                    "atpg_test_patterns",
                    "scan_chains",
                    "simulations",
                    "log_sha256",
                    "source_lines",
                    "evidence_ids",
                )
            }
        )
    gaps = []
    if not result["full_flow"]["complete"]:
        gaps.append("完整流程尚未通过。先区分本次授权与项目未验项。")
    if result["coverage"]:
        gaps.append("核对故障模型、分母和获批覆盖率门槛。ATPG effectiveness 不能替代 test coverage。")
    if compares:
        gaps.append("按加载方式核对实际比较数和抽样要求。零错配只覆盖实测范围。")
    if any("C27" in str(r) for r in result["risks"]):
        gaps.append("C27 需分模式核对复位来源、使能、复位引脚和 Q 波形。结构告警不能证明已发生毛刺。")
    for item in steps:
        if item["exit"] is None and item["status"] == "INCOMPLETE":
            gaps.append(item["id"] + " 缺同次原生退出记录。查找原回执或另开获准尝试。")
    return dict(
        schema=1,
        origin=result.get("format", "native"),
        run_id=result.get("run_id"),
        project_id=result.get("project_id") or result.get("profile"),
        revision=result["revision"],
        tasks=steps,
        request=result["request"],
        passed=result["passed"],
        full_flow=result["full_flow"],
        project_scope=result.get("project_scope"),
        coverage=result["coverage"],
        coverage_decision="UNSPECIFIED",
        comparisons=compares,
        risks=result["risks"],
        next_checks=gaps,
        signoff_granted=False,
        execution_authorized=False,
    )


def _checked_run(base, src, baseline):
    fields(src, ("kind", "run_id", "plan_sha256", "published_sha256"))
    run = src["run_id"]
    require(text(run) and ID.fullmatch(run), "invalid run id")
    prefix = "runs/" + run + "/"
    plan_file = local_file(base, prefix + "plan.json")
    published = local_file(base, prefix + "published.json")
    require(
        digest(plan_file) == src["plan_sha256"] and digest(published) == src["published_sha256"],
        "native run digest mismatch",
    )
    plan = load(plan_file)
    require(
        plan["run_id"] == run
        and plan["project_id"] == baseline["project_id"]
        and plan["revision"] == baseline["snapshot"]
        and plan["synthetic"] is False
        and valid_sha(baseline.get("project_scope_sha256"))
        and plan["project_scope"]["sha256"] == baseline["project_scope_sha256"],
        "different project, scope or snapshot",
    )
    verified = read_run(plan_file.parent)
    require(
        verified["job_state"] == "finished"
        and verified["plan_sha256"] == src["plan_sha256"] == digest(plan_file)
        and src["published_sha256"] == digest(published),
        "unfinished or changed publication",
    )
    return plan, verified


def _simulation_count(stage, row):
    if stage.get("tool") != "questa":
        return sum(c[3] for c in row.get("simulations", []))
    # A Questa run writes one declared transcript per simulation. Counts from
    # Tessent's scheduler refer to different processes and must not be added.
    complete = 0
    for name in set(stage["checks"].get("transcripts", [])):
        info = row.get("transcripts", {}).get(name)
        if (
            info
            and info.get("compare_summary")
            and info.get("error_count") == 0
            and info.get("log_status") not in (None, "FAIL", "INCOMPLETE")
            and info.get("miscompares")
            and not any(info["miscompares"])
        ):
            complete += 1
    return complete


def _measured_scope(context, row, needs_coverage):
    """An inherited mode in the plan cannot overrule a mode observed by the tool."""
    actual = {k: row.get(k) for k in ("design", "mode", "scan_mode", "atpg_mode", "fault_model")}
    if actual["design"] is None:
        actual["design"] = row.get("stage_design")
    conflicts = [
        "scope." + key
        for key, value in actual.items()
        if value is not None and context.get(key) and context[key] != value
    ]
    missing = []
    if needs_coverage:
        # A denominator alone cannot distinguish stuck-at from transition.
        for key in ("fault_model", "design", "mode", "scan_mode", "atpg_mode"):
            if (key == "fault_model" or context.get(key)) and (not context.get(key) or not actual[key]):
                missing.append("scope." + key)
    return actual, conflicts, missing


def _consumed_artifacts(verified, row):
    """Resolve generated inputs only through the manifests this attempt consumed."""
    index = {
        (item["id"], item["manifest_sha256"]): item
        for item in verified["attempts"]
        if item.get("manifest_sha256") and item["status"] == "PASS"
    }
    pending = list(row.get("upstream", {}).items())
    seen, outputs = set(), {}
    while pending:
        key = pending.pop()
        if key in seen or key not in index:
            continue
        seen.add(key)
        parent = index[key]
        pending.extend(parent.get("upstream", {}).items())
        for name, stamp in parent.get("artifacts", {}).items():
            if name in outputs and outputs[name] != stamp:
                outputs[name] = None
            else:
                outputs[name] = stamp
    return outputs


def _input_gaps(plan, verified, stage, row, baseline, req):
    declared = set(stage.get("reads", []))
    inputs = row.get("inputs", {})
    generated = None
    for name in req["inputs"]:
        expected = baseline["inputs"][name]
        if name == stage["script"]:
            # Older snapshots can attest the script separately from the reads.
            stamp = row.get("script_sha256")
            valid = stamp == stage["script_sha256"] == inputs.get(name, stamp) == expected
        elif name not in declared or inputs.get(name) != expected:
            valid = False
        elif name in plan["input_manifest"]:
            valid = plan["input_manifest"][name] == expected or (
                (row.get("patch") or {}).get("file") == name and row["status"] == "PASS"
            )
        else:
            if generated is None:
                generated = _consumed_artifacts(verified, row)
            valid = generated.get(name) == expected
        if not valid:
            yield "input." + name


def _native(base, src, baseline, req, cache):
    pin = sha(src)
    if pin not in cache:
        cache[pin] = _checked_run(base, src, baseline)
    plan, verified = cache[pin]
    sid = req["stage"]
    stage = next((s for s in plan["stages"] if s["id"] == sid), None)
    scope = plan["project_scope"]
    require(
        sid not in scope["unmatched"] and not any(g["blockers"] for g in scope["goals"] if g["stage"] == sid),
        "native stage belongs to a different project goal",
    )
    require(
        stage and valid_sha(req.get("stage_sha256")) and stage["stage_sha256"] == req["stage_sha256"],
        "wrong native stage",
    )
    checks, bound = stage.get("checks", {}), stage.get("context", {})
    require(all(checks[k] == bound[k] for k in checks.keys() & bound.keys()), "contradictory native scope")
    context = {**checks, **bound}
    context["configuration"] = stage.get("configuration")
    context["object"] = context.get("design") or context.get("definition")
    require(all(context.get(k) == value for k, value in req["scope"].items()), "native scope mismatch")
    records = [r for r in verified["attempts"] if r["id"] == sid]
    latest = next(r for r in verified["stages"] if r["id"] == sid)
    records[-1] = latest  # Includes lineage invalidation after an upstream retry.
    for row in records:
        if row.get("not_started"):
            # Keep the event for closure. It has no upstream consumption to attest.
            yield dict(
                status="BLOCKED",
                recorded_status="BLOCKED",
                run_id=src["run_id"],
                attempt=0,
                reasons=row.get("errors", []),
            )
            continue
        actual, conflicts, missing = _measured_scope(context, row, bool(req["criteria"].get("coverage")))
        missing.extend(_input_gaps(plan, verified, stage, row, baseline, req))
        counts = {}
        for name, check in comparisons(row):
            sizes = check.get("simulated_scan_patterns", [])
            if len(sizes) == 1 and check.get("compare_summary") and not any(check.get("miscompares", [])):
                counts[name] = sizes[0]
        facts = {key: row.get(key, {}) for key in ("coverage_pct", "faults", "scan_chains")}
        yield dict(
            facts,
            status=row["status"],
            observed_scope=actual,
            scope_conflicts=conflicts,
            unverified=missing,
            recorded_status=row.get("recorded"),
            exit=row.get("exit"),
            run_id=src["run_id"],
            attempt=row.get("attempt"),
            report_sha256=row.get("manifest_sha256"),
            upstream_manifests={k: row.get("upstream", {}).get(k) for k in stage["needs"]},
            compares=counts,
            risks=row.get("risks", []),
            reasons=row.get("errors", []),
            evidence_ids=row.get("evidence_ids", []),
            simulations=_simulation_count(stage, row),
        )


def _document(base, src, baseline, req):
    fields(src, ("kind", "file", "sha256", "by", "verdict", "reason"))
    path = local_file(base, src["file"])
    require(path.stat().st_size and digest(path) == src["sha256"], "reviewed file has changed")
    require(
        src["by"] in baseline["approvers"]
        and src["by"] != req["owner"]
        and text(src["reason"])
        and src["verdict"] in ("PASS", "FAIL"),
        "invalid review",
    )
    return dict(
        status=src["verdict"],
        report_sha256=src["sha256"],
        reasons=[src["reason"]],
        evidence_ids=[src["file"] + "#" + src["sha256"]],
    )


def observe(base, bundle, req, record, cache):
    src = record["source"]
    kind = src.get("kind")
    if kind == "exercise" and bundle["origin"] == "exercise":
        fields(
            src,
            ("kind", "run_id", "attempt", "status", "exit", "report_sha256"),
            ("coverage_pct", "faults", "compares", "scan_chains", "simulations", "risks"),
        )
        require(
            text(src["run_id"]) and type(src["attempt"]) is int and src["attempt"] > 0,
            "invalid exercise attempt",
        )
        require(
            src["status"] in ("PASS", "FAIL", "BLOCKED", "INCOMPLETE")
            and (src["exit"] is None or type(src["exit"]) is int),
            "invalid simulated outcome",
        )
        return [src]
    if kind == "native" and req["kind"] == "run":
        return list(_native(base, src, bundle["baseline"], req, cache))
    if kind == "document" and req["kind"] == "document":
        return [_document(base, src, bundle["baseline"], req)]
    raise ValueError("evidence source is not eligible")
