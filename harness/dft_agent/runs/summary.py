"""Display the scope of evidence without combining coverage denominators."""

from dft_agent.project import scope as project_scope


def summarize(plan: dict, rows: list[dict]) -> dict:
    """Rows are the latest decisions. Earlier attempts belong in history."""
    if type(plan.get("schema")) != int or plan["schema"] != 1:
        raise ValueError("unsupported report plan")
    stages = {s["id"]: s for s in plan["stages"]}
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows) or not by_id.keys() <= stages.keys():
        raise ValueError("duplicate or foreign results")
    passed = {sid for sid, row in by_id.items() if row["status"] == "PASS"}

    def scope(ids):
        ids = list(dict.fromkeys(ids))
        return dict(stages=ids, total=len(ids), passed=len(passed.intersection(ids)),
                    complete=bool(ids) and passed.issuperset(ids),
                    missing=[sid for sid in ids if sid not in by_id])

    full = scope([*plan.get("full_flow", []), *stages])
    target = plan.get("target")
    request = scope(plan.get("requested", [target] if target else stages))
    goals, configs, links, access = [], {}, [], {}
    for goal in plan.get("goals", []):
        sid = goal["stage"]
        row = by_id.get(sid, {})
        status = row.get("status", "INCOMPLETE")
        route = goal.get("access", {})
        if "access" in goal:
            access[goal["id"]] = route
            if (not route.get("reachable") or route.get("missing")) and status == "PASS":
                status = "INCOMPLETE"
        config = goal.get("configuration", stages.get(sid, {}).get("configuration", "unknown"))
        configs.setdefault(config, []).append(goal["id"])
        result = dict(goal, status=status, configuration=config,
                      simulations=row.get("simulations", []),
                      reasons=row.get("errors", []) + route.get("missing", []),
                      pattern_source=goal.get("pattern_source", row.get("pattern_source", "unknown")))
        goals.append(result)
        if goal.get("link") or goal.get("kind") == "interconnect":
            for path in route.get("paths") or [{}]:
                drive = path["forward"][-1] if path else goal.get("stimulus", "unknown")
                capture = path["return"][0] if path else goal.get("observation", "unknown")
                links.append(dict(result, direction=goal.get("direction", f"{drive} -> {capture}"),
                                  stimulus=drive, observation=capture))
    if len({g["id"] for g in goals}) != len(goals):
        raise ValueError("duplicate goal")
    verified = {g["id"] for g in goals if g["status"] == "PASS"}
    for goal in goals:
        if goal["id"] not in verified:
            full["complete"] = False
            if goal["stage"] in request["stages"]:
                request["complete"] = False
    if plan.get("blockers") or plan.get("missing_inputs"):
        full["complete"] = request["complete"] = False
    configurations = {key: dict(goals=ids, complete=verified.issuperset(ids))
                      for key, ids in configs.items()}
    scope_info = plan.get("project_scope")
    if scope_info is not None:
        eligible = passed.difference(scope_info["unmatched"])
        full["passed"] = len(eligible.intersection(full["stages"]))
        full["missing"] = [sid for sid in full["stages"] if sid not in by_id or sid in scope_info["unmatched"]]
        configurations = project_scope.configurations(scope_info, eligible)
        if (not configurations or scope_info["unmatched"] or
                not all(group["complete"] for group in configurations.values())):
            full["complete"] = False
    risks = list(plan.get("risks", []))
    for row in rows:
        risks.extend(dict(stage=row["id"], risk=v) for v in row.get("risks", []))
    return dict(schema=1, stages=rows, request=request, full_flow=full, passed=len(passed),
                **({"project_scope": scope_info} if scope_info is not None else {}),
                complete=full["complete"], missing=full["missing"], goals=goals, risks=risks,
                missing_inputs=plan.get("missing_inputs", []), blockers=plan.get("blockers", {}),
                configurations=configurations, links=links, access=access,
                executed=[sid for sid, r in by_id.items() if r["status"] not in (None, "BLOCKED")],
                coverage={sid: r["coverage_pct"] for sid, r in by_id.items() if r.get("coverage_pct")},
                simulations={sid: r.get("simulations", []) for sid, r in by_id.items()},
                timing={sid: r.get("timing", "unknown") for sid, r in by_id.items()},
                artifact_count=sum(len(r.get("artifacts", {})) for r in rows),
                simulation_passes=sum(c[3] for r in rows for c in r.get("simulations", [])))
