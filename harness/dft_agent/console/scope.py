"""Resolve named DFT objects before interpreting model, operation or denominator words."""

import re
from dataclasses import dataclass

from dft_agent.core.errors import require
from dft_agent.inspection.navigator import SCOPE_SYNTAX

# Consume a whole qualifier. The identifier may itself be an intent word, such
# as a die named "transition" or an instance named "sim".
_FIELD = re.compile(
    r"(?:(?P<design>设计(?:名(?:称)?)?|裸片(?:名(?:称)?)?|\b(?:design|die)\b)"
    r"|(?P<scan_mode>扫描模式|\bscan[ _]mode\b)"
    r"|(?P<atpg_mode>\batpg[ _]?模式|\batpg[ _]mode\b)"
    r"|(?P<mode>模式|\bmode\b)|(?P<instance>实例|\binstance\b)"
    r"|(?P<stage>阶段|步骤|\b(?:stage|step)\b))"
    r"\s*(?:[=：:＝#为是]\s*|(?=[a-z_0-9]))(?P<value>[^\s,;，；。！？!?、\u4e00-\u9fff]*)",
    re.ASCII,
)
_REF = re.compile(SCOPE_SYNTAX["identifier"])
_STAGE = re.compile(r"(?:^|[.])(?:sim|atpg|retarget|rtl|gate|scan|assembly|logic|access)[.]")
_UNBOUND = re.compile(
    r"(?:\b(?:job|project|revision|run|input|dut|top)(?:_id)?\b|作业|工程|版本|顶层|任务)\s*[=:：＝]",
    re.ASCII,
)
_UNKNOWN = SCOPE_SYNTAX["messages"]["not_found"]


@dataclass(frozen=True)
class Query:
    text: str
    named: dict

    @classmethod
    def parse(cls, question):
        named = {}

        def consume(match):
            key = next(key for key, item in match.groupdict().items() if key != "value" and item)
            value = match["value"]
            require(_REF.fullmatch(value), _UNKNOWN)
            require(named.setdefault(key, value) == value, "指定的范围有冲突。请只指定一个对象。")
            return " "

        rest = _FIELD.sub(consume, question).strip()
        require(not _UNBOUND.search(rest), "无法核实指定的作业或工程标识。请先选择对应材料。")
        return cls(rest, named)

    @property
    def route(self):
        # Keep explicit stage and instance resolution in the shared navigator.
        selectors = [f"{key}={self.named[key]}" for key in ("stage", "instance") if key in self.named]
        return " ".join([self.text, *selectors]).strip()

    def accepts(self, design, meta):
        def matches(key, *values):
            return key not in self.named or any(
                value and value.casefold() == self.named[key] for value in values
            )

        atpg, scan = meta.get("atpg_mode"), meta.get("scan_mode")
        return (
            matches("design", design)
            and matches("mode", atpg, scan)
            and matches("atpg_mode", atpg)
            and matches("scan_mode", scan)
        )

    def check_log(self, log):
        require(
            not self.named.keys() & {"stage", "instance"}
            and not any(_STAGE.search(token) for token in _REF.findall(self.text)),
            "独立日志无法确认工程阶段或实例。请提供工程和作业索引。",
        )
        require(self.accepts(log.get("design"), log), "当前日志无法确认指定的设计或模式。请核对原始报告。")


def coverage_scope(q):
    """Labels refer to different denominators. Never substitute one for the other."""
    scopes = set(re.findall(r"\b(?:total|relevant)\b", q, re.ASCII))
    return next(iter(scopes)) if len(scopes) == 1 else None


def fault_request(q):
    from dft_agent.flow.spec import FAULTS, WORDS, match_terms

    terms = {key: WORDS[key] for key in FAULTS}
    terms["transition"] += "|过渡故障"
    choices = {key for key, _ in match_terms(q, terms)}
    require(len(choices) <= 1, "匹配到多个故障模型。请指定一个模型或完整阶段名。")
    return next(iter(choices), None)


def stage_matches(scene, query, target):
    """Return only stages in the resolved scope and the remaining denominator request."""
    stage, instance = target["stage"], target["instance"]
    q = query.text
    tokens = set(_REF.findall(q))
    require("stage" not in query.named or stage, _UNKNOWN)
    require(
        instance or ("instance" not in query.named and not re.search(r"实例|\binstance\b", q, re.ASCII)),
        "无法确认指定实例。请提供完整实例路径。",
    )
    # Reject an additional unresolved stage even when another exact stage matched.
    stage_name = stage.casefold() if stage else None
    require(not any(_STAGE.search(t) and t != stage_name for t in tokens), _UNKNOWN)
    rows = [r for r in scene["stages"] if query.accepts(r.get("object"), r.get("flow", {}))]
    require(rows or not query.named, "未找到指定的设计或模式。请核对工程和作业名称。")
    names = {r["object"].casefold() for r in scene["stages"] if r.get("object")}
    designs = names & tokens
    if query.named.get("design"):
        designs.discard(query.named["design"])
    require(len(designs) <= 1, "匹配到多个设计。请指定一个设计或完整阶段名。")
    if designs:
        rows = [r for r in rows if (r.get("object") or "").casefold() in designs]

    identities = {stage_name, *designs}
    if instance:
        identities.update((instance.casefold(), instance.rsplit("/", 1)[-1].casefold()))
    q = _REF.sub(lambda match: " " if match[0] in identities else match[0], q)
    scope = coverage_scope(q)
    if stage:
        row = next((r for r in rows if r["id"] == stage), None)
        require(row, "指定的设计或模式与阶段不一致。请核对完整阶段名。")
        fault = fault_request(q)
        require(
            not fault or row.get("flow", {}).get("fault") == fault,
            "故障模型与指定阶段不一致。请核对完整阶段名。",
        )
        return [row], scope

    if instance:
        rows = [
            r
            for r in rows
            if r.get("instance") == instance
            or ("/" not in instance and not r.get("instance") and r.get("object") == instance)
        ]
    fault = fault_request(q)
    sim = re.search(r"仿真|模拟|\bsim\b|simulat", q, re.ASCII)
    retarget = re.search(r"重定向|\bretarget\b", q, re.ASCII)
    synth = re.search(r"综合|\bsynthesis\b|负裕量|时序违例", q, re.ASCII)
    if synth:
        rows = [r for r in rows if r["id"].split(".")[-1] == "synthesis"]
    elif retarget:
        prefix = "sim.retarget." if sim else "retarget."
        rows = [r for r in rows if r["id"].startswith(prefix)]
    elif sim:
        rows = [r for r in rows if ".sim." in "." + r["id"]]
    elif fault or re.search(r"atpg|覆盖率|coverage|\b(?:tc|fc)\b", q, re.ASCII):
        rows = [r for r in rows if ".atpg." in "." + r["id"]]
    elif not (instance or designs or query.named):
        return [], scope
    if fault:
        rows = [r for r in rows if r.get("flow", {}).get("fault") == fault]
    where = instance or next(iter(designs), "当前工程")
    require(rows, f"{where} 未找到符合条件的阶段。请核对实例路径、阶段和故障模型。")
    return rows, scope


def selection(q):
    """An occurrence is an explicit choice. Reject partial matches and mixed scopes."""
    if not re.search(r"\bc[34]\s*[-@]|第\s*[0-9一二三四五六七八九十]+\s*(?:个?\s*违规|组)", q, re.ASCII):
        return None
    match = re.fullmatch(
        r"\s*(?:请\s*)?(?:去\s*tessent\s*)?(?:(?:查看|看|定位|选择)\s*)?"
        r"(?:(c[34])\s*)?(?:([-@])([1-9][0-9]{0,17})|第\s*([一二三四五六七八九]|[1-9][0-9]{0,7})\s*(个?\s*违规点?|组))"
        r"\s*[。？?]?",
        q,
        re.ASCII,
    )
    require(match and (match[1] or not match[2]), "请只指定一个完整的发生号、日志行号或当前报告中的序号。")
    rule, sep, number, ordinal, label = match.groups()
    value = number or ordinal
    n = int(value) if value.isdecimal() else "一二三四五六七八九".index(value) + 1
    key = "line" if sep == "@" else "group" if label == "组" else "occurrence"
    return rule.upper() if rule else None, key, n
