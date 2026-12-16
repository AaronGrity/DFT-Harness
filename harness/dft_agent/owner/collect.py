"""Prepare, never approve, a new checklist referencing one native publication."""

import json
import os
import time

from dft_agent.core.errors import require
from dft_agent.core.files import local_file
from dft_agent.core.records import load, sha
from dft_agent.core.resources import digest
from dft_agent.owner.delivery import binding, evaluate
from dft_agent.owner.evidence import _checked_run


def _save(path, value):
    data = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _prepare(args):
    base = args.bundle.resolve(strict=True).parent
    require(args.out.parent.resolve(strict=True) == base, "write a new file beside the original bundle")
    b = load(args.bundle)
    baseline, requirements, groups = binding(b)
    require(b["origin"] == "field", "native collection requires a field draft")
    directory = args.run_dir.resolve(strict=True)
    require(directory == base / "runs" / directory.name, "bundle must be beside the native runs directory")
    prefix = "runs/" + directory.name + "/"
    src = dict(
        kind="native",
        run_id=directory.name,
        plan_sha256=digest(local_file(base, prefix + "plan.json")),
        published_sha256=digest(local_file(base, prefix + "published.json")),
    )
    plan, verified = _checked_run(base, src, baseline)
    return base, b, requirements, groups, src, plan, verified


def collect(args):
    base, b, requirements, groups, src, plan, verified = _prepare(args)
    pin = sha(b["baseline"])
    current = {i["id"]: i["evidence_sha256"] for i in evaluate(b, int(time.time()), base=base)["items"]}
    available = {s["id"]: s["stage_sha256"] for s in plan["stages"]}
    attempted = {s["id"] for s in verified["attempts"]}
    added = []
    for req in requirements:
        key, sid = req["id"], req.get("stage")
        if req["kind"] != "run" or sid not in attempted or not req.get("applicable", True):
            continue
        require(
            sid in available and available[sid] == req.get("stage_sha256"),
            "stage fingerprint differs from draft",
        )
        if any(r["source"] == src for r in groups[key]):
            continue
        row = dict(
            id="native-" + sha([key, src])[:24],
            requirement=key,
            baseline_sha256=pin,
            scope=req["scope"],
            upstream={i: current[i] for i in req["depends"]},
            source=src,
        )
        b["records"].append(row)
        current[key] = sha(row)
        added.append(key)
    require(added, "no new matching stages")
    # A previous receipt or recommendation cannot apply to an amended package.
    stale = [key for key in ("signoff", "receipts") if b.pop(key, None)]
    assessed = evaluate(b, int(time.time()), base=base)
    status = {i["id"]: i["state"] for i in assessed["items"] if i["id"] in added}
    require(
        any(i["attempts"] and i["id"] in added for i in assessed["items"]),
        "no new verifiable evidence, check scope and prerequisites",
    )
    _save(args.out, b)
    return dict(
        schema=1,
        run_id=src["run_id"],
        added=added,
        status=status,
        renew=stale,
        site_verified=assessed["site_verified"],
        bundle_sha256=assessed["bundle_sha256"],
        execution_authorized=False,
        signoff_granted=False,
    )
