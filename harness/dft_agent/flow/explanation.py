"""Flow labels and scope descriptions, independent of authoring and binding."""

STATUS = {"draft": "脚本草稿", "reference": "原脚本引用", "blocked": "待补齐", "review": "待复核"}
METRICS = {
    "min_chains": "最少链数",
    "min_longest_chain": "最长链长度下界",
    "shift_lower_bound_ns": "纯移位下界 ns",
    "bus_raw_bps": "总线理论带宽 bit/s",
    "data_pins": "独占数据脚数",
}
GAPS = {
    "top": "设计顶层名",
    "input": "设计入口",
    "level": "设计层级",
    "release": "Tessent 版本",
    "version": "设计版本",
    "manufacture": "制造或装配阶段",
    "features": "DFT 目标",
    "topology": "设计拓扑",
    "rtl": "RTL 文件",
    "netlist": "输入网表",
    "tsdb": "同版 TSDB",
    "libraries": "Tessent 单元库",
    "memory_libraries": "存储器 TCD",
    "timing_libraries": "综合库",
    "sdc": "经审核的约束",
    "simulation_libraries": "仿真模型",
    "repair_mode": "修复策略",
    "repair_map": "冗余、BISR 及存储映射",
    "repair_evidence": "加载与复验记录",
    "pad_policy": "PAD 与 TAP 约束",
    "clocks": "时钟周期与定义",
    "occ": "OCC 控制器与拦截点",
    "faults": "故障模型",
    "blocks": "实际核或裸片定义与实例",
    "links": "跨裸片互连组",
    "link_map": "独立端点映射",
    "clock_map": "时钟域映射",
    "core_map": "复用核与实例清单",
    "die_map": "裸片数量",
    "active": "封装顶层是否含有源逻辑",
    "child_views": "子级视图与接口约束",
    "gate_mapping": "门级插入的单元映射与复综合策略",
    "instrument_icl": "仪器 ICL 与控制入口",
    "ssn.datapath": "ScanHost 连接与流水级规划",
    "ssn.pdl": "SSN 路径配置与 PDL",
    "scan_mode": "Scan 模式名",
    "wrapper_mode": "wrapper 与外部模式交付",
    "access_map": "访问与返回通路",
    "external_mode": "外部模式与端点方向",
    "instance_access": "实例选择、时钟与测试设置",
    "layout_mapping": "布局后映射与时序复核",
    "bench_scope": "实际仿真顶层与比较范围",
    "capture_procedure": "捕获时序过程与验证",
    "kgd": "单裸片交付与隔离",
    "signoff_evidence": "现场原生报告、例外审批与复验",
    "source.script": "原流程未绑定脚本",
    "source.review": "原流程存在待核条件",
    "tool_release": "核对现场版本与命令范围，2025.4 仅支持限定的 flat RTL 实验",
    "memory_count": "实际存储器实例数量",
    "edt.chains": "EDT 内部链数",
    "edt.inputs": "EDT 输入通道数",
    "edt.outputs": "EDT 输出通道数",
    "edt.min_length": "最长链的允许下限",
    "edt.max_length": "最长链的允许上限",
    "edt.input_pins": "按通道顺序给出输入端口",
    "edt.output_pins": "按通道顺序给出输出端口",
    "edt.capacity": "核对链数乘以长度上限能否容纳扫描单元",
    "edt.empty": "核对空链",
    "ssn.width": "总线宽度",
    "budget.test_pins": "核对输入输出数据脚预算",
    "modes.stuck": "Stuck-at 的 ATPG 模式",
    "modes.transition": "Transition 的 ATPG 模式",
    "design_id": "已有 TSDB 中对应的设计标识",
    "capture_ns": "核内 SSN 捕获周期，单位 ns",
}


def explain(key):
    hint = GAPS.get(key)
    if key.startswith("signals."):
        hint = "请填写该信号在设计中的真实端口或引脚"
    if key.startswith("site."):
        hint = "缺少已登记的现场 Tcl 文件或文件为空"
    return key + (" · " + hint if hint else "")


def stage_scope(row):
    """Use the same explicit scope in the CLI, desktop and architecture report."""
    for field, label in (
        ("view", "设计视图"),
        ("mode", "原工程模式"),
        ("scan_mode", "Scan 模式"),
        ("atpg_mode", "ATPG 模式"),
        ("fault_model", "故障模型"),
        ("fault", "故障模型"),
    ):
        if row.get(field):
            yield label, row[field]
