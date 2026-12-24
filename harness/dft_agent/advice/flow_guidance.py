"""Join reviewed methodology to actual stages, without treating prose as tool input."""

import hashlib
import re

from dft_agent.advice.knowledge import REQUIRED, parse_text
from dft_agent.advice.reference import documents
from dft_agent.core.errors import require
from dft_agent.core.files import read
from dft_agent.flow.explanation import explain
from dft_agent.flow.spec import TOPOLOGIES, resolve_features

_FEATURE = {
    "scan": "methodology.scan.architecture",
    "ijtag": "methodology.ijtag.access-contract",
    "mbist": "methodology.mbist.memory-contract",
    "edt": "methodology.edt.compression",
    "occ": "methodology.occ.clock-control",
    "ssn": "methodology.ssn.continuity",
    "atpg": "methodology.atpg.contract",
}
_TASKS = {
    "rtl_drc": ["debug.drc.playbook"],
    "access": ["debug.drc.playbook", "methodology.ijtag.access-contract"],
    "logic": ["debug.drc.playbook"],
    "scan": ["debug.chain.playbook"],
    "patterns": ["methodology.atpg.contract", "debug.coverage.playbook"],
    "simulation": ["debug.first-miscompare.playbook", "debug.waveform.x-playbook"],
    "access_sim": ["debug.first-miscompare.playbook"],
    "retarget": ["handoff.block.delivery", "methodology.atpg.contract"],
    "handoff": ["handoff.block.delivery"],
    "signoff": ["handoff.signoff.evidence"],
}
_PROMPTS = {
    "release": "现场 Tessent 的版本号是多少？请从目标工具的版本记录确认。",
    "version": "这批 RTL、库和约束对应哪一版设计交付？",
    "topology": "设计是单层、层次化、2.5D、3D 还是混合装配？",
    "level": "当前处理的是整芯片还是独立物理块？",
    "manufacture": "本次测试面向哪个制造或装配阶段？",
    "features": "这个设计需要哪些 DFT 功能？请明确本次实施范围。",
    "top": "需要在哪个顶层模块实施 DFT？",
    "input": "请确认这是 RTL、综合网表、已插链网表还是布局后网表。",
    "clocks": "测试时钟接在哪些端口，各自的周期是多少 ns？",
    "libraries": "本版本使用哪一组 Tessent 单元库？",
    "rtl": "本次交付的 RTL 文件清单和编译顺序在哪里？",
}


def methods(paths, pins=()):
    """An operator selects each reviewed site card. Text never becomes a command."""
    require(len(paths) <= 8 and (not pins or len(pins) == len(paths)), "最多指定八张本地方法卡并逐一核对摘要")
    result = []
    for i, path in enumerate(paths):
        raw = read(path.parent.resolve(strict=True), path.name, 32768)
        digest = hashlib.sha256(raw).hexdigest()
        require(not pins or digest == pins[i], "方法卡内容已变更，请复核后更新工程接入")
        parsed = parse_text(raw.decode("utf-8"), "local")
        m = parsed["metadata"]
        require(
            m.keys() <= set(REQUIRED) | {"required_signals", "fail_on_rules"}
            and m["evidence"] == "site-reviewed"
            and m["status"] == "reviewed"
            and m["topic"] == "rtl_drc"
            and m["domain"] == "methodology"
            and re.fullmatch(r"site\.[a-zA-Z0-9_.-]{1,80}", m["id"])
            and m["id"] not in {v["id"] for v in result}
            and 0 < len(parsed["body"]) <= 2000
            and len(m["title"]) <= 128
            and 0 < len(m["versions"]) <= 16
            and set(m["design_types"]) <= set(TOPOLOGIES)
            and m["design_types"]
            and all(re.fullmatch(r"\d{4}\.\d{1,2}(?:[._-][A-Za-z0-9]+)*", v) for v in m["versions"]),
            "请选择适用于 RTL DRC 的唯一、已审阅站点方法卡",
        )
        signals = [s.strip() for s in m["required_signals"].split(",")] if "required_signals" in m else []
        rules = [s.strip() for s in m["fail_on_rules"].split(",")] if "fail_on_rules" in m else []
        require(
            set(signals) <= {"reset", "scan_en", "test_clock"}
            and len(signals) == len(set(signals))
            and len(set(rules)) == len(rules) <= 64
            and all(re.fullmatch(r"[A-Z]{1,12}[0-9]{1,8}", r) for r in rules),
            "站点卡片中的必需信号或 DRC 规则无效",
        )
        result.append(
            dict(
                id=m["id"],
                title=m["title"],
                versions=m["versions"],
                evidence=m["evidence"],
                status=m["status"],
                design_types=m["design_types"],
                review=parsed["body"],
                sha256=digest,
                required_signals=signals,
                fail_on_rules=rules,
            )
        )
    return result


def guidance(doc, spec, site_cards=(), *, expert=False) -> dict:
    release = spec.get("release") or ""
    version = re.match(r"\d{4}\.\d{1,2}", release)
    version = version[0] if version else None
    ids = {}
    by_design = {b["name"]: resolve_features(b) for b in spec.get("blocks", [])}
    for row in doc["stages"]:
        if expert:
            ids[row["id"]] = []
            continue
        keys = ["tessent.shell.session-basics"]
        if doc["architecture"]["topology"] in ("2.5d", "3d", "hybrid", "package"):
            keys.append("methodology.multi-die.assembly")
        keys.extend(_TASKS.get(row["task"], []))
        features = row.get("features") or by_design.get(row["design"], doc["architecture"]["features"])
        keys.extend(_FEATURE[f] for f in features if f in _FEATURE)
        ids[row["id"]] = list(dict.fromkeys(keys))
    requested = {key for keys in ids.values() for key in keys}
    cards = {}
    for _, _, _, _, title, text, card in (() if expert else documents(None)):
        if not card or card["id"] not in requested:
            continue
        meta = card["metadata"]
        if version and version not in meta["versions"]:
            continue
        cards[card["id"]] = dict(
            id=card["id"],
            title=title,
            status=meta["status"],
            versions=meta["versions"],
            design_types=meta["design_types"],
            applicability="matched"
            if version and spec.get("topology") in meta["design_types"]
            else "reference",
            evidence=meta["evidence"],
            review=text[:1200],
            truncated=len(text) > 1200,
        )
    intake = doc["discovery"]
    selected = intake["unit"] or spec.get("top") or "UNBOUND"
    for item in (() if expert else site_cards):
        if item["id"] in intake["methods"]:
            cards[item["id"]] = dict(item, applicability="matched", truncated=False)
            for row in doc["stages"]:
                if row["design"] == selected and row["task"] == "rtl_drc":
                    ids[row["id"]].append(item["id"])
    actions = {"discovery." + i["code"]: i["action"] for i in doc["discovery"]["issues"]}
    pending = {}
    for row in doc["stages"]:
        for field in row["missing"]:
            pending.setdefault(
                field,
                dict(
                    field=field,
                    stage=row["id"],
                    ask=actions.get(field) or _PROMPTS.get(field) or explain(field),
                ),
            )
    return dict(
        release=version,
        cards=[cards[k] for k in sorted(cards)],
        gaps=sorted(requested - cards.keys()),
        stages={sid: [k for k in keys if k in cards] for sid, keys in ids.items()},
        questions=list(pending.values()),
        ready_for_review=not doc["blockers"],
        next_action="resolve_inputs" if pending else "review_generated_scripts",
        execution_authorized=False,
        signoff_granted=False,
    )


def required_fields(view):
    """Only fixed intake keys may enter the host's prompt. Never copy question text."""
    return sorted({q["field"] for q in view["questions"] if q["field"] in _PROMPTS})
