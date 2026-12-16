"""Verify the manifest, review directory membership and selected source inventory."""

import hashlib
import os
import re

from dft_agent.core.errors import require
from dft_agent.core.files import read, read_json
from dft_agent.core.watch import observe_inventory
from dft_agent.flow.inventory import source_status

DIRS = ("constraints", "debug", "logs", "reports", "results", "scripts", "tsdb", "config")


def verify(directory, source=None, expected=None):
    require(not directory.is_symlink() and directory.is_dir(), "请指定有效的流程目录")
    folder = directory.resolve(strict=True)
    manifest = read(folder, "SHA256SUMS", 2**20)
    digest = hashlib.sha256(manifest).hexdigest()
    require(expected is None or expected == digest, "与保留的校验清单摘要不符")
    paths = set()
    for line in manifest.decode("ascii").splitlines():
        m = re.fullmatch(r"([a-f0-9]{64})  ([a-zA-Z0-9_./-]+)", line)
        require(m and m[2] not in paths and m[2] != "SHA256SUMS", "流程校验清单格式错误")
        paths.add(m[2])
        require(read(folder, m[2])[1] == m[1], "流程文件已变更，请用新目录重新生成")
    require(
        {"dft.project.json", "flow.json", "Makefile", "README.md", "config/inputs.json"} <= paths,
        "流程校验清单不完整",
    )
    allowed = {folder, *(folder / d for d in DIRS)}
    for name in paths:
        allowed.update(p for p in (folder / name).parents if p.is_relative_to(folder))
    for p in allowed:
        require(p.is_dir() and not p.is_symlink(), "流程目录缺失或已替换")
        names = set()
        with os.scandir(p) as stream:
            for f in stream:
                names.add(f.name)
                child = p / f.name
                require(
                    child in allowed
                    or str(child.relative_to(folder)) in paths
                    or child == folder / "SHA256SUMS",
                    "流程目录包含未登记的文件或目录",
                )
        observe_inventory(p, names)
    checked = 0
    dirs = 0
    unresolved = 0
    if source is not None:
        base = source.resolve(strict=True)
        require(base.is_dir(), "请提供有效的输入目录")
        inputs = read_json(folder / "config/inputs.json", 8 * 2**20)
        require(isinstance(inputs, list) and len(inputs) <= 8192, "输入清单无效")
        for item in inputs:
            require(isinstance(item, dict) and item.get("kind") in ("file", "directory"), "输入清单无效")
            actual = source_status(base, item["path"], item["kind"] == "directory")
            require(actual == item, "工程输入发生变化，请核对来源并重新生成")
            checked += actual["status"] == "present"
            dirs += actual["status"] == "directory_only"
            unresolved += actual["status"] in ("missing", "empty")
    return dict(
        schema=1,
        intact=True,
        manifest_sha256=digest,
        files=len(paths),
        compared_inputs=source is not None,
        verified_inputs=checked,
        directories_only=dirs,
        unresolved_inputs=unresolved,
        executable=False,
        signoff_granted=False,
        execution_authorized=False,
    )
