"""Read Tessent scan export headers, opaque IDs and explicit vector lists. Never evaluate HDL."""

import hashlib
import re
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.files import read, stable_stream
from dft_agent.flow.inventory import source_status
from dft_agent.flow.spec import NAME


def _header(audit, path, bench):
    """Inspect bounded lines, hashing all bytes to match the original observation."""
    headers = {}
    modules = []
    digest = hashlib.sha256()
    head = bytearray()
    tail = b""
    with stable_stream(audit.root, path) as src:
        for chunk in iter(lambda: src.read(2**20), b""):
            digest.update(chunk)
            head.extend(chunk[: max(0, 16384 - len(head))])
            if not bench or len(modules) > 1:
                continue
            # Do not interpret arbitrarily long lines or join fragments into a module header.
            parts = (tail + chunk).split(b"\n")
            tail = parts.pop()
            require(len(tail) <= 2**20, "testbench 单行超过 1 MiB")
            for line in parts:
                if line.lstrip().startswith(b"module "):
                    modules.append(line.strip())
                    if len(modules) > 1:
                        break
    if bench and tail.lstrip().startswith(b"module "):
        modules.append(tail.strip())
    require(digest.hexdigest() == audit.files[path]["sha256"], "testbench 或向量在检查中发生变化")
    for line in head.decode("ascii", "replace").splitlines():
        row = re.fullmatch(r"//\s*(Scan operation|Fault|Idstamp)\s*:\s*([A-Za-z0-9._:+-]{1,200})\s*", line)
        if not row and bench:
            row = re.fullmatch(r"//\s*(test_set_type)\s*=\s*(\w{1,64})\s*", line)
        if row:
            require(row[1] not in headers, "导出文件头的字段重复")
            headers[row[1]] = row[2]
    if len(modules) == 1:
        m = re.fullmatch(rb"module\s+(\w+)\s*;", modules[0])
        if m and NAME.fullmatch(m[1].decode("ascii")):
            headers["top"] = m[1].decode("ascii")
    return headers


def _vectors(audit, bench):
    cfg = bench + ".cfg"
    if not audit.inspect(cfg):
        return []
    raw = read(audit.root, cfg, 2**20)
    require(hashlib.sha256(raw).hexdigest() == audit.files[cfg]["sha256"], "向量清单在检查中发生变化")
    names = [line.split()[0] for line in raw.decode("ascii").splitlines() if line.strip()]
    pattern = re.compile(re.escape(Path(bench).name) + r"\.[0-9]+\.vec")
    require(
        0 < len(names) <= 4096 and len(names) == len(set(names)) and all(pattern.fullmatch(n) for n in names),
        "请核对 cfg 中的向量文件名、分片及重复项",
    )
    for name in names:
        audit.inspect(str(Path(bench).parent / name))
    audit.inspect(bench + ".po.name")
    if bench.endswith("_parallel.v"):
        audit.inspect(bench + ".chain.name")
    return names


def inspect_benches(audit, stage, unit, upstream=None):
    fault = stage["fault"]
    benches = stage["read_artifacts"] if stage["task"] == "simulation" else stage["write_artifacts"]
    expected = unit.get("bench_tops", {}).get(fault, {})
    ids = set()
    info = {}
    require(len(benches) == 2, "需要并行和串行测试台")
    for kind, bench in zip(("parallel", "serial"), benches):
        require(bench.endswith(f"_{fault}_{kind}.v"), "测试台与故障或仿真类型不符")
        vectors = _vectors(audit, bench)
        row = info[kind] = dict(bench=bench, vectors=vectors, top=None)
        for path in [bench] + [str(Path(bench).parent / name) for name in vectors]:
            if not audit.inspect(path):
                continue
            h = _header(audit, path, path == bench)
            for label, value in (("Scan operation", kind), ("Fault", fault)):
                if label not in h:
                    audit.missing.append(label + " " + path)
                elif h[label].lower() != value:
                    audit.failed.append(label.lower() + " " + path)
            if "Idstamp" in h:
                ids.add(h["Idstamp"])
            else:
                audit.missing.append("Idstamp " + path)
            if path == bench:
                if kind == "serial" and fault == "stuck" and unit.get("serial_chain_test"):
                    category = h.get("test_set_type")
                    if not category:
                        audit.missing.append("chain test set " + bench)
                    elif not category.endswith("ALL_TEST"):
                        audit.failed.append("chain test set " + bench)
                row["top"] = h.get("top")
                if not row["top"]:
                    audit.missing.append("unique bench top " + bench)
                elif kind in expected and row["top"] != expected[kind]:
                    audit.failed.append("bench top " + bench)
    if len(ids) > 1:
        audit.failed.append("Idstamp mismatch")
    if upstream:
        require(upstream.is_dir() and not upstream.is_symlink(), "请提供上游 ATPG 作业目录")
        base = upstream.resolve(strict=True)
        require(base != audit.root, "仿真目录与上游作业必须独立")
        for path, item in audit.files.items():
            if any(path == b or path.startswith(b + ".") for b in benches):
                actual = source_status(base, path)
                if actual["status"] != "present":
                    audit.missing.append("upstream " + path)
                elif actual != item:
                    audit.failed.append("changed upstream " + path)
    audit.benches = {fault: {k: b["top"] for k, b in info.items() if b["top"]}}
    return info
