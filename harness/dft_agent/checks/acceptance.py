"""Shared measurement checks and verdicts for verified attempt evidence."""

from dft_agent.checks.evidence import stage_digest


def metrics(facts: dict, baseline: dict) -> dict:
    """Compare the final report against stage-local min_coverage gates.

    Each key names both a measurement and its denominator. Optional scope
    constraints and FU counts must match the same report before comparison.
    Legacy profiles without those fields only constrain the named columns.
    """
    coverage = facts["coverage_pct"]
    fields = ("design", "mode", "scan_mode", "atpg_mode", "fault_model")
    measured = {k: facts.get(k) for k in (*fields, "faults", "scan_chains",
                                           "atpg_test_patterns", "coverage_pct")}
    failed, missing = [], []
    result = dict(measurements=measured, failed=failed, missing=missing, warnings=[])
    require_test = baseline.get("coverage") and not coverage.get("test_coverage")
    gates = baseline.get("min_coverage", {})
    if require_test:
        missing.append("missing ATPG coverage")
    if not gates:
        return result
    scope_errors = []
    for field, value in baseline.get("scope", {}).items():
        if field not in fields or measured[field] != value:
            scope_errors.append(f"incomparable coverage scope {field}")
    for field in fields:
        if baseline.get(field) and baseline[field] != measured[field]:
            scope_errors.append(f"incomparable coverage {field}")
    for column, count in baseline.get("faults", {}).items():
        if facts["faults"].get(column) != count:
            scope_errors.append(f"incomparable fault count for {column}")
    if scope_errors:
        missing.extend(scope_errors)
        return result
    for metric, threshold in gates.items():
        name, _, column = metric.partition(".")
        value = coverage.get(name, {}).get(column)
        if (name not in ("test_coverage", "fault_coverage") or column not in ("total", "relevant")
                or column != baseline.get("denominator", column) or value is None
                or facts["faults"].get(column) == 0):
            missing.append("missing comparable " + metric)
        elif not threshold <= value <= 100:
            failed.append(f"{metric} requires >= {threshold}%, got {value}")
    return result


RULE_VERSION = 1
CHECKS = set("""
design mode scan_mode atpg_mode fault_model tessent coverage min_coverage scope faults
denominator tests require_drc fail_on_rules scan_chains sims transcripts benches
vector_format sampled fault_injection outputs chain_transcript
""".split())


def simulation_targets(plan):
    return {g["stage"] for g in plan.get("goals", []) if g.get("kind") in ("logic", "interconnect")}


def simulation_gate(tool, checks):
    chain = checks.get("chain_transcript", "")
    if not isinstance(chain, str) or (chain and tool != "questa"):
        return False
    count = checks.get("sims")
    positive = type(count) is int and count > 0
    if tool in ("tessent", "dofile"):
        return positive or count == "reported"
    transcripts = checks.get("transcripts", [])
    return (tool == "questa" and positive and isinstance(transcripts, list)
            and (not chain or chain in transcripts)
            and len(transcripts) == len(set(transcripts)) == count)


def blocking_rules(info, rules):
    return [rule for rule in rules if info["warning_rules"].get(rule)
            or info["other_rule_reports"].get(rule) or rule in info["ignored_drc"]]


def check_log(stage, checks, info, failed, missing, risks):
    tool = stage["tool"]
    if info["error_count"]:
        failed.append("tool or simulation failure")
    if info["log_status"] == "INCOMPLETE":
        missing.append("incomplete log")
    for rule in blocking_rules(info, checks.get("fail_on_rules", [])):
        failed.append("blocking rule " + rule)
    if info["warning_count"]:
        risks.append("warnings")
    if info.get("sampled_export") and "sampled" not in risks:
        risks.append("sampled")
    if info.get("dc_unresolved_reports"):
        risks.append("unresolved_reference")
    if info.get("timing_slack", {}).get("violated"):
        risks.append("timing_violation")
    risks.extend(sorted(set(info["warning_rules"]) | set(info["other_rule_reports"])
                        | set(info["ignored_drc"])))
    for name in ("design", "mode", "scan_mode", "atpg_mode", "fault_model", "tessent"):
        field = "stage_design" if name == "design" and not checks.get("mode") else name
        if checks.get(name) and checks[name] != info[field]:
            (missing if info[field] is None else failed).append("expected " + name)
    if tool == "dc":
        if not info["dc_exit"] or not stage.get("writes"):
            missing.append("DC completion or output")
    elif tool in ("tessent", "dofile"):
        if not info["normal_exit"] or not checks.get("design"):
            missing.append("normal exit or declared design")
        count = checks.get("sims", 0)
        if count == "reported":
            if len(info["started"]) != 1 or info["started"][0] <= 0:
                missing.append("simulation start")
            count = sum(info["started"])
        if info["simulations"] != ([[0, 0, 0, count, 0]] if count else []):
            missing.append("simulation counts")
    elif tool != "questa":
        missing.append("unsupported tool")
    for name in checks.get("tests", []):
        if not any(t["name"] == name and t["status"] == "pass" for t in info["tests"]):
            missing.append("test " + name)
    if checks.get("require_drc") and not info["checked_drc"]:
        missing.append("check_design_rules")
    for mode, count in checks.get("scan_chains", {}).items():
        actual = info["scan_chains"].get(mode)
        if count != actual:
            (missing if actual is None else failed).append("scan chains " + mode)
    if stage.get("task") == "patterns":
        count = info.get("atpg_test_patterns")
        if type(count) is not int or count <= 0:
            missing.append("positive ATPG pattern count")
    compared = metrics(info, checks)
    failed.extend(compared["failed"])
    missing.extend(compared["missing"])


def decide(stage: dict, proof: dict) -> dict:
    """Require evidence.collect output for this independently approved stage."""

    def result(status, reasons, ids=(), risks=()):
        return dict(status=status, reasons=reasons, evidence_ids=list(ids),
                    risks=list(risks), rule_version=RULE_VERSION)

    state = stage.get("job_state")
    if state == "blocked":
        return result("BLOCKED", [stage.get("reason", "prerequisite or launch blocked")])
    if state != "finished":
        return result(None, [state or "unknown job state"])
    if proof.get("schema") != 1 or proof.get("stage_digest") != stage_digest(stage):
        return result("INCOMPLETE", ["foreign or missing proof"])
    failed, missing = list(proof["failed"]), list(proof["missing"])
    risks = []
    if any(type(r.get("rule_version")) is not int or r["rule_version"] != RULE_VERSION
           for r in (proof, stage)):
        missing.append("checker version")
    checks = stage.get("checks") or {}
    if not checks or set(checks) - CHECKS or (stage["tool"] == "dc" and not checks.get("outputs")):
        missing.append("missing or unknown checks")
    if not set(checks.get("outputs", [])) <= set(stage.get("writes") or []):
        missing.append("required outputs")
    if (checks.get("vector_format") or checks.get("benches")) and (not checks.get("benches")
                                        or checks.get("vector_format") not in ("single", "cfg")):
        missing.append("vector format or benches")
    risks.extend(k for k in ("sampled", "fault_injection") if checks.get(k))
    if proof["facts"]:
        check_log(stage, checks, proof["facts"], failed, missing, risks)
    else:
        missing.append("verified log")
    if checks.get("chain_transcript") and not simulation_gate(stage["tool"], checks):
        missing.append("declared serial chain transcript")
    paths = checks.get("transcripts", [])
    if (stage.get("task") == "simulation" or stage["tool"] == "questa") and not simulation_gate(
            stage["tool"], checks):
        missing.append("positive simulation gate or transcript count")
    for path in paths:
        info = proof["transcripts"].get(path)
        if info and info["error_count"]:
            failed.append("simulation failure " + path)
        if info and info["log_status"] == "INCOMPLETE":
            missing.append("incomplete transcript " + path)
        if not info or not info["compare_summary"]:
            missing.append("compare summary " + path)
        if path == checks.get("chain_transcript"):
            for kind in ("chain", "scan"):
                counts = (info or {}).get("simulated_" + kind + "_patterns", [])
                if len(counts) != 1 or counts[0] <= 0:
                    missing.append("positive serial " + kind + " pattern count " + path)
    status = "FAIL" if failed else "INCOMPLETE" if missing else "PASS"
    return result(status, failed + missing, proof["evidence_ids"], risks)
