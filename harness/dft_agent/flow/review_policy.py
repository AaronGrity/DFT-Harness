"""Operator-selected minimum signal checks before preparing a single-design job."""

from dft_agent.checks.review_input import SIGNALS as RULES
from dft_agent.core.errors import require
from dft_agent.flow.spec import SIGNALS


def requirements(values):
    """Canonical, bounded obligations. These are never model-selected arguments."""
    seen = set()
    for value in values:
        role, _, rule = value.partition("=")
        require(role in SIGNALS and rule in RULES and value not in seen,
                "请指定不重复的必需角色和可计算规则，例如 scan_en=SIG-03")
        seen.add(value)
    return sorted(seen)


def _satisfied(pair, groups, selected, findings, stages):
    role, rule = pair.split("=")
    matches = [(i, g) for i, g in enumerate(groups)
               if g["role"] == role and g["rule"] == rule and g["stage"] in stages
               and g["applies"] is not False]
    # Evidence from another candidate or a later stage cannot stand in. An
    # applicable weaker group must not be hidden by one good group elsewhere.
    if not matches or role not in selected:
        return False
    for index, group in matches:
        row = findings.get((index, selected[role]))
        if not (group["level"] == "required" and group["action"] in ("build", "prepare")
                and group["applies"] is True and row and row["visible"] and row["complete"]
                and row["state"] == "supported"):
            return False
    return True


def evaluate(required, review, assessment, doc):
    """Derive gaps from the full local assessment before redaction or truncation."""
    missing = list(required)
    if review and assessment and not assessment["uncovered_instances"]:
        design = assessment["subject"]["design"]
        stages = {s["id"] for s in doc["stages"] if s["design"] == design}
        selected = doc["discovery"]["selection"].get("signals", {})
        findings = {(r["group"], r["candidate"]): r for r in assessment["findings"]}
        missing = [pair for pair in required
                   if not _satisfied(pair, review["groups"], selected, findings, stages)]
    return dict(required=required, missing=missing)
