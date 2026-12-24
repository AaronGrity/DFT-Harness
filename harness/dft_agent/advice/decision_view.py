"""Project a local assessment onto the bounded fields available to the flow host."""

from dft_agent.advice.investigations import GUIDANCE, probe
from dft_agent.core.errors import require
from dft_agent.flow.spec import SIGNALS

ORDER = ("conflict", "refuted", "unknown", "deferred", "supported", "not_applicable")
ACTIONS = {
    "conflict": "resolve_sources",
    "refuted": "inspect_counterexample",
    "unknown": "obtain_evidence",
    "deferred": "revisit_at_stage",
    "supported": "check_remaining_conditions",
    "not_applicable": "retain_scope",
}


def _visible(row):
    return row.get("visible") is True and row.get("source_kind") == "port"


def _stage(stage):
    # A deferred obligation may name an instance outside the selected graph.
    if stage.startswith(("retarget.", "sim.retarget.")):
        return dict(stage=None, stage_filtered=True)
    return dict(stage=stage)


def _finding(row):
    item = {k: row[k] for k in ("rule", "revision", "group", "state")}
    item.update(_stage(row["stage"]))
    if row["role"] in SIGNALS:
        item["role"] = row["role"]
    if _visible(row):
        item["candidate"] = row["candidate"]
    item["evidence_ref"] = "G" + str(row["group"])
    item["next"] = ACTIONS[row["state"]]
    return item


def investigations(pending):
    """Only a due, applicable reviewed group can select a conditional investigation."""
    return {"G" + str(item["group"]): dict(probe(item["rule"]), conditional=True)
            for item in pending if item["rule"] in GUIDANCE and item.get("level") == "reviewed"
            and item.get("applies") is True and item.get("due") is True}


def _pending(item, steps):
    stage = _stage(item["stage"])
    group = "G" + str(item["group"])
    if group in steps:
        return dict(steps[group], **stage)
    if item.get("handoff") is True:
        return dict(rule=item["rule"], action="manual_handoff", evidence_ref=group, **stage)
    return dict(rule=item["rule"], action="review", **stage)


def public(result: dict, limit: int = 32) -> dict:
    """Restrict choices to disclosed ports while preserving every hold, including cropped rows."""
    require(type(limit) is int and limit >= 0, "判断显示条数无效")
    rows = sorted(result["findings"], key=lambda r: (ORDER.index(r["state"]), r["group"], r["candidate"]))
    shown = [_finding(row) for row in rows[:limit]]
    visible = {(r["role"], r["candidate"]) for r in rows if _visible(r)}
    choices = {k: v for k, v in result["choices"].items() if k in SIGNALS and (k, v) in visible}
    incomplete = sorted({r["group"] for r in rows if not r["complete"]})
    steps = investigations(result["pending"])
    return dict(findings=shown, total=len(rows), returned=len(shown), truncated=len(shown) < len(rows),
                choices=choices, holds={k: list(result["holds"][k]) for k in ("build", "prepare")},
                incomplete_groups=["G" + str(i) for i in incomplete],
                pending=[_pending(item, steps) for item in result["pending"]],
                execution_authorized=False, signoff_granted=False)
