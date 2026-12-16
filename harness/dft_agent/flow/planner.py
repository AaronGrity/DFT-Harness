"""Offline goal expansion. A planned stage is neither authorized nor verified.

Schema 2 'stages' bind metadata and additional prerequisites by generated id.
A custom goal selects a declared terminal 'stage'. Other goals use their id
as a prefix. Capabilities on a goal select a subset of the instance defaults.
"""

import hashlib
import json
from copy import deepcopy

from dft_agent.flow.contracts import validate_review
from dft_agent.project.access import trace
from dft_agent.project.handoff import matches
from dft_agent.project.intent import INPUTS
from dft_agent.project.observations import scoped_links
from dft_agent.project.profiles import ordered
from dft_agent.project.scope import attach

_FEATURES = ("scan", "edt", "occ", "mbist", "repair", "boundary_scan", "ijtag", "ssn")
_MODES = ("scan_mode", "atpg_mode", "fault_model")
_SCOPE = (*_MODES, "configuration", "variant", "design_id", "view", "instance",
          "definition", "path", "group", "link", "input", "manufacture", "version")


class _Graph:
    def __init__(self, model):
        self.rows = {}
        self.variants = {}
        self.blockers = {}
        self.bindings = {}
        for binding in model.get("stages", []):
            sid = binding["id"]
            if not sid or sid in self.bindings:
                raise ValueError("invalid or duplicate stage: " + sid)
            self.bindings[sid] = binding

    def block(self, sid, reasons):
        if reasons:
            self.blockers[sid] = list(dict.fromkeys(self.blockers.get(sid, []) + reasons))

    def add(self, sid, task, scope, needs, goal):
        row = dict(scope, task=task, needs=needs)
        variants = self.variants.setdefault(sid, [])
        for existing in variants:
            if self.rows[existing] == row:
                return existing
        if sid in self.rows:
            sid += "." + goal["id"]
        if sid in self.rows and self.rows[sid] != row:
            raise ValueError("conflicting stage: " + sid)
        variants.append(sid)
        self.rows[sid] = row
        return sid

    def finish(self, terminals):
        # Freeze generated edges before adding project edges. A binding cannot
        # remove a prerequisite or change a stage's test scope.
        stages = []
        for sid in dict.fromkeys([*self.rows, *self.bindings]):
            row = self.rows.get(sid, {})
            binding = self.bindings.get(sid, {})
            for key in (row.keys() & binding.keys()) - {"needs"}:
                if binding[key] != row[key]:
                    raise ValueError(f"conflicting {key} for {sid}")
            needs = list(dict.fromkeys(row.get("needs", []) + binding.get("needs", [])))
            stage = {**binding, **row, "id": sid, "needs": needs}
            # Keep inherited modes in the stage identity and handoff fingerprint.
            # A mode explicitly repeated in the binding is also a log gate.
            if "task" in row:
                stage["inherited_modes"] = [key for key in _MODES if key in row and key not in binding]
            stages.append(stage)
        selected = {}
        for terminal in terminals:
            for stage in ordered(dict(stages=stages), terminal):
                selected[stage["id"]] = stage
        return list(selected.values())


def _entry(graph, goal, scope, features, prefix=None, prerequisites=()):
    """Return the last delivery needed for a logic or insertion goal."""
    verification_prefix = "core." if prefix == "core" else ""
    prefix = prefix or goal["id"]
    entry = scope.get("input")
    needs = list(prerequisites)

    def step(name, task):
        sid = graph.add(name, task, scope, needs[:], goal)
        if not needs:
            graph.block(sid, [k for k in scope.get("required_capabilities", [])
                              if k not in features])
        needs[:] = [sid]

    if entry == "rtl":
        for feature in features:
            if feature != "scan":
                step(prefix + "." + feature, feature)
        step(prefix + ".synthesis", "synthesis")
    if entry in ("rtl", "synthesized"):
        for feature in features:
            if entry == "synthesized" or feature == "scan":
                step(prefix + "." + feature, feature)
    if entry in ("scanned", "post_layout") or goal["kind"] == "logic" or not needs:
        check = "layout.verify" if entry == "post_layout" else "gate.verify"
        step(verification_prefix + check, "verify")
    if entry not in INPUTS:
        graph.block(needs[-1], ["input"])
    return needs[-1]


def expand(model: dict, observations: dict) -> dict:
    """Compute the requested closure only. Blockers are keyed by stage or project."""
    if model.get("schema") != 2:
        target = model.get("target")
        stages = deepcopy(ordered(model, target))
        goals = [dict(id=s["id"], stage=s["id"]) for s in stages if not target or s["id"] == target]
        return dict(schema=1, stages=stages, goals=goals, blockers={}, excluded={})

    graph = _Graph(model)
    if model.get("flow_draft"):
        # A review is already expanded. Preserve its edges and local gaps exactly.
        # Legacy inputs may have no manufacturing stage. Keep that as a project
        # fact in missing_inputs, not an invented prerequisite on every node.
        if model.get("inventory") or model.get("_project_model") or model.get("scripts"):
            raise ValueError("review-only flow does not accept inventory, scripts or intent overrides")
        validate_review(model)
        for binding in graph.bindings.values():
            graph.block(binding["id"], binding["flow"]["missing"])
        return deepcopy(dict(schema=1,stages=ordered(model),goals=model["goals"],
                             blockers=graph.blockers,excluded={}))
    instances = {i["path"]: i for i in model["instances"]}
    definitions = {d["id"]: d for d in model["definitions"]}
    routes = {r["id"]: r for r in model["paths"]}
    assembly = model["assembly"] or {}
    root = instances.get(model["root"], {})
    passive = bool(assembly) and not root.get("active")
    missing = [m["field"] for m in model["missing"]]
    graph.block("project", [k for k in missing if not k.startswith("goals.")])
    goals, excluded, comparisons = [], {}, {}
    for goal in deepcopy(model["goals"]):
        gid, kind = goal["id"], goal.get("kind")
        instance = instances.get(goal.get("instance"), {})
        definition = instance.get("definition") or goal.get("definition")
        entry = instance.get("input", model["input"])
        available = instance.get("capabilities", model["capabilities"])
        defaults = [k for k in available if k in _FEATURES] if kind in ("logic", "retarget") else []
        requested = goal.get("capabilities", defaults)
        if kind in _FEATURES:
            requested = [kind]
        wiring = instance.get("wiring_only") or (
            passive and goal.get("instance") == model["root"])
        if goal.get("applicable") is False or (wiring and kind in (*_FEATURES, "logic")):
            excluded[gid] = "not applicable" if goal.get("applicable") is False else "wiring only"
            continue
        scope = dict(input=entry, manufacture=model["manufacture"], definition=definition,
                     version=definitions.get(definition, {}).get("version"))
        if assembly:
            scope["configuration"] = assembly.get("id")
        problems = [k for k in scope if k in goal and goal[k] != scope[k]]
        scope.update({k: goal[k] for k in _SCOPE if k in goal and k not in scope})
        if entry not in INPUTS:
            problems.append("input")
        problems.extend(k for k in missing if k.startswith(f"goals.{gid}."))
        unavailable = [k for k in requested if k not in available or k not in _FEATURES]
        problems.extend(unavailable)
        features = [k for k in requested if k in available and k in _FEATURES]
        needs = []
        if kind == "logic" or kind in _FEATURES:
            scope["capabilities"] = features
            scope["required_capabilities"] = requested
            needs.append(_entry(graph, goal, scope, features))
        if kind == "custom":
            sid = terminal = goal["stage"]
            if sid not in graph.bindings:
                raise ValueError("unknown stage: " + sid)
            if sid in graph.rows and graph.rows[sid] != scope:
                raise ValueError("conflicting scope: " + sid)
            graph.rows[sid] = scope
        elif kind in _FEATURES:
            sid = terminal = needs[-1]
        elif kind in ("logic", "retarget", "interconnect"):
            modes = [k for k in _MODES if not goal.get(k)]
            problems.extend(modes)
            access = goal["access"] = trace(model, goal, observations)
            if "link_comparison" in access:
                comparisons[gid] = access.pop("link_comparison")
            if not access["reachable"]:
                problems.extend(access["missing"] or ["access"])
            route = routes.get(goal.get("path"), {})
            if route.get("method") == "ssn":
                if "ssn" not in available:
                    problems.append("ssn")
                else:
                    continuity = graph.add("ssn.continuity", "continuity", scope, needs, goal)
                    graph.block(continuity, access["missing"])
                    needs = [continuity]
            if kind == "retarget":
                # Patterns belong to the definition. Access evidence belongs
                # only to the consuming instance.
                core = {k: v for k, v in scope.items() if k not in ("instance", "path")}
                core["capabilities"] = features
                core["required_capabilities"] = requested
                delivery = []
                if entry in ("rtl", "synthesized", "post_layout"):
                    delivery.append(_entry(graph, dict(goal, kind="logic"), core, features, "core"))
                patterns = graph.add("core.patterns", "patterns", core, delivery, goal)
                graph.block(patterns, modes + unavailable)
                parent = patterns
                if not passive:
                    top = {k: scope[k] for k in (*_MODES, "manufacture", "configuration") if k in scope}
                    top.update(instance=model["root"], definition=root.get("definition"),
                               input=root.get("input", model["input"]),
                               capabilities=root.get("capabilities", model["capabilities"]))
                    top["version"] = definitions.get(top["definition"], {}).get("version")
                    top_needs = [patterns]
                    if top["input"] != "scanned":
                        selected = [k for k in top["capabilities"] if k in _FEATURES]
                        top_needs.append(_entry(graph, dict(goal, kind="logic"), top,
                                                selected, "top", [patterns]))
                    parent = graph.add("top.atpg", "residual_atpg", top, top_needs, goal)
                leaf = goal.get("instance", gid).split("/")[-1]
                terminal = sid = graph.add("retarget." + leaf, kind, scope, [parent, *needs], goal)
            else:
                suffix = ".generate" if kind == "interconnect" else ".atpg"
                sid = graph.add(gid + suffix, kind, scope, needs, goal)
                terminal = graph.add(gid + ".sim", "simulation", scope, [sid], goal)
        else:
            raise ValueError(f"unknown goal kind: {kind}")
        graph.block(sid, problems)
        goals.append(dict(goal, stage=terminal))
    stages = graph.finish(g["stage"] for g in goals)
    return deepcopy(dict(schema=1, stages=stages, goals=goals, blockers=graph.blockers,
                         excluded=excluded, link_comparisons=comparisons))


def _fingerprint(stage, model, observations, keys):
    """Bind a record to its producer, its inputs and the transitive DAG."""
    context = dict(project=model.get("name"), stage=stage,
                   needs=[keys[k] for k in stage["needs"]])
    for group, field, key in (("definitions", "id", "definition"),
                              ("instances", "path", "instance"), ("paths", "id", "path")):
        if stage.get(key):
            context[group] = [r for r in model.get(group, []) if r[field] == stage[key]]
    if stage.get("script"):
        context["scripts"] = [s for s in model.get("scripts", [])
                              if stage["script"] in (s["id"], s.get("path"))]
    if stage.get("path"):
        context["state"] = observations.get("paths", {}).get(stage["path"])
        if any(route.get("method") == "ssn" for route in context["paths"]):
            context["ssn_access"] = observations.get("ssn_access")
    if stage.get("link") or stage.get("group"):
        links = (model.get("assembly") or {}).get("links", [])
        context["links"] = [r for r in links if (not stage.get("link") or r["id"] == stage["link"])
                            and (not stage.get("group") or r.get("group") == stage["group"])]
        if model.get("schema") == 2:
            context["comparison"] = scoped_links(model, stage, observations)
    raw = json.dumps(context, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def plan(model: dict, observations: dict, inventory: list[dict]) -> dict:
    """Compute work, including expansion awaiting approval. No grants or passes."""
    result = _plan(model, observations, inventory)
    original = model.get("_project_model") if model.get("schema") == 2 else None
    if original:
        # Script hashes are observed by the caller after normalization.
        original = dict(original, scripts=model["scripts"])
    full = (_plan(dict(original or model, target=None), observations, [])
            if original or model.get("target") else result)
    attach(result, full)
    if model.get("flow_draft"):
        result.update(draft_only=True,run=[],needs_approval=[],executable=False)
    return result


def _plan(model, observations, inventory):
    result = expand(model, observations)
    result["_declared_goals"] = (result["goals"] if model.get("schema") == 2 else
                                 [dict(id=s["id"], stage=s["id"]) for s in result["stages"]])
    target = model.get("target")
    if target:
        result["stages"] = ordered(result, target)
        selected = {s["id"] for s in result["stages"]}
        if "link_comparisons" in result:
            active = {g["id"] for g in result["goals"] if g["stage"] in selected
                      or g["id"] + ".generate" in selected}
            result["link_comparisons"] = {k: v for k, v in result["link_comparisons"].items() if k in active}
        result["goals"] = [g for g in result["goals"] if g["stage"] == target]
        result["blockers"] = {k: v for k, v in result["blockers"].items()
                              if k == "project" or k in selected}
    requested = [target] if target else list(dict.fromkeys(g["stage"] for g in result["goals"]))
    if target and not result["goals"]:
        result["goals"] = [dict(id=target, stage=target)]
    approved = model.get("intent", {}).get("approved_stages", [])
    if not isinstance(approved, list) or not all(isinstance(s, str) and s for s in approved):
        raise ValueError("expected approved_stages array")
    by_stage = {}
    if not isinstance(inventory, list):
        raise ValueError("expected inventory array")
    for record in inventory:
        if not isinstance(record, dict) or not isinstance(record.get("stage"), str):
            raise ValueError("expected inventory stage")
        by_stage.setdefault(record["stage"], []).append(record)
    result.update(executable=False, requested=requested, passed=[], run=[], reuse=[], missing=[],
                  invalidated=[], unverified=[], needs_approval=[], stage_sha256={},
                  synthetic=model.get("synthetic") is True, notice=model.get("notice", ""),
                  missing_inputs=deepcopy(model.get("missing", [])))
    blockers = result["blockers"]
    if observations.get("errors"):
        blockers.setdefault("project", []).extend(observations["errors"])
    if "hierarchy" in observations:
        result["hierarchy"] = deepcopy(observations["hierarchy"])
    keys = result["stage_sha256"]
    for stage in result["stages"]:
        sid = stage["id"]
        keys[sid] = _fingerprint(stage, model, observations, keys)
        blocked = [dep for dep in stage["needs"] if dep in blockers]
        if "project" in blockers and sid != "project":
            blocked.append("project")
        if blocked:
            blockers.setdefault(sid, []).extend("requires " + dep for dep in blocked)
        rows = by_stage.get(sid, [])
        required = stage.get("handoff", {})
        scope = {k: stage[k] for k in _SCOPE if k in stage}
        if not rows:
            result["missing"].append(sid)
        elif (len(rows) != 1 or not isinstance(required, dict)
              or any(required[k] != scope[k] for k in scope.keys() & required.keys())
              or not matches({**scope, **required}, rows[0])
              or rows[0].get("synthetic", False) is not result["synthetic"]
              or rows[0].get("stage_sha256") != keys[sid]):
            result["unverified"].append(sid)
        elif sid not in blockers and all(dep in result["reuse"] for dep in stage["needs"]):
            result["reuse"].append(sid)
            continue
        if rows:
            result["invalidated"].append(sid)
        if sid not in blockers:
            result["run"].append(sid)
            if sid not in requested and sid not in approved:
                result["needs_approval"].append(sid)
    return result
