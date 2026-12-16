"""Present findings and reported coverage without granting verification status."""

import re

from dft_agent.inspection.facts import add_fact


def _rule_refs(log, rule):
    detail = [r["id"] for r in log.get("drc_findings", []) if r["rule"] == rule]
    summary = [f"L{r['line']}" for r in log.get("rule_events", []) if r["rule"] == rule]
    return detail + summary


def _reported_metrics(scene, log, ref):
    """Only derived categories, numbers and line references. No raw log identifiers."""
    lines = log["source_lines"]

    def note(title, detail, routes, priority, locations, severity="observation", hint=None):
        refs = list(dict.fromkeys("L" + str(n) for n in locations if n is not None))
        add_fact(
            scene,
            title,
            detail,
            routes,
            " ".join([ref] + refs[:12]),
            priority,
            severity,
            "unbound-log",
            hint=hint,
        )

    if log["log_status"] == "FAIL":
        first = next(iter(log["first_errors"]), {})
        kind = first.get("kind")
        check = {
            "CRASH": "工具崩溃。隔离本次产物，核对首次异常前的工具版本和输入。",
            "LICENSE": "许可相关错误。先核对工具、许可功能及签出记录。",
            "DRC": "DRC 相关错误。查同次运行的规则号、模式和完整对象。",
            "TSDB": "TSDB 相关错误。核对生成步骤、design_id 和所需视图。",
            "SIM": "仿真异常。核对首错和比较汇总。",
        }.get(kind, "请核对首条异常及前序命令。")
        exit_code = "缺少同名 .exit" if log["exit"] is None else f"同名 .exit 记录退出码 {log['exit']}"
        category = f"最早识别的异常为 {kind}。" if kind else "未提取到具体错误行。"
        detail = f"{exit_code}。{category}{check}尚需核对是否同一次尝试。"
        routes = ["receipt"] + {"DRC": ["drc"], "SIM": ["simulation"], "TSDB": ["tsdb"]}.get(kind, [])
        if log.get("tool_event_lines", {}).get("lc_failure_report") or log.get("dc_unresolved_reports"):
            routes.append("synthesis")
        note("日志异常", detail, routes, 93, [first.get("line")], "warning", check)

    events = log.get("tool_event_lines", {})
    timing = log.get("timing_slack")
    if timing:
        note(
            "路径裕量读数",
            f"日志报告 {timing['reported']} 条路径裕量，违例 {timing['violated']} 条。"
            f"所列最小值 {timing['minimum']}，单位以报告为准。还需核对时序角、模式、库与例外。",
            ["timing", "synthesis"],
            78 if timing["violated"] else 42,
            [timing["line"]],
            "warning" if timing["violated"] else "observation",
        )
    if events.get("dc_unresolved"):
        note(
            "DC 链接告警",
            f"检测到 {log['dc_unresolved_reports']} 条未解析引用记录。LINK-5 与 UID-341 可重复指向同一宏。"
            "核对缺失引用、黑盒范围和宏时序库。",
            ["synthesis", "timing", "receipt"],
            79,
            [events["dc_unresolved"]],
            "warning",
        )
    if events.get("lc_reported_library_write"):
        note(
            "库文件写出记录",
            "LC 曾报告写出库文件。需同时核对进程退出、独立回读和库资格。",
            ["synthesis", "receipt"],
            42,
            [events["lc_reported_library_write"]],
        )
    for subset in log.get("filtered_exports", [])[:8]:
        kind = {"serial": "串行", "parallel": "并行"}.get(subset["kind"], "待核对格式的")
        note(
            "图样过滤记录",
            f"{kind}图样保存数 / 原始数为 {subset['selected']} / {subset['total']}。"
            "仿真通过仅适用于实际运行的图样，另查 testbench 汇总。",
            ["simulation", "atpg", "coverage"],
            75,
            [subset["line"]],
            "warning",
        )
    ram_groups = [g for g in log.get("drc_groups", []) if g["rule"] == "RAM"]
    for g in ram_groups[:4]:
        memories = g["distinct_memories"]
        common = g["common_a6_a14_a16"]
        scope = f"本次明细按路径去重有 {memories} 个 RAM。"
        if common and common == memories:
            scope += f"A6、A14、A16 涉及同一批 {common} 个 RAM。"
        elif common:
            scope += f"其中 {common} 个在三类明细中均出现。"
        if log.get("drc_truncated"):
            scope += "仅统计已保留明细。"
        note(
            "RAM 规则明细",
            scope + "核对移位期读控制、读出路径与写使能。另查 MBIST 仿真。",
            ["drc", "mbist", "atpg"],
            66,
            [g["check_line"], g["first_line"]],
            "warning",
        )
    ram = [r for r in ("A6", "A14", "A16") if r in log["warning_rules"]]
    if ram:
        text = "，".join(f"{r} 报告 {log['warning_rules'][r]} 次" for r in ram)
        note(
            "RAM 测试模式告警",
            text + "。按测试模式核对 RAM 可控性、可观察性和写使能。不同规则的次数不能相加为存储器数量。",
            ["drc", "mbist", "atpg"],
            64,
            [event["line"] for event in log["rule_events"] if event["rule"] in ram],
            "warning",
        )
    ignores = [r for r in log.get("ignored_drc", []) if re.fullmatch("[A-Z]+[0-9]+", r)][:12]
    if ignores:
        note(
            "DRC 忽略记录",
            "、".join(ignores) + " 出现过忽略设置。核对生效范围和例外依据。",
            ["drc", "scan"],
            74,
            [lines.get("ignored_drc." + r) for r in ignores],
            "warning",
        )

    from dft_agent.diagnostics.coverage import coverage_cells

    values, locations = [], []
    metrics = ("test_coverage", "fault_coverage", "atpg_effectiveness")
    readings, evidence, warnings = coverage_cells(log, metrics)
    for metric in metrics:
        cells = [f"{column} {value}%" for column, value in readings.get(metric, {}).items()]
        if cells:
            values.append(metric + "  " + "，".join(cells))
    locations.extend(lines.get(key) for key in (*metrics, "faults") if key in evidence)
    values.extend(warnings)
    patterns = log["atpg_test_patterns"]
    if patterns is not None:
        values.append(f"报告图样数 {patterns}")
        locations.append(lines.get("atpg_test_patterns"))
    if log.get("saved_chain_patterns"):
        values.append(
            "保存链测试图样 "
            + " / ".join(map(str, log["saved_chain_patterns"][:8]))
            + "，是否执行需查串行记录"
        )
        locations.extend(lines.get("saved_chain_patterns", [])[:3])
    if values:
        note(
            "ATPG 报告读数",
            "。".join(values) + "。仅限日志最后保留的报告范围，未核对阈值。",
            ["coverage", "atpg"],
            53,
            locations,
            "warning" if warnings else "observation",
        )

    classes, subs = log.get("fault_classes", {}), log.get("fault_subclasses", {})
    if classes:
        metrics = [("FU", log.get("faults", {}), "faults")]
        metrics.extend((k, classes[k], "fault_classes." + k) for k in ("AU", "UC", "UO") if k in classes)
        for parent, label in (("AU", "Unclassified"), ("UC+UO", "AAB")):
            if label in subs.get(parent, {}):
                metrics.append(
                    (parent + "/" + label, subs[parent][label], f"fault_subclasses.{parent}.{label}")
                )
        columns = []
        for column in ("total", "relevant"):
            values = [label + " " + str(count[column]) for label, count, _ in metrics if column in count]
            if values:
                columns.append(column + "  " + "，".join(values))
        if columns:
            note(
                "故障分类读数",
                "。".join(columns)
                + "。子类已包含在父类内。先按故障清单复核 AU 的约束，再查 AAB 的搜索限制。",
                ["coverage", "atpg"],
                55,
                [lines.get(field) for _, _, field in metrics],
            )
    trials = log.get("fault_analysis")
    if trials:
        counts = trials["counts"]
        detail = [
            label + " " + str(counts[k])
            for k, label in (
                ("not_propagated", "不能传播到观察点"),
                ("detected", "单独检出"),
                ("unresolved", "结论待查"),
            )
            if k in counts
        ]
        sample = trials["samples"]
        contrast = sum(
            row["launch_confirmed"] and row["stuck_propagated"] and row["result"] == "not_propagated"
            for row in sample
        )
        if contrast:
            detail.append(f"可见样本中有 {contrast} 项启动成功且相应固定故障可传播")
        if trials["context"] == "read_faults":
            detail.append("从故障清单恢复，需回原 ATPG 会话复核分类和图样")
        note(
            "单故障分析  ·  analyze_fault",
            "。".join(detail) + "。按分析次数计数。单独检出不能计入已交付图样覆盖率。",
            ["coverage", "atpg"],
            61,
            [row.get("summary_line", row["line"]) for row in sample],
        )
    trace = log.get("scan_trace")
    if trace:
        capture = f"fast_capture {trace['fast_capture']}。" if trace["fast_capture"] else ""
        note(
            "实际追链",
            f"{capture}工具追踪到 {trace['chains']} 条链，共 {trace['cells']} 个单元。"
            "与插入报告对照时另查已有连接和模式。逐项对比可用 dft flow chains。",
            ["scan", "edt"],
            49,
            [trace["line"]],
        )
    chains = log["scan_chains"]
    if chains:
        rows = [(lines.get("scan_chains." + mode), size) for mode, size in list(chains.items())[:8]]
        counts = "，".join(f"L{n} 为 {size} 条" for n, size in rows)
        omitted = "仅列前 8 个模式。" if len(chains) > 8 else ""
        note(
            "扫描链计数",
            f"{counts}。{omitted}按原行核对各自的模式和链序，不能跨模式相加。",
            ["scan", "edt"],
            45,
            [n for n, _ in rows],
        )
    simulated = log["simulated_scan_patterns"]
    compares = log["miscompares"]
    summaries = log["simulations"]
    if simulated or log.get("simulated_chain_patterns") or compares or summaries or log["started"]:
        info, locations = [], []
        for key, label in (
            ("started", "启动仿真"),
            ("simulated_scan_patterns", "加载扫描图样"),
            ("simulated_chain_patterns", "执行链测试图样"),
            ("miscompares", "错配计数"),
        ):
            if log.get(key):
                info.append(
                    label + " " + " / ".join(map(str, log[key][:8])) + (" …" if len(log[key]) > 8 else "")
                )
                locations.extend(lines.get(key, [])[:3])
        if summaries:
            queued, waiting, running, passed, failed = summaries[-1]
            info.append(
                f"末次汇总通过 {passed}，失败 {failed}，未调度 {queued}，排队 {waiting}，运行中 {running}"
            )
            locations.append(lines["simulations"][-1])
        note(
            "仿真报告读数",
            "。".join(info) + "。按各自记录列出，尚未核对是否覆盖全部目标。",
            ["simulation"],
            44,
            locations,
        )


def add_log(scene, path, *, local=None):
    from dft_agent.diagnostics.logs import read_log

    log = read_log(
        path, True, native_ids=local is not None, checked=local is not None and "identity" in local
    )
    if local is not None:
        local["log"] = log
    scene["sources"].append("log")
    ref = "log#" + log["log_sha256"][:16]
    c = log.get("c27_comparison") or {}
    detail = c.get("shared_load_count")
    rules = log.get("warning_rules", {})
    other = log.get("other_rule_reports", {})
    findings = log.get("drc_findings", [])
    origin = "unbound-log"
    if rules.get("C27") or other.get("C27") or c or any(x["rule"] == "C27" for x in findings):
        message = (
            f"跨模式对齐后有 {detail} 个共同负载。" if detail is not None else "缺少跨模式完整负载对照。"
        )
        add_fact(
            scene,
            "C27 结构风险",
            message + "未提供同窗波形，仍无法证明引脚实际出现毛刺。",
            ["c27", "drc"],
            ref + " " + ", ".join((c.get("findings") or _rule_refs(log, "C27"))[:8]),
            82,
            "warning",
            origin,
            hint=f"从独立日志的 {detail} 个共同负载中选同一寄存器，分别核对两种模式。"
            if detail is not None
            else None,
        )
    for rule in ("C2", "C3", "C4"):
        # Summary counters and verbose rows can cover the same violations.
        rows = [r for r in findings if r["rule"] == rule]
        parts = []
        if rules.get(rule):
            parts.append(f"警告汇总 {rules[rule]} 项")
        if other.get(rule):
            parts.append(f"规则报告 {other[rule]} 项")
        if rows:
            parts.append(f"已提取 {len(rows)} 条明细（OPEN）")
            groups = [g for g in log.get("drc_groups", []) if g["rule"] == rule]
            if groups:
                g = groups[0]
                first = "首组" if len(groups) > 1 else "已保留明细"
                parts.append(
                    f"{first}涉及 {g['clocks']} 个时钟、{g['sources']} 个源端、{g['endpoints']} 个报错端"
                )
                if g["source_missing"]:
                    parts.append(f"{g['source_missing']} 条未找到相邻源端")
                if g["max_endpoints_per_source"] > 1:
                    parts.append(f"单一源端最多关联 {g['max_endpoints_per_source']} 个报错端")
        if not parts:
            continue
        if rule in log.get("ignored_drc", []):
            parts.append("日志有忽略记录")
        if log.get("drc_truncated"):
            parts.append("明细已截断")
        add_fact(
            scene,
            rule + " 时钟检查",
            "，".join(parts) + "。各项可能重叠，请按模式和端点核实。",
            ["drc", "occ"],
            ref + " " + ", ".join(_rule_refs(log, rule)[:8]),
            56,
            "warning",
            origin,
        )
    first = log.get("pattern_debug", {}).get("first") or {}
    if first or any(log.get("miscompares", [])):
        msg = "首个记录的错配字段尚未完整关联。"
        if first and log["pattern_debug"].get("first_bound"):
            msg = f"图样 {first['pattern']} · 周期 {first['cycle']} · 期望 {first['expected']}，实际 {first['actual']}。"
        add_fact(
            scene,
            "图样比较失败",
            msg,
            ["pattern", "simulation"],
            ref + " L" + str(first.get("line", "?")),
            98,
            "blocker",
            origin,
            hint=msg,
        )
    _reported_metrics(scene, log, ref)
    missing_exit = log["exit"] is None
    add_fact(
        scene,
        "独立日志",
        ("缺少同名 .exit。" if missing_exit else "")
        + "日志仅用于定位。未核对所属快照与同次回执，不参与项目通过判定。",
        ["receipt", "drc"],
        ref,
        16 if missing_exit else 2,
        "unknown",
        origin,
    )
