"""Deterministic walkthroughs with invented inputs and measurements."""

from copy import deepcopy

from dft_agent.core.records import parse, sha
from dft_agent.core.resources import ASSETS
from dft_agent.owner.delivery import evaluate, impact


def _asset(folder, name):
    return parse((ASSETS / "examples" / folder / name).read_text(encoding="utf-8"))


def _invented_observations():
    """Construct all example measurements locally, without touching a run directory."""
    faults = dict(total=1520, relevant=1460)
    coverage = dict(test_coverage={k: round(100 * 1387 / n, 2) for k, n in faults.items()},
                    atpg_effectiveness=dict(total=98.5))
    compares = {
        mode: {style: dict(patterns=count, miscompares=[0]) for style, count in samples.items()}
        for mode, samples in (
            ("stuck", dict(parallel=64, serial_scan=2)),
            ("transition", dict(parallel=96, serial_scan=4)),
        )
    }
    nets = [{"reset_a", "reset_b", "reset_c", "rst_local"}, {"reset_a", "reset_b", "reset_c"}]
    return dict(coverage=coverage, faults=faults, coverage_log_sha256=sha(coverage),
                passed=7, total=15, comparisons=compares,
                c27=dict(shared_load_count=len(set.intersection(*nets)), findings=["core", "wrapper"],
                         same_reported_drivers=True),
                final=dict(exit=None, status="INCOMPLETE", simulations=[[0, 0, 0, 12, 0]],
                           log_sha256=sha("synthetic simulation summary")))


def _partial():
    from pathlib import Path

    from dft_agent.flow.planner import plan
    from dft_agent.project.intent import normalize
    from dft_agent.runs.summary import summarize

    data = _asset("", "tam.json")
    intent = deepcopy(data["intent"])
    intent["goals"] = intent["goals"][:1]
    planned = plan(normalize(Path.cwd(), data, intent), data["observations"], [])
    r = summarize(planned, [dict(id=s["id"], status="PASS") for s in planned["stages"]])
    return dict(
        request=r["request"]["complete"],
        full_flow=r["full_flow"]["complete"],
        missing=r["full_flow"]["missing"],
        issue=r["project_scope"]["goals"][1]["blockers"],
    )


def _urgent():
    from dft_agent.owner.decision import compare

    opinion = dict(recommendation="HOLD", views={"E1": "support"})
    r = compare(
        dict(
            start=dict(evidence=[dict(id="E1", critical=True)]),
            urgent=dict(assisted=True),
            first=dict(answer=opinion, independent=False),
            agent=dict(answer=opinion, visible=["E1"], origin="replay"),
        )
    )
    return {k: r[k] for k in ("independent_first", "dual_complete")}


def _scope(bundle, count=1):
    b = deepcopy(bundle)
    base = b["baseline"]
    base["requirements"] = base["requirements"][:count]
    b["records"] = b["records"][:count]
    return b


def _bind(b):
    pin = sha(b["baseline"])
    b["confirmation"]["baseline_sha256"] = pin
    for row in b["records"]:
        row["baseline_sha256"] = pin
    return b


def _example_cases(data, source, check):
    coverage = _scope(source)
    coverage["baseline"]["requirements"][0].update(
        stage="fir.transition", criteria={}, scope={"object": "fir", "fault_model": "transition"}
    )
    row = coverage["records"][0]
    row["scope"] = deepcopy(coverage["baseline"]["requirements"][0]["scope"])
    row["source"].update(
        coverage_pct=data["coverage"], faults=data["faults"], report_sha256=data["coverage_log_sha256"]
    )
    item = evaluate(_bind(coverage), 1)["items"][0]
    numbers = item["attempts"][0]["measurements"]["coverage_pct"]
    check(
        "fir-coverage",
        "覆盖率口径",
        dict(
            decision=item["coverage_decision"],
            total=numbers["test_coverage"]["total"],
            relevant=numbers["test_coverage"]["relevant"],
            effectiveness=numbers["atpg_effectiveness"]["total"],
        ),
        dict(decision="UNSPECIFIED", total=91.25, relevant=95.0, effectiveness=98.5),
        "总体 91.25%，相关故障 95.0%，有效性 98.5%。没有给定验收线。",
    )
    sims = data["comparisons"]
    counts = [r for family in sims.values() for r in family.values()]
    check(
        "fir-simulation",
        "仿真抽样",
        dict(
            logs=len(counts),
            zero=all(r["miscompares"] and not any(r["miscompares"]) for r in counts),
            parallel=sims["transition"]["parallel"]["patterns"],
            serial_scan=sims["transition"]["serial_scan"]["patterns"],
            passed=data["passed"],
            total=data["total"],
        ),
        dict(logs=4, zero=True, parallel=96, serial_scan=4, passed=7, total=15),
        "4 份合成记录零错配。transition 并行 96 个图样，串行扫描 4 个。仅模拟 SSN 的前 7 步，共 15 步。",
    )
    c = data["c27"]
    check(
        "c27",
        "结构告警",
        dict(
            shared_load_count=c["shared_load_count"],
            reports=len(c["findings"]),
            same_drivers=c["same_reported_drivers"],
        ),
        dict(shared_load_count=3, reports=2, same_drivers=True),
        "两种模式共用 3 个负载。按模式检查驱动、复位端和 Q，仍缺毛刺实际发生的波形证据。",
    )
    stage = data["final"]
    total = sum(c[3] for c in stage["simulations"])
    b = _scope(source)
    b["baseline"]["requirements"][0].update(
        stage="12", domain="debug", scope={"object": "stack"}, criteria=dict(simulations=12)
    )
    rec = b["records"][0]
    rec["scope"] = {"object": "stack"}
    rec["source"] = dict(
        kind="exercise",
        run_id="synthetic-exit",
        attempt=1,
        exit=stage["exit"],
        status=stage["status"],
        report_sha256=stage["log_sha256"],
        simulations=total,
    )
    item = evaluate(_bind(b), 1)["items"][0]
    check(
        "step-12",
        "原生回执",
        dict(
            state=item["state"],
            simulations=total,
            exit_missing="native_exit" in item["attempts"][0]["missing"],
        ),
        dict(state="INCOMPLETE", simulations=12, exit_missing=True),
        "3D 第 12 步有 12 项仿真通过，缺同次退出记录，保留 INCOMPLETE。",
    )


def _delivery_cases(source, check):
    r = evaluate(source, 1)
    check(
        "two-runs",
        "分次汇总",
        dict(
            core=r["core"]["state"],
            runs=[i["attempts"][0]["run_id"] for i in r["items"]],
            top=r["top"]["complete"],
        ),
        dict(core="REVIEW", runs=["run-sa", "run-td"], top=False),
        "两种故障模型各自证据完整，核级可评审，顶层尚未接收。",
    )
    b = _bind(_scope(source))
    bad = deepcopy(b["records"][0])
    bad["id"] = "previous"
    bad["source"].update(exit=1, status="FAIL", run_id="before", report_sha256=sha("failed"))
    b["records"].insert(0, bad)
    r = evaluate(b, 1)
    old, new = r["items"][0]["attempts"]
    b["closures"] = [
        dict(
            by=b["baseline"]["requirements"][0]["owner"],
            requirement=bad["requirement"],
            prior=old["attempt_sha256"],
            replacement=new["attempt_sha256"],
            cause="约束未读入",
            action="核实所用约束及复验范围",
            baseline_sha256=sha(b["baseline"]),
            downstream=[],
        )
    ]
    check(
        "retry",
        "重跑关闭",
        dict(unresolved=r["core"]["state"], closed=evaluate(b, 1)["core"]["state"]),
        dict(unresolved="HOLD", closed="REVIEW"),
        "保留失败，责任人关联原因、替代尝试及下游复验范围后才恢复评审。",
    )
    b = _scope(source)
    b["baseline"].update(approvers=["peer", "lead"], manual_fallback=True)
    b["baseline"]["requirements"][0]["waivable"] = ["test_coverage.total"]
    b["records"][0]["source"]["coverage_pct"]["test_coverage"]["total"] = 85
    a = evaluate(_bind(b), 1)["items"][0]["attempts"][-1]
    b["waivers"] = [
        dict(
            requirement=b["records"][0]["requirement"],
            metrics=["test_coverage.total"],
            by="lead",
            reason="教学示例，已评估未检测故障",
            risk="残余未覆盖故障",
            invalid_if="输入变化",
            baseline_sha256=sha(b["baseline"]),
            purpose="waiver",
            subject_sha256=a["attempt_sha256"],
            expires_at=10,
            review=dict(
                route="manual", by="peer", reason="隔离环境人工复查", evidence_sha256=sha("teaching")
            ),
        )
    ]
    check(
        "waiver",
        "例外过期",
        dict(active=evaluate(b, 9)["items"][0]["state"], expired=evaluate(b, 10)["core"]["state"]),
        dict(active="EXCEPTION", expired="HOLD"),
        "例外仅限获准指标和版本，到期自动恢复阻断。",
    )
    b = deepcopy(source)
    reqs = b["baseline"]["requirements"]
    reqs.append(
        dict(
            id="sim",
            owner="dv",
            kind="run",
            stage="sim",
            domain="debug",
            scope={"object": "unit"},
            inputs=[],
            depends=[r["id"] for r in reqs],
            criteria={},
        )
    )
    after = deepcopy(b)
    after["baseline"].update(snapshot="R2", revision="B2", inputs={"mux": sha("eco")})
    check(
        "eco",
        "共用输入变更",
        dict(recheck=impact(b, after)["recheck"]),
        dict(recheck=["sa", "td", "sim"]),
        "选择逻辑变化时，两个模式和下游仿真按依赖顺序复核。",
    )


def demo(fmt="json"):
    checks = []

    def check(key, title, actual, expected, note):
        checks.append(
            dict(id=key, title=title, observed=actual, expected=expected, ok=actual == expected, note=note)
        )

    source = _asset("owner", "rehearsal.json")
    _example_cases(_invented_observations(), source, check)
    from dft_agent.owner.budget import estimate

    a, b = estimate(_asset("owner", "budget.json"))["candidates"]
    check(
        "budget",
        "测试时间取舍",
        dict(original=a["state"], shorter_chains=b["state"]),
        dict(original="WITHIN_LIMITS", shorter_chains="OVER_LIMIT"),
        "图样数上升抵消了短链的收益。4.20 ms 在预算内，4.51 ms 超过 4.50 ms 上限。",
    )
    check(
        "partial",
        "局部授权",
        _partial(),
        dict(request=True, full_flow=False, missing=["retarget.FIR_2"], issue=["selection"]),
        "FIR_1 局部完成，FIR_2 仍有选通问题。",
    )
    _delivery_cases(source, check)
    check(
        "urgent",
        "紧急求助",
        _urgent(),
        dict(independent_first=False, dual_complete=False),
        "已共享结论的两份意见不能作为独立复核。重大决定交指定人员审查。",
    )
    passed = sum(c["ok"] for c in checks)
    if fmt == "text":
        lines = [f"核级交付演练    {passed}/{len(checks)} 项符合预期    全部为合成案例"]
        for i, c in enumerate(checks, 1):
            lines.append(f"{i:02d}  {'✓' if c['ok'] else '×'}  {c['title']}    {c['note']}")
        return "\n".join([*lines, "未运行 EDA，未调用模型，不授予执行权或签核权。", ""])
    return dict(
        schema=1,
        origin="exercise",
        checks=checks,
        passed=passed,
        complete=passed == len(checks),
        execution_authorized=False,
        signoff_granted=False,
    )
