"""Materialize a reviewed dofile closure in a fresh private directory, without dispatch."""

import os
import shutil

from dft_agent.checks.freeze import stage_inputs
from dft_agent.core.errors import require
from dft_agent.core.files import stable_stream


def _copy(source, path, output):
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with stable_stream(source, path) as src, output.open("xb") as dest:
        os.fchmod(dest.fileno(), 0o600)
        shutil.copyfileobj(src, dest, length=1024 * 1024)


def materialize(root, review, job, rows, selected, catalog):
    """Copy only external files the selected stages consume. Never copy a TSDB by walking it."""
    copied = set()
    for (row, external, _), stage in zip(stage_inputs(rows), selected):
        require(
            row["tool"] == "dofile" and row["script"] == stage["id"] + ".do",
            "prepare 只支持原样生成的 Tessent dofile，其他工具或站点脚本请用 flow bind",
        )
        _copy(review, stage["script"], job / row["script"])
        for name in external:
            require(
                name in stage["source_inputs"] and catalog[name]["kind"] == "file",
                "只能复制阶段已登记的源文件，额外输入或已有 TSDB 请用 flow bind",
            )
            if name not in copied:
                _copy(root, name, job / name)
                copied.add(name)
