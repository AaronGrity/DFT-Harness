"""Choose read-only guidance from a prompt and present already scoped judgments."""

import re
import unicodedata

from dft_agent.advice.flow_guidance import required_fields
from dft_agent.advice.prompt_scope import permission

SCAN = r"\bscan[ _-]?(?:en(?:able)?(?:_n)?|chain|mode|in|out)\b|\bshift[ _-]?enable\b|\bse\s*脚|扫描链|扫描使能|移位使能|断链"
CLOCK = r"\btest[ _-]?(?:clock|clk)\b|测试时钟|时钟门控|clock gating"
# These are conditional questions, never executable rules or evidence about a project.
TOPICS = {
    "flow": (r"\brtl[ ._-]?drc\b|\bdft[ _-]?flow\b|tessent.{0,15}dofile|搭建.{0,5}dft流程",
             "核对顶层、库、时钟、输入版本和目标阶段。区分草稿、作业准备和运行结果。"),
    "scan": (SCAN,
             "按同一链、移位方向和有效沿对齐 SI、SE、D 与 Q，找第一个可区分的错误采样。"),
    "clock": (CLOCK,
              "检查同一可达状态下的源选择和所有门控，不能跨行拼接。"),
    "occ": (r"\bocc\b|片上时钟控制", "逐域对齐启动和捕获脉冲，核对使能稳定窗口及实际叶端边沿。"),
    "edt": (r"\bedt\b(?!\s*(?:时间|时区|to utc))|testkompress", "分开核对通道顺序、链长、旁路和压缩模式下的首个错配。"),
    "mbist": (r"\b(?:mbist|bisr|memory[ _-]?bist)\b|存储器自测", "按实例核对片选、地址、写掩码和读延迟，检查比较点是否可观察。"),
    "ijtag": (r"\bijtag\b|\bsib\b|\bicl\b|(?:ieee\s*1687|1687\s*(?:网络|访问))", "核对复位后的访问路径和每次更新后的有效段，复查读回长度。"),
    "atpg": (r"\batpg\b|故障覆盖率|\btransition\b.{0,24}\b(?:tc|fc)\b", "按模式和故障模型核对覆盖率分母、导出图样及仿真比较次数。"),
    "wave": (r"波形|waveform|miscompare|[xz]传播|\bgls\b.{0,40}\b(?:so|x)\b", "核对时间单位和同一端点，区分缺测、四态值和首个实际分歧。"),
    "drc": (r"\bdrc\b|\bc[34](?:-\d+)?\b|设计规则检查",
            "对齐检查轮次、实例、模式、引脚和原生发生号。关闭前复核同范围详报及下游末次回执。"),
    "dft": (r"\bdft\b|tessent|可测性设计", "确认设计层级、测试模式、版本和可用证据。"),
}
PROBES = {
    "scan": ("同一链的 SI、SE、D、Q 和移位沿", "若 D 与 SI 同值，不能从该拍 Q 反推选中了哪路。"),
    "occ": ("同域的源时钟、门控、叶端波形和预期脉冲数", "源端有两次脉冲而叶端少一次时，源端计数不能证明捕获成功。"),
    "edt": ("同一链序、输入激励、旁路和压缩两组比较记录", "旁路一致但压缩错配时，仍需单独检查通道映射与压缩配置。"),
    "mbist": ("同一地址的两组不同写值、读回延迟、掩码和比较器结果", "比较点完全被掩蔽时，零错配不能证明存储器读写正确。"),
    "ijtag": ("复位和逐次更新后的有效段、移位长度与读回值", "两个等长分支可产生相同位数，长度吻合不能证明访问了目标仪器。"),
}
SIGNAL = re.compile(r"扫描链使能|\bdft[ _-]?(?:signals?|信号)|复位信号|信号映射|端口映射|"
                    + SCAN + "|" + CLOCK, re.ASCII)
SAFE = dict(execution_authorized=False, signoff_granted=False)


def route(prompt, target):
    # The prompt selects a task only. Never forward it to a tool, path or compiler.
    text = unicodedata.normalize("NFKC", prompt).casefold()
    modes = [k for k, (pattern, _) in TOPICS.items() if re.search(pattern, text, re.ASCII)]
    if "dft" in modes and len(modes) > 1:
        modes.remove("dft")
    if not modes and SIGNAL.search(text):
        modes.append("dft")
    if not modes:
        return dict(kind="unrelated", **SAFE)
    plan = ("flow" in modes or SIGNAL.search(text) or "准备作业" in text)
    scope = permission(text, target)
    if plan and scope == "current":
        return dict(kind="plan", topics=modes, **SAFE)
    steps = [TOPICS[k][1] for k in modes]
    if scope == "other_stage":
        steps.insert(0, "提问目标与登记阶段不符，先核对有源设计和目标。")
    elif plan:
        steps.insert(0, "本轮仅提供方法，不使用工程资料或沿用既有推荐。")
    checks = [dict(topic=k, evidence=PROBES[k][0], counterexample=PROBES[k][1]) for k in modes if k in PROBES]
    steps.extend("需要 " + r["evidence"] + "。" + r["counterexample"] for r in checks)
    return dict(kind="guidance", topics=modes, next=steps, checks=checks,
                summary="DFT · 仅方法提示，未读取工程。", **SAFE)


def blocked():
    return dict(kind="blocked", preparation_state="blocked",
                summary="DFT · 工程核验失败，当前不能准备作业，禁止据此推荐或放行。",
                next=["核验失败不能推断为未接入。核对登记范围、版本、源文件和审阅摘要，重新规划。"], **SAFE)


def _mapping(data):
    return " ".join(f"{k}={v}" for k, v in sorted(data.items())) or "无"


def summary_sections(result):
    """Serve the same bounded evidence to text and read-only cards."""
    state = "当前不能准备作业" if result["preparation_state"] == "blocked" else "等待工程师复核，尚未准备作业"
    fields = []
    if result["kind"] == "unbound":
        fields.append("未绑定专家证据，无法确认信号语义")
    else:
        fields.append("已选 " + _mapping(result["selected"]))
        states = {"conflict": "冲突", "unknown": "缺证", "refuted": "有反例", "supported": "支持",
                  "deferred": "待后续阶段", "not_applicable": "不适用"}
        for f in result["findings"][:6]:
            note = f'{f["role"]}={f["candidate"]} {f["rule"]} {f["evidence_ref"]} {states[f["state"]]}'
            for key, label in (("violation_at", "首个违例"), ("missing_at", "首个缺测"), ("witness_at", "见证行")):
                if key in f:
                    note += f" {label}#{f[key]}"
            if "windows" in f:
                for window, status in f["windows"].items():
                    note += f" {window} {states[status]}"
            fields.append(note)
        fields.append("唯一推荐 " + _mapping(result["choices"]))
        for action, rules in result["holds"].items():
            if rules:
                fields.append(action + " 受限 " + ",".join(rules))
        if result["coverage_gaps"]:
            fields.append("未覆盖 " + ",".join(result["coverage_gaps"]))
        if result["partial"]:
            fields.append("展示或候选清单不完整")
    if result["missing"]:
        fields.append("准备缺件 " + ",".join(result["missing"]))
    if result["required_inputs"]:
        fields.append("待确认 " + ",".join(result["required_inputs"]))
    if result["input_issues"]:
        fields.append("盘点有待核问题")
    return result["target"] or "未披露单一目标", state, fields


def decision(view, ordinals=None):
    """Use only the public flow view, optionally attaching approved numeric locations."""
    expert = view.get("expert", {})
    selected = view["selection"].get("signals", {})
    if not expert:
        selected = {}
    rows = []
    for row in expert.get("findings", []):
        role = row.get("role")
        if role not in selected or row.get("candidate") != selected[role]:
            continue
        detail = {k: row[k] for k in ("role", "candidate", "rule", "state", "evidence_ref")}
        if ordinals:
            detail.update(ordinals.get((row["group"], row["candidate"]), {}))
        rows.append(detail)
    result = dict(kind="review" if expert else "unbound", target=view["target"],
                  required_inputs=required_fields(view["guidance"]),
                  selected=selected, choices=expert.get("choices", {}), findings=rows,
                  holds=expert.get("holds", {}), missing=view["preparation"]["missing"],
                  coverage_gaps=view.get("expert_coverage_gaps", []), input_issues=bool(view["issues"]),
                  partial=bool(view["input_ports_truncated"] or expert.get("truncated")
                               or expert.get("incomplete_groups") or len(rows) > 6 or view["signals_filtered"]),
                  **SAFE)
    if "review_policy" in view:
        result["review_policy"] = view["review_policy"]
    pending = bool(result["missing"] or result["input_issues"] or not view["preparation"]["available_after_review"])
    result["preparation_state"] = "blocked" if pending else "review_required"
    target, readiness, details = summary_sections(result)
    result["summary"] = " · ".join(["DFT", target, readiness, *details, "只读，未执行或签核"])
    result["next_check"] = next_check(result)
    return result


def decision_fields(result):
    """Keep the selected port's evidence separate from its possible replacement."""
    keys = ("kind", "target", "selected", "choices", "holds", "preparation_state", "missing",
            "coverage_gaps", "required_inputs", "input_issues", "partial")
    data = dict({k: result[k] for k in keys}, selected_findings=result["findings"][:6],
                next_check=result["next_check"], **SAFE)
    if "review_policy" in result:
        data["review_policy"] = result["review_policy"]
    return data


def next_check(result):
    """A recommendation cannot substitute for an outstanding obligation."""
    for finding in result["findings"]:
        state = finding["state"]
        if state not in ("conflict", "refuted", "unknown"):
            continue
        action = {"conflict": "resolve_sources", "refuted": "inspect_counterexample",
                  "unknown": "obtain_evidence"}[state]
        location = {key: finding[key] for key in ("rule", "evidence_ref", "role")}
        for field in ("violation_at", "violation_window", "condition") if state == "refuted" else (
                "missing_at", "missing_window", "condition"):
            if field in finding:
                location[field] = finding[field]
                break
        return dict(action=action, **location)
    if result.get("review_policy", {}).get("missing"):
        return dict(action="obtain_required_review", requirement=result["review_policy"]["missing"][0])
    if result["missing"]:
        return dict(action="resolve_gap", gap=result["missing"][0])
    if result["partial"] or result["coverage_gaps"] or result["kind"] == "unbound":
        return dict(action="obtain_evidence")
    return dict(action="review_inputs" if result["input_issues"] else "operator_review")


def guidance(result):
    steps = []
    states = {f["state"] for f in result["findings"]}
    if "conflict" in states:
        steps.append("保留冲突双方，复核同一协议事件的来源。")
    if "refuted" in states:
        steps.append("回到本地核对反例，再由工程师确认映射并重算。")
    if "unknown" in states or result["kind"] == "unbound" or result["coverage_gaps"]:
        steps.append("补齐该实例、模式和事件窗口的站点证据。")
    if result.get("review_policy", {}).get("missing"):
        steps.append("核对站点要求的角色与强制规则，建议项不能替代必需审核。")
    if result["partial"]:
        steps.append("在本地复核完整原件，不根据缺席的条目推断通过。")
    steps.extend(TOPICS[k][1] for k in result["topics"])
    return steps
