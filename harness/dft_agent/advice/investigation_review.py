"""Private, read-only review of one independently pinned before/after investigation."""

from hashlib import sha256
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.files import read
from dft_agent.core.records import fields, names, number, parse, schema, sha, valid_sha
from dft_agent.core.watch import observe_inputs, resolve_input
from dft_agent.diagnostics import debug_case
from dft_agent.project.profiles import ID
from dft_agent.runs import comparison
from dft_agent.runs.history import read_run


def _identifier(value):
    return type(value) is str and ID.fullmatch(value)


def _label(value):
    return type(value) is str and value.strip() and value == value.strip() and value.isprintable()


def _positive(value):
    return type(value) is int and value > 0


def results(run: dict, required: list, attempts: dict) -> dict:
    """Never search historical attempts to fill gaps in the final decisions."""
    if (type(run) is not dict or type(attempts) is not dict or not names(required)
            or run.get("differences") != [] or run.get("job_state") != "finished"
            or not _identifier(run.get("run_id")) or not valid_sha(run.get("plan_sha256"))):
        return {}
    rows = run.get("stages")
    if (type(rows) is not list or not all(type(row) is dict and _identifier(row.get("id")) for row in rows)
            or len({row["id"] for row in rows}) != len(rows)):
        return {}
    wanted = set(required)
    return {r["id"]: r.get("status") for r in rows if r["id"] in wanted
            and _positive(r.get("attempt")) and _positive(attempts.get(r["id"]))
            and r["attempt"] == attempts[r["id"]]}


def stop(repeated, remaining, authorized):
    if not authorized:
        return "authorization"
    if remaining <= 0:
        return "budget"
    return "new_evidence_needed" if repeated else "review_next_check"


def _side(side):
    fields(side, ("run_id plan_sha256 attempt log_sha256 comparable policy "
                  "enabled started finished complete scope_ok unparsed ignored waived "
                  "events occurrence").split())
    require(_identifier(side["run_id"]) and _positive(side["attempt"]) and valid_sha(side["plan_sha256"])
            and valid_sha(side["log_sha256"]), "无效尝试记录")
    require(_label(side["comparable"]) and _label(side["policy"])
            and all(type(side[k]) is bool for k in ("enabled", "started", "finished", "complete", "scope_ok"))
            and type(side["unparsed"]) is int and side["unparsed"] >= 0, "无效检查范围")
    for key in ("events", "ignored", "waived"):
        require(type(side[key]) is list and all(map(_label, side[key])), "无效发生项清单")
    ref = side["occurrence"]
    fields(ref, ("inputs release design instance view stage mode run attempt round rule object "
                 "log_sha256 line occurrence").split())
    require(valid_sha(ref["inputs"]) and valid_sha(ref["log_sha256"])
            and all(_label(ref[k]) for k in ("release", "design", "instance", "view", "stage", "mode",
                                            "run", "rule", "object"))
            and all(_positive(ref[k]) for k in ("attempt", "round", "line"))
            and (ref["occurrence"] is None or _positive(ref["occurrence"])), "无效发生项身份")


def _load(args):
    path = args.comparison.absolute()
    raw = read(Path("/"), str(path.relative_to("/")), 2**20)
    require(valid_sha(args.comparison_sha256) and sha256(raw).hexdigest() == args.comparison_sha256,
            "调查对照文件未核准")
    record = parse(raw.decode("utf-8"))
    schema(record)
    fields(record, ("schema case_sha256 review_sha256 stage old new required "
                    "attempts changes prediction observed hypothesis remaining authorized previous").split())
    _side(record["old"])
    _side(record["new"])
    need, stage, attempts = record["required"], record["stage"], record["attempts"]
    require(_identifier(stage) and names(need) and all(map(_identifier, need)) and stage not in need,
            "复验阶段清单无效")
    require(type(attempts) is dict and attempts.keys() <= set(need + [stage])
            and all(map(_positive, attempts.values())), "复验尝试号无效")
    require(names(record["changes"]) and all(map(_label, record["changes"])) and _label(record["hypothesis"])
            and type(record["remaining"]) is int and record["remaining"] >= 0
            and type(record["authorized"]) is bool
            and (record["previous"] is None or valid_sha(record["previous"])), "调查条件无效")
    for sample in (record["prediction"], record["observed"]):
        if sample is not None:
            fields(sample, ("endpoint", "event", "unit", "value"))
            require(all(_label(sample[k]) for k in ("endpoint", "event", "unit"))
                    and (number(sample["value"]) or _label(sample["value"])), "预测或观测无效")
    return record


def first_stage_without_pass(required, observed):
    """Return a stage name in review order, independently of diagnostic priority."""
    return next((stage for stage in required if observed.get(stage) != "PASS"), None)


def _follow_up(action, result, observed, stages):
    """Select a diagnostic question without changing closure or the stop decision."""
    stops = {
        "authorization": "先确认本次调查授权，暂停后续操作。",
        "budget": "调查预算已用尽，保留现有证据并交接。",
        "new_evidence_needed": "同一假设已核对，先补充不同的观测或对照条件。",
    }
    if action in stops:
        return dict(reason=action), stops[action]
    if result["diff"]["verdict"] is None:
        return dict(reason="scope"), "先按 gaps 核对原检查、策略和变更范围，暂不比较违规数量。"
    if result["diff"]["verdict"] is False:
        return dict(reason="violations"), "对照 kept 和 added 的端点及发生次数，优先定位仍存在或新增的违规。"
    if result["prediction_matches"] is False:
        return dict(reason="prediction_mismatch"), "预测与实测不符，复核同一模式、端点和事件后撤回不符的假设。"
    for stage in stages:
        if observed.get(stage) == "FAIL":
            return dict(reason="failed", stage=stage), f"先查 {stage} 登记末次失败的首个差异和实际输入。"
    missing = first_stage_without_pass(stages, observed)
    if missing is not None:
        return dict(reason="missing", stage=missing), f"核对 {missing} 的登记号和末次回执，不能用旧结果补齐。"
    if result["outcome"] is True:
        return dict(reason="archive"), "留存同范围复验证据，另行核对交付条件。"
    return dict(reason="evidence"), "按 gaps 核对单一变更、预测和下游对变更输入的实际使用。"


def receipt_decision(outcome, need, observed, follow_up, next_check):
    """Keep closure, the first unverified receipt and diagnostic priority distinct."""
    first = first_stage_without_pass(need, observed)
    state, label = {None: ("unknown", "证据不足"), False: ("refuted", "未通过"),
                    True: ("supported", "已通过")}[outcome]
    summary = f"本次调查复验{label} · 下游首个未通过或缺件阶段 {first or '无'} · {next_check} · 未执行或签核"
    return dict(decision_summary=summary, first_stage_without_pass=first, follow_up=follow_up,
                next_check=next_check, decision_fields=dict(claim="investigation_closure", state=state,
                first_stage_without_pass=first, follow_up=follow_up, execution_authorized=False, signoff_granted=False))


def review_case(args) -> dict:
    """Only the operator selects local inputs. Review neither runs jobs nor publishes drafts."""
    with observe_inputs():
        record = _load(args)
        case, digest = debug_case.load(resolve_input(args.case))
        schema(case)
        schema(case["session"])
        require(record["case_sha256"] == digest and record["review_sha256"] == args.expert_sha256,
                "调查材料与批准范围不符")
        require(case["source"]["log_sha256"] == record["old"]["log_sha256"], "原始日志不匹配")
        for path in [case["source"]["log"], *(link["path"] for link in case["links"])]:
            resolve_input(path)
        debug_case.verify_links(case)
        before, after = resolve_input(args.before), resolve_input(args.after)
        old, new = read_run(before), read_run(after)
        stage, need = record["stage"], record["required"]
        observed = results(new, need + [stage], record["attempts"])
        result = comparison.assess(record, case, args.expert_review, args.expert_sha256,
                                   (before, old), (after, new), observed)
    key = sha([record["hypothesis"], record["changes"], record["new"]["log_sha256"]])
    action = stop(key == record["previous"], record["remaining"], record["authorized"])
    follow_up, next_check = _follow_up(action, result, observed, [stage] + need)
    counterexamples = dict(observed=record["observed"] if result["prediction_matches"] is False else None,
                           failed_stages=[k for k, v in observed.items() if v == "FAIL"])
    return dict(result, schema=1, project_id=case["project_id"], case_id=case["case_id"], case_sha256=digest,
                comparison_sha256=args.comparison_sha256, review_sha256=args.expert_sha256,
                hypothesis=record["hypothesis"], hypothesis_confirmed=False, changes=record["changes"],
                prediction=record["prediction"], observed=record["observed"], counterexamples=counterexamples,
                action=action, key=key, stage=stage, recheck=[stage] + need, attempts=record["attempts"],
                missing=[k for k in need if observed.get(k) not in ("PASS", "FAIL")],
                **receipt_decision(result["outcome"], need, observed, follow_up, next_check),
                rollback="保留原冻结输入和脚本，回退方案须在新目录重新冻结并独立审批。",
                archive="仅在工程允许时将结果保存在受控调查档案中，可用 experience draft 创建私有草稿。",
                execution_authorized=False, signoff_granted=False)
