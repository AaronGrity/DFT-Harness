"""Read-only OpenUI Lang for a local host. No model, HTML, links or actions."""
import json
import re

from dft_agent.advice.flow_assist import summary_sections


def _literal(text):
    # Only generated labels and bounded public conclusions. Avoid Markdown
    # links, HTML, control characters or extra OpenUI statements in a label.
    text = re.sub(r'[\x00-\x1f\x7f<>!\x60{}@\\]', " ", text)
    text = re.sub(r'\[(?![0-9]+\])|\](?=\()', " ", text)
    text = re.sub(r'(?:https?://|www\.)\S+', "…", text, flags=re.I)
    return json.dumps(text, ensure_ascii=False)


def _card(title, status, description, steps, warning):
    tone = "warning" if warning else "info"
    items = ["heading", "verdict"]
    lines = [f'heading = TextContent({_literal(title)}, "large-heavy")',
             f'verdict = Callout("{tone}", {_literal(status)}, {_literal(description)})']
    for n, step in enumerate(steps):
        items.append(f"step{n}")
        lines.append(f"step{n} = TextContent({_literal(step)})")
    items.append("boundary")
    lines.append('boundary = TextContent("DFT Harness · 本地只读 · 未授权执行或签核", "small")')
    return "\n".join([f'root = Card([{", ".join(items)}])', *lines, ""])


def render(mode, result):
    """Render existing decisions without recomputing or promoting a verdict."""
    if mode == "wave":
        scope = "合成样本" if result.get("origin") == "synthetic" else "本地波形"
        gap = result.get("before", {}).get("first_gap")
        steps = [result["next_check"]]
        if gap:
            steps.insert(0, f"首个证据缺口 · {gap['at_ps']} ps · {gap['code']}")
        return _card(scope + " · 波形复核", result["decision_summary"],
                     result.get("repair_hint", "未能绑定所需证据。"), steps,
                     result["recheck"]["status"] != "WINDOW_MATCHES")
    if mode == "window":
        return _card("波形窗口核对", result["decision_summary"], "仅依据提交的采样，未核实波形来源或根因。",
                     [result["next_check"]], result["state"] != "supported")
    if mode == "investigate":
        fields = result["decision_fields"]
        status = {"supported": "局部复验通过", "refuted": "局部复验未通过", "unknown": "复验证据不足"}
        first = fields["first_stage_without_pass"]
        desc = "下游首个未通过或缺件阶段 · " + first if first else "没有未通过的下游回执项"
        return _card("调查复验", status[fields["state"]], desc, [result["next_check"]],
                     fields["state"] != "supported")
    kind = result["kind"]
    if kind == "unrelated":
        return ""
    if kind in ("blocked", "guidance"):
        return _card("DFT Flow", "核验失败" if kind == "blocked" else "仅提供方法",
                     result["summary"], result["next"], kind == "blocked")
    target, status, rows = summary_sections(result)
    title = "DFT Flow · " + target
    if result.get("review_policy"):
        rows.append("准备前必需审核 · " + "、".join(result["review_policy"]["required"]))
    rows.extend(result["next"][:1])
    return _card(title, status, rows[0], rows[1:], result["preparation_state"] == "blocked")
