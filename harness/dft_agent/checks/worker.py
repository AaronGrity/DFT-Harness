"""Isolated, read-only checker for a stopped native job."""

import hashlib
import json
import sys
from pathlib import Path

from dft_agent.checks import acceptance, evidence
from dft_agent.core.records import same_json, unique_pairs


def check(request: dict) -> dict:
    keys = {*evidence.COMMON, "schema", "case_root", "stage", "receipt", "manifest", "rule_version"}
    if (set(request) != keys or not same_json(request["schema"], 1)
            or not same_json(request["rule_version"], acceptance.RULE_VERSION)):
        raise ValueError("invalid worker request")
    owner = {k: request[k] for k in evidence.COMMON}
    root = Path(request["case_root"])
    if (root.name != "case" or root.resolve(strict=True) != root
            or request["stage"]["id"] != owner["stage_id"]):
        raise ValueError("foreign case")
    stage = dict(request["stage"], **owner, **request["manifest"], job_state="finished",
                 rule_version=request["rule_version"], receipt=request["receipt"])
    proof = evidence.collect(root.parent, stage)
    return dict(schema=1, **owner, **acceptance.decide(stage, proof))


def main():
    raw = sys.stdin.buffer.read()
    result = check(json.loads(raw.decode(), object_pairs_hook=unique_pairs))
    result["request_sha256"] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(result, allow_nan=False))
