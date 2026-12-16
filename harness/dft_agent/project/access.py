"""Static access for one normalized goal. Observations v1 contain paths by
id (observed settings), expanded links and optionally engineering.ssn_access.
Graph nodes are instance paths or qualified pins. Direct scan alone permits
an implicit pair of arcs. A link joins its drive and capture pins explicitly.
"""

from collections import deque

from dft_agent.project.observations import scoped_links


def _matches(actual, expected):
    if expected in (None, "", {}, []) or type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(_matches(actual[k], v) for k, v in expected.items())
    return actual == expected


def _walk(edges, start, stop, mode, state, blocked, boxes):
    """Yield one route per arrival mode so a dead return can be retried."""
    queue = deque([(start, mode, [start])])
    seen = set()
    while queue:
        node, mode, path = queue.popleft()
        if (node, mode) in seen:
            continue
        seen.add((node, mode))
        if any(node == name or (node.startswith(name + "/") and node not in pins)
               for name, pins in boxes.items()):
            blocked.add("visibility " + node)
            continue
        if node == stop:
            yield mode, path
            continue
        for edge in edges:
            if edge["from"] != node or edge.get("mode", mode) != mode:
                continue
            unmet = [k for k, v in edge.get("requires", {}).items() if not _matches(state.get(k), v)]
            if unmet:
                blocked.update(unmet)
                continue
            queue.append((edge["to"], edge.get("set_mode", mode), path + [edge["to"]]))


def _roundtrip(route, state, drive, capture, missing, boxes):
    edges = route.get("edges", [])
    if "edges" not in route and route.get("method", "direct") == "direct":
        edges = [{"from": route["entry"], "to": drive}, {"from": capture, "to": route["return"]}]
    blocked = set()
    segment = "forward"
    for mode, forward in _walk(edges, route["entry"], drive, route["mode"], state, blocked, boxes):
        segment = "return"
        for _, back in _walk(edges, capture, route["return"], mode, state, blocked, boxes):
            return {"forward": forward, "return": back}
    missing.update(blocked, [segment])
    return None


def _pdl(route, access, root):
    instance = route["instance"].removeprefix(root + "/")
    mux = route["mux"]
    pdl_mux = route.get("pdl_mux", mux)
    member = any(row["mux"] == mux and instance in row["instances"]
                 for row in access.get("muxes", []))
    return member and any(
        row["procedure"] == route["pdl"]
        and [value for name, value in row["selections"] if name == pdl_mux] == [route["selection"]]
        for row in access.get("continuity", {}).values()
    )


def directed_pairs(direction, endpoints):
    """Keep reachability and the package diagram on the same declared directions."""
    if direction in ("forward", "bidirectional"):
        yield endpoints
    if direction in ("reverse", "bidirectional"):
        yield endpoints[::-1]


def _links(comparison, instances, missing):
    links = comparison["expected"]
    if comparison["state"] != "VERIFIED":
        missing.add("links")
        return []
    pairs = []
    for row in links:
        pins = []
        for side in ("from", "to"):
            name = row[side + "_instance"]
            pin = name + "/" + row[side]
            if instances[name].get("black_box") and row[side] not in instances[name].get("visible", []):
                missing.add(pin)
            pins.append(pin)
        pairs.extend(directed_pairs(row["direction"], pins))
    return pairs


def trace(model: dict, target: dict, observations: dict) -> dict:
    missing, paths, visible = set(), [], []

    interconnect = target.get("kind") == "interconnect" or bool(target.get("link") or target.get("group"))
    comparison = scoped_links(model, target, observations) if interconnect else None

    def result():
        report = dict(schema=1, reachable=bool(paths) and not missing, missing=sorted(missing),
                      visible=visible, paths=paths)
        if comparison is not None:
            report["link_comparison"] = comparison
        return report

    route = next((r for r in model["paths"] if r["id"] == target.get("path")), None)
    instances = {row["path"]: row for row in model["instances"]}
    instance = target.get("instance")
    if not route or instance not in instances or route.get("instance") != instance:
        missing.add("instance" if route else "path")
        return result()
    if (type(observations.get("schema")) is not int or observations.get("schema") != 1 or
            (observations.get("synthetic") and not model.get("synthetic"))):
        missing.add("observations")
        return result()
    state = observations.get("paths", {}).get(route["id"], {})
    if any(not isinstance(route.get(k), str) or not route[k].strip()
           for k in ("entry", "return", "clock", "mode")) or not isinstance(route.get("reset"), dict):
        missing.add("settings")
    if instance in (route.get("entry"), route.get("return")):
        missing.add("endpoint")
    method = route.get("method", "direct")
    required = {"instance", "entry", "return", "clock", "reset", "mode"}
    methods = {"direct": (), "tam": ("mux", "selection", "isolation"),
               "ssn": ("mux", "selection"), "stack": ("position", "dwr", "graybox"),
               "dual_bonding": ("view", "enable"), "scan_capture": ()}
    if method not in methods:
        missing.add("method")
    required.update(methods.get(method, ()))
    if method in ("dual_bonding", "scan_capture") and not target.get("group") and not target.get("link"):
        missing.add("links")
    required.update(route.keys() & {"configuration", "position", "dwr", "graybox", "mux",
                                    "selection", "isolation", "view", "enable", "bypass",
                                    "ptap", "stap", "initialised"})
    reset = route.get("reset")
    if isinstance(reset, dict) and any(
            not name or type(level) is not int or level not in (0, 1) for name, level in reset.items()):
        missing.add("reset")
    if target.get("scan_mode", route.get("mode")) != route.get("mode"):
        missing.add("mode")
    if interconnect or method == "stack" or "configuration" in route or "configuration" in target:
        config = (model.get("assembly") or {}).get("id")
        if config in ("partial", "full") and model["manufacture"] != config:
            missing.add("manufacture")
        if not config or route.get("configuration") != config or target.get("configuration", config) != config:
            missing.add("configuration")
    missing.update(k for k in required if not _matches(state.get(k), route.get(k)))
    if method == "ssn" and not missing:
        if not route.get("pdl") or not _pdl(route, observations.get("ssn_access", {}), model["root"]):
            missing.add("pdl")
    if instances[instance].get("black_box"):
        visible.extend(instances[instance].get("visible", []))
        missing.add("internal")
    if missing:
        return result()

    if interconnect:
        pairs = _links(comparison, instances, missing)
        if method == "dual_bonding":
            if state["view"] != "all_ports" or state["enable"] is not True:
                missing.add("all_ports/enable")
        elif method != "scan_capture":
            missing.add("method")
        evidence = state.get("capture" if method == "scan_capture" else "visible", [])
        if missing:
            return result()
    else:
        pairs = [(instance, instance)]
        evidence = [instance]
    boxes = {name: {name + "/" + pin for pin in row.get("visible", [])}
             for name, row in instances.items() if row.get("black_box")}
    for drive, capture in pairs:
        if not isinstance(evidence, list) or drive not in evidence or capture not in evidence:
            missing.add(f"visibility {drive} -> {capture}")
            continue
        path = _roundtrip(route, state, drive, capture, missing, boxes)
        if path:
            paths.append(path)
            visible.extend(pin for pin in (drive, capture) if pin not in visible)
    return result()
