"""Only matched jobs can contribute per-stage coverage and ATPG results."""

from dft_agent.core.text import clean
from dft_agent.diagnostics.coverage import COVERAGE_LABELS, coverage_cells


def measured_job(result):
    """Raw observations remain in the audit. Only matched pattern jobs supply stage metrics."""
    job = result["logs"].get("job", {})
    model = job.get("fault_model")
    if (
        result["status"] == "REVIEW"
        and model in ("stuck", "transition")
        and ("." + result["stage"]).endswith(".atpg." + model)
    ):
        return job
    return {}


def job_facts(result, *, include_coverage=True):
    job = result["logs"].get("job", {})
    details = []
    if job.get("simulations"):
        details.append("仿真通过 %s，失败 %s" % tuple(job["simulations"][-1][-2:]))
    if job.get("scan_chains"):
        details.append("插入链数 " + " / ".join(map(str, job["scan_chains"].values())))
    if job.get("scan_trace"):
        t = job["scan_trace"]
        mode = f"，fast_capture {t['fast_capture']}" if t["fast_capture"] else ""
        details.append(f"追踪 {t['chains']} 条链，{t['cells']} 个单元{mode}")
    timing = job.get("timing_slack", {})
    if timing:
        details.append(f"最小 slack {timing['minimum']}，违例 {timing['violated']}")
    if job.get("dc_unresolved_reports"):
        details.append("存在未解析引用")
    if job.get("atpg_test_patterns") and measured_job(result):
        details.append("图样 " + str(job["atpg_test_patterns"]))
        if include_coverage:
            readings, _, warnings = coverage_cells(job, dict(COVERAGE_LABELS))
            for key, label in COVERAGE_LABELS:
                values = [f"{label}({col}) {value:.2f}%" for col, value in readings.get(key, {}).items()]
                if values:
                    details.append("    ".join(values))
            details.extend(warnings)
    for file, transcript in result["logs"].items():
        if "simulated_scan_patterns" not in transcript:
            continue
        mode = "串行" if file.endswith(".serial.log") else "并行"
        text = mode + " " + "/".join(map(str, transcript["simulated_scan_patterns"]))
        if transcript["simulated_chain_patterns"]:
            text += "，链测试 " + "/".join(map(str, transcript["simulated_chain_patterns"]))
        for field, label in (
            ("port_compares", "端口比较"),
            ("chain_compares", "扫描链比较"),
            ("port_miscompares", "端口错配"),
            ("cell_miscompares", "扫描单元错配"),
        ):
            if transcript[field]:
                text += "，" + label + " " + "、".join(map(str, transcript[field]))
        details.append(text)
    if job.get("warning_count"):
        details.append(f"告警行 {job['warning_count']}")
    return details


def render_index(report):

    labels = dict(FAIL="不一致", INCOMPLETE="缺件", REVIEW="待复核")
    lines = [f"DFT  /  {len(report['stages'])} 个工具阶段  /  {labels[report['status']]}"]
    for row in report["stages"]:
        text = "  ·  ".join(job_facts(row))
        lines.append(f"{labels[row['status']]}  {clean(row['stage']):<21}  {text}".rstrip())
        for reason in row["failed"] + row["missing"]:
            lines.append("        " + clean(reason))
    lines.append(f"已对照 {report['compared_artifacts']} 处上游定名文件。向量与测试台另作逐文件比对。")
    if report["excluded"]:
        lines.append("人工审阅步骤  " + "  ".join(map(clean, report["excluded"])))
    lines.append("仅检查本地文件与日志。未认证作业来源或整个 TSDB，未执行 EDA，未签核。")
    return "\n".join(lines) + "\n"
