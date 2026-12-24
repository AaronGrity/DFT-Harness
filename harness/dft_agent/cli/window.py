"""Ingest caller-supplied samples without selecting project files from model text."""

import json
from decimal import Decimal

from dft_agent.core.errors import InputError
from dft_agent.core.files import read
from dft_agent.core.records import unique_pairs
from dft_agent.wave.windows import evaluate


_NEXT = {
    "sample_enable": "补采比较使能，再核对同一比较点。",
    "sample_branch": "补采该时刻的支路值和比较使能。",
    "trace_witness": "从首个已确认敏感点回溯，另查其他路径和时序。",
    "extend_window": "补齐有效比较点或有效沿，确认窗口覆盖范围。",
    "record_masking": "仅记录本窗口内已启用的比较均不敏感。",
    "sample_edge": "补采同一有效沿前的 SE、SI、D 和沿后的 Q。",
    "differentiate_inputs": "安排 SI 与 D 不同的可区分激励。",
    "inspect_scan": "检查 SI 和扫描选择路径。",
    "inspect_capture": "检查 D 和功能捕获选择路径。",
    "retain_window": "保留本窗口记录，其他窗口另行核对。",
}


def interpret(raw):
    try:
        result = evaluate(json.loads(raw, object_pairs_hook=unique_pairs, parse_float=Decimal))
    except (ValueError, ArithmeticError, RecursionError):
        raise InputError("采样格式无效，请核对窗口、单位、顺序、使能和缺测标记") from None

    if result["claim"] == "x_sensitivity":
        claim = "比较点对源 X 的敏感性"
        labels = {"supported": "已找到敏感点", "refuted": "本窗口均不敏感", "unknown": "证据不足"}
    else:
        claim = "Scan 有效沿"
        labels = {"supported": "输入可区分且 Q 一致", "refuted": "存在异常采样", "unknown": "证据不足"}
    label = labels[result["state"]]
    location = ""
    if result.get("at_ps") is not None:
        location = f" · {result['at_ps']} ps"
    if result.get("row") is not None:
        location = f" · 原始第 {result['row']} 行"
    return dict(result, decision_summary=f"{claim} · {label}{location}", next_check=_NEXT[result["action"]])


def local(path):
    absolute = path.parent.resolve(strict=True) / path.name
    return interpret(read(absolute.parent, absolute.name, 4 * 2**20))
