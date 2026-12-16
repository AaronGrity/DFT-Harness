"""Resolve topology, stage scope and project observations."""

import re

from dft_agent.inspection.facts import add_fact
from dft_agent.project.access import directed_pairs


def _route(s):
    task = s.get("task") or s["id"].split(".")[-1]
    if s.get("flow"):
        features = s["flow"].get("features", [])
        if task in ("logic", "access"):
            for k in ("ssn", "edt", "occ", "repair", "mbist", "boundary_scan", "ijtag"):
                if k in features:
                    return {"boundary_scan": "boundary", "repair": "mbist"}.get(k, k)
        guides = {
            "rtl_drc": "drc",
            "verify": "scan",
            "layout": "timing",
            "access_sim": "simulation",
            "repair": "mbist",
            "model": "atpg",
            "assembly": "interconnect",
            "signoff": "handoff",
            "handoff": "handoff",
            "continuity": "ssn",
            "hierarchy": "builder",
            "reference": "survey",
            "icl_verify": "ijtag",
            "writeback": "handoff",
            "retarget_sim": "simulation",
            "boundary_scan": "boundary",
        }
        if task in guides:
            return guides[task]
    if task in ("retarget", "interconnect", "scan", "mbist", "access", "edt", "occ"):
        return task
    if task in ("atpg", "patterns", "logic", "stuck", "transition", "residual_atpg") or s.get("patterns"):
        return "atpg"
    if task in ("sim", "simulation", "verify") or s.get("tool") == "questa":
        return "simulation"
    if task in ("synthesis", "dc"):
        return "synthesis"
    if task in ("icl", "ijtag"):
        return "ijtag"
    if task == "insert":
        return "scan"
    return "survey"


def _kind(profile, d):
    if profile == "ssn":
        return "ssn"
    if profile == "stack":
        return "stack"
    kind = (d.get("assembly") or {}).get("kind")
    if kind in ("2.5D", "chiplet"):
        return "chiplet"
    if kind in ("3D", "stack"):
        return "stack"
    if kind == "hybrid":
        return "hybrid"
    caps = d.get("capabilities", [])
    if "tam" in caps:
        return "tam"
    if "ssn" in caps:
        return "ssn"
    if d.get("schema") == 2 and not (d.get("intent") or {}).get("goals"):
        return "project"
    return "flat" if len(d.get("instances", [])) == 1 else "project"


def _topology(scene, d):
    instances = d.get("instances", {})
    if isinstance(instances, dict):
        definitions = dict(instances)
    else:
        definitions = {i["path"]: i.get("definition") or "定义待确认" for i in instances}
    if not definitions:
        definitions = {s["object"]: s["object"] for s in scene["stages"]}
    paths = d.get("paths", []) if isinstance(d.get("paths"), list) else []
    for identifier, definition in definitions.items():
        links = [p for p in paths if p.get("instance") == identifier]
        controls = [
            {
                k: v
                for k, v in p.items()
                if k in ("id", "selection", "entry", "return", "clock", "mode", "method")
                and isinstance(v, (str, int))
            }
            for p in links
        ]
        routes = list(
            dict.fromkeys(
                s["route"]
                for s in scene["stages"]
                if s["object"] == definition or s["instance"] == identifier
            )
        )
        scene["nodes"].append(
            dict(
                id=identifier,
                label=identifier.split("/")[-1],
                definition=definition,
                controls=controls,
                routes=routes or scene["focus"][:1],
            )
        )

    def edge(a, b, label, kind):
        if a in definitions and b in definitions and a != b:
            scene["edges"].append(dict(source=a, target=b, label=label, kind=kind))

    for link in (d.get("assembly") or {}).get("links", []):
        endpoints = (link.get("from_instance"), link.get("to_instance"))
        for start, end in directed_pairs(link.get("direction"), endpoints):
            edge(start, end, link.get("id", ""), "interconnect")
    for link in d.get("links", []):
        if d.get("flow_draft"):
            edge(link.get("parent"), link.get("child"), link.get("label", ""), "interconnect")
        else:
            edge(link.get("parent"), link.get("child"), "TAP / SSN" if "nets" in link else "", "access")
    if scene["kind"] == "hybrid":

        def endpoint(k):
            return max((x for x in definitions if k == x or k.startswith(x + "/")), key=len, default=None)

        for path in paths:
            for e in path.get("edges", []):
                edge(endpoint(e["from"]), endpoint(e["to"]), path["id"], "access")


_CAUSES = frozenset(
    (
        "access path selection settings configuration scan_mode atpg_mode fault_model mode instance "
        "enable entry return endpoint observations reset clock mux method isolation pdl links visibility input "
        "manufacture goals definitions instances top position dwr capture all_ports/enable scan ssn edt mbist occ ijtag internal"
    ).split()
)


def _causes(issues):
    # Planner diagnostics can include operating-system paths and free-form text.
    # Only controlled field names may enter the snapshot or model-facing view.
    return "、".join(
        dict.fromkeys(
            x if x in _CAUSES else "前置阶段未满足" if x.startswith("requires ") else "工程输入待核对"
            for x in issues[:8]
        )
    )


def _selection(value):
    return type(value) in (int, str) and bool(re.fullmatch("[a-zA-Z0-9_'+.-]{1,64}", str(value)))


def add_project(scene, p, d, profile, observations):
    scene.update(
        kind=_kind(profile, d),
        origin="synthetic" if p["synthetic"] else "profile",
        capabilities=list(d.get("capabilities", [])),
        project_scope_sha256=p["project_scope"]["sha256"],
    )
    scene["sources"].append("project")
    if p.get("draft_only"):
        scene["flow_draft"] = True
        scene["flow_origin"] = d["flow_draft"]["origin"]
    if d.get("schema") == 2 and (d.get("intent") or {}).get("target"):
        scene["requested_target"] = d["intent"]["target"]
    focus = {
        "tam": ["access", "retarget"],
        "ssn": ["ssn", "retarget"],
        "chiplet": ["interconnect", "access"],
        "flat": ["scan", "atpg"],
        "hybrid": ["retarget", "access"],
        "stack": ["access", "retarget"],
    }
    scene["focus"] = focus.get(scene["kind"], ["survey"])
    scene["counts"]["total"] = len(p["full_flow"])
    for s in p["stages"]:
        sid = s["id"]
        blocked = p["blockers"].get(sid, [])
        scene["stages"].append(
            dict(
                id=sid,
                object=s.get("design") or s.get("definition") or scene["project_id"],
                instance=s.get("instance"),
                state="BLOCKED" if blocked else "PLANNED",
                needs=s["needs"],
                route=_route(s),
                attempt=None,
                **({"flow": s["flow"]} if p.get("draft_only") else {}),
            )
        )
    _topology(scene, d)
    missing_fields = {item["field"] for item in p["missing_inputs"]}
    for sid, issues in p["blockers"].items():
        # Missing fields already have their own fact. Preserve all independent project issues.
        if sid == "project" and missing_fields:
            issues = [issue for issue in issues if issue not in missing_fields]
            if not issues:
                continue
        causes = _causes(issues)
        s = next((s for s in p["stages"] if s["id"] == sid), {})
        hint = None
        route = (
            "access"
            if any(k in causes.lower() for k in ("select", "path", "isolation", "access"))
            else "survey"
        )
        if s.get("flow"):
            route = _route(s)
        detail = f"{sid} 缺少或不匹配的条件为 {causes}。"
        ref = "plan.blockers." + sid
        if "selection" in causes:
            name = s.get("path")
            spec = next((x for x in d.get("paths", []) if x.get("id") == name), {})
            obs = observations["paths"].get(name, {})
            if _selection(obs.get("selection")) and _selection(spec.get("selection")) and _selection(name):
                if observations.get("access_sha256"):
                    ref += " access#" + observations["access_sha256"][:16]
                detail += f" 路径 {name} 期望选择 {spec['selection']}，观察到 {obs['selection']}。"
                hint = f"先在路径 {name} 核对选择寄存器更新。期望 {spec['selection']}，观察到 {obs['selection']}。"
        add_fact(
            scene,
            "访问条件不符" if route == "access" else "计划阻断",
            detail,
            list(dict.fromkeys([route, "builder" if s.get("flow") else "retarget"])),
            ref,
            95,
            "blocker",
            stage=s.get("id"),
            hint=hint,
        )
    if p["missing_inputs"]:
        # Never relay free-form fields or source paths in the model-facing explanation.
        labels = {
            "top": "顶层（top）",
            "input": "设计输入阶段（input）",
            "manufacture": "制造阶段（manufacture）",
            "goals": "测试目标（intent.goals）",
            "instances": "实例（instances）",
            "definitions": "设计定义（definitions）",
        }
        missing = [label for k, label in labels.items() if k in missing_fields]
        if any(k.startswith("definitions.") and k.endswith(".version") for k in missing_fields):
            missing.append("设计版本（definitions[].version）")
        summary = "、".join(missing)
        add_fact(
            scene,
            "缺少工程输入",
            f"{len(p['missing_inputs'])} 处待确认。"
            + (f"请核对{summary}。" if summary else "请补齐目标、输入和责任人。"),
            ["survey"],
            "plan.missing_inputs",
            96 if not p["stages"] else 86,
            "blocker",
        )
    for goal in p["goals"]:
        if "access" in goal and goal["access"].get("reachable"):
            kind = (
                "interconnect"
                if goal.get("kind") == "interconnect"
                else "retarget"
                if goal.get("kind") == "retarget"
                else "atpg"
            )
            add_fact(
                scene,
                "静态路径可达",
                f"{goal.get('instance', goal['id'])} 的 {goal.get('path', goal['id'])} "
                "在当前声明下可达，尚需实际激励与响应记录。",
                [kind, "access"],
                "plan.goals." + goal["id"],
                9 if kind in scene["focus"] else 4,
                stage=goal["stage"],
                instances=[goal["instance"]] if goal.get("instance") else [],
            )
    if not scene["facts"]:
        add_fact(
            scene,
            "等待运行证据",
            "配置可用于规划。尚未纳入本次原生运行结果。",
            scene["focus"],
            "plan.stages",
            3,
            "unknown",
        )
