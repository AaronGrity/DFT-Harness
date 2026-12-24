"""Select locally bound facts and project only the approved fields for a host."""

import json
import time

from dft_agent.advice import disclosure as policy

FINDING_TOOLS = {
    "dft_explain_rule": "Explain a finding from the selected DRC log and suggest a check.",
    "dft_trace_path": "Summarize previously checked C27 paths for a finding.",
    "dft_inspect_window": "Summarize the operator-selected C27 observation window for a finding.",
}

# This catalog is intentionally static. It is safe to expose before a project
# disclosure is accepted because it contains no project facts, paths or logs.
CAPABILITIES = (
    dict(id="architecture", name="架构规划", entry="dft_plan / dft_stage",
         detail="查看 DFT 阶段、依赖、工具和缺件"),
    dict(id="flow", name="已有流程复核", entry="dft_plan / dft_stage",
         detail="查询已声明的目标、阶段和依赖顺序"),
    dict(id="debug", name="日志调试", entry="dft_debug",
         detail="提取 DRC、退出状态、错配和覆盖率证据"),
    dict(id="rules", name="DRC 调查", entry="dft_explain_rule / dft_trace_path / dft_inspect_window",
         detail="解释已选告警并核对绑定的路径和观测窗口"),
    dict(id="waveform", name="波形调查", entry="dft_trace_x / dft_diagnose_mismatch / dft_wave_review",
         detail="用已绑定的波形追踪 X、定位移位链异常或复核首个错配"),
    dict(id="review", name="交付复核", entry="dft_review / dft_delivery",
         detail="核对阶段交接、运行材料和核级接收缺口"),
    dict(id="recommend", name="工程建议", entry="dft_recommend",
         detail="基于已披露证据给出下一项检查和反证条件"),
)


KNOWLEDGE_TOOLS = ("dft_capabilities", "dft_lookup")
KNOWLEDGE = dict(id="knowledge", name="离线知识", entry="dft_lookup",
                 detail="检索已审阅的 DFT 知识卡片、检查顺序和反证条件")
FLOW_TOOLS = (
    dict(id="intake", name="工程盘点", entry="dft_flow_discover / dft_flow_plan",
         detail="从工程 RTL、清单和时钟约束提取事实并按知识卡预览脚本"),
    dict(id="authoring", name="Flow 生成", entry="dft_flow_build / dft_flow_prepare",
         detail="只向预设的新目录写入已复核的草稿或输入副本"),
    dict(id="supervised", name="单计划执行", entry="dft_flow_job / dft_flow_run / dft_flow_result",
         detail="独立监督器核验站点批准并复核作业结果"),
)


def capability_rows(names):
    """Describe only the configured entry points for this server or host panel."""
    rows = []
    for item in (KNOWLEDGE, *CAPABILITIES, *FLOW_TOOLS):
        entry = " / ".join(tool for tool in item["entry"].split(" / ") if tool in names)
        if entry:
            rows.append(dict(item, entry=entry))
    return rows


def capabilities(names=None):
    """Return the host-visible catalog without reading project material."""
    return dict(
        schema=1,
        product="DFT Harness",
        description="Tessent DFT 的只读规划、调试和证据复核层",
        capabilities=capability_rows(names) if names is not None else [dict(item) for item in CAPABILITIES],
        tools=sorted(names) if names is not None else [],
        safety=dict(read_only=True, execution_authorized=False, signoff_granted=False),
        next_steps=[
            "按本次服务列出的工具核对已授权的工程资料",
            "需要执行、修改或签核时回到本地 CLI 和人工审批流程",
        ],
    )


def knowledge_query(name, args):
    """No project, local document root, disclosure file or example is accepted here."""
    if name == "dft_capabilities":
        return dict(
            capabilities(KNOWLEDGE_TOOLS), scope="knowledge",
            description="只读查询随包 DFT 知识。当前服务未绑定工程资料。",
            project_capabilities=[item["name"] for item in CAPABILITIES],
            optional_services=[item["name"] for item in FLOW_TOOLS],
            next_steps=[
                "用 dft_lookup 检索 DFT 问题，引用知识卡片并注明版本范围",
                "仅在另有已授权的工程服务时，使用该服务列出的工具核对工程证据",
                "工程盘点可用 dft setup codex --project --flow 开启。生成需指定 --flow-out，执行另需单计划服务。",
            ],
        )
    if name != "dft_lookup":
        raise ValueError("unknown knowledge tool")
    from dft_agent.advice.reference import lookup

    hits = lookup(args["query"], cards_only=True)
    return dict(hits=hits, knowledge_gap=not hits)


def facts(name, args, bound):
    from dft_agent.advice.reference import lookup
    from dft_agent.diagnostics.logs import read_log
    from dft_agent.flow.planning import review_view
    from dft_agent.project.profiles import ordered

    expected = {
        "dft_stage": {"stage"},
        "dft_lookup": {"query"},
        "dft_plan": set(),
        "dft_review": set(),
        "dft_debug": set(),
        "dft_trace_x": set(),
        "dft_wave_review": set(),
        "dft_diagnose_mismatch": set(),
        "dft_delivery": set(),
        "dft_recommend": {"query"},
    }
    expected.update({tool: {"finding_id"} for tool in FINDING_TOOLS})
    if (
        not isinstance(args, dict)
        or expected.get(name) != set(args)
        or any(not isinstance(x, str) or not 0 < len(x) <= 600 for x in args.values())
    ):
        raise ValueError("invalid tool or arguments")
    if name == "dft_recommend":
        from dft_agent.inspection.navigator import public_recommendation

        return public_recommendation(bound, args["query"])
    if name == "dft_delivery":
        from dft_agent.inspection.delivery import public_view

        if not bound.get("delivery"):
            raise ValueError("unbound delivery")
        return public_view(bound["delivery"], bound, int(time.time()))
    if name == "dft_diagnose_mismatch":
        if bound.get("pattern_view") is None:
            raise ValueError("unbound pattern diagnosis")
        return bound["pattern_view"]
    if name == "dft_wave_review":
        if bound.get("wave_view") is None:
            raise ValueError("unbound wave review")
        return bound["wave_view"]
    if name == "dft_trace_x":
        if bound.get("x_view") is None:
            raise ValueError("unbound X trace")
        return bound["x_view"]
    if name == "dft_debug" or name in FINDING_TOOLS:
        if not bound.get("log"):
            raise ValueError("unbound log")
        snapshot = bound.get("snapshot")
        log = snapshot["log"] if snapshot else read_log(bound["log"], verbose=True)
        if name == "dft_debug":
            return log
        from dft_agent.diagnostics.drc import answer

        return answer(name, args["finding_id"], log, snapshot and snapshot["investigation"])
    if name == "dft_lookup":
        hits = lookup(args["query"], bound.get("docs"))
        return dict(hits=hits, knowledge_gap=not bool(hits))
    base, data = bound["base"], bound["data"]
    if name == "dft_review" and bound.get("run_dir"):
        from dft_agent.flow.planning import project_view
        from dft_agent.runs.binding import bind_run

        plan, _ = project_view(base, data)
        current, _, _ = bind_run(bound["run_dir"], bound.get("profile"), data["name"], plan)
        return dict(run=current)
    if name == "dft_review":
        return review_view(base, data)
    from dft_agent.flow.planning import plan_view

    # A stage query inspects the declared closure. It must not replace its target.
    plan = plan_view(base, data)
    if name == "dft_stage":
        steps = ordered(plan, args["stage"])
        return dict(stage=steps[-1], order=[s["id"] for s in steps])
    return plan


def query(name: str, args: dict, bound: dict) -> dict:
    if name == "dft_capabilities":
        return capabilities()
    rules = bound["rules"]
    policy.authorize_tool(rules, bound["data"].get("name"), name)
    ticket = policy.preview({name: facts(name, args, bound)}, "mcp", rules)
    return json.loads(policy.release(ticket, rules)).get(name, {})
