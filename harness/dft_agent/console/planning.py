"""Gather a preview of a Flow without writing files or authorizing execution."""

import re
import shlex

from dft_agent.console.page import page
from dft_agent.core.errors import require


def parse_brief(text, previous=None):
    """Consume complete declarations before matching feature names in the remaining brief."""
    from dft_agent.flow.spec import NAME
    from dft_agent.project.intent import INPUTS

    values = dict(previous or {})

    def put(key, value):
        if key == "top":
            require(NAME.fullmatch(value), "请提供完整有效的 HDL 顶层名，最多 48 个字符。")
        else:
            value = value.lower()
            require(value in INPUTS, "不支持该输入形态。可用 RTL、synthesized、scanned、post_layout。")
        label = "顶层名" if key == "top" else "输入形态"
        require(values.get(key, value) == value, f"{label}有冲突，请只指定一个值。")
        values[key] = value

    def consume(match):
        put("top" if match["top"] else "input", match["value"])
        return " "

    brief = re.sub(
        r"(?:(?P<top>(?ai:\btop\b)|顶层(?:名(?:称)?|模块)?)\s*(?:[=:：＝]|为|是)?"
        r"|(?:(?ai:\binput\b)|输入形态|入口)\s*(?:[=:：＝]|为|是))\s*"
        r"(?P<value>[^\s，,;；、。！？!?]*)[，,;；、]?",
        consume,
        text,
    )
    for match in re.finditer(r"\b(?:" + "|".join(INPUTS) + r")\b", brief, re.ASCII | re.IGNORECASE):
        put("input", match[0])
    return values, re.sub(" +", " ", brief).strip()


def advance(previous, answer):
    """Return the next planning state and a page, leaving the previous state untouched."""
    from dft_agent.flow.explanation import GAPS
    from dft_agent.flow.spec import NAME, propose
    from dft_agent.project.intent import INPUTS

    current, brief = previous
    data = current.copy()
    if answer:
        if "top" not in data and NAME.fullmatch(answer):
            data["top"] = answer
        elif "top" in data and "input" not in data and answer.lower() in INPUTS:
            data["input"] = answer.lower()
        else:
            data, extra = parse_brief(answer, current)
            require("top" in data, "请填入一个有效 HDL 顶层名。")
            require(
                "top" not in current or "input" in data,
                "可用入口  RTL、synthesized、scanned、post_layout。",
            )
            brief = (brief + " " + extra).strip()
    _, arch = propose(data, brief)
    pending = data, brief
    if "top" not in data:
        return pending, page(["开始规划 Flow。设计顶层叫什么？"])
    if "input" not in data:
        return pending, page([f"{data['top']} 从哪一步开始？  RTL / synthesized / scanned / post_layout"])
    if "features" in arch["missing"]:
        return pending, page(["希望覆盖哪些 DFT 功能？可直接输入 MBIST、EDT、OCC 或其他需求。"])
    features = " · ".join(x.upper() for x in arch["features"])
    lines = [
        f"{data['top']}  /  {data['input'].upper()}  /  建议 {arch['topology']}  ·  仅预览",
        features or "请核对架构要求。",
    ]
    if arch["missing"]:
        gap = arch["missing"][0]
        lines.append("下一步补齐 " + GAPS.get(gap, gap) + "。")
    args = [
        "dft",
        "flow",
        "build",
        "--top",
        data["top"],
        "--input",
        data["input"],
        "-q",
        brief,
        "--out",
        "review-01",
    ]
    return None, page(
        lines,
        ("生成命令", lambda: page(["仅预览，核对后在终端执行。", shlex.join(args)])),
        ("看依据", lambda: page([a["reason"] for a in arch["decisions"]] + arch["assumptions"])),
    )
