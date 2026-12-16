"""Capture a new job index only after validating the proposed observations."""

import hashlib
import json
import os
from types import SimpleNamespace

from dft_agent.audit.jobs import audit
from dft_agent.core.errors import require
from dft_agent.core.files import read
from dft_agent.core.records import parse
from dft_agent.flow.files import verify
from dft_agent.flow.spec import relative


def capture(args):
    """Pin current observations without scanning the project or replacing any previous index."""

    base = args.out.parent.resolve(strict=True)
    out = base / args.out.name
    review = args.directory.resolve(strict=True)
    require(review != out and review not in out.parents, "索引须独立存放在审阅目录之外")
    pin = verify(review, expected=args.manifest_sha256)["manifest_sha256"]
    jobs = {}
    for sid, root, log in args.job:
        require(sid not in jobs, "一个阶段只能指定一份作业")
        root, log = relative(root), relative(log)
        jobs[sid] = dict(root=root, log=log, log_sha256=read(base, log)[1])
    doc = dict(schema=1, manifest_sha256=pin, jobs=jobs)
    request = SimpleNamespace(
        directory=review,
        stage=None,
        index=out,
        log=None,
        job_root=None,
        patterns_log=None,
        patterns_root=None,
        manifest_sha256=pin,
    )
    report = audit(request, candidate=doc)
    stages = {s["stage"]: s for s in report["stages"]}
    plan = parse(read(review, "flow.json", 32 * 2**20).decode("utf-8"))
    definitions = {s["id"]: s for s in plan["stages"]}
    for sid, row in jobs.items():
        result = stages[sid]
        issues = result["failed"] + result["missing"]
        if issues:
            raise ValueError(f"请用 flow audit 单独核对 {sid}，首项问题为 {issues[0]}")
        step = definitions[sid]
        declared = set(step["write_artifacts"])

        def output(name):
            return name in declared or (
                step["task"] == "patterns" and any(name.startswith(b + ".") for b in declared)
            )

        row["outputs"] = {
            f["path"]: f["sha256"] for f in result["files"] if f["status"] == "present" and output(f["path"])
        }
    raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    require(len(raw) <= 8 * 2**20, "作业索引过大")
    verify(review, expected=pin)
    with os.fdopen(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(raw)
    return dict(
        schema=1,
        stages=list(jobs),
        index_sha256=hashlib.sha256(raw).hexdigest(),
        manifest_sha256=pin,
        site_verified=False,
        signoff_granted=False,
        execution_authorized=False,
    )
