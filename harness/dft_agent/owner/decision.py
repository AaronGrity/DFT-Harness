"""Independent DFT decisions. The model sees only a fresh, explicitly filtered fact set."""

import json
import re

from dft_agent.core.errors import require
from dft_agent.core.records import (
    fields,
    load,
    names,
    parse,
    schema,
    sha,
    text,
    valid_sha,
)
from dft_agent.owner.review import DOMAINS
from dft_agent.owner.session import session

RECOMMENDATIONS = ("HOLD", "MORE_EVIDENCE", "PROCEED")
PURPOSES = ("architecture", "clock", "reset", "exclusion", "waiver", "baseline", "signoff", "debug")
def _case(case):
    schema(case)
    fields(
        case,
        (
            "schema",
            "case_id",
            "project_id",
            "purpose",
            "domain",
            "question",
            "baseline_sha256",
            "subject_sha256",
            "evidence",
        ),
        ("origin",),
    )
    require(case.get("origin", "exercise") in ("field", "exercise"), "invalid case origin")
    require(
        case["purpose"] in PURPOSES
        and case["domain"] in DOMAINS
        and all(text(case[k]) for k in ("question", "project_id", "case_id"))
        and valid_sha(case["baseline_sha256"])
        and valid_sha(case["subject_sha256"])
        and isinstance(case["evidence"], list)
        and case["evidence"],
        "invalid question",
    )
    for n, item in enumerate(case["evidence"], 1):
        fields(item, ("id", "text", "critical", "model"))
        require(
            item["id"] == f"E{n}"
            and text(item["text"])
            and all(type(item[k]) is bool for k in ("critical", "model")),
            "invalid evidence",
        )
    return case


def _answer(answer, allowed):
    fields(answer, ("recommendation", "views", "reason", "counterexample", "next_check", "change_if"))
    require(
        answer["recommendation"] in RECOMMENDATIONS
        and type(answer["views"]) is dict
        and bool(answer["views"])
        and answer["views"].keys() <= set(allowed)
        and all(v in ("support", "oppose", "unknown") for v in answer["views"].values()),
        "unknown recommendation or evidence",
    )
    for k in ("reason", "counterexample", "next_check", "change_if"):
        require(
            text(answer[k])
            and set(re.findall(r"(?<![A-Za-z0-9_])E[0-9]+(?![A-Za-z0-9_])", answer[k])) <= set(allowed),
            "missing explanation or invalid reference",
        )
    return answer


def _projection(case):
    return dict(
        question=case["question"],
        evidence=[dict(id=x["id"], text=x["text"]) for x in case["evidence"] if x["model"]],
    )


def _model(case, args):
    """Build an independent technical view using only the shared engineering evidence."""
    from dft_agent.advice import advisor
    from dft_agent.advice import disclosure as policy

    visible = _projection(case)
    require(visible["evidence"], "no facts visible to the reviewer")
    rules = policy.bind(args.disclosure, case["project_id"])
    ticket = advisor.prepare(visible, "independent_review", rules)
    view = policy.requests([ticket], rules, args.send, args.preview_sha256)
    if not args.send:
        return view
    raw = advisor.post(ticket, rules, proof=view["proofs"][0])
    require(isinstance(raw, str), "invalid model answer")
    return parse(raw)


def compare(record: dict) -> dict:
    case = record["start"]
    first, other = record["first"], record["agent"]
    a, b = first["answer"], other["answer"]
    ids = [e["id"] for e in case["evidence"]]
    critical = {e["id"] for e in case["evidence"] if e["critical"]}
    both = a["views"].keys() & b["views"].keys()
    conflict = [i for i in ids if i in both and a["views"][i] != b["views"][i]]
    missing = [i for i in ids if i not in both or "unknown" in (a["views"][i], b["views"][i])]
    hidden = [i for i in ids if i not in other["visible"]]
    independent = (
        first["independent"]
        and "urgent" not in record
        and other["origin"] == "api"
        and bool(critical)
        and not critical.intersection(missing + hidden)
    )
    receipt = None
    if independent and "resolve" in record:
        reply = record["resolve"]
        receipt = dict(
            route="dual",
            project_id=case["project_id"],
            purpose=case["purpose"],
            subject_sha256=case["subject_sha256"],
            baseline_sha256=case["baseline_sha256"],
            case_sha256=sha(case),
            human_sha256=sha(first),
            agent_sha256=sha(other),
            decision_sha256=sha(reply),
            by=reply["by"],
            decision=reply["decision"],
        )
    return dict(
        schema=1,
        first=a,
        agent=b,
        model_origin=other["origin"],
        visible=other["visible"],
        independent_first=first["independent"],
        dual_complete=independent,
        not_visible=hidden,
        conflicts=conflict,
        unconfirmed=missing,
        recommendations_differ=a["recommendation"] != b["recommendation"],
        next_step=(
            "manual review or fresh independent reviewer"
            if not independent
            else "challenge counterexamples and resolve differences"
            if not receipt
            else "recorded"
        ),
        review=receipt,
        signoff_granted=False,
        execution_authorized=False,
    )


def _resolve(value, record, ids):
    require(compare(record)["dual_complete"], "independent review unavailable")
    fields(value, ("reviewed", "decision", "by", "reason", "experiment", "observation", "residual_risk"))
    require(
        names(value["reviewed"])
        and set(value["reviewed"]) == set(ids)
        and value["decision"] in RECOMMENDATIONS
        and all(text(value[k]) for k in ("by", "reason", "experiment", "observation", "residual_risk")),
        "incomplete resolution",
    )
    return value


def prepare(path, waiver):
    """Only the criteria and observations, never authors, dispositions or hints."""
    import time

    from dft_agent.owner.delivery import evaluate

    bundle = load(path)
    report = evaluate(bundle, int(time.time()), base=path.resolve().parent)
    subject, evidence = report["delivery_sha256"], []
    domain = "handoff"
    rules = {r["id"]: r for r in bundle["baseline"]["requirements"]}
    for req in report["items"]:
        if waiver and req["id"] != waiver:
            continue
        if waiver:
            require(req["attempts"], "missing waiver observation")
            subject = req["attempts"][-1]["attempt_sha256"]
            domain = req["domain"]
        neutral = {k: req[k] for k in ("scope", "criteria", "domain")}
        requirement = rules[req["id"]]
        neutral.update(
            snapshot=report["snapshot"],
            revision=report["revision"],
            applicable=requirement.get("applicable", True),
            waivable=requirement.get("waivable", []),
            prerequisites=requirement["depends"],
            baseline_confirmed=report["core"]["confirmed"],
        )
        neutral["observations"] = [
            {k: row[k] for k in ("raw_status", "exit", "measurements", "risks")} for row in req["attempts"]
        ]
        neutral["unbound_records"] = len(req["issues"])
        evidence.append(
            dict(
                id="E" + str(len(evidence) + 1),
                critical=True,
                model=True,
                text=json.dumps(neutral, ensure_ascii=False, sort_keys=True),
            )
        )
    purpose = "waiver" if waiver else "signoff"
    question = (
        "本次尝试是否满足例外评审条件，哪些风险仍需核实？"
        if waiver
        else "按给出的验收条件和观测，本核能否提请签核？请给出反例和最小复验。"
    )
    return _case(
        dict(
            schema=1,
            project_id=report["project_id"],
            origin=report["origin"],
            purpose=purpose,
            question=question,
            case_id=purpose + "-" + subject[:12],
            domain=domain,
            evidence=evidence,
            baseline_sha256=report["baseline_sha256"],
            subject_sha256=subject,
        )
    )


def run(args):
    action = args.step
    if action == "prepare":
        return prepare(args.bundle, args.waiver)
    new = action == "start"
    case = _case(load(args.case)) if new else None
    with session(args.session, create=new, readonly=action == "compare") as (events, append):
        if new:
            return dict(
                locked=append("start", case),
                case_sha256=sha(case),
                question=case["question"],
                evidence=case["evidence"],
            )
        record = {e["action"]: e["data"] for e in events}
        require(len(record) == len(events) and events[0]["action"] == "start", "invalid session")
        case = _case(record["start"])
        ids = [v["id"] for v in case["evidence"]]
        require(action not in record or action == "urgent", "already locked")
        if action == "urgent":
            require("resolve" not in record, "already resolved")
            if "urgent" not in record:
                append("urgent", dict(assisted=True))
            return dict(
                assisted=True,
                question=case["question"],
                evidence=case["evidence"],
                actions=[
                    "保留当前版本、首错和回执，先限制受影响的交付范围。",
                    "按证据号确认缺口，先在已获准范围做能区分假设的最小验证。",
                    "敏感变更和放行转授权人复核。可立即请求后续模型建议。",
                ],
                agent=record.get("agent", {}).get("answer"),
                dual_complete=False,
            )
        if action == "first":
            answer = _answer(load(args.answer), ids)
            independent = not args.assisted and "urgent" not in record
            return dict(
                locked=append("first", dict(answer=answer, independent=independent)),
                independent_first=independent,
            )
        if action == "agent":
            require("first" in record or "urgent" in record, "first judgment or urgent request required")
            visible = [v["id"] for v in _projection(case)["evidence"]]
            if args.answer:
                require(not args.send and not args.preview_sha256, "replay cannot send")
                answer, origin = load(args.answer), "replay"
            else:
                answer = _model(case, args)
                if not args.send:
                    return answer
                origin = "api"
            opinion = dict(
                answer=_answer(answer, visible),
                visible=visible,
                origin=origin,
                request_sha256=args.preview_sha256,
            )
            locked = append("agent", opinion)
            if "urgent" in record:
                return dict(locked=locked, assisted=True, agent=answer)
            return dict(locked=locked, origin=origin)
        require("first" in record and "agent" in record, "two locked answers required")
        if action == "resolve":
            value = _resolve(load(args.answer), record, ids)
            append("resolve", value)
            record["resolve"] = value
        return compare(record)
