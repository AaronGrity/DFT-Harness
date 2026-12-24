"""Bridge new designs and existing Harness plans into a single, non-runnable review."""

import re
from copy import deepcopy

from dft_agent.core.errors import require
from dft_agent.core.files import read, read_json
from dft_agent.flow.contracts import safe_label
from dft_agent.flow.files import verify
from dft_agent.flow.graph import WORK, closure, derive, design_units, propagate
from dft_agent.flow.inventory import inputs, source_status
from dft_agent.flow.planning import plan_view
from dft_agent.flow.spec import FEATURES, propose
from dft_agent.flow.tcl import emit
from dft_agent.project.profiles import ID


def _record(name, origin, architecture, stages, inventory, target, synthetic=False):
    require(stages, "没有可搭建的阶段，请明确测试目标")
    blockers = {}
    for i, row in enumerate(stages, 1):
        sid = row["id"]
        require(ID.fullmatch(sid), "需要简单且唯一的阶段 ID")
        row["directory"] = f"scripts/{i:02d}_{sid}"
        if row["missing"] or row["blocked_by"]:
            blockers[sid] = row["missing"] + ["requires " + x for x in row["blocked_by"]]
            row["status"] = "blocked"
        else:
            row["status"] = "reference" if row.get("reference") else "review"
    return dict(
        schema=1,
        name=name,
        origin=origin,
        target=target,
        architecture=architecture,
        synthetic=synthetic,
        inputs=inventory,
        stages=stages,
        blockers=blockers,
        signoff_granted=False,
        executable=False,
        execution_authorized=False,
    )


def compile_design(root, requirements, brief="", target=None, *, discovery=None):
    spec, arch = propose(requirements, brief)
    name = spec.get("project") or spec.get("top") or "UNBOUND"
    rows = closure(derive(spec, arch), target)
    inventory = inputs(root, spec, design_units(spec), rows)
    if discovery is not None:
        selected = discovery["unit"] or spec.get("top") or "UNBOUND"
        entry = next((s for s in rows if s["design"] == selected and s["task"] == "rtl_drc"), None)
        require(entry, "选定阶段未使用本次盘点的设计，请核对 --unit 与 --stage")
        entry["missing"].extend("discovery." + item["code"] for item in discovery["issues"])
        known = {item["path"]: item for item in inventory}
        for item in discovery["sources"]:
            require(known.setdefault(item["path"], item) == item, "盘点期间源文件发生变化，请重新盘点")
        inventory = [known[k] for k in sorted(known)]
    doc = _record(name, "requirements", arch, propagate(rows), inventory, target)
    if discovery is not None:
        doc["discovery"] = discovery
    scripts = {}
    for row in rows:
        draft = emit(row, spec)
        if draft:
            file, text = draft
            path = row["directory"] + "/" + file
            row["script"] = path
            if row["status"] != "blocked":
                row["status"] = "draft"
            scripts[path] = text
    return doc, spec, scripts


def _reference_task(row, prior):
    """Interpret a declared task first. Old profiles may only supply an ID and checks."""
    parts = row["id"].split(".")
    task = row.get("task")
    sims = row.get("sims") not in (None, 0, "0", "")
    if task == "verify":
        if sims:
            return "retarget_sim" if any(prior.get(k) == "retarget" for k in row["needs"]) else "simulation"
        return "layout" if row.get("input") == "post_layout" else "verify"
    if task == "logic" and parts[-1] == "atpg":
        # Schema 2 goal expansion uses "logic" for the ATPG step, not RTL insertion.
        return "patterns"
    if not task:
        task = parts[-1]
        if "retarget" in parts[:-1]:
            if task == "sim" or row.get("tool") == "questa":
                return "retarget_sim"
            if task in ("atpg", "stuck", "transition") or row.get("patterns"):
                return "retarget"
        if task == "icl" and sims:
            return "icl_verify"
    task = {
        "atpg": "patterns",
        "stuck": "patterns",
        "transition": "patterns",
        "sim": "simulation",
        "dc": "synthesis",
        "bscan": "boundary_scan",
    }.get(task, task)
    return task if task in WORK else "reference"


def import_design(base, data, target=None, profile=None):
    """Retain the original closure, file identities and source blockers. No Tcl copying."""

    require(not data.get("flow_draft"), "已有搭建目录请执行 flow check，编辑设计需求后从 --spec 重新生成")
    plan = plan_view(base, data, target)
    require(len(plan["stages"]) <= 1500, "单次导入最多 1500 个阶段")
    name = safe_label(plan["project"])
    rows, files, prior = [], {}, {}
    for source in plan["stages"]:
        sid = source["id"]
        issues = []
        for key in ("project", sid):
            issues.extend(
                "source." + x if isinstance(x, str) and re.fullmatch(r"[\w.-]{1,80}", x) else "source.review"
                for x in plan["blockers"].get(key, [])
                if not x.startswith("requires ")
            )
        task = prior[sid] = _reference_task(source, prior)
        title, deliveries, verify = WORK.get(
            task, ("原工程阶段", "原工程声明的交付物", "按原始脚本和验收条件复核。")
        )
        row = dict(
            id=sid,
            task=task,
            title=title,
            design=safe_label(source.get("design") or source.get("definition") or name),
            needs=source["needs"],
            missing=issues,
            deliverables=deliveries,
            verify=verify,
        )
        for key in ("instance", "mode", "scan_mode", "atpg_mode", "fault_model", "design_id", "view"):
            if source.get(key):
                row[key] = safe_label(source[key])
        if source.get("script"):
            file = source["script"]
            info = source_status(base, file)
            require(
                info.get("status") == "present"
                and source.get("observed_sha256", info["sha256"]) == info["sha256"],
                "原脚本缺失、为空或在读取时变化",
            )
            files[file] = info
            row["reference"] = dict(
                path=file, sha256=info["sha256"], tool=safe_label(source.get("tool") or "unbound")
            )
        else:
            row["missing"].append("source.script")
        rows.append(row)
    assembly = data.get("assembly") or {}
    kind = safe_label(
        {"stack": "3d", "ssn": "hierarchical"}.get(profile, assembly.get("kind", "profile").lower())
    )
    arch = dict(
        topology=kind,
        features=[k for k in data.get("capabilities", []) if k in FEATURES],
        implied=[],
        risks={},
        decisions=[],
        assumptions=["只引用原流程及脚本，未复制设计内容或授予执行权限。"],
        counts=dict(instances=len(data.get("instances", []))),
        metrics={},
        missing=["source.review"] if plan["missing_inputs"] else [],
    )
    doc = _record(
        name,
        "profile",
        arch,
        propagate(rows),
        [files[k] for k in sorted(files)],
        plan["target"],
        plan["synthetic"],
    )
    doc["source_scope_sha256"] = plan["project_scope"]["sha256"]
    return doc, dict(schema=1, origin="profile", name=name, target=plan["target"]), {}


def _structure(spec, source):
    """Only copy hierarchy and edges needed for local navigation, never raw observations."""
    if source is None:
        name = spec.get("top") or "UNBOUND"
        instances = [dict(path=name, definition=name)]
        defs = [dict(id=name, version=spec.get("version"))]
        for b in spec.get("blocks", []):
            defs.append(dict(id=b["name"], version=b.get("version")))
            instances.extend(dict(path=name + "/" + i, definition=b["name"]) for i in b["instances"])
        edges = [
            dict(parent=name + "/" + link["from"], child=name + "/" + link["to"], label=link["id"])
            for link in spec.get("links", [])
        ]
        return name, defs, instances, edges
    if source.get("schema") == 2:
        name = safe_label(source["top"])
        defs = [dict(id=safe_label(d["id"]), version=d.get("version")) for d in source["definitions"]]
        instances = [
            dict(path=safe_label(i["path"]), definition=safe_label(i["definition"]))
            for i in source["instances"]
        ]
        edges = [
            dict(
                parent=safe_label(e["from_instance"]),
                child=safe_label(e["to_instance"]),
                label=safe_label(e["id"]),
            )
            for e in (source.get("assembly") or {}).get("links", [])
        ]
        return name, defs, instances, edges
    name = safe_label(source["name"])
    definitions = [name]
    instances = [dict(path=name, definition=name)]
    if isinstance(source.get("instances"), dict):
        for key, design in source["instances"].items():
            definitions.append(safe_label(design))
            instances.append(dict(path=name + "/" + safe_label(key), definition=design))
    # The review describes a pinned script scope, never a claimed silicon revision.
    defs = [dict(id=d, version="script_scope") for d in dict.fromkeys(definitions)]
    edges = [
        dict(
            parent=name + "/" + safe_label(e["parent"]),
            child=name + "/" + safe_label(e["child"]),
            label="TAP / SSN",
        )
        for e in source.get("links", [])
        if e.get("parent") and e.get("child")
    ]
    return name, defs, instances, edges


def review_profile(doc, spec, source=None):
    """Export the normal schema 2 interface, without executable tool or script bindings."""
    top, defs, instances, edges = _structure(spec, source)
    info = source if source is not None else spec
    stages, goals = [], []
    consumed = {p for s in doc["stages"] for p in s["needs"]}
    for row in doc["stages"]:
        sid = row["id"]
        base = dict(id=sid, task=row["task"], needs=row["needs"], design=row["design"])
        if row.get("instance"):
            base["instance"] = row["instance"]
        base["flow"] = {
            k: deepcopy(row[k])
            for k in (
                "title",
                "status",
                "script",
                "missing",
                "deliverables",
                "verify",
                "design_id",
                "previous_id",
                "fault",
                "features",
                "directory",
                "mode",
                "scan_mode",
                "atpg_mode",
                "fault_model",
                "view",
                "tsdb_reads",
                "tsdb_output",
            )
            if row.get(k) is not None
        }
        if row.get("reference"):
            base["flow"].update(
                source_sha256=row["reference"]["sha256"], source_script=row["reference"]["path"]
            )
        stages.append(base)
        if sid not in consumed:
            goals.append(dict(id=sid, stage=sid, kind="custom", instance=row.get("instance") or top))
    arch = doc["architecture"]
    profile = dict(
        schema=2,
        name=doc["name"],
        root=".",
        top=top,
        input=info.get("input"),
        manufacture=info.get("manufacture"),
        definitions=defs,
        instances=instances,
        links=edges,
        paths=[],
        scripts=[],
        sources=[],
        stages=stages,
        synthetic=doc["synthetic"],
        capabilities=arch["features"],
        intent=dict(schema=1, goals=goals),
        flow_draft=dict(schema=1, origin=doc["origin"], topology=arch["topology"], target=doc["target"]),
    )
    if arch["topology"] in ("2.5d", "3d", "hybrid"):
        profile["assembly"] = dict(
            kind=arch["topology"].replace("d", "D"), id=(info.get("assembly") or {}).get("id", "draft")
        )
    return profile


def preview(base, data, target):
    """Display only the matching generated Tessent dofile, without mutation."""

    verify(base)
    doc = read_json(base / "flow.json", 64 * 2**20)
    require(doc.get("origin") == "requirements", "原脚本请在原工程执行 draft")
    spec, _ = propose(read_json(base / "config/design.json", 8 * 2**20))
    require(data == review_profile(doc, spec), "工程配置与流程快照不一致")
    row = closure(doc["stages"], target)[-1]
    draft = emit(row, spec)
    require(draft and draft[0] == "tessent.do", "该阶段无 Tessent 脚本，请检查 stage.json")
    require(read(base, row["script"], 4 * 2**20) == draft[1].encode(), "生成脚本已变化，请重新搭建")
    return draft[1]
