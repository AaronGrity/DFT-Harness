"""Local evidence for the inline prompt. Pin names stay private until requested."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from dft_agent.diagnostics.coverage import COVERAGE_LABELS, coverage_cells


def pin(item):
    return item["path"], item["input"]


@dataclass(frozen=True)
class SourceGroup:
    row: dict
    count: int

    @property
    def name(self):
        return f"{self.row['rule']}-{self.row['occurrence']}"


@dataclass(frozen=True)
class ClockReport:
    rule: str
    line: Optional[int]
    endpoints: int
    leaders: tuple
    union: int
    percent: Optional[str]
    missing: int
    clocks: int
    expected: Optional[int]
    check: Optional[int]
    design: Optional[str]
    mode: Optional[str]
    active_mode: Optional[str]
    later_check: bool

    @property
    def label(self):
        fields = [f"第 {self.line} 行", self.design, self.active_mode or self.mode]
        if self.active_mode and self.mode and self.mode != self.active_mode:
            fields.append("扫描 " + self.mode)
        if not self.endpoints:
            fields.append(f"汇总 {self.expected} 项" if self.expected is not None else "无明细")
        return " · ".join(value for value in fields if value)


def _clock_index(log, rule):
    """Only a preceding summary from the same check may validate a report."""
    pending = {}
    totals = defaultdict(set)
    reports = {}
    for event in log.get("clock_events", ()):
        if event["rule"] != rule:
            continue
        check, line = event["check"], event["line"]
        if event["count"] is not None:
            key = check or -line  # Keep unbound summaries independent.
            totals[key].add(event["count"])
            pending[key] = event
        else:
            pending.pop(check, None)
            counts = totals[check]
            reports[check, line] = (event, next(iter(counts)) if len(counts) == 1 else None)
    for key, event in pending.items():
        reports[event["check"], event["line"]] = (event, event["count"] if len(totals[key]) == 1 else None)
    return reports


def clock_groups(log: dict, rule: str) -> list:
    """Rank by distinct receiving pins, never across separate reports or checks."""
    metadata = _clock_index(log, rule)
    reports = {key: [] for key in metadata}
    for row in log["drc_findings"]:
        if row["rule"] == rule and rule in ("C3", "C4"):
            reports.setdefault((row["check_line"], row["report_line"]), []).append(row)
    result = []
    for check, line in sorted(reports, key=lambda k: k[1] or 0):
        rows = reports[check, line]
        info, expected = metadata.get((check, line), ({}, log.get("snapshot_total")))
        targets = set()
        sources = defaultdict(set)
        first = {}
        missing = 0
        for row in rows:
            end = pin(row["endpoint"])
            targets.add(end)
            if not row["source"]:
                missing += 1
                continue
            key = pin(row["source"])
            sources[key].add(end)
            first.setdefault(key, row)
        ranked = sorted(sources, key=lambda k: (-len(sources[k]), first[k]["line"]))
        leaders = tuple(SourceGroup(first[k], len(sources[k])) for k in ranked)
        union = len(set().union(*(sources[k] for k in ranked[:2])))
        # A clipped or hand-edited log may consist of a plausible contiguous prefix.
        complete = (
            bool(targets)
            and expected == len(rows)
            and not missing
            and not log["drc_truncated"]
            and not log.get("clock_overflow")
            and {r["occurrence"] for r in rows} == set(range(1, len(rows) + 1))
        )
        result.append(
            ClockReport(
                rule,
                line,
                len(targets),
                leaders,
                union,
                f"{union / len(targets):.1%}" if complete else None,
                missing,
                len({r["clock"] for r in rows}),
                expected,
                check,
                info.get("design"),
                info.get("mode"),
                info.get("active_mode"),
                (log.get("last_clock_check") or 0) > (line or 0),
            )
        )
    return result


def clock_answer(report):
    top = report.leaders[:2]
    if not report.endpoints:
        count = f"汇总 {report.expected} 项，" if report.expected is not None else ""
        return [f"{report.rule} {count}未见可用的明细。请补同次详细报告。"]
    if not top:
        return [
            f"{report.rule} 已见 {report.endpoints} 个报错端，缺少相邻的源端记录。",
            "请补充同轮检查的完整详细报告。",
        ]
    if len(top) == 1:
        title = "首个源端"
    elif top[0].count == top[1].count and top[0].count <= 1 and len(report.leaders) > 2:
        title = "未见集中源端。前两个示例"
    elif top[0].count == top[1].count:
        title = f"两个源端各关联 {top[0].count} 个端点，"
    else:
        title = f"两个源端分别关联 {top[0].count}、{top[1].count} 个端点，"
    if report.percent is None:
        caution = f"缺 {report.missing} 条源端记录" if report.missing else "明细完整性未确认"
        answer = f"{report.rule} 已见 {report.endpoints} 个报错端，{caution}。仅列已见记录。"
    else:
        union = (
            "去重后" if report.union < sum(s.count for s in top) else "共关联" if len(top) == 1 else "合计"
        )
        answer = f"{title}{union} {report.union} / {report.endpoints}（{report.percent}）。"
    action = "时钟门控与模式选择" if report.rule == "C4" else "时钟有效沿和重定时条件"
    return [answer, "先核对 " + " 和 ".join(g.name for g in top) + f" 的{action}。根因待查。"]


def clock_evidence(report, origin="日志"):
    lines = []
    for item in report.leaders[:2]:
        row = item.row
        lines.append(
            f"{item.name}  {origin} {row['line']}–{row['source']['line']} 行  对应源端关联 {item.count} 个端点"
        )
    if report.leaders:
        lines.append(
            f"已见 {report.clocks} 个时钟、{len(report.leaders)} 个源端、{report.endpoints} 个报错端。"
        )
    other = report.leaders[2:]
    if other:
        suffix = "各关联 1 个端点" if other[0].count == 1 else f"最多关联 {other[0].count} 个端点"
        lines.append(f"另外 {len(other)} 个源端{suffix}。")
    return lines or [f"日志第 {report.line} 行起，尚未找到相邻的源端记录。"]


def failure(log):
    code = log.get("exit")
    detail = "缺少同名 .exit" if code is None else f"退出码 {code}"
    first = next(iter(log.get("first_errors", ())), None)
    if first:
        detail += f"  ·  首条异常 {first['kind']} L{first['line']}"
    return "日志异常  ·  " + detail


def coverage(log, requested=None, locations=None):
    """Build brief and proof from exactly the same cells, including invalid-cell diagnostics."""
    values, evidence, warnings = coverage_cells(log, dict(COVERAGE_LABELS), requested)
    lines = []
    for scope in (requested,) if requested else ("total", "relevant"):
        readings = [
            f"{label} {values[key][scope]:.2f}%"
            for key, label in COVERAGE_LABELS
            if scope in values.get(key, {})
        ]
        if readings:
            lines.append(f"{scope}    " + "    ".join(readings))
    lines.extend(message + "。" for message in warnings)
    if requested and not lines:
        lines.append(f"缺少 {requested} 口径的覆盖率。请核对原始报告。")
    locations = log.get("source_lines", {}) if locations is None else locations
    refs = [
        f"{label} L{locations[key]}"
        for key, label in (*COVERAGE_LABELS, ("faults", "FU"))
        if key in evidence and key in locations
    ]
    return lines, refs, bool(values) and not warnings


def first_stage(board):
    """Follow the ordered dependency graph. Do not treat a review as approval."""
    stages = board.scene["stages"]
    jobs = board.local.get("jobs", {})
    for row in stages:
        job = jobs.get(row["id"])
        if job and (
            job["status"] != "REVIEW"
            or {"timing_violation", "unresolved_reference"}.intersection(job["risks"])
        ):
            return row
        if not job and row["state"] in ("FAIL", "INCOMPLETE", "BLOCKED"):
            return row
    return next((r for r in stages if r["state"] != "PASS"), stages[0] if stages else None)


def _identity_issues(row, record):
    issues = record["failed"] + record["missing"]
    observed = record["logs"].get("job", {})
    meta = row.get("flow", {})
    fields = (
        ("fault_model", "故障模型", meta.get("fault"), "fault_model"),
        ("design", "设计", row["object"], "stage_design"),
        ("atpg_mode", "ATPG 模式", meta.get("atpg_mode"), "atpg_mode"),
        ("scan_mode", "扫描模式", meta.get("scan_mode"), "scan_mode"),
    )
    conflicts = []
    for field, label, expected, key in fields:
        if "expected " + field in issues:
            conflicts.append(f"{label}应为 {expected or '声明值'}，日志为 {observed.get(key) or '未知'}。")
    conflicts += [v for v in issues if "log_sha256" in v or v.startswith("job exit ")]
    return conflicts


def _stage_observation(board, row, scope):
    from dft_agent.audit.metrics import job_facts, measured_job

    sid, obs = row["id"], row["local_job"]
    record = board.local["jobs"][sid]
    job = measured_job(record)
    conflicts = _identity_issues(row, record)
    details = job_facts(record, include_coverage=False)
    brief = [f"{sid}  ·  {obs['label']}  ·  未签核"]
    proof = [sid + "  ·  " + obs["exit"], *conflicts, *details, *obs["issues"]]
    if record["status"] != "REVIEW":
        brief += conflicts or obs["issues"][:1] or ["先核对作业与上游材料。"]
        if record["logs"].get("job", {}).get("coverage_pct"):
            brief.append("作业未通过一致性检查，暂不引用覆盖率与故障分类。")
    if job:
        locations = board.local.get("job_lines", {}).get(sid, {})
        stats, refs, comparable = coverage(job, scope, locations)
        brief += stats
        proof += stats
        au = job.get("fault_subclasses", {}).get("AU", {}).get("Unclassified", {}).get("total")
        if comparable and au is not None and not scope:
            brief.append(
                f"先查 {au:,} 个未分类 AU 的集中位置。" if au else "未分类 AU 为 0，仍需复核故障分类。"
            )
            proof.append(f"total    AU / Unclassified  {au:,}")
            if "fault_subclasses.AU.Unclassified" in locations:
                refs.append("AU L" + str(locations["fault_subclasses.AU.Unclassified"]))
        if refs:
            proof.append("  ·  ".join(refs))
    elif not conflicts:
        brief += details[:2] or [obs["exit"]]
        if "unresolved_reference" in record["risks"]:
            brief.append("先补齐未解析的库引用，再复核时序。")
    if obs.get("log"):
        proof.append("日志 SHA-256  " + obs["log"])
    return brief, proof


def stage_answer(board, row, scope=None):
    from dft_agent.console.views import STATES
    from dft_agent.flow.explanation import GAPS, STATUS

    sid = row["id"]
    meta = row.get("flow", {})
    downstream = [x["id"] for x in board.scene["stages"] if sid in x["needs"]]
    if row.get("local_job"):
        brief, proof = _stage_observation(board, row, scope)
    else:
        label = STATUS[meta["status"]] if meta else STATES[row["state"]][0]
        brief = [sid + "  ·  " + label + ("  ·  流程草稿，未执行" if meta else "  ·  未签核")]
        gaps = [GAPS.get(k, k) for k in meta.get("missing", ())]
        if gaps:
            brief.append("先补 " + gaps[0] + f"。本阶段有 {len(gaps)} 项待补。")
        elif row["state"] == "BLOCKED":
            brief.append("先查上游 " + ("、".join(row["needs"][:2]) or "约束") + "。")
        else:
            brief.append(meta.get("verify") or "核对同一作业的输出与回执。")
        proof = [sid, *gaps]
    identity = [row.get("object"), row.get("instance"), meta.get("fault")]
    label = "  ·  ".join(name for name in identity if name)
    if label:
        brief[0] += "  ·  " + label
        proof[0] += "  ·  " + label
    if downstream:
        brief.append("直接下游  " + "、".join(downstream[:3]) + (" …" if len(downstream) > 3 else ""))
    if row["needs"]:
        proof.append("依赖  " + "、".join(row["needs"]))
    if meta:
        proof.extend(x for x in [meta.get("script"), meta.get("deliverables"), meta.get("verify")] if x)
    return brief, proof


def evidence_lines(facts):
    """Pin references and limitations belong to the evidence being expanded."""
    result = []
    for x in facts[:8]:
        result += [x["title"] + "   " + x["detail"], "  " + x["ref"]]
    return result or ["当前范围没有可核对的记录。"]
