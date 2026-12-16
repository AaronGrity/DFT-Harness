"""Audit indexed job edges against the same reviewed inputs and upstream jobs."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

from dft_agent.core.errors import require
from dft_agent.core.files import read
from dft_agent.core.records import fields, parse, schema, valid_sha
from dft_agent.flow.graph import closure
from dft_agent.flow.inventory import source_status
from dft_agent.flow.spec import relative


def _entries(index, stages, pin, candidate):
    base = index.parent.resolve(strict=True)
    if candidate is None:
        raw = read(base, index.name, 8 * 2**20)
        doc = parse(raw.decode("utf-8"))
        digest = hashlib.sha256(raw).hexdigest()
    else:
        doc, digest = candidate, None
    schema(doc)
    fields(doc, ["schema", "manifest_sha256", "jobs"])
    require(doc["manifest_sha256"] == pin, "作业索引与流程清单摘要不符")
    jobs = doc["jobs"]
    require(isinstance(jobs, dict) and jobs and jobs.keys() <= stages.keys(), "作业索引包含未知阶段或为空")
    roots, logs = set(), set()
    for sid, row in jobs.items():
        fields(row, ["root", "log", "log_sha256"], ["outputs"])
        require(stages[sid]["status"] == "draft", "受阻或人工审阅步骤不能作为已运行作业")
        root, log = relative(row["root"]), relative(row["log"])
        require(root not in roots and log not in logs, "各阶段须使用独立的作业目录和原始日志")
        require(valid_sha(row["log_sha256"]), "请绑定同次原始日志的 SHA256")
        pins = row.get("outputs", {})
        require(isinstance(pins, dict) and all(valid_sha(v) for v in pins.values()), "输出摘要无效")
        for file in pins:
            relative(file)
        roots.add(root)
        logs.add(log)
        # Validate intermediate directories relative to the index before resolving log paths.
        parent = str(Path(log).parent)
        for d in [root] + ([parent] if parent != "." else []):
            source_status(base, d, directory=True)
    return base, jobs, digest


def _status(item):
    return "FAIL" if item["failed"] else "INCOMPLETE" if item["missing"] else "REVIEW"


def _compare(result, stage, row, producers):
    sid = stage["id"]
    observed = {f["path"]: f["sha256"] for f in result["files"] if f["status"] == "present"}
    compared = 0
    if result["logs"]["job"]["sha256"] != row["log_sha256"]:
        result["failed"].append("log_sha256")
    for p, value in row.get("outputs", {}).items():
        if p not in observed:
            result["missing"].append("indexed output " + p)
        elif observed[p] != value:
            result["failed"].append("changed output " + p)
    for p, value in observed.items():
        if p in producers:
            src, old = producers[p]
            if old != value:
                result["failed"].append(f"changed upstream {src} {p}")
            else:
                compared += 1
    for p in stage["write_artifacts"]:
        require(p not in producers, "重复的文件生产者")
        if p in observed:
            producers[p] = (sid, observed[p])
    return compared


def indexed(args, checked, stages, inspect, candidate=None):
    require(
        not any((args.log, args.job_root, args.patterns_log, args.patterns_root)),
        "请不要混用索引与单作业路径",
    )
    pin = checked["manifest_sha256"]
    selected = closure(list(stages.values()), args.stage)
    base, jobs, digest = _entries(args.index, stages, pin, candidate)
    rows, excluded, missing, failed = [], [], [], []
    producers, available = {}, {}
    compared = 0
    for step in selected:
        sid = step["id"]
        if step["task"] in ("handoff", "signoff"):
            excluded.append(sid)
            continue
        row = jobs.get(sid)
        result = dict(stage=sid, failed=[], missing=[], risks=[], logs={}, files=[])
        if step["status"] != "draft":
            result["missing"].append("blocked stage " + sid)
        elif not row:
            result["missing"].append("job " + sid)
        else:
            current = SimpleNamespace(
                stage=sid,
                job_root=base / row["root"],
                log=base / row["log"],
                patterns_log=None,
                patterns_root=None,
                manifest_sha256=pin,
            )
            if step["task"] == "simulation" and step["needs"][0] in available:
                upstream = available[step["needs"][0]]
                current.patterns_log, current.patterns_root = upstream.log, upstream.job_root
            try:
                result = inspect(current)
            except FileNotFoundError:
                result["missing"].append("job or log " + sid)
            else:
                available[sid] = current
                compared += _compare(result, step, row, producers)
                if current.patterns_log:
                    original = jobs[step["needs"][0]]
                    if result["logs"]["patterns"]["sha256"] != original["log_sha256"]:
                        result["failed"].append("upstream log_sha256")
        result["status"] = _status(result)
        if result["failed"]:
            failed.append(sid)
        if result["missing"]:
            missing.append(sid)
        rows.append(result)
    require(rows, "没有可核对的工具阶段")
    if digest:
        require(read(base, args.index.name)[1] == digest, "检查中作业索引发生变化")
    return dict(
        schema=1,
        scope="indexed_local_files",
        stages=rows,
        excluded=excluded,
        missing=missing,
        failed=failed,
        status=_status(dict(failed=failed, missing=missing)),
        compared_artifacts=compared,
        manifest_sha256=pin,
        manifest_pinned=bool(args.manifest_sha256),
        index_sha256=digest,
        site_verified=False,
        signoff_granted=False,
        execution_authorized=False,
    )
