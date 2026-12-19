"""Immutable, hash-linked records for one DFT debugging investigation.

The case is deliberately kept outside the execution contract.  It records
which evidence led to a review and which files were later associated with
the repair.  A frozen plan may carry only the case manifest digest, so the
Rust supervisor remains unaware of advisory metadata and keeps its strict
schema.
"""

import hashlib
import re
from pathlib import Path

from dft_agent.core.records import compact, parse, sha, valid_sha
from dft_agent.core.resources import digest


KINDS = ("advice", "proposal", "plan", "run", "verification", "signoff")
_CASE_ID = re.compile(r"DC-[0-9a-f]{16}")
_PROJECT_ID = re.compile(r"[A-Za-z0-9_.-]{1,96}")
_MAX_LINKS = 8


def _required(condition, message):
    if not condition:
        raise ValueError(message)


def _file(path):
    path = Path(path)
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
        raise ValueError("debug case link must be a regular file")
    return path.resolve()


def _link(path, kind):
    path = _file(path)
    _required(kind in KINDS, "unknown debug case link kind")
    return dict(kind=kind, path=str(path), sha256=digest(path))


def validate(case):
    """Validate the case shape and all derived fields without opening links."""
    _required(isinstance(case, dict), "invalid debug case")
    _required(set(case) == {"schema", "case_id", "project_id", "source", "session", "links"},
              "invalid debug case fields")
    _required(case["schema"] == 1, "expected debug case schema 1")
    _required(isinstance(case["case_id"], str) and _CASE_ID.fullmatch(case["case_id"]),
              "invalid debug case ID")
    _required(isinstance(case["project_id"], str) and _PROJECT_ID.fullmatch(case["project_id"]),
              "invalid debug case project ID")
    source = case["source"]
    _required(isinstance(source, dict) and set(source) == {"log", "log_sha256", "session_sha256"},
              "invalid debug case source")
    _required(isinstance(source["log"], str) and source["log"].strip(), "invalid debug case log")
    _required(valid_sha(source["log_sha256"]) and valid_sha(source["session_sha256"]),
              "invalid debug case digest")
    session = case["session"]
    _required(isinstance(session, dict) and session.get("schema") == 1,
              "invalid debug session in case")
    _required(sha(session) == source["session_sha256"], "debug session digest mismatch")
    evidence = session.get("evidence")
    _required(isinstance(evidence, dict) and valid_sha(evidence.get("log_sha256")),
              "debug session log evidence missing")
    _required(evidence["log_sha256"] == source["log_sha256"], "debug case log digest mismatch")
    links = case["links"]
    _required(isinstance(links, list) and len(links) <= _MAX_LINKS, "invalid debug case links")
    seen = set()
    for item in links:
        _required(isinstance(item, dict) and set(item) == {"kind", "path", "sha256"},
                  "invalid debug case link")
        _required(item["kind"] in KINDS and item["kind"] not in seen, "duplicate debug case link")
        _required(isinstance(item["path"], str) and item["path"].strip(), "invalid debug case link path")
        _required(valid_sha(item["sha256"]), "invalid debug case link digest")
        seen.add(item["kind"])
    expected_id = "DC-" + source["session_sha256"][:16]
    _required(case["case_id"] == expected_id, "debug case ID does not match session")
    return case


def create(session, project_id, log_path):
    """Create a new case from the bounded session produced by ``dft debug``."""
    _required(isinstance(session, dict) and session.get("schema") == 1, "invalid debug session")
    _required(isinstance(project_id, str) and _PROJECT_ID.fullmatch(project_id),
              "invalid debug case project ID")
    evidence = session.get("evidence")
    _required(isinstance(evidence, dict) and valid_sha(evidence.get("log_sha256")),
              "debug session log evidence missing")
    log_path = _file(log_path)
    _required(digest(log_path) == evidence["log_sha256"], "debug case log changed during capture")
    case = dict(
        schema=1,
        case_id="DC-" + sha(session)[:16],
        project_id=project_id,
        source=dict(log=str(log_path), log_sha256=evidence["log_sha256"],
                    session_sha256=sha(session)),
        session=session,
        links=[],
    )
    return validate(case)


def load(path):
    """Read and validate a case, returning the case and its exact file digest."""
    path = Path(path)
    raw = path.read_bytes()
    case = parse(raw.decode("utf-8"))
    validate(case)
    return case, hashlib.sha256(raw).hexdigest()


def write(case, path):
    """Write a new case file without overwriting an existing record."""
    validate(case)
    path = Path(path)
    raw = compact(case) + b"\n"
    with path.open("xb") as out:
        out.write(raw)
    return hashlib.sha256(raw).hexdigest()


def link(case_path, kind, linked_path, out_path):
    """Append one content-addressed link and write an immutable successor case."""
    case, parent_sha256 = load(case_path)
    _required(not any(item["kind"] == kind for item in case["links"]),
              "debug case already has this link kind")
    # Verify the existing chain before extending it.  A changed earlier file
    # must be repaired as a new case rather than silently hidden by a new link.
    verify_links(case)
    linked = _file(linked_path)
    if kind == "plan":
        try:
            plan = parse(linked.read_bytes().decode("utf-8"))
        except (UnicodeError, ValueError):
            raise ValueError("debug case plan link is not valid JSON") from None
        _required(plan.get("debug_case_sha256") == parent_sha256,
                  "debug case plan is not bound to its parent case")
    successor = dict(case)
    successor["links"] = [*case["links"], _link(linked, kind)]
    raw = compact(successor) + b"\n"
    out_path = Path(out_path)
    with out_path.open("xb") as out:
        out.write(raw)
    return dict(case=successor, parent_sha256=parent_sha256,
                sha256=hashlib.sha256(raw).hexdigest())


def verify_links(case):
    """Verify every external file currently attached to a case."""
    validate(case)
    source = _file(case["source"]["log"])
    _required(digest(source) == case["source"]["log_sha256"],
              "debug case source log digest mismatch")
    checked = []
    for item in case["links"]:
        path = _file(item["path"])
        actual = digest(path)
        _required(actual == item["sha256"], "debug case link digest mismatch: " + item["kind"])
        checked.append(dict(kind=item["kind"], path=str(path), sha256=actual))
    return checked


def require_link(case, kind, path=None):
    """Require a link, optionally checking it points at a specific file."""
    validate(case)
    item = next((row for row in case["links"] if row["kind"] == kind), None)
    _required(item is not None, "debug case requires " + kind + " link")
    if path is not None:
        expected = _file(path)
        _required(str(expected) == item["path"] and digest(expected) == item["sha256"],
                  "debug case " + kind + " link does not match file")
    return item


def summary(case, manifest_sha256=None):
    validate(case)
    kinds = [item["kind"] for item in case["links"]]
    missing = [kind for kind in KINDS if kind not in kinds]
    return dict(
        schema=1,
        case_id=case["case_id"],
        project_id=case["project_id"],
        decision=case["session"].get("decision"),
        categories=case["session"].get("evidence", {}).get("categories", []),
        links=kinds,
        missing=missing,
        complete=not missing,
        manifest_sha256=manifest_sha256,
    )
