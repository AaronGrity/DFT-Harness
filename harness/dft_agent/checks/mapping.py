"""Assess a site's signal observations within one subject and a target's stage closure."""

from collections import defaultdict
from copy import deepcopy

from dft_agent.checks.claims import compare_bits, merge_facts, state
from dft_agent.checks.review_input import SCOPE, SIGNALS, validate
from dft_agent.checks.signals import signal
from dft_agent.core.errors import require
from dft_agent.core.records import names, same_json, sha, valid_sha


def enough(report: dict) -> bool:
    """A cropped inventory or duplicate port cannot establish coverage."""
    if type(report) is not dict:
        return False
    ports, count = report.get("input_ports"), report.get("input_port_count")
    return type(count) is int and names(ports) and len(ports) == count


def unique(results, complete):
    good = [c for c, states in results.items() if states and set(states) == {"supported"}]
    if (complete and len(good) == 1
            and all("refuted" in states and "conflict" not in states
                    for c, states in results.items() if c != good[0])):
        return good[0]
    return None


def _choices(obligations, findings, stages):
    states = defaultdict(lambda: defaultdict(list))
    for row in findings:
        if row["state"] != "not_applicable":
            states[row["role"]][row["candidate"]].append(row["state"])

    choices = {}
    for role, groups in sorted(obligations.items()):
        candidates = set(groups[0]["candidates"])
        complete = all(g["complete"] and g["source_kind"] == "port" and g["level"] != "reviewed"
                       and g["stage"] in stages and g["applies"] is True
                       and set(g["candidates"]) == candidates for g in groups)
        choice = unique(states[role], complete)
        if choice is not None:
            choices[role] = choice
    return choices


def _comparison(group, facts, status):
    """Keep the inputs to a counterexample private, with the affected event or condition."""
    rule = group["rule"]
    failed = status == "refuted"
    if rule == "SIG-01":
        want = dict(route=True, legal=True)
        return want, facts, [key for key in want if failed and facts.get(key) is False]
    if rule == "SIG-02":
        active = int(status == "supported") if status in ("supported", "refuted") else None
        return 1, dict(facts, active=active), ["polarity"] if failed else []
    if rule == "SIG-03":
        want, seen = facts.get("want"), facts.get("seen")
        events = group["window"].split(",")
        differences = []
        if failed:
            differences = [e for e, a, b in zip(events, want, seen) if compare_bits(a, b) is False]
        return want, seen, differences
    if rule == "SIG-04":
        want = facts.get("want_states")
        reachable = ["00", "11"] if facts.get("direct") is True else None
        return want, reachable, sorted(set(want) - set(reachable)) if failed else []
    if rule == "SIG-06":
        want = dict(shift="11", follow="01")
        differences = [k for k in want if failed and compare_bits(want[k], facts.get(k)) is False]
        return want, facts, differences
    # SIG-07 requires one reachable state selecting the source and opening every gate.
    return dict(gate_intersection=True), facts, ["gate_intersection"] if failed else []


def _protocol_conflicts(review):
    """Opposite requirements on a shared event invalidate every candidate in the affected groups."""
    events = defaultdict(list)
    for row in review["observations"]:
        if row["field"] != "want":
            continue
        index = row["group"]
        group = review["groups"][index]
        if group["level"] == "reviewed":
            continue
        # Only applicable groups can constrain other windows of the same protocol.
        scope = tuple(group[k] for k in SCOPE if k != "window") if group["applies"] is True else (index,)
        for event, bit in zip(group["window"].split(","), row["value"]):
            if bit != "-":
                events[scope, event].append((index, bit, row["id"]))

    conflicts = defaultdict(set)
    for claims in events.values():
        if len({bit for _, bit, _ in claims}) == 2:
            refs = {ref for _, _, ref in claims}
            for index in {i for i, _, _ in claims}:
                conflicts[index].update(refs)
    return conflicts


def _finding(index, group, candidate, rows, due, protocol_conflicts):
    scope = dict(group=index, candidate=candidate)
    facts, conflicts, refs = merge_facts(scope, rows)
    rule = group["rule"]
    if protocol_conflicts:
        conflicts["want"] = sorted(protocol_conflicts)
        refs = sorted(set(refs) | protocol_conflicts)
        facts.pop("want", None)
    elif "want" in conflicts:
        # Explicit bits agree. Combine only this candidate's compatible partial masks.
        masks = [r["value"] for r in rows if r["field"] == "want"]
        facts["want"] = "".join(next((b for b in bits if b != "-"), "-") for bits in zip(*masks))
        del conflicts["want"]
    if rule == "SIG-07" and not any(r["field"] == "paths" and r["origin"] == "logic" for r in rows):
        # Replay can witness one open path but cannot rule out an unobserved combination.
        facts.pop("exhaustive", None)
    verdict = signal(rule, facts) if due else None
    status = state(group["applies"], not due, conflicts, verdict)
    expected, observed, counterexample = _comparison(group, facts, status)
    identity = {k: group[k] for k in SCOPE}
    return dict(identity, revision=group["revision"], group=index, candidate=candidate,
                visible=group["source_kind"] == "port", complete=group["complete"],
                state=status, refs=refs, conflicts=conflicts, expected=expected, observed=observed,
                counterexample=counterexample)


def assess(review: dict, subject: dict, stages: list, selected: dict, *, unavailable=None) -> dict:
    """The caller verifies the legal stage list and bounds port coverage to its inventory."""
    require(type(review) is dict and type(subject) is dict and same_json(subject, review.get("subject")),
            "审阅范围已变化")
    validate(review)
    require(names(stages) and type(selected) is dict
            and all(type(k) is str and k and type(v) is str and v for k, v in selected.items()),
            "阶段或映射无效")
    protocol_conflicts = _protocol_conflicts(review)
    # Shared IDs appear in both refs and conflicts.want for every candidate. Limit
    # their expansion to 256K entries before allocating or sorting any per-port lists.
    repeated = sum(len(refs) * len(review["groups"][i]["candidates"])
                   for i, refs in protocol_conflicts.items())
    require(2 * repeated <= 2**18, "冲突证据引用过多，请缩小审阅范围")
    observations = defaultdict(list)
    for row in review["observations"]:
        scope = dict(group=row["group"], candidate=row["candidate"])
        observations[row["group"], row["candidate"]].append(dict(row, scope=scope))

    findings, pending = [], []
    holds = {"build": set(), "prepare": set()}
    obligations = defaultdict(list)
    for index, group in enumerate(review["groups"]):
        rule, role = group["rule"], group["role"]
        due = group["stage"] in stages
        applicable = group["applies"] is not False
        if rule in SIGNALS and applicable:
            obligations[role].append(group)
        advisory = rule not in SIGNALS or group["level"] == "reviewed"
        handoff = rule in SIGNALS and group["source_kind"] != "port" and applicable and due
        if advisory or handoff:
            pending.append(dict(rule=rule, stage=group["stage"], role=role, revision=group["revision"],
                                group=index, level=group["level"], applies=group["applies"],
                                due=due, handoff=handoff))
        if advisory:
            continue

        chosen = selected.get(role) if group["source_kind"] == "port" else None
        missing = unavailable.get(index, ()) if unavailable else ()
        supported = False
        for candidate in group["candidates"]:
            rows = observations[index, candidate]
            # Missing ports cannot certify a claim. Keep the original protocol scope
            # for conflicts and independently check every observed alternative.
            local = dict(group, applies=None) if applicable and candidate in missing else group
            finding = _finding(index, local, candidate, rows, due, protocol_conflicts[index])
            findings.append(finding)
            if candidate == chosen:
                supported = finding["state"] == "supported"
        if due and applicable and group["level"] == "required" and (missing or not supported):
            holds[group["action"]].add(rule)

    choices = _choices(obligations, findings, stages)
    return dict(findings=findings, choices=choices, holds={k: sorted(v) for k, v in holds.items()},
                pending=pending)


def project_review(doc: dict, spec: dict, review: dict, pin: str) -> dict:
    """Match a pinned local review to one design, instance and selected stage closure."""
    info, unit = doc["discovery"], spec["unit"]
    subject = dict(design=unit["name"], instance=spec["instance"], version=unit.get("version"),
                   topology=spec["topology"], release=spec["release"], sources=sha(info["sources"]))
    require(valid_sha(pin), "缺少站点确认的规则摘要")
    validate(review)
    require(all(g["stage"] in spec["stage_ids"] for g in review["groups"]), "核对规则到期阶段")
    stages = [s["id"] for s in doc["stages"] if s["design"] == unit["name"]]
    require(stages and set(stages) <= set(spec["stage_ids"]), "盘点设计与目标阶段不符")
    require(names(info.get("input_ports")) and len(info["input_ports"]) <= 256
            and type(info.get("input_port_count")) is int
            and len(info["input_ports"]) <= info["input_port_count"], "端口盘点范围无效")
    ports = set(info["input_ports"])
    complete = enough(info)
    scoped = deepcopy(review)
    unavailable = {}
    for index, group in enumerate(scoped["groups"]):
        if group["source_kind"] == "port" and group["rule"] in SIGNALS:
            missing = set(group["candidates"]) - ports
            if not complete or missing:
                group["complete"] = False
            if missing:
                unavailable[index] = missing
    selected = unit.get("signals", {})
    result = assess(scoped, subject, stages, selected, unavailable=unavailable)
    covered = set()
    for row in result["findings"]:
        row["visible"] = row["visible"] and row["candidate"] in ports
        if (row["visible"] and row["stage"] in stages and row["state"] != "not_applicable"
                and row["candidate"] == selected.get(row["role"])):
            covered.add(row["role"])
    others = sorted(set(unit.get("instances", [])) - {spec["instance"]})
    return dict(result, pin=pin, subject=subject, uncovered_instances=others,
                uncovered_roles=sorted(selected.keys() - covered))
