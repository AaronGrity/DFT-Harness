"""Local evidence from Tessent, synthesis and Questa logs. No LLM verdicts."""

import hashlib
import io
import re
from collections import Counter

from dft_agent.core.files import read, stable_stream
from dft_agent.diagnostics.coverage import FaultSamples, FaultTable
from dft_agent.diagnostics.drc import GLITCH, Details
from dft_agent.diagnostics.miscompare import Mismatches

SUMMARY = re.compile(r'unscheduled\s+(\d+)\s+queued\s+(\d+)\s+running\s+(\d+)\s+pass\s+(\d+)\s+fail\s+(\d+)')

ERROR = re.compile(
    r"^\s*(?://|#)?\s*(?:\*\*\s*)?(?:Error(?:\s+\(suppressible\))?|Fatal|Severe|Internal error)(?:\s*:|\s+code=|\s*\()",
    re.I,
)
REPORT = re.compile(r"^//\s+(\S+)\s+(pass|fail)\s+(\d+)\s+(\d+)\s+", re.I)
MISCOMPARE = re.compile(r"Number of (?:scan cell )?miscompares\s*=\s*(\d+)", re.I)
COVERAGE = re.compile(
    r"^\s*(test_coverage|fault_coverage|atpg_effectiveness)\s+(\d+(?:\.\d+)?)%(?:\s+(\d+(?:\.\d+)?)%)?", re.M
)
_SLACK = re.compile(r"^\s*slack \((MET|VIOLATED)\)\s+([+-]?\d{1,18}(?:\.\d{1,18})?)\s*$", re.I)
_FILTERED = re.compile(
    r"^//\s+Note:\s+pattern filtering is on,\s*#-saved-pattern\(s\)\s*=\s*(\d+),\s*"
    r"#-total-pattern\(s\)\s*=\s*(\d+)\s*$"
)
_RAM_WARNING = re.compile(
    r"^//\s+Warning:\s+(?:There (?:was|were)|All)\s+(\d+)\s+"
    r"(?:occurrences? of uncontrolled RAMs? during test procedures|RAMs? (?:are unobservable|cannot write))"
    r"\.\s+\((A6|A14|A16)\)\s*$"
)
_IGNORED = re.compile(r"^//\s+Warning:\s+DRC handling for ([A-Z]+\d+) rule has been set to ignore\.")
_DC_UNRESOLVED = re.compile(
    r"^Warning: (?:Unable to resolve reference .* \(LINK-5\)|"
    r"Design .* has '[1-9]\d*' unresolved references?\..* \(UID-341\))\s*$"
)

TIPS = {
    "UNDEFINED_MODULE": "核对首个未定义模块、RTL 文件清单、宏开关和库模型。补齐定义后用相同约束复跑，避免自动黑盒掩盖缺件。",
    "TIMING": "存在负裕量或时序违例。核对路径端点、时钟模式、库单位与实际约束，不能用优化过程的进度列判断收敛。",
    "LINK": "DC 报告未解析引用。检查 LINK-5、UID-341、link_library 与宏单元模型，再核对链接结果和时序检查范围。",
    "FILTERED": "检测到过滤后写出的图样。逐份比对保存数、仿真数和 ATPG 总数，单独记录串行和并行范围。",
    "LICENSE": "检查出现问题的工具和许可证 feature。先确认能签出许可，再重跑该阶段。",
    "CRASH": "保留原始退出码。隔离本次生成的文件，用独立进程读回并对照库或设计清单。读回通过也不能改写失败记录。",
    "SIM": "用首个异常的 pattern、cycle 和实例定位失败。先查 ICLNetwork，再查 SSN 数据路径、PDL 选择及实际使用的模型。",
    "TSDB": "核对生产者阶段、TSDB 路径、design_id 和所需 view，重定向还要核对 child mode 与 PatDB。",
    "DRC": "定位首条规则及对应对象。核对 context、时钟、测试使能和约束，避免直接增加 ignore。",
    "C27": "在相同模式下执行 report_drc_rules C27 -verbose，追踪置位或复位端的潜在毛刺。不同模式的告警次数不代表独立故障数。",
    "CLOCK": "在出现报告的 DRC 阶段用 report_drc_rules C2 -verbose、report_drc_rules C3 -verbose 或 report_drc_rules C4 -verbose 查看对象。区分插链前的时钟可达性和插链后各模式的捕获路径。",
    "EXIT": "检查同一次执行的 .exit 和日志末尾。没有退出证据时不要合并其他重试的结果。",
    "COUNT": "对照启动、排队、完成和失败数，检查是否缺失 testbench 或仍有未结束的任务。",
}


def analyze(text, code=None):
    return scan_lines(io.StringIO(text, newline=None), code)


def scan_lines(lines, code, details=None, *, event_stats=False) -> dict:
    mismatches = Mismatches()
    breakdown = FaultTable()
    trials = FaultSamples()
    scan_trace, fast_capture = {}, None
    counts, starts, ignored, coverage, version = [], [], set(), {}, None
    scan_chains, source_lines, faults = {}, {}, {}
    clocks, miscompares = set(), []
    clock_rows = warning_count = 0
    design = stage_design = current_mode = fault_model = None
    normal_exit = dc_exit = checked_drc = compare_summary = False
    columns = ("total", "relevant")

    def reset_report():
        nonlocal columns, atpg_patterns
        columns = ("total", "relevant")
        atpg_patterns = None
        for field in (*coverage, "faults", "atpg_test_patterns"):
            source_lines.pop(field, None)
        coverage.clear()
        faults.clear()
        breakdown.reset()

    def reset_scope(keep_drc=False):
        nonlocal design, mode, scan_mode, current_mode, fault_model, checked_drc, fast_capture
        fast_capture = None
        scan_trace.clear()
        design = mode = scan_mode = current_mode = fault_model = None
        if not keep_drc:
            checked_drc = False
            source_lines.pop("checked_drc", None)
        for field in ("design", "mode", "scan_mode", "fault_model"):
            source_lines.pop(field, None)
        reset_report()

    def reset_design():
        nonlocal stage_design
        stage_design = None
        source_lines.pop("stage_design", None)
        for clock in clocks:
            source_lines.pop("clock." + clock, None)
        for chain in scan_chains:
            source_lines.pop("scan_chains." + chain, None)
        clocks.clear()
        scan_chains.clear()

    scan_mode = None
    mode, rule_events, reset_risks = None, [], []
    event_count = 0
    tests, rules, evidence, hints = [], Counter(), [], {}
    rule_reports = Counter()
    errors = 0
    dc_progress = None
    timing = {}
    sampled = False
    tool_events = {}
    dc_unresolved = 0
    filtered_exports = []
    export_kind = None
    atpg_patterns, simulated_patterns = None, []
    saved_chains, simulated_chains = [], []
    chain_number = None
    in_mapping = False
    for number, line in enumerate(lines, 1):
        if line.startswith(("lc_shell> Wrote the ", "Wrote the ")) and " library to " in line:
            tool_events["lc_reported_library_write"] = number
        if "Program = 'Library Compiler'" in line or re.search(r"Segmentation fault.*\blc_shell\b", line):
            tool_events.setdefault("lc_failure_report", number)
        if "Tessent Shell" in line and not version:
            version = re.search(r"Tessent Shell\s+([0-9][\w.+-]*)", line)
            if version:
                source_lines["tessent"] = number
        if re.match(r"^(?://)?\s*Warning:", line):
            warning_count += 1
            if _DC_UNRESOLVED.match(line):
                tool_events.setdefault("dc_unresolved", number)
                dc_unresolved += 1
                hints["LINK"] = True
            match = _IGNORED.match(line)
            if match:
                ignored.add(match[1])
                source_lines["ignored_drc." + match[1]] = number
        if re.match(r"^Thank you\.\.\.\s*$", line):
            dc_exit = True
            source_lines["dc_exit"] = number
        if trials.current:
            trials.consume(line, number)
        if "scan cells have been identified in" in line:
            found = re.fullmatch(r"//\s+(\d{1,12}) scan cells have been identified in (\d{1,12}) scan chains?\.\s*", line)
            if found:
                scan_trace = dict(cells=int(found[1]), chains=int(found[2]), fast_capture=fast_capture, line=number)
        if "command:" in line:
            clock_rows = 0
            command = line.partition("command:")[2].strip().split()
            if re.match(r"^//\s+command:", line):
                export_kind = None
                trials.command(command, number)
                if command[:1] == ["write_patterns"]:
                    export_kind = next((k for k in ("serial", "parallel") if "-" + k in command), None)
            if command == ["exit"] and re.match(r"^//\s+command:", line):
                normal_exit = True
                source_lines["normal_exit"] = number
            if command[:1] == ["check_design_rules"]:
                checked_drc = True
                source_lines["checked_drc"] = number
            if command[:1] == ["set_context"]:
                # FIR and stack run IJTAG after scan insertion. Keep the
                # completed design's chain report, never its active scope.
                reset_scope()
            if len(command) >= 2:
                op, value = command[:2]
                if op == "set_current_design" and not value.startswith("-"):
                    if design != value:
                        # Legacy dofiles can check rules before their first design command.
                        reset_scope(keep_drc=stage_design is None)
                        reset_design()
                    design = stage_design = value
                    source_lines["design"] = source_lines["stage_design"] = number
                elif op == "set_current_mode":
                    if current_mode != value:
                        reset_report()
                        scan_mode = fault_model = fast_capture = None
                        scan_trace.clear()
                        source_lines.pop("scan_mode", None)
                        source_lines.pop("fault_model", None)
                    mode = current_mode = value
                    source_lines["mode"] = number
                elif op == "import_scan_mode":
                    fast = command[3] if (len(command) == 4 and command[2] == "-fast_capture_mode"
                                            and command[3] in ("off", "on")) else None
                    if scan_mode != value or fast != fast_capture:
                        reset_report()
                    fast_capture = fast
                    scan_trace.clear()
                    mode = scan_mode = value
                    source_lines["scan_mode"] = number
                elif op == "set_fault_type":
                    if fault_model != value:
                        reset_report()
                    fault_model = value
                    source_lines["fault_model"] = number
                elif op == "set_drc_handling" and command[2:3] == ["ignore"]:
                    ignored.add(value)
                    source_lines["ignored_drc." + value] = number
                elif op in ("add_clocks", "add_clock"):
                    for clock in command[1:]:
                        if clock.startswith("-"):
                            break
                        if clock.startswith("{") and clock.endswith("}"):
                            clock = clock[1:-1]
                        if clock not in ("0", "1"):
                            clocks.add(clock)
                            source_lines["clock." + clock] = number
        if details is not None:
            details.consume(line, number, design, mode, current_mode)
        if "User-defined Clocks" in line:
            header = re.match(r"\s*User-defined Clocks \((\d+)\):", line)
            if header:
                clock_rows = int(header[1])
        if clock_rows:
            clock = re.match(r"\s*'([^']+)'\s+\S+\s+\S+\s+(?:Yes|No)\b", line)
            if clock:
                clock_rows -= 1
                clocks.add(clock[1])
                source_lines["clock." + clock[1]] = number
        if "unscheduled" in line:
            for row in SUMMARY.findall(line):
                counts.append(list(map(int, row)))
                source_lines.setdefault("simulations", []).append(number)
        if line.startswith("Starting"):
            for n in re.findall(r"^Starting (\d+) simulation", line):
                starts.append(int(n))
                source_lines.setdefault("started", []).append(number)
        if "pattern filtering is on" in line:
            item = _FILTERED.match(line)
            if item:
                hints["FILTERED"] = True
                sampled |= int(item[1]) < int(item[2])
                if len(filtered_exports) < 100:
                    filtered_exports.append(
                        dict(kind=export_kind, selected=int(item[1]), total=int(item[2]), line=number)
                    )
        if "#test_patterns" in line:
            size = re.match(r"^\s*#test_patterns\s+(\d+)\s*$", line)
            if size:
                atpg_patterns = int(size[1])
                source_lines["atpg_test_patterns"] = number
        if "chain test patterns saved" in line:
            saved = re.fullmatch(r"//\s+Note:\s+Number of chain test patterns saved = (\d{1,18})\.\s*", line)
            if saved:
                saved_chains.append(int(saved[1]))
                source_lines.setdefault("saved_chain_patterns", []).append(number)
        if "chain" in line and line.startswith("#"):
            if re.fullmatch(r"#\s*Begin chain test\s*", line):
                chain_number = 0 if chain_number is None else -1
            elif chain_number is not None:
                n_chain = re.fullmatch(r"#\s*Simulated chain pattern\s+(\d{1,18})\s*", line)
                if n_chain:
                    chain_number = chain_number+1 if int(n_chain[1]) == chain_number else -1
                elif re.match(r"#\s*(?:Skipped|Simulated) chain pattern", line):
                    chain_number = -1
                elif re.fullmatch(r"#\s*End chain test\s*", line):
                    if chain_number > 0:
                        simulated_chains.append(chain_number)
                        source_lines.setdefault("simulated_chain_patterns", []).append(number)
                    chain_number = None
        if "Simulated " in line:
            for n in re.findall(r"^#\s*Simulated (\d{1,18}) chain test patterns?\s*$", line):
                simulated_chains.append(int(n))
                source_lines.setdefault("simulated_chain_patterns", []).append(number)
            for n in re.findall(r"^#\s*Simulated (\d{1,18}) scan patterns?\s*$", line):
                simulated_patterns.append(int(n))
                source_lines.setdefault("simulated_scan_patterns", []).append(number)
        if "Scan mode '" in line:
            match = re.match(r"\s*Scan mode '([^']+)' has (\d+) scan chains?:", line)
            if match:
                if design is None and stage_design is not None:
                    reset_design()
                scan_chains[match[1]] = int(match[2])
                source_lines["scan_chains." + match[1]] = number
        if line.lstrip().startswith("Fault Classes"):
            reset_report()
        if line.lstrip().startswith(("(total)", "(total relevant)")):
            reset_report()
            columns = tuple("relevant" if label else "total"
                            for label in re.findall(r"\(total(\s+relevant)?\)", line))
        if "FU (full)" in line:
            row = re.match(r"\s*FU \(full\)\s+([\d ]+)\s*$", line)
            if row:
                faults.update(zip(columns, map(int, row[1].split())))
                source_lines["faults"] = number
                breakdown.start(columns)
        breakdown.consume(line, number)
        for k, first, second in COVERAGE.findall(line):
            if design is None and stage_design is not None:
                reset_design()
            coverage[k] = {col: float(value) for col, value in zip(columns, (first, second)) if value}
            source_lines[k] = number
        if "slack (" in line.lower():
            slack = _SLACK.match(line)
            if slack:
                val = float(slack[2])
                timing["reported"] = timing.get("reported", 0) + 1
                bad = slack[1].upper() == "VIOLATED" or val < 0
                timing["violated"] = timing.get("violated", 0) + int(bad)
                if val < timing.get("minimum", float("inf")):
                    timing.update(minimum=val, line=number)
                if bad:
                    hints["TIMING"] = True
        if "SLACK" in line and "RULE COST" in line and "ENDPOINT" in line:
            in_mapping = True
        if in_mapping:
            sample = re.match(
                r"^\s*(\d+:\d\d:\d\d)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s|$)", line
            )
            if sample:
                dc_progress = dict(
                    line=number,
                    elapsed=sample[1],
                    area=float(sample[2]),
                    worst_neg_slack_column=float(sample[3]),
                    setup_cost=float(sample[4]),
                    design_rule_cost=float(sample[5]),
                )
        if "Warning:" in line or "clock rule " in line:
            glitch = GLITCH.search(line)
            if glitch and len(reset_risks) < 100:
                reset_risks.append(
                    dict(
                        line=number,
                        mode=mode,
                        pin=glitch[1],
                        port=glitch[2],
                        affected_elements=int(glitch[3]),
                    )
                )
            rule = re.search(r"Warning: Rule (\w+) violation occurs (\d+)", line)
            other = re.search(
                r"There (?:was|were) (\d+) (?:clock rule )?([A-Z]+\d+) (?:violation|fail)", line
            )
            if not other:
                other = _RAM_WARNING.match(line)
            if rule or other:
                event_count += 1
                key, n = (rule[1], int(rule[2])) if rule else (other[2], int(other[1]))
                is_warning = "Warning:" in line
                if is_warning:
                    rules[key] += n
                else:
                    rule_reports[key] += n
                if details is not None:
                    details.clock_event(key, number, design, mode, n, current_mode)
                if len(rule_events) < 100:
                    rule_events.append(
                        dict(rule=key, occurrences=n, line=number, mode=mode, warning=is_warning)
                    )
        name = None
        test = REPORT.match(line)
        if test:
            source_lines.setdefault("tests", []).append(number)
            tests.append(
                dict(name=test[1], status=test[2].lower(), unexpected=int(test[3]), missing=int(test[4]))
            )
            if test[2].lower() != "pass" or int(test[3]) or int(test[4]):
                name = "SIM"
        comparisons = list(map(int, MISCOMPARE.findall(line)))
        if mismatches.consume(line, number, comparisons):
            name = "SIM"
        if comparisons:
            miscompares.extend(comparisons)
            source_lines.setdefault("miscompares", []).append(number)
            if re.search(r"Number of miscompares", line, re.I):
                compare_summary = True
        if re.search(r"segmentation fault|internal system error|core dumped", line, re.I):
            name = "CRASH"
        elif ERROR.search(line):
            name = "DRC" if "rule" in line.lower() else "ERROR"
            if re.match(r"^//\s+Error:\s+(?:Undefined module\b|Instance of undefined model\b)", line, re.I):
                name = "UNDEFINED_MODULE"
            elif re.search(r"licen[cs]e|checkout", line, re.I):
                name = "LICENSE"
            elif re.search(r"tsdb|graybox|read_design|design_id|\.tcd|dft_inserted_designs/", line, re.I):
                name = "TSDB"
        elif any(comparisons) or re.search(r"^#?\s*Errors:\s*[1-9]", line):
            name = "SIM"
        if name:
            errors += 1
            hints[name] = True
            if len(evidence) < 5:
                evidence.append(dict(line=number, kind=name, text=line.strip()[:240]))
    if details is not None:
        details.pattern = mismatches.report()
    if code != 0:
        hints["EXIT"] = True
    if code in (-11, 139):
        hints["CRASH"] = True
    if any(c[-1] for c in counts):
        hints["SIM"] = True
        errors += 1
    if starts and starts != [c[3] for c in counts] or any(any(c[:3]) for c in counts):
        hints["COUNT"] = True
    if rules or rule_reports:
        hints["DRC"] = True
    if any(rules[k] or rule_reports[k] for k in ("C2", "C3", "C4")):
        hints["CLOCK"] = True
    if rules["C27"] or reset_risks:
        hints["C27"] = True
    source_lines.update(breakdown.lines)
    # A standalone log cannot establish a stage pass without required outputs.
    state = (
        "FAIL"
        if errors or code not in (0, None)
        else "INCOMPLETE"
        if code is None or "COUNT" in hints
        else "NO_ERROR_DETECTED"
    )
    result = dict(
        stage_design=stage_design,
        design=design, mode=current_mode, atpg_mode=current_mode, scan_mode=scan_mode, clocks=sorted(clocks),
        fault_model=fault_model, faults=faults, source_lines=source_lines,
        fault_classes=breakdown.classes, fault_subclasses=breakdown.subclasses,
        normal_exit=normal_exit, dc_exit=dc_exit, checked_drc=checked_drc,
        warning_count=warning_count, miscompares=miscompares, compare_summary=compare_summary,
        log_status=state,
        exit=code,
        tessent=version[1] if version else None,
        tool_event_lines=tool_events,
        dc_unresolved_reports=dc_unresolved,
        filtered_exports=filtered_exports,
        sampled_export=sampled,
        timing_slack=timing,
        simulations=counts,
        dc_last_optimization_sample=dc_progress,
        started=starts,
        tests=tests,
        scan_chains=scan_chains, scan_trace=scan_trace, fast_capture=fast_capture,
        fault_analysis=trials.report(),
        atpg_test_patterns=atpg_patterns,
        simulated_scan_patterns=simulated_patterns,
        saved_chain_patterns=saved_chains, simulated_chain_patterns=simulated_chains,
        coverage_pct=coverage,
        warning_rules=dict(rules),
        other_rule_reports=dict(rule_reports),
        rule_events=rule_events,
        potential_glitches=reset_risks,
        ignored_drc=sorted(ignored),
        error_count=errors,
        first_errors=evidence,
        checks=[TIPS[k] for k in hints if k in TIPS],
    )
    if event_stats:
        result["event_stats"] = dict(events=event_count, retained=len(rule_events))
    return result


def exit_file(path):
    return (
        path.with_name(path.name[:-11] + ".exit")
        if path.name.endswith(".stdout.log")
        else path.with_suffix(".exit")
    )


def read_log(path, verbose=False, *, native_ids=False, checked=False):
    rc = exit_file(path)
    if checked:
        import os
        from pathlib import Path


        # Re-open every component without following links. A swap to a FIFO
        # between the stat and open cannot block the interactive terminal.
        root = Path("/")
        try:
            code = int(read(root, str(Path(os.path.abspath(rc)).relative_to(root)), 128))
        except FileNotFoundError:
            code = None
    else:
        code = int(rc.read_text()) if rc.exists() else None
    if not verbose:
        with path.open(encoding="utf-8", errors="replace") as log:
            return scan_lines(log, code)
    details = Details(native_ids=native_ids)
    digest = hashlib.sha256()

    def decoded(log):
        for raw in log:
            digest.update(raw)
            yield from io.StringIO(raw.decode("utf-8", errors="replace"), newline=None)

    stream = stable_stream(root, str(Path(os.path.abspath(path)).relative_to(root))) if checked else path.open("rb")
    with stream as log:
        result = scan_lines(decoded(log), code, details)
    if native_ids:
        result.update(clock_events=details.clock_events, clock_overflow=details.clock_overflow,
                      last_clock_check=details.last_check)
    return dict(result, pattern_debug=details.pattern, log_sha256=digest.hexdigest(), drc_findings=details.rows,
                drc_truncated=details.truncated, drc_groups=details.groups(), c27_comparison=details.compare())
