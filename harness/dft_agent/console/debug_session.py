"""Evidence-first orchestration for the unified ``dft debug`` command.

This module coordinates deterministic readers and diagnosis engines. It never
asks a model for a conclusion and never starts an EDA executable.
"""

from pathlib import Path

from dft_agent.diagnostics.logs import TIPS, read_log


CATEGORY_ACTIONS = {
    "UNDEFINED_MODULE": TIPS["UNDEFINED_MODULE"],
    "ERROR": "从首条工具错误的行号回查失败命令和输入，保留原始日志与退出码，修复后在独立目录复跑。",
    "DRC": "核对首条 DRC 的对象、模式和约束，再决定修复或受控 waiver。",
    "CLOCK": "检查相关时钟的可达性、OCC 配置和 capture 条件。",
    "C27": "绑定网表、库和对应波形后运行 --case，确认毛刺路径及实际时间窗口。",
    "SIM": "用首个 pattern、cycle 和 compare 点绑定 --pattern-case，避免只修改 expected 值。",
    "X": "提供 --x-case、网表和波形，追踪首个 X 与传播路径。",
    "LICENSE": "先确认工具 feature 和许可证 checkout，再重跑同一阶段。",
    "LINK": "补齐库和 unresolved reference，确认链接结果后再分析时序或 ATPG。",
    "TIMING": "核对时钟、端点、库单位和 SDF/约束来源。",
    "TSDB": "核对生产者阶段、design_id、TSDB 路径和所需 view。",
    "CRASH": "保留原始退出码和日志，隔离重试目录后检查工具崩溃证据。",
    "EXIT": "补齐同一次执行的 .exit 文件，避免把其他重试结果拼入本次调查。",
    "FILTERED": "核对保存图样数、仿真图样数和 ATPG 总数，分开记录串行与并行范围。",
}


def _categories(report):
    categories = []
    for row in report.get("first_errors", []):
        kind = row.get("kind")
        if kind and kind not in categories:
            categories.append(kind)
    rules = report.get("warning_rules", {})
    if rules.get("C27") and "C27" not in categories:
        categories.append("C27")
    if any(rules.get(k) for k in ("C2", "C3", "C4")) and "CLOCK" not in categories:
        categories.append("CLOCK")
    if report.get("miscompares") and "SIM" not in categories:
        categories.append("SIM")
    if report.get("potential_glitches") and "C27" not in categories:
        categories.append("C27")
    for key in ("timing_slack", "dc_unresolved_reports", "filtered_exports"):
        if report.get(key):
            kind = {"timing_slack": "TIMING", "dc_unresolved_reports": "LINK",
                    "filtered_exports": "FILTERED"}[key]
            if kind not in categories:
                categories.append(kind)
    return categories


def _evidence(report, categories):
    return {
        "log_sha256": report.get("log_sha256"),
        "status": report.get("log_status"),
        "exit": report.get("exit"),
        "normal_exit": bool(report.get("normal_exit")),
        "checked_drc": bool(report.get("checked_drc")),
        "tessent": report.get("tessent"),
        "error_count": report.get("error_count", 0),
        "warning_count": report.get("warning_count", 0),
        "categories": categories,
        "first_errors": report.get("first_errors", [])[:5],
        "drc_findings": [
            {k: row.get(k) for k in ("id", "rule", "line", "design", "mode", "pin", "complete")}
            for row in report.get("drc_findings", [])[:20]
        ],
        "miscompares": report.get("miscompares", [])[:20],
        "coverage_pct": report.get("coverage_pct", {}),
    }


def _investigation(args, report):
    selected = [name for name in ("pattern_case", "x_case", "case") if getattr(args, name, None)]
    if len(selected) > 1:
        raise ValueError("choose one of --pattern-case, --x-case or --case")
    if not selected:
        return None
    if selected[0] == "pattern_case":
        from dft_agent.wave.pattern_trace import diagnose

        return {"kind": "pattern", "result": diagnose(args, args.pattern_case, report)}
    if selected[0] == "x_case":
        from dft_agent.wave.xtrace import inspect_x

        return {"kind": "x", "result": inspect_x(args, args.x_case)}
    from dft_agent.wave.c27_trace import investigate

    return {"kind": "c27", "result": investigate(args, report)}


def _next_actions(categories, investigation, report):
    actions = [CATEGORY_ACTIONS[k] for k in categories if k in CATEGORY_ACTIONS]
    if investigation:
        result = investigation["result"]
        status = result.get("observation") or result.get("status")
        if investigation["kind"] == "pattern":
            actions.insert(0, "先核对 compare 点、波形和网表清单的 SHA-256，再处理首个 mismatch。")
        elif investigation["kind"] == "x":
            actions.insert(0, "先核对首个 X 的时间、时钟采样点和候选源，再判断是设计未知值还是测试环境问题。")
        if status in ("INCONCLUSIVE", "OPEN"):
            actions.append("调查证据不足，先补齐清单、网表、波形或参考数据，不要把假设当作根因。")
        elif status in ("CANDIDATES", "WINDOW_OBSERVED", "PATHS_MATCHED"):
            actions.append("复核调查结果中的时间点和信号值，再决定修复层级并安排回归。")
    if not actions and report.get("log_status") == "NO_ERROR_DETECTED":
        if report.get("exit") == 0 and report.get("normal_exit") and report.get("checked_drc"):
            actions.append(
                "工具退出码为 0，日志包含 check_design_rules 和正常 exit。进入人工复核，"
                "补齐 DRC 报告、TSDB 产物及验收条件后再决定是否进入下一阶段。"
            )
        else:
            actions.append(
                "当前未发现工具错误，但仍缺少完整的退出、检查或交付证据。"
                "补齐同次 .exit、报告或波形后再判断。"
            )
    if not actions:
        actions.append("日志没有足够的失败证据。补充工具退出状态、报告或波形后再判断。")
    return list(dict.fromkeys(actions))


def analyze(args):
    """Build one bounded debug session from a log and optional investigation."""
    report = read_log(args.log, verbose=True)
    categories = _categories(report)
    investigation = _investigation(args, report)
    if investigation:
        item = investigation["result"]
        status = item.get("observation") or item.get("status")
        investigation_summary = {"kind": investigation["kind"], "status": status}
        if item.get("reason"):
            investigation_summary["reason"] = item["reason"]
        if item.get("first_observed_x_ps") is not None:
            investigation_summary["first_observed_x_ps"] = item["first_observed_x_ps"]
        if item.get("first_divergence_ps") is not None:
            investigation_summary["first_divergence_ps"] = item["first_divergence_ps"]
    else:
        investigation_summary = None
    blocked = report.get("log_status") in ("FAIL", "INCOMPLETE")
    if investigation_summary and investigation_summary["status"] == "INCONCLUSIVE":
        blocked = True
    session = {
        "schema": 1,
        "command": "debug",
        "log": str(Path(args.log).resolve()),
        "evidence": _evidence(report, categories),
        "investigation": investigation_summary,
        "decision": "BLOCKED" if blocked else "REVIEW",
        "next_actions": _next_actions(categories, investigation, report),
        "limitations": [
            "日志分析不等于 EDA 许可证验证。",
            "没有绑定波形时不会推断信号历史或 X 起点。",
            "修复建议需要工程师批准，命令不会修改设计或执行 EDA 作业。",
        ],
    }
    output = dict(report, debug_session=session)
    # Preserve the pre-session debug contract for callers that supplied --case.
    if investigation:
        output["investigation"] = investigation["result"]
    return output


def render_text(result):
    session = result["debug_session"]
    evidence = session["evidence"]
    lines = [
        "DFT Debug Session",
        f"状态       {session['decision']}",
        f"日志状态   {evidence['status']}",
        f"退出/检查  {evidence.get('exit')} / "
        f"{'check_design_rules + exit' if evidence.get('normal_exit') and evidence.get('checked_drc') else '证据未齐'}",
        f"分类       {', '.join(evidence['categories']) or '未分类'}",
        f"错误/警告  {evidence['error_count']} / {evidence['warning_count']}",
    ]
    investigation = session.get("investigation")
    if investigation:
        lines.append(f"调查       {investigation['kind']} · {investigation['status']}")
        if "first_observed_x_ps" in investigation:
            lines.append(f"首个 X     {investigation['first_observed_x_ps']} ps")
        if "first_divergence_ps" in investigation:
            lines.append(f"首个分歧   {investigation['first_divergence_ps']} ps")
        if investigation.get("reason"):
            lines.append(f"原因       {investigation['reason']}")
    lines.append("下一步")
    lines.extend("  - " + action for action in session["next_actions"])
    advice = result.get("advice")
    if advice:
        lines.append("AI")
        if advice.get("preview"):
            if advice.get("preview_sha256"):
                lines.append("  - 已生成请求预览，确认 preview_sha256 后再使用 --send")
                lines.append("  - preview_sha256  " + advice["preview_sha256"])
            else:
                lines.append("  - 已生成本地提示词预览。使用 --disclosure 后可生成可确认的发送摘要")
        elif advice.get("suggestion"):
            suggestion = advice["suggestion"]
            lines.append("  - " + suggestion["analysis"])
            lines.extend("  - " + item for item in suggestion["next_checks"])
    return "\n".join(lines) + "\n"
