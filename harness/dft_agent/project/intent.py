"""Normalize a schema 2 project and its schema 1 test intent for offline planning.

The profile's root is the project directory. The model's root is the top
instance path. Keep the project-specific fields on each record for consumers
that understand the relevant test method, tool or assembly.
"""

from copy import deepcopy
from pathlib import Path

from dft_agent.project.observations import registered_link
from dft_agent.project.profiles import local

INPUTS = ("rtl", "synthesized", "scanned", "post_layout")
MANUFACTURE = ("wafer", "bare_die", "partial", "full")


def _index(records, group, key="id"):
    """Keep manifest order while checking identities before resolving references."""
    if not isinstance(records, list):
        raise ValueError(f"{group} must be an array")
    index = {}
    for row in records:
        ident = row.get(key) if isinstance(row, dict) else None
        if not isinstance(ident, str) or not ident.strip():
            raise ValueError(f"invalid {group} {key}")
        if ident in index:
            raise ValueError(f"duplicate {group} {key}: {ident}")
        index[ident] = row
    return index


def _check_hierarchy(root, instances):
    if root is not None and (not isinstance(root, str) or "/" in root or root in (".", "..")):
        raise ValueError(f"invalid top instance path: {root}")
    for path in instances:
        if any(part in ("", ".", "..") for part in path.split("/")):
            raise ValueError(f"invalid instance path: {path}")
        parent = path.rpartition("/")[0]
        if parent and parent not in instances:
            raise ValueError(f"unknown parent instance: {parent}")
        if root and path.split("/")[0] != root:
            raise ValueError(f"instance outside top: {path}")


def _names(row, key):
    names = row.get(key, [])
    if (not isinstance(names, list)
            or not all(isinstance(name, str) and name.strip() for name in names)
            or len(names) != len(set(names))):
        raise ValueError(f"invalid or duplicate {key}")
    return names


def _references(row, targets):
    for field, allowed in targets.items():
        value = row.get(field)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or value not in allowed:
            raise ValueError(f"unknown {field}: {value}")


def normalize(base: Path, data: dict, intent: dict) -> dict:
    """Return a detached model. Missing inputs block planning, broken references are errors."""
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 2:
        raise ValueError("expected project schema 2")
    model = deepcopy(data)
    model.pop("_project_model", None)
    if intent:
        # Keep the original project scope outside the execution intent.
        model["_project_model"] = normalize(base, data, {})
    # {} selects the built-in intent. Explicit requests must never expand scope
    # by inheriting any default goal that the engineer did not request.
    request = deepcopy(intent) if intent else model.get("intent", {})
    if not isinstance(intent, dict) or not isinstance(request, dict):
        raise ValueError("expected intent object")
    if request and (type(request.get("schema")) is not int or request["schema"] != 1):
        raise ValueError("expected intent schema 1")
    model["intent"] = request
    model["root"] = model.get("top")
    model["goals"] = request.get("goals", [])
    for field, choices in (("input", INPUTS), ("manufacture", MANUFACTURE)):
        value = request.get(field, model.get(field))
        if value is not None and value not in choices:
            raise ValueError(f"invalid {field}: {value}")
        model[field] = value

    missing = model["missing"] = []
    owners = model.get("owners", {})
    if not isinstance(owners, dict):
        raise ValueError("owners must be an object")

    def require(row, field, prefix="", reason=None):
        if reason or row.get(field) in (None, "", [], {}):
            name = prefix + field
            owner = row.get("owner") or owners.get(name) or owners.get(field) or "unassigned"
            missing.append(dict(field=name, owner=owner, reason=reason or "required input is missing"))

    required = ("name", "top", "definitions", "instances", "input", "manufacture", "goals")
    for field in dict.fromkeys((*required, *_names(model, "required"))):
        require(model, field)
    for field in _names(request, "required"):
        require(request if field in request else model, field)

    definitions = _index(model.setdefault("definitions", []), "definitions")
    instances = _index(model.setdefault("instances", []), "instances", "path")
    _check_hierarchy(model["root"], instances)
    capabilities = model["capabilities"] = _names(model, "capabilities")
    assembly = model.setdefault("assembly", None)
    if assembly is not None:
        if not isinstance(assembly, dict):
            raise ValueError("expected assembly object")
        require(assembly, "id", "assembly.")
    links = _index((assembly or {}).get("links", []), "links")
    sources = _index(model.setdefault("sources", []), "sources")
    scripts = _index(model.setdefault("scripts", []), "scripts")
    paths = _index(model.setdefault("paths", []), "paths")
    goals = _index(model["goals"], "goals")

    for group, rows in (("definitions", definitions), ("sources", sources)):
        for ident, row in rows.items():
            require(row, "version", f"{group}.{ident}.")
    for path, row in instances.items():
        require(row, "definition", f"instances.{path}.")
    for ident, link in links.items():
        for field in ("from_instance", "from", "to_instance", "to"):
            require(link, field, f"links.{ident}.")
    for ident, script in scripts.items():
        prefix = f"scripts.{ident}."
        require(script, "tool", prefix)
        require(script, "path", prefix)
        if script.get("path"):
            src = local(base.resolve(), script["path"])
            if not src.is_file() or not src.stat().st_size:
                require(script, "path", prefix, f"missing or empty script {script['path']}")
    targets = dict(definition=definitions, instance=instances, from_instance=instances,
                   to_instance=instances, source=sources, capability=capabilities, link=links)
    if assembly is not None:
        _references(assembly, targets)
    for rows in (definitions, instances, links, scripts, paths):
        for row in rows.values():
            _references(row, targets)
    if links:
        assembly["links"] = [registered_link(row, assembly, sources) for row in links.values()]
    for ident, goal in goals.items():
        _references(goal, dict(targets, path=paths, script=scripts))
        if not any(goal.get(k) for k in ("instance", "link", "path", "definition")):
            require(goal, "instance", f"goals.{ident}.", "missing test target")
        for field in _names(goal, "required"):
            require(goal, field, f"goals.{ident}.")
    return model
