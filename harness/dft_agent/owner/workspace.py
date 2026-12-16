"""Build a draft from existing project intent. No grants, approvals or execution."""

import json
from pathlib import Path

from dft_agent.checks.freeze import input_digest, stage_inputs
from dft_agent.core.errors import require
from dft_agent.core.records import sha, text
from dft_agent.owner.budget import blank
from dft_agent.owner.delivery import evaluate
from dft_agent.owner.review import DOMAINS

# Each review describes a human deliverable. An EDA exit code alone cannot prove it.
CHECKS = {
    "architecture": (
        "方案和预算",
        "核对通道、引脚、面积、布线、测试时间和峰值功耗。比较两个候选排程，记录否决条件。",
    ),
    "scan": ("Scan 与 DRC", "锁定链序与测试协议，核对各模式链长、跨域锁存、控制信号、规则例外及串行标记。"),
    "edt": ("EDT", "核对内外通道、最长链、可编码性、屏蔽、图样数和压缩旁路，说明 X 来源。"),
    "occ": ("OCC 与复位", "对齐控制位、锁存窗口和叶端发起捕获沿，逐模式检查异步复位、隔离与电源状态。"),
    "mbist": ("MBIST 与修复", "核对每块存储器实例、地址范围、算法、修复能力、修复后重测及上电重载记录。"),
    "access": ("IJTAG 和上层访问", "按实例和构型核对端点、ICL/PDL、选择、返回、方向、互连及图样重定向。"),
    "atpg": (
        "ATPG 故障清单",
        "分开 stuck-at 和 transition，核对约束、分类、分母、排除审批、目标和图样版本。",
    ),
    "debug": (
        "图样与比较仿真",
        "区分生成、执行、实际比较和屏蔽。核对抽样、首错、时序角、工具回执和未消除告警。",
    ),
    "timing": ("后端和 ECO", "核对最终网表、链序、shift/capture 时序、例外、等价性、功耗与后端责任人结论。"),
    "handoff": (
        "交付与回退",
        "核对 TSDB、网表、协议、版本清单、读入步骤、独立复跑、残余风险、责任人和回退版本。",
    ),
}


def _select(plan, block):
    stages = {s["id"]: s for s in plan["stages"]}
    if not block:
        return list(stages.values())
    selected = {sid for sid, s in stages.items() if block in (s.get("design"), s.get("definition"))}
    require(selected, "no stages match this design or definition")
    queue = list(selected)
    while queue:
        for parent in stages[queue.pop()]["needs"]:
            if parent not in selected:
                selected.add(parent)
                queue.append(parent)
    return [r for sid, r in stages.items() if sid in selected]


def _domain(stage):
    hint = stage.get("task") or stage["id"].split(".")[-1]
    if hint in ("logic", "patterns", "atpg", "stuck", "transition", "residual_atpg"):
        return "atpg"
    if hint in ("retarget", "interconnect", "icl"):
        return "access"
    if hint in ("sim", "simulation", "verify") or stage.get("tool") == "questa":
        return "debug"
    if hint in ("dc", "synthesis"):
        return "timing"
    return hint if hint in DOMAINS else "scan"


def _targets(data, plan, block):
    receivers = []
    instances = data.get("instances", {})
    if isinstance(instances, dict):
        for instance, design in instances.items():
            if not block or block == design:
                receivers.append(dict(id=instance, instance=instance, configuration="TBD", path="TBD"))
    else:
        selected = {s["path"] for s in instances if not block or s["definition"] == block}
        configurations = {goal["id"]: goal["configuration"] for goal in plan["project_scope"]["goals"]}
        for goal in plan["goals"]:
            if goal.get("instance") not in selected:
                continue
            configuration = configurations[goal["id"]]
            if configuration == "unknown":
                configuration = "TBD"
            receivers.append(
                dict(
                    id=goal["id"],
                    instance=goal["instance"],
                    configuration=configuration,
                    path=goal.get("path") or "TBD",
                )
            )
    return receivers


def _run_requirements(plan, selected, block, inputs, missing):
    root = Path(plan["root"])
    for row, external, _ in stage_inputs(selected):
        sid = row["id"]
        scope = {"object": row.get("design") or row.get("definition") or block}
        for key in (
            "definition",
            "mode",
            "scan_mode",
            "atpg_mode",
            "fault_model",
            "instance",
            "configuration",
            "path",
        ):
            if text(row.get(key)):
                scope[key] = row[key]
        script = row.get("script")
        tracked = []
        for path in ([script] if script else []) + external:
            if path not in inputs:
                try:
                    inputs[path] = input_digest(root, path)
                except (OSError, RuntimeError, ValueError):
                    field = "script" if path == script else "reads"
                    missing.append(dict(stage=sid, field=field, file=path))
                    continue
            if path == script and row.get("observed_sha256"):
                require(inputs[path] == row["observed_sha256"], "script changed while preparing draft")
            tracked.append(path)
        criteria = {}
        if str(row.get("sims", "")).isdigit() and int(row["sims"]) > 0:
            criteria["simulations"] = int(row["sims"])
        yield dict(
            id=sid,
            domain=_domain(row),
            kind="run",
            stage=sid,
            owner="DFT",
            inputs=tracked,
            depends=row["needs"],
            scope=scope,
            criteria=criteria,
            stage_sha256=plan["stage_sha256"][sid],
        )


def _draft(args):
    require(not args.root or args.project, "root requires a project")
    stages, inputs, targets = [], {}, []
    project, block, origin = "local-project", args.block or "blockA", "exercise"
    scope = dict(
        schema=1, blockers={}, project_scope=None, project_stages=[], selected_stages=[], missing_inputs=[]
    )
    if args.project:
        from dft_agent.flow.planning import project_view
        from dft_agent.project.profiles import profile

        root, data = profile(args.project, args.root)
        p, requested = project_view(root, data)
        project = data["name"]
        block = args.block or project
        selected = _select(p, args.block)
        missing = list(p["missing_inputs"])
        stages = list(_run_requirements(p, selected, block, inputs, missing))
        targets = _targets(data, p, args.block)
        origin = "exercise" if p["synthetic"] else "field"
        scope.update(
            project_scope=p["project_scope"],
            requested_stages=requested,
            project_stages=p["full_flow"],
            blockers=p["blockers"],
            selected_stages=[s["id"] for s in stages],
            missing_inputs=missing,
        )
    docs = [
        dict(
            id="review." + domain,
            kind="document",
            domain=domain,
            scope=dict(object=block),
            inputs=[],
            depends=[],
            owner="STA" if domain == "timing" else "DFT",
            criteria={},
        )
        for domain in DOMAINS
    ]
    base = dict(
        project_id=project,
        block=block,
        snapshot=args.snapshot or "TBD",
        revision="draft-1",
        inputs=inputs,
        approvers=["reviewer"],
        requirements=stages + docs,
        targets=targets,
    )
    if scope["project_scope"]:
        base["project_scope_sha256"] = scope["project_scope"]["sha256"]
    return dict(schema=1, origin=origin, baseline=base, records=[]), scope


def _checklist(bundle, scope):
    base = bundle["baseline"]
    lines = [
        "# 核级交付工作单",
        "",
        "**草稿，未批准。** 先与接收方核对范围，补充项目的真实门槛和责任人。",
        "默认清单列出待复核的十项材料。不适用项须写明理由。",
        "",
        f"项目 `{base['project_id']}` · 核 `{base['block']}` · 版本 `{base['snapshot']}`",
        f"选中 {len(scope['selected_stages'])} 步，项目共 {len(scope['project_stages'])} 步。",
        "查看 `scope.json` 中未选目标、已知阻断与缺失输入。",
        "",
        "## 执行前",
        "",
        "- [ ] 修订 bundle.json。补齐实际网表、链序、TSDB、视图、约束与文件摘要，按输入补齐依赖。",
        "- [ ] 核对工具阶段指纹，给每个模式明确检查项和门槛。无工程描述时先增加 run 条目。",
        "- [ ] 将占位角色、TBD、设计版本和示例数据替换为现场值，核对每一项适用性及其负责人。",
        "- [ ] 约定上层每个实例的接收人、访问路径、装配构型与复跑范围。",
        "",
        "## 工程证据",
        "",
    ]
    for domain, (title, note) in CHECKS.items():
        lines.append(f"- [ ] **{title}**　{note}　`review.{domain}`")
    lines += [
        "",
        "## 谨慎交接",
        "",
        "- [ ] 对失败、未决风险、例外及变更影响逐一列出责任人和复验条件。",
        "- [ ] 接收人独立记录实读内容与复跑结果。技术意见原稿按现场披露规则保管。",
        "- [ ] 仅在现场授权的存储中保留私人文件。原生运行记录由监督者管理。",
        "",
        "详见部署包中的 OWNER.md。",
    ]
    return "\n".join(lines) + "\n"


def _templates(bundle):
    b = bundle["baseline"]
    project = b["project_id"]
    model = dict(
        recipient="https://replace.invalid/v1/chat/completions",
        purpose="independent_review",
        model="replace-with-approved-model",
        fields=["question", "evidence.id", "evidence.text"],
    )
    mcp = dict(
        recipient="stdio",
        purpose="query",
        model="",
        fields=[
            "dft_recommend.primary",
            "dft_recommend.basis",
            "dft_recommend.origin",
            "dft_recommend.action.name",
            "dft_recommend.action.target",
            "dft_recommend.action.inputs",
            "dft_recommend.action.caution",
            "dft_recommend.action.expected",
            "dft_recommend.action.otherwise",
            "dft_recommend.next_check",
            "dft_recommend.evidence.id",
            "dft_recommend.evidence.title",
            "dft_recommend.evidence.origin",
            "dft_recommend.evidence.detail",
            "dft_recommend.attention.id",
            "dft_recommend.attention.title",
            "dft_recommend.attention.origin",
            "dft_recommend.missing",
            "dft_plan.stages.id",
            "dft_plan.stages.needs",
            "dft_plan.synthetic",
            "dft_stage.stage.id",
            "dft_stage.order",
            "dft_delivery.project_id",
            "dft_delivery.origin",
            "dft_delivery.site_verified",
            "dft_delivery.core.state",
            "dft_delivery.items.id",
            "dft_delivery.items.state",
            "dft_delivery.items.blocked_by",
            "dft_delivery.top.complete",
            "dft_delivery.top.pending",
        ],
    )
    grants = dict(model=model, mcp=mcp)
    return {
        "opinion.json": dict(
            recommendation="",
            views={"E1": "unknown"},
            reason="",
            counterexample="",
            next_check="",
            change_if="",
        ),
        "resolution.json": dict(
            reviewed=[], decision="", by="", reason="", experiment="", observation="", residual_risk=""
        ),
        "budget.json": blank(project, b["snapshot"], bundle["origin"]),
        "disclosure.json": dict(
            schema=1, version=1, project_id=project, site=grants, project=grants, expires_at=0
        ),
    }


def initialize(args):
    bundle, scope = _draft(args)
    evaluate(bundle, 0)  # Never create a draft that cannot be read.
    contents = {
        "bundle.json": bundle,
        "scope.json": scope,
        "checklist.md": _checklist(bundle, scope),
        **_templates(bundle),
    }
    args.out.mkdir(mode=0o700)
    for name, data in contents.items():
        raw = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        with (args.out / name).open("x", encoding="utf-8") as f:
            f.write(raw)
    return dict(
        schema=1,
        files=sorted(contents),
        project_id=bundle["baseline"]["project_id"],
        origin=bundle["origin"],
        selected_stages=len(scope["selected_stages"]),
        project_stages=len(scope["project_stages"]),
        baseline_sha256=sha(bundle["baseline"]),
        draft=True,
        execution_authorized=False,
        signoff_granted=False,
    )
