"""Resolve the requested DFT plan and its observations, with no export or grant."""

import json
from copy import deepcopy

from dft_agent.core.resources import digest
from dft_agent.flow.contracts import validate_binding
from dft_agent.flow.planner import plan
from dft_agent.project.intent import normalize
from dft_agent.project.observations import load_profile
from dft_agent.project.profiles import local


def _planned(base, data, stage=None, intent_file=None):
    """Return the plan and the validated observations used to produce it together."""
    data = deepcopy(data)

    intent = json.loads(intent_file.read_text(encoding="utf-8")) if intent_file else {}
    if intent_file and (
        not isinstance(intent, dict) or type(intent.get("schema")) is not int or intent["schema"] != 1
    ):
        raise ValueError("expected intent schema 1")
    observations = dict(schema=1, paths={}, links=[])
    if data.get("schema") == 2:
        if "flow_binding" in data:
            validate_binding(base, data)
            if intent and (
                intent.get("goals") != data["intent"]["goals"]
                or set(intent) - {"schema", "goals", "approved_stages", "target"}
            ):
                raise ValueError("keep the bound goals, stages and design scope")
        model = normalize(base, data, intent)
        if not intent_file:
            model["intent"].pop("approved_stages", None)
        for script in model["scripts"]:
            if script.get("path"):
                path = local(base, script["path"])
                if path.is_file():
                    script["observed_sha256"] = digest(path)
        observations = load_profile(base, model)
    else:
        if set(intent) - {"schema", "target", "approved_stages"}:
            raise ValueError("legacy intent expects target and approved_stages")
        model = dict(data, intent=intent)
        for row in model["stages"]:
            path = local(base, row["script"])
            row["observed_sha256"] = digest(path)
    target = model["intent"].get("target")
    if target is not None and (
        not isinstance(target, str) or not target or stage is not None and stage != target
    ):
        raise ValueError("invalid or conflicting intent target")
    model["target"] = stage if stage is not None else target
    if model["target"] == "":
        raise ValueError("empty stage")
    result = plan(model, observations, model.get("inventory", []))
    result.update(project=data.get("name"), root=str(base), target=model["target"])
    if "flow_binding" in data:
        result["flow_binding"] = data["flow_binding"]
    return result, observations


def plan_view(base, data, stage=None, *, intent_file=None):
    """Compute only the requested executable closure, without writing it."""
    return _planned(base, data, stage, intent_file)[0]


def project_details(base, data):
    """Read all declared obligations for displays and handoff. Never change executable scope."""
    requested, observations = _planned(base, data)
    if requested["target"] is None:
        return requested, requested["requested"], observations
    expanded = dict(data, intent={k: v for k, v in data["intent"].items() if k != "target"})
    full, observations = _planned(base, expanded)
    if requested["project_scope"]["sha256"] != full["project_scope"]["sha256"]:
        raise ValueError("project changed while resolving the requested scope")
    return full, requested["requested"], observations


def project_view(base, data):
    return project_details(base, data)[:2]


def review_view(base, data):
    """Share the same review scope across local and restricted host queries."""
    if data.get("schema") == 2:
        return plan_view(base, data)
    from dft_agent.project.engineering import review

    return review(base, data)
