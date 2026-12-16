"""Observe exactly the inputs used by a requested closure."""

import os
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.files import open_input, read
from dft_agent.flow.spec import FILES, relative


def source_status(root, name, directory=False):
    relative(name)
    result = dict(path=name, kind="directory" if directory else "file")
    try:
        if directory:
            fd = open_input(root, name, True)
            os.close(fd)
            result["status"] = "directory_only"
        else:
            size, digest = read(root, name)
            result.update(status="present" if size else "empty", bytes=size, sha256=digest)
    except FileNotFoundError:
        result.update(status="missing")
    return result


def inputs(root, spec, units, stages):
    """Read only files used by this closure, once. Never traverse TSDB contents."""
    records = {}
    dbs = [s["tsdb_output"] for s in stages if s.get("tsdb_output")]
    require(len(dbs) == len(set(dbs)), "不能将多个阶段写入同一 TSDB")
    targets = {Path(p) for p in dbs}
    parents = {p for db in targets for p in db.parents}
    maps = {link["id"]: link.get("map") for link in spec.get("links", [])}
    for stage in stages:
        unit = units[stage["design"]]
        selected = {}
        for field in (*FILES, "tsdb"):
            if not unit.get(field) or not _uses(field, stage, unit):
                continue
            paths = [unit[field]] if field == "tsdb" else unit[field]
            for path in paths:
                selected[path] = field
        if maps.get(stage.get("link")):
            selected[maps[stage["link"]]] = "link_map"
        for key, path in stage["site"].items():
            selected[path] = "site." + key
        stage["source_inputs"] = sorted(selected)
        for path, field in selected.items():
            k = path, field == "tsdb"
            if k not in records:
                file = Path(path)
                require(
                    file not in targets | parents and not targets.intersection(file.parents),
                    "输入与输出 TSDB 重叠，请将输入放在独立目录",
                )
                records[k] = source_status(root, *k)
            if records[k]["status"] not in ("present", "directory_only"):
                stage["missing"].append(field)
    return [records[k] for k in sorted(records)]


def _uses(field, s, unit):
    task = s["task"]
    if field in ("timing_libraries", "sdc"):
        return task == "synthesis"
    if field == "simulation_libraries":
        return task in ("simulation", "access_sim")
    if field == "rtl":
        return unit.get("input") in ("rtl", None) and (
            task == "synthesis" or task in ("rtl_drc", "access", "logic") and not s.get("previous_id")
        )
    if field == "netlist":
        if unit.get("input") == "synthesized":
            return task in ("access", "logic", "scan") and not s.get("previous_id")
        return unit.get("input") in ("scanned", "post_layout") and task in (
            "verify",
            "layout",
            "patterns",
            "simulation",
        )
    if field == "tsdb":
        return unit.get("input") in ("scanned", "post_layout") and task in (
            "verify",
            "layout",
            "patterns",
            "retarget",
        )
    if field == "memory_libraries":
        return task in ("rtl_drc", "access") and "mbist" in s.get("features", [])
    return task in (
        "rtl_drc",
        "access",
        "logic",
        "access_sim",
        "scan",
        "verify",
        "layout",
        "patterns",
        "retarget",
    )
