"""Validate imported review rows and input pins independently of draft generation."""

import re

from dft_agent.core.errors import require
from dft_agent.core.records import fields, names, schema, sha, valid_sha
from dft_agent.flow.graph import closure
from dft_agent.flow.inventory import source_status
from dft_agent.flow.spec import FAULTS, FEATURES, relative, resolve_features
from dft_agent.project.profiles import ID


def safe_label(value, key="工程标识"):
    require(
        isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]{0,239}", value),
        key + " 中含不支持的字符",
    )
    return value


def validate_review(model):
    """A projection can show only planning states and never introduce a job binding."""

    marker = model["flow_draft"]
    schema(marker)
    fields(marker, ["schema", "origin", "topology", "target"])
    require(marker["origin"] in ("requirements", "profile"), "无效的草稿来源")
    safe_label(marker["topology"])
    ordered = closure(model["stages"])
    blocked = set()
    for i, row in enumerate(ordered, 1):
        fields(row, ["id", "task", "design", "needs", "flow"], ["instance"])
        sid = row["id"]
        require(isinstance(sid, str) and ID.fullmatch(sid), "阶段名称无效")
        safe_label(row["design"])
        meta = row["flow"]
        fields(
            meta,
            ["status", "missing", "title", "deliverables", "verify", "directory"],
            [
                "script",
                "source_sha256",
                "source_script",
                "features",
                "design_id",
                "previous_id",
                "mode",
                "view",
                "fault",
                "atpg_mode",
                "scan_mode",
                "fault_model",
                "tsdb_output",
                "tsdb_reads",
            ],
        )
        require(
            all(
                isinstance(meta[k], str) and meta[k].isprintable() and len(meta[k]) <= 240
                for k in ("title", "verify", "deliverables")
            ),
            "流程文字无效",
        )
        require(meta["directory"] == f"scripts/{i:02d}_{sid}", "流程目录不匹配")
        require(names(meta["missing"]) and all(ID.fullmatch(k) for k in meta["missing"]), "缺件代码无效")
        require(
            names(meta.get("features", []))
            and set(meta.get("features", [])) <= set(FEATURES)
            and meta.get("fault") in (None, *FAULTS),
            "功能或故障模型无效",
        )
        for k in ("design_id", "previous_id", "mode", "view", "scan_mode", "atpg_mode", "fault_model"):
            if k in meta:
                safe_label(meta[k])
        if "tsdb_output" in meta:
            relative(meta["tsdb_output"])
        require(names(meta.get("tsdb_reads", [])), "数据库清单无效")
        for path in meta.get("tsdb_reads", []):
            relative(path)
        expected = "review"
        if "script" in meta:
            require(
                marker["origin"] == "requirements"
                and meta["script"]
                in {meta["directory"] + "/" + f for f in ("tessent.do", "dc.tcl", "questa.do")},
                "草稿脚本路径无效",
            )
            expected = "draft"
        if "source_sha256" in meta or "source_script" in meta:
            relative(meta.get("source_script"))
            require(marker["origin"] == "profile" and valid_sha(meta["source_sha256"]), "无效的源脚本摘要")
            expected = "reference"
        if meta["missing"] or blocked.intersection(row["needs"]):
            blocked.add(sid)
            expected = "blocked"
        require(meta["status"] == expected, "草稿状态与依赖或交付不符")


def binding_info(data):
    """Validate the profile seal before using any recorded stage or path."""
    require(isinstance(data, dict), "无效的绑定工程")
    info = data.get("flow_binding")
    require(isinstance(info, dict), "绑定工程的范围信息无效")
    body = dict(data, flow_binding={k: v for k, v in info.items() if k != "profile_sha256"})
    require(info.get("profile_sha256") == sha(body), "绑定工程已变更，请重新绑定")
    return info


def validate_binding(root, data):
    """Detect stale local bindings before planning. Site approval remains independent."""
    binding_info(data)
    seen = {}
    for s in data["stages"]:
        pin = s["binding"]
        for p, expected in {**pin["inputs"], s["script"]: pin["script_sha256"]}.items():
            if p not in seen:
                seen[p] = source_status(root, p).get("sha256")
            require(seen[p] == expected and valid_sha(expected), "绑定的脚本或输入已变化，请重新审核并绑定")


def tool_for(step):
    return {"synthesis": "dc", "simulation": "questa"}.get(step["task"], "dofile")


def required_checks(s, unit):
    """Minimum gates follow command forms. Site thresholds are never invented."""
    tool, task = tool_for(s), s["task"]
    if tool == "dc":
        return {}
    if tool == "questa":
        gates = dict(sims=2)
        if s.get("fault") == "stuck" and unit.get("serial_chain_test") and not s.get("instance"):
            gates["chain_transcript"] = s["write_artifacts"][1]
        return gates
    c = dict(design=s["design"], require_drc=True)
    if task == "access_sim":
        c["sims"] = "reported"
    if task == "scan" and "edt" in resolve_features(unit) and unit.get("edt", {}).get("chains"):
        c["scan_chains"] = {unit["scan_mode"]: unit["edt"]["chains"]}
    if task in ("patterns", "verify", "layout"):
        c["scan_mode"] = unit["scan_mode"]
    if task == "patterns":
        c.update(coverage=True, atpg_mode=unit["modes"][s["fault"]], fault_model=s["fault"])
    return c
