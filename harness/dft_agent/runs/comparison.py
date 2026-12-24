"""Bind reviewed DRC claims to stopped, published attempts and their native checks."""

import re
from collections import Counter
from hashlib import sha256

from dft_agent.checks.drc_review import same_occurrence
from dft_agent.checks.recheck import closure, compare
from dft_agent.checks.review_input import SCOPE, load_review
from dft_agent.core.errors import require
from dft_agent.core.files import read, read_json, stable_stream
from dft_agent.core.records import compact, parse, same_json, sha, valid_sha
from dft_agent.diagnostics.drc import Details
from dft_agent.diagnostics.logs import scan_lines
from dft_agent.project.profiles import ID


_BANNER = re.compile(r"//\s+Tessent Shell ([A-Za-z0-9_.-]+)")
_COMMAND = re.compile(r"^//\s+command:\s*(.*)")
_COUNT = re.compile(
    r"//\s+(?:(?:Warning: )?There (?:was|were) [0-9]{1,9} clock rule C[34] (?:fails?|violations?)"
    r"|Warning: Rule C[34] violation occurs [0-9]{1,9} times?)\.?"
)


class _ClockCheck(Details):
    """Accept only a complete original check in one explicitly loaded RTL context."""

    def __init__(self, rule):
        super().__init__(native_ids=True)
        self.rule = rule
        self.commands = sha256()
        self.release = None
        self.phase = "banner"
        self.lines = 0
        self.supported = rule in ("C3", "C4")

    def _accept(self, line, args):
        if self.phase == "banner":
            banner = _BANNER.fullmatch(line)
            self.release = banner[1] if banner else None
            self.phase = "context"
            return banner is not None
        if self.phase == "exit" or "Tessent Shell" in line:
            return False
        if self.phase == "context":
            self.phase = "design"
            return (args[:3] == ["set_context", "dft", "-rtl"]
                    and (len(args) == 3 or len(args) == 5 and args[3] == "-design_id"
                         and ID.fullmatch(args[4]) is not None))
        if self.phase in ("design", "mode"):
            command = "set_current_" + self.phase
            self.phase = "mode" if self.phase == "design" else "check"
            return len(args) == 2 and args[0] == command and ID.fullmatch(args[1]) is not None
        if self.phase == "check":
            self.phase = "count"
            return args == ["check_design_rules"]
        if self.phase == "count":
            self.phase = "report"
            return _COUNT.fullmatch(line) is not None
        if self.phase == "report":
            self.phase = "details"
            return args == ["report_drc_rules", self.rule, "-verbose"]
        if args == ["exit"]:
            self.phase = "exit"
            return True
        self.lines += 1
        return not args

    def consume(self, line, number, design, mode, active_mode=None):
        if not self.supported or not line.strip():
            return
        command = _COMMAND.match(line)
        args = command[1].split() if command else []
        if command:
            self.commands.update(compact(args))
        self.supported = self._accept(line.rstrip(), args)
        super().consume(line, number, design, mode, active_mode)

    def complete(self, identity, row):
        # Every nonblank line must belong to the same report. A zero from the
        # general log scanner alone cannot establish original coverage.
        if (not self.supported or self.truncated or self.clock_overflow
                or self.phase != "exit" or self.release != identity["release"]
                or len(self.clock_events) != 2 or self.lines != 2 * len(self.rows)):
            return False
        total, report = self.clock_events
        return (total["count"] == len(self.rows) and report["count"] is None
                and self.last_check == row["source_lines"].get("checked_drc")
                and self.last_check < total["line"] < report["line"] < row["source_lines"]["normal_exit"]
                and all(e["rule"] == self.rule and e["design"] == identity["design"]
                        and e["mode"] == identity["mode"] and e["check"] == self.last_check
                        for e in self.clock_events)
                and all(r["rule"] == self.rule and r["check_line"] == self.last_check and r["source"]
                        and r["report_line"] == report["line"] for r in self.rows)
                and {r["occurrence"] for r in self.rows} == set(range(1, len(self.rows) + 1)))


def _original(directory, side, row, trace, group):
    """Reopen exactly the log checked by history, without using a sidecar exit."""
    published = read_json(directory / "published.json", 64 * 2**20)
    current = next(s for s in reversed(published["stages"]) if s["id"] == row["id"])
    require(current["attempt"] == row["attempt"] and current["plan_sha256"] == side["plan_sha256"]
            and ID.fullmatch(current["token"]), "发布尝试已变化")
    name = f"attempts/{row['id']}/{row['attempt']}-{current['token']}/tool.log"
    ref = side["occurrence"]
    details = _ClockCheck(ref["rule"])
    digest = sha256()

    def decoded(log):
        for raw in log:
            digest.update(raw)
            yield raw.decode("utf-8")

    try:
        with stable_stream(directory, name) as log:
            scan_lines(decoded(log), row["exit"], details)
    except UnicodeDecodeError:
        return False
    require(digest.hexdigest() == side["log_sha256"], "原检查日志已变化")
    if not details.complete(ref, row):
        return False
    trace["commands_sha256"] = details.commands.hexdigest()
    matched = ref["occurrence"] is None and ref["line"] == details.last_check
    for item in details.rows:
        source, end = item["source"], item["endpoint"]
        if group and (item["clock"] != "/" + group["domain"] or
                      group["candidates"] and end["path"].lstrip("/") not in group["candidates"]):
            return False
        key = sha([item["rule"], ref["instance"], item["mode"], item["clock"],
                   source["path"], source["input"], end["path"], end["input"]])
        trace["events"].append(dict(key=key, occurrence=item["occurrence"], line=item["line"]))
        # Compare the two references only inside this attempt, never across runs.
        if item["line"] == ref["line"] and ref["occurrence"] is not None:
            native = dict(ref, rule=item["rule"], design=item["design"], mode=item["mode"],
                          object=end["path"], occurrence=item["occurrence"])
            matched = same_occurrence(ref, native) is True
    return matched and Counter(e["key"] for e in trace["events"]) == Counter(side["events"])


def _consumed(plan, stage, row, produced):
    """The supervisor consumes the script in addition to the stage's reads."""
    script = stage["script"]
    reads = set(stage["reads"]) - {script}
    inputs = row["inputs"]
    return (inputs.keys() == reads | {script}
            and inputs[script] == stage["script_sha256"] == plan["baseline"].get("scripts", {}).get(script)
            and all(inputs[k] == plan["input_manifest"].get(k, produced.get(k)) for k in reads))


def _goals(plan, stages):
    """Keep the full goal and both directions of each access route, keyed by goal ID."""
    return {g["id"]: g for g in plan.get("goals", []) if g["stage"] in stages}


def _goal_matches(goal, stage, identity=None):
    """Check a goal against its own stage, plus the native identity for the DRC target."""
    context, checks = stage.get("context", {}), stage["checks"]
    scopes = [context, checks, checks.get("scope", {}), stage]
    if any(type(scope) is not dict for scope in scopes):
        return False
    if identity:
        scopes.append(dict(instance=identity["instance"], definition=identity["design"],
                           scan_mode=identity["mode"], atpg_mode=identity["mode"]))
    for key in ("instance", "definition", "path", "configuration", "scan_mode", "atpg_mode", "fault_model"):
        if key not in goal:
            continue
        if type(goal[key]) is not str or not goal[key].strip() or not goal[key].isprintable():
            return False
        declared = [scope[key] for scope in scopes if key in scope]
        if not declared and key in ("scan_mode", "atpg_mode", "definition"):
            fallback = "design" if key == "definition" else "mode"
            declared = [scope[fallback] for scope in scopes if fallback in scope]
        if any(value != goal[key] for value in declared):
            return False
    return True


def _frozen(plan, stage, row, identity, subject):
    """Check the in-snapshot pins. The site separately reviews both job approvals."""
    base, policy = plan.get("baseline", {}), plan.get("policy", {})
    context, checks = stage.get("context", {}), stage["checks"]
    tool = stage["tool"]
    inputs = row["inputs"]
    root = identity["design"] if subject["topology"] == "flat" else None
    return (plan.get("synthetic") is False and same_json(plan.get("rule_version"), 1)
            and same_json(base.get("schema"), 1) and same_json(policy.get("schema"), 1)
            and plan.get("baseline_sha256") == sha(base) and plan.get("policy_sha256") == sha(policy)
            and base.get("revision") and base["revision"] == plan.get("revision")
            and valid_sha(plan.get("checker_sha256")) and base.get("checker_sha256") == plan["checker_sha256"]
            and policy.get("project_id") == plan["project_id"] and stage["id"] in policy.get("stages", [])
            and tool in ("tessent", "dofile") and valid_sha(policy.get("tools", {}).get(tool, {}).get("sha256"))
            and stage.get("task") == "rtl_drc" and identity["view"] == "rtl" and identity["round"] == 1
            and checks.get("require_drc") is True and checks.get("design") == identity["design"]
            and type(context) is dict and context.get("design", checks["design"]) == identity["design"]
            and context.get("instance", root) == identity["instance"]
            and (root is None or root == identity["instance"])
            and context.get("definition", identity["design"]) == identity["design"]
            and context.get("mode", identity["mode"]) == identity["mode"]
            and context.get("view", "rtl") == identity["view"]
            and all(_goal_matches(g, stage, identity) for g in _goals(plan, {stage["id"]}).values())
            and sha(inputs) == identity["inputs"] and _consumed(plan, stage, row, {}))


def _binding(run, row, side, subject, target, old):
    identity = side["occurrence"]
    rule = identity["rule"]
    # A blocking DRC may be the reason for the original failure. A missing
    # manifest or another error must not hide behind that same FAIL status.
    status_ok = (row["status"] == "PASS" or old and row["status"] == "FAIL"
                 and row.get("errors") == ["blocking rule " + rule])
    return (run.get("differences") == [] and run.get("job_state") == "finished"
            and row.get("job_state") == "finished" and status_ok and row.get("recorded") == row["status"]
            and row.get("exit") == 0 and row.get("normal_exit") is True and row.get("checked_drc") is True
            and row.get("ignored_drc") == [] and not row.get("potential_glitches")
            and row.get("tessent") == subject["release"] == identity["release"]
            and row.get("design") == subject["design"] == identity["design"]
            and (row.get("mode") or row.get("scan_mode")) == identity["mode"]
            and identity["instance"] == subject["instance"] and identity["stage"] == target
            and identity["run"] == run["run_id"] and identity["attempt"] == row["attempt"]
            and identity["log_sha256"] == side["log_sha256"]
            and (identity["occurrence"] is not None if old else
                 subject["version"] == run["revision"] and identity["inputs"] == subject["sources"])
            and all(not n or k == rule for field in ("warning_rules", "other_rule_reports")
                    for k, n in row[field].items())
            and row["event_stats"] == dict(events=1, retained=1))


def _check(snapshot, side, case, subject, target, old, trace, group):
    directory, run = snapshot
    if not run.get("project_id") or not run.get("run_id") or not valid_sha(run.get("plan_sha256")):
        return None
    require(run.get("project_id") == case["project_id"], "工程不匹配")
    require(all(run[k] == side[k] for k in ("run_id", "plan_sha256")), "运行不匹配")
    rows = [r for r in run["stages"] if r["id"] == target]
    if not rows or rows[0].get("job_state") != "finished":
        return None
    row = rows[0]
    require(len(rows) == 1 and row.get("attempt") == side["attempt"], "尝试不匹配")
    trace.update(status=row["status"], manifest_sha256=row["manifest_sha256"])
    logs = [ref for ref in row["evidence_ids"] if ref.startswith("tool.log#")]
    if not logs:
        return None
    require(logs == ["tool.log#" + side["log_sha256"]], "尝试与日志不匹配")
    if not _binding(run, row, side, subject, target, old):
        return None
    raw = read(directory, "plan.json", 64 * 2**20)
    require(sha256(raw).hexdigest() == side["plan_sha256"], "冻结计划不匹配")
    plan = parse(raw.decode("utf-8"))
    stage = next(s for s in plan["stages"] if s["id"] == target)
    ref = side["occurrence"]
    if (not _frozen(plan, stage, row, ref, subject) or not _original(directory, side, row, trace, group)
            or target in plan.get("project_scope", {}).get("unmatched", [])):
        return None
    # Reviewed object mapping and policy identifiers can narrow but cannot
    # override a changed scope, script, tool, checker or acceptance criterion.
    scope = [ref[k] for k in ("instance", "design", "release", "stage", "mode", "view", "rule", "round", "object")]
    trace.update(comparable=sha([side["comparable"], scope, stage.get("context"), stage.get("configuration"),
                                 stage["needs"], sorted(row["inputs"]), _goals(plan, {target})]),
                 policy=sha([side["policy"], plan["policy_sha256"], plan["checker_sha256"], stage["tool"],
                             stage["script_sha256"], stage.get("args"), stage["checks"], trace["commands_sha256"]]))
    return plan


def _eligible(review, identity):
    pairs = {}
    for group in review["groups"]:
        if (group["rule"] in ("DRC-09", "DRC-10") and group["level"] in ("verified", "required")
                and group["complete"] and group["applies"] is True and group["role"] == identity["rule"]
                and all(group[k] == identity[k] for k in ("mode", "view", "stage"))
                and (not group["candidates"] or identity["object"].lstrip("/") in group["candidates"])):
            key = tuple(group[k] for k in SCOPE if k != "rule") + (tuple(sorted(group["candidates"])),)
            pairs.setdefault(key, []).append(group)
    complete = [groups for groups in pairs.values() if len(groups) == 2]
    return complete[0] if len(complete) == 1 else []


def _prediction(record, groups):
    expected, actual = record["prediction"], record["observed"]
    if (not groups or expected is None or actual is None
            or expected["endpoint"] != record["old"]["occurrence"]["object"]
            or expected["event"] not in groups[0]["window"].split(",")
            or any(expected[k] != actual[k] for k in ("endpoint", "event", "unit"))):
        return None
    if any(type(sample["value"]) not in (int, float) or sample["unit"] == "bit"
           and (type(sample["value"]) is not int or sample["value"] not in (0, 1))
           for sample in (expected, actual)):
        return None
    return same_json(expected, actual)


def _complete_access(access):
    """A reachable flag requires a complete forward and return path on every route."""
    def nodes(values):
        return type(values) is list and all(type(node) is str and node.strip() and node.isprintable()
                                            for node in values)

    if (type(access) is not dict or access.keys() != {"schema", "reachable", "missing", "visible", "paths"}
            or not same_json(access["schema"], 1) or access["reachable"] is not True or access["missing"] != []
            or not nodes(access["visible"]) or type(access["paths"]) is not list or not access["paths"]):
        return False
    return all(type(route) is dict and route.keys() == {"forward", "return"}
               and all(nodes(path) and path for path in route.values()) for route in access["paths"])


def _trial_scope(record, case, plans):
    old_plan, new_plan = plans
    relevant = set(record["required"]) | {record["stage"]}
    goals = _goals(new_plan, relevant)
    if not same_json(_goals(old_plan, relevant), goals):
        return False
    if any("access" in goal and not _complete_access(goal["access"]) for goal in goals.values()):
        return False
    for plan in plans:
        stages = {s["id"]: s for s in plan["stages"]}
        if any(g["stage"] not in stages or not _goal_matches(g, stages[g["stage"]]) for g in goals.values()):
            return False
    before, after = old_plan["input_manifest"], new_plan["input_manifest"]
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    if changed != set(record["changes"]) or any(
            not changed.issubset(stage["reads"]) for plan in plans
            for stage in plan["stages"] if stage["id"] == record["stage"]):
        return False
    # Also prevent weakening a downstream test while retaining its stage ID.
    prior = {s["id"]: s for s in old_plan["stages"]}
    if not prior.keys() <= {s["id"] for s in new_plan["stages"]}:
        return False
    frozen = ("tool", "task", "script_sha256", "args", "needs", "reads", "writes", "checks", "context",
              "configuration")
    for stage in new_plan["stages"]:
        previous = prior.get(stage["id"])
        if previous and any(not same_json(stage.get(k), previous.get(k)) for k in frozen):
            return False
    # A linked plan is pinned to the case as it existed before the link.
    parent = record["case_sha256"]
    for i, link in enumerate(case["links"]):
        if link["kind"] == "plan":
            if link["sha256"] != record["new"]["plan_sha256"] or "debug_case_sha256" not in new_plan:
                return False
            parent = sha256(compact(dict(case, links=case["links"][:i])) + b"\n").hexdigest()
    return new_plan.get("debug_case_sha256", parent) == parent


def _downstream(plan, run, target, need, changes):
    """A PASS on other inputs cannot stand in for a recheck of this design."""
    if plan is None or not run["request"]["complete"]:
        return False
    rows = {r["id"]: r for r in run["stages"]}
    descendants = {target}
    affected = set(changes)
    required = set(need)
    # A path has exactly one producer in a frozen plan. Visibility through a
    # dependency is necessary, but only a verified read carries the change.
    occupied = set(plan["input_manifest"]) | {s["script"] for s in plan["stages"]}
    visible = {}
    for stage in plan["stages"]:
        sid = stage["id"]
        row = rows.get(sid)
        if (not row or row["status"] != "PASS" or row["recorded"] != "PASS"
                or sid in plan.get("project_scope", {}).get("unmatched", [])
                or sid not in plan["policy"]["stages"]):
            return False
        if descendants.intersection(stage["needs"]):
            descendants.add(sid)
        # history checked the exact parent manifests. Match each read to its
        # frozen input or to an output visible through that same lineage.
        produced = {}
        for dep in stage["needs"]:
            if dep not in visible:
                return False
            produced.update(visible[dep])
        if not _consumed(plan, stage, row, produced) or not occupied.isdisjoint(row["artifacts"]):
            return False
        occupied.update(row["artifacts"])
        if affected.intersection(set(stage["reads"]) - {stage["script"]}):
            affected.update(row["artifacts"])
        elif sid == target or sid in required:
            return False
        visible[sid] = {**produced, **row["artifacts"]}
    return descendants - {target} <= required <= rows.keys()


def assess(record, case, review_path, pin, before, after, observed):
    review = load_review(review_path, pin)
    subject = review["subject"]
    target, need = record["stage"], record["required"]
    groups = _eligible(review, record["old"]["occurrence"])
    gaps, traces, plans, checks = [], {}, [], []
    if not groups:
        gaps.append("DRC-09/DRC-10")
    if (not re.fullmatch(r"2026\.1(?:[._-][A-Za-z0-9]+)*", subject["release"])
            or subject["topology"] not in ("flat", "hierarchical", "2.5d", "3d", "hybrid")):
        gaps.append("release_or_topology")
    for key, snapshot in (("old", before), ("new", after)):
        side = record[key]
        trace = dict(run_id=side["run_id"], plan_sha256=side["plan_sha256"], occurrence=side["occurrence"],
                     events=[])
        plan = _check(snapshot, side, case, subject, target, key == "old", trace, groups[0] if groups else None)
        if plan is None:
            gaps.append(key + ".original")
        traces[key] = trace
        plans.append(plan)
        checks.append(dict(side, comparable=trace.get("comparable"), policy=trace.get("policy")))
    old, new = before[1], after[1]
    independent = (before[0] != after[0] and old.get("run_id") != new.get("run_id")
                   and old.get("plan_sha256") != new.get("plan_sha256"))
    if not independent:
        gaps.append("independent")
    if all(plans) and not _trial_scope(record, case, plans):
        gaps.append("changes")
    diff = compare(*checks) if not gaps else compare({}, {})
    if diff["verdict"] is None and not gaps:
        gaps.append("coverage_or_policy")
    downstream = {k: v for k, v in observed.items() if k != target}
    trial = dict(baseline=bool(record["old"]["events"]), independent=independent,
                 one_change=len(record["changes"]) == 1, comparable=diff["verdict"] is not None,
                 prediction=None if gaps else _prediction(record, groups), required=need, results=downstream,
                 rerun={"PASS": True, "FAIL": False}.get(observed.get(target)))
    outcome = closure(diff, trial) if not gaps else None
    if not trial["one_change"]:
        gaps.append("one_change")
    if trial["prediction"] is None:
        gaps.append("prediction")
    if trial["rerun"] is None:
        gaps.append("rerun")
    if (not _downstream(plans[1], new, target, need, record["changes"])
            or any(downstream.get(k) not in ("PASS", "FAIL") for k in need)):
        gaps.append("downstream")
    traces["downstream"] = {r["id"]: dict(attempt=r["attempt"], manifest_sha256=r.get("manifest_sha256"))
                            for r in new["stages"] if r["id"] in downstream}
    return dict(scope=subject, reviews=groups, evidence=traces, diff=diff, gaps=gaps,
                prediction_matches=trial["prediction"], results=downstream,
                outcome=None if outcome is True and gaps else outcome)
