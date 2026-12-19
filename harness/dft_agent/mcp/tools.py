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
    dict(id="flow", name="Flow 搭建", entry="dft_plan / dft_stage",
         detail="从 RTL、综合网表、2.5D 或 3D 目标整理可复核流程"),
    dict(id="debug", name="日志调试", entry="dft_debug",
         detail="提取 DRC、退出状态、错配和覆盖率证据"),
    dict(id="waveform", name="波形调查", entry="dft_trace_x / dft_diagnose_mismatch",
         detail="在已绑定波形和案例后追踪 X、C27 和首个错配"),
    dict(id="review", name="交付复核", entry="dft_review / dft_delivery",
         detail="核对阶段交接、运行材料和核级接收缺口"),
    dict(id="recommend", name="工程建议", entry="dft_recommend",
         detail="基于已披露证据给出下一项检查和反证条件"),
)


def capabilities():
    """Return the host-visible catalog without reading project material."""
    return dict(
        schema=1,
        product="DFT Harness",
        description="Tessent DFT 的只读规划、调试和证据复核层",
        capabilities=[dict(item) for item in CAPABILITIES],
        safety=dict(read_only=True, execution_authorized=False, signoff_granted=False),
        next_steps=[
            "先调用 dft_recommend，说明当前目标或症状",
            "再用 dft_plan 或 dft_stage 查看工程范围",
            "需要执行、修改或签核时回到本地 CLI 和人工审批流程",
        ],
    )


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
