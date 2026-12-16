"""Attach local audited job observations to the selected project view."""

from types import SimpleNamespace

from dft_agent.audit.jobs import audit
from dft_agent.audit.metrics import job_facts, measured_job
from dft_agent.core.errors import require
from dft_agent.core.text import clean
from dft_agent.core.watch import observe_inputs


def observe(scene, project, index, *, local=None):
    """Stage-page observations only. Keep the draft's planned states, facts and approval scope intact."""

    require(
        project.name == "dft.project.json"
        and not project.is_symlink()
        and scene.get("flow_draft")
        and scene.get("flow_origin") == "requirements",
        "请用 -p 指向 flow build 生成的 dft.project.json",
    )
    args = SimpleNamespace(
        directory=project.parent,
        index=index,
        stage=None,
        manifest_sha256=None,
        job_root=None,
        log=None,
        patterns_log=None,
        patterns_root=None,
    )
    if local is None:
        report = audit(args)
    else:
        with observe_inputs() as inputs:
            report = audit(args, source_lines=local.setdefault("job_lines", {}))
        local["audit_inputs"] = inputs
    rows = {s["stage"]: s for s in report["stages"]}
    require(set(rows) | set(report["excluded"]) == {s["id"] for s in scene["stages"]}, "索引与工程阶段不符")
    if local is not None:
        local["jobs"] = rows
    n = sum(r["status"] == "REVIEW" for r in rows.values())
    heading = ["本地作业", f"{n} 项待复核"]
    if n < len(rows):
        heading.append(f"{len(rows) - n} 项不一致或缺件")
    if any("timing_violation" in r["risks"] for r in rows.values()):
        heading.append("时序违例")
    if any("unresolved_reference" in r["risks"] for r in rows.values()):
        heading.append("未解析引用")
    scene["indexed_jobs"] = "   ·   ".join(heading + ["未签核"])
    for row in scene["stages"]:
        r = rows.get(row["id"])
        if not r:
            continue
        job = r["logs"].get("job", {})
        label, tone = {
            "FAIL": ("不一致", "danger"),
            "INCOMPLETE": ("缺件", "warn"),
            "REVIEW": ("待复核", "accent"),
        }[r["status"]]
        details = job_facts(r)
        issues = [clean(s) for s in r["failed"] + r["missing"]]
        risks = [k for k in r["risks"] if k not in ("warnings", "unresolved_reference", "timing_violation")]
        if risks:
            issues.append("待查    " + "  ".join(clean(k) for k in risks[:12]))
        caption = label
        if r["status"] == "REVIEW":
            if job.get("timing_slack", {}).get("violated"):
                caption, tone, label = "时序违例", "warn", "时序违例"
            elif job.get("atpg_test_patterns") and measured_job(r):
                caption = f"{job['atpg_test_patterns']} 条图样"
                au = job.get("fault_classes", {}).get("AU", {}).get("total")
                if au is not None:
                    unclassified = (
                        job["fault_subclasses"].get("AU", {}).get("Unclassified", {}).get("total")
                    )
                    details.append(
                        f"AU  {au}" + (f"    其中未分类 {unclassified}" if unclassified is not None else "")
                    )
            elif job.get("simulations"):
                caption = f"仿真 {job['simulations'][-1][-2]} 项"
            elif job.get("scan_chains"):
                caption = "链数 " + " / ".join(map(str, job["scan_chains"].values()))
            elif r["producer_files_compared"]:
                caption = "并行与串行"
                details.append("已对照上游测试台和向量")
        exit_text = str(job["exit"]) if job.get("exit") is not None else "未知"
        row["local_job"] = dict(
            label=label,
            tone=tone,
            caption=caption,
            exit="原生退出 " + exit_text,
            details=details,
            issues=issues,
            log=job.get("sha256"),
        )
