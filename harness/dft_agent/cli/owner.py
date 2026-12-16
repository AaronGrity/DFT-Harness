"""Block delivery, read-only evidence review and technical decisions."""

import time
from pathlib import Path


def register(sub):
    owner = sub.add_parser("owner", help="Review projects, check budgets and prepare engineering decisions")
    ops = owner.add_subparsers(dest="operation", required=True)
    budget = ops.add_parser("budget", help="Compare test time, power and resources against declared limits")
    budget.add_argument("--plan", type=Path, required=True)
    demo = ops.add_parser("demo", help="Replay the eleven offline block-owner checks")
    demo.add_argument("--format", choices=("json", "text"), default="json")
    init = ops.add_parser("init", help="Create a new private checklist with no approvals")
    init.add_argument("--out", type=Path, required=True)
    init.add_argument("-p", "--project", help="stack, ssn or a project profile")
    init.add_argument("--root", type=Path)
    init.add_argument("--block", help="Restrict the draft to a design and its prerequisites")
    init.add_argument("--snapshot", help="Frozen design revision")
    collect = ops.add_parser("collect", help="Bind an intact native publication in a new bundle")
    collect.add_argument("--run-dir", type=Path, required=True)
    collect.add_argument("--bundle", type=Path, required=True)
    collect.add_argument("--out", type=Path, required=True)
    brief = ops.add_parser("brief", help="Recheck a saved run and explain the measured scope")
    brief.add_argument("--run-dir", type=Path, required=True)
    review = ops.add_parser("review", help="Assess a block handoff against its versioned checklist")
    review.add_argument("--bundle", type=Path, required=True)
    review.add_argument("--format", choices=("json", "text"), default="json")
    impact = ops.add_parser("impact", help="Compare two baselines and list the ECO recheck order")
    for name in ("before", "after"):
        impact.add_argument("--" + name, type=Path, required=True)
    decision = ops.add_parser("decision", help="Lock two independent judgments or request urgent advice")
    steps = decision.add_subparsers(dest="step", required=True)
    prepare = steps.add_parser("prepare", help="Build neutral facts for independent review")
    prepare.add_argument("--bundle", type=Path, required=True)
    prepare.add_argument("--waiver", help="Use the latest attempt for one requirement")
    for name in ("start", "first", "agent", "urgent", "compare", "resolve"):
        step = steps.add_parser(name)
        step.add_argument("--session", type=Path, required=True)
        if name == "start":
            step.add_argument("--case", type=Path, required=True)
        if name == "first":
            step.add_argument("--assisted", action="store_true", help="Report prior hints or advice")
        if name in ("first", "resolve"):
            step.add_argument("--answer", type=Path, required=True)
        if name == "agent":
            mode = step.add_mutually_exclusive_group(required=True)
            mode.add_argument("--answer", type=Path, help="Offline replay only")
            mode.add_argument("--disclosure", type=Path, help="Independent reviewer grant")
            step.add_argument("--send", action="store_true")
            step.add_argument("--preview-sha256")


def handoff(report):
    decisions = {
        "UNCONFIRMED": "基线或现场记录未确认，仅列实测值。",
        "HOLD": "暂缓，先处理已知失败和阻断。",
        "NEED_EVIDENCE": "待补证，逐项确认缺失材料。",
        "REVIEW": "证据已齐，待授权人复核。",
        "RECOMMEND_SUBMIT": "可提请签核。",
        "RECOMMEND_WITH_EXCEPTION": "带已审核例外提请签核。",
    }
    state = report["core"]["state"]
    lines = [
        f"{report['project_id']} / {report['block']} · {report['snapshot']} · {report['revision']}",
        "离线演练" if report["origin"] == "exercise" else "现场资料复核",
        f"核级交付  {state}  {decisions[state]}",
        "交付摘要  " + report["delivery_sha256"],
    ]
    for item in report["items"]:
        lines.append(f"  {item['state']}  {item['id']}  负责方 {item['owner']}")
        if item["blocked_by"]:
            lines.append("    前置项  " + ", ".join(item["blocked_by"]))
        for issue in item["issues"]:
            lines.append(f"    {issue['id']}  {issue['reason']}")
        for attempt in item["attempts"]:
            lines.append(
                f"    {attempt['record']}  {attempt['status']}  "
                + ", ".join(attempt["missing"] + attempt["failed"] + attempt["risks"])
            )
            if "waiver" in attempt:
                w = attempt["waiver"]
                lines.append(
                    f"    批准人 {w['by']}  风险 {w['risk']}  失效条件 {w['invalid_if']}  "
                    f"有效期至 {w['expires_at']} (Unix UTC)"
                )
    top = report["top"]
    lines.append("顶层接收  " + ("已复核" if top["complete"] else "未完成"))
    for target in top["pending"]:
        lines.append(
            f"  待复核  {target['id']}  {target['instance']}  {target['configuration']}  {target['path']}"
        )
    lines.append("本报告不授予执行权或签核权。")
    return "\n".join(lines) + "\n"


def command(args):
    from dft_agent.core.records import load
    from dft_agent.owner.delivery import impact, review
    from dft_agent.owner.evidence import snapshot

    if args.operation == "demo":
        from dft_agent.owner.demo import demo

        return demo(args.format)
    if args.operation == "init":
        from dft_agent.owner.workspace import initialize

        return initialize(args)
    if args.operation == "collect":
        from dft_agent.owner.collect import collect

        return collect(args)
    if args.operation == "brief":
        return snapshot(args.run_dir)
    if args.operation == "decision":
        from dft_agent.owner.decision import run

        return run(args)
    if args.operation == "budget":
        from dft_agent.owner.budget import estimate

        return estimate(load(args.plan))
    if args.operation == "review":
        result = review(args.bundle, int(time.time()))
        return handoff(result) if args.format == "text" else result
    if args.operation == "impact":
        return impact(
            load(args.before),
            load(args.after),
            before_base=args.before.resolve().parent,
            after_base=args.after.resolve().parent,
        )
    raise ValueError("unknown owner operation")
