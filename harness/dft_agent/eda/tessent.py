"""Tessent Shell 2025.4 C4 only. Bind the whole report, never a historic occurrence ID."""

import re

from dft_agent.core.errors import require
from dft_agent.core.records import fields
from dft_agent.diagnostics.drc import CLOCK, SOURCE, Details
from dft_agent.eda.context import Context
from dft_agent.eda.store import Reason

SITE = ("project", "job", "revision", "instance")
STATE = ("version", "epoch", "design", "model", "context", "system", "mode", "summary", "report")
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")
SUMMARY = re.compile(r"^C4:\s+#fails=([1-9][0-9]{0,5})\s+handling=(?:note|warning|error)\b", re.M | re.I)
INCOMPLETE = Reason(
    "未见唯一完整的 C4 发生项与相邻源端。请在本轮报告中人工复核。",
    "No complete, unique C4 report and source pair. Inspect manually.",
)
CHANGED = Reason(
    "设计、模式、检查批次或报告已经变化。请重新登记。",
    "Design, mode, check or report changed. Register again.",
)


def _path(value):
    # Allow generated netlist names, escaped identifiers and literal numeric indices.
    return (
        isinstance(value, str)
        and 0 < len(value) <= 4096
        and all(
            re.fullmatch(r"\\?[A-Za-z0-9_.$:-][A-Za-z0-9_.$:-]*(?:\\?\[\d{1,12}\\?\])*", part)
            for part in value.removeprefix("/").split("/")
        )
    )


def _validate(doc):
    fields(doc, SITE + STATE)
    require(all(isinstance(v, str) and v for v in doc.values()), "缺少登记身份或报告。")
    require(
        doc["version"] == "2025.4"
        and doc["context"] == "patterns -scan -no_rtl"
        and doc["system"] == "analysis",
        "仅支持 Tessent Shell 2025.4 的非 RTL patterns -scan 分析状态。",
    )
    require(
        re.fullmatch(r"[1-9][0-9]{0,15}", doc["epoch"])
        and _path(doc["instance"])
        and all(
            NAME.fullmatch(doc[key]) for key in ("project", "job", "revision", "design", "model", "mode")
        ),
        "请核对工程、作业、版本、完整实例及当前设计信息。",
    )
    summary, detail = doc["summary"], doc["report"]
    require(len(summary) <= 256 * 1024 and len(detail) <= 4 * 1024 * 1024, INCOMPLETE)
    counts = SUMMARY.findall(summary)
    require(
        len(counts) == 1 and sum(line.startswith("C4:") for line in summary.splitlines()) == 1, INCOMPLETE
    )
    n = int(counts[0])
    require(
        n <= 512,
        Reason(
            "超过 512 条 C4 完整登记上限，请人工定位。", "More than 512 C4 occurrences. Inspect manually."
        ),
    )
    lines = detail.splitlines()
    require(len(lines) == 2 * n and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", detail), INCOMPLETE)
    reader = Details(native_ids=True)
    reader.report = "C4"
    gates = {}
    for i in range(n):
        endpoint, source = lines[2 * i : 2 * i + 2]
        hit, origin = CLOCK.fullmatch(endpoint), SOURCE.fullmatch(source)
        require(hit and origin and hit[2] == "C4" and hit[5] == str(i + 1), INCOMPLETE)
        require(all(_path(path) and path.startswith("/") for path in (hit[1], hit[4], origin[2])), INCOMPLETE)
        require(all(re.fullmatch("[0-9]{1,10}", v) for v in (hit[3], origin[1])), INCOMPLETE)
        for j, line in enumerate((endpoint, source), 2 * i + 1):
            reader.consume(line, j, doc["design"], doc["mode"])
        pair = tuple(re.search(r"\s\(([0-9]{1,12})\)\.", line) for line in (source, endpoint))
        require(all(pair), INCOMPLETE)
        gates[f"C4-{i + 1}"] = tuple(item[1] for item in pair)
    require(
        len(reader.rows) == n and not reader.truncated and all(row["source"] for row in reader.rows),
        INCOMPLETE,
    )
    log = dict(drc_findings=reader.rows, drc_truncated=False, rule_events=[], snapshot_total=n)
    return log, gates


def capture(*args):
    require(len(args) == len(SITE + STATE), "登记字段缺失。")
    doc = dict(zip(SITE + STATE, args))
    _validate(doc)
    return doc


def inspect(doc):
    log, _ = _validate(doc)
    label = f"Tessent  ·  {doc['project']}/{doc['job']}  ·  {doc['design']} / {doc['mode']}"
    return Context(
        label, log=log, evidence=(f"实例  {doc['instance']}", f"版本  {doc['revision']}  ·  {doc['model']}")
    )


def validate(doc, target):
    _, gates = _validate(doc)
    require(target in gates, INCOMPLETE)
    return gates[target]


def resolve(doc, target, *current):
    require(tuple(doc[k] for k in STATE) == current, CHANGED)
    return (target, *validate(doc, target))
