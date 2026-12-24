"""Read only a stopped, owner-verified attempt.

Worker enriches frozen stage with COMMON, job_state='finished', rule_version=1,
receipt (supervisor snapshot), manifest_sha256 (journal digest at generation),
inputs {case-relative input: sha256}, upstream {need id: manifest sha256}.
Both maps default to {}. Never derive these expectations from job files.

receipt.json = schema 1 + COMMON + native_exit, signal (one null), log_sha256
of tool.log, finished_at (UTC seconds). manifest.json = schema 1 + COMMON +
started_ns (UTC ns), inputs, upstream, files {case-relative output: sha256}.
writes is the exact output list under case/. Script is separately plan-pinned.
"""

import hashlib
import json
import re
import stat
from pathlib import Path

from dft_agent.core import resources
from dft_agent.core.records import same_json, unique_pairs, valid_sha
from dft_agent.core.watch import observe_inventory, observe_path
from dft_agent.diagnostics.logs import scan_lines

COMMON = ("run_id", "stage_id", "attempt", "token", "plan_sha256")


def _file(root, name):
    path = root / name
    if (not name or Path(name).is_absolute() or ".." in Path(name).parts
            or str(Path(name)) != name or path.resolve() != path.absolute()):
        raise ValueError("unsafe path")
    observe_path(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("unsafe or shared file")
    return path


def _check_databases(case, roots, names):
    """Match the Rust snapshot inventory, including input-only databases."""
    if not isinstance(roots, list):
        raise ValueError("invalid TSDB roots")
    for root in roots:
        if (not isinstance(root, str) or not root or Path(root).is_absolute()
                or any(part in ("", ".", "..") for part in root.split("/"))):
            raise ValueError("invalid TSDB root")
        expected = {case / name for name in names if name.startswith(root + "/")}
        if not expected:
            continue
        pending = [case / root]
        while pending:
            directory = pending.pop()
            if (not stat.S_ISDIR(directory.lstat().st_mode)
                    or directory.resolve(strict=True) != directory.absolute()):
                raise ValueError("unsafe TSDB directory")
            observe_inventory(directory)
            for path in directory.iterdir():
                info = path.lstat()
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and path in expected:
                    expected.remove(path)
                else:
                    raise ValueError("undeclared TSDB file or link " + str(path.relative_to(case)))
        if expected:
            raise ValueError("missing TSDB file")


def stage_digest(stage):
    return hashlib.sha256(json.dumps(stage, sort_keys=True).encode()).hexdigest()


def collect(attempt: Path, stage: dict) -> dict:
    identity = {k: stage.get(k) for k in COMMON}
    proof = dict(schema=1, stage_digest=stage_digest(stage), **identity, failed=[], missing=[], evidence_ids=[],
                 facts={}, transcripts={}, rule_version=stage.get("rule_version"))
    failed, missing = proof["failed"], proof["missing"]
    if stage.get("job_state") != "finished":
        return proof
    if (not all(isinstance(identity[k], str) and identity[k] for k in ("run_id", "stage_id", "token"))
            or type(identity["attempt"]) != int or identity["attempt"] < 1
            or not valid_sha(identity["plan_sha256"]) or identity["stage_id"] != stage.get("id")):
        missing.append("invalid attempt identity")
        return proof

    def record(name, extra):
        try:
            raw = _file(attempt, name).read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if name == "manifest.json":
                if not valid_sha(stage.get("manifest_sha256")):
                    raise ValueError()
                if digest != stage["manifest_sha256"]:
                    failed.append("changed " + name)
                    return {}
            data = json.loads(raw.decode(), object_pairs_hook=unique_pairs)
            if (not isinstance(data, dict) or set(data) != set(COMMON) | extra | {"schema"}
                    or not same_json({k: data[k] for k in COMMON}, identity)
                    or not same_json(data["schema"], 1)):
                raise ValueError()
            if name == "receipt.json":
                if not isinstance(stage.get("receipt"), dict):
                    raise ValueError()
                if not same_json(data, stage["receipt"]):
                    failed.append("changed " + name)
                    return {}
            proof["evidence_ids"].append(name + "#" + digest)
            return data
        except (OSError, ValueError, RuntimeError):
            missing.append("missing or invalid " + name)
            return {}

    receipt = record("receipt.json", {"native_exit", "signal", "log_sha256", "finished_at"})
    # An authenticated nonzero exit survives loss of the local receipt.
    saved = stage.get("receipt")
    if isinstance(saved, dict) and same_json({k: saved.get(k) for k in COMMON}, identity):
        code, signal = saved.get("native_exit"), saved.get("signal")
    else:
        code = signal = None
    if type(signal) is int and 1 <= signal <= 64:
        failed.append(f"signal {signal}")
    elif type(code) is int and 1 <= code <= 255:
        failed.append(f"exit {code}")
    elif type(code) is not int or code != 0 or signal is not None:
        missing.append("no valid native exit")
    manifest = record("manifest.json", {"started_ns", "files", "upstream", "inputs"})
    start, end = manifest.get("started_ns"), receipt.get("finished_at")
    if type(start) is not int or start <= 0 or type(end) is not int or end < start // 10**9:
        missing.append("invalid attempt timestamps")
        start = 0
    checks = stage.get("checks") or {}
    files = manifest.get("files")
    writes = stage.get("writes")
    if not isinstance(files, dict) or not isinstance(writes, list) or sorted(files) != sorted(writes):
        missing.append("output inventory")
        files = files if isinstance(files, dict) else {}
    inputs, upstream = stage.get("inputs", {}), stage.get("upstream", {})
    if not set(stage.get("reads", [])) <= (set(inputs) | {stage["script"]}):
        missing.append("input inventory")
    if sorted(upstream) != sorted(stage["needs"]) or not all(map(valid_sha, upstream.values())):
        missing.append("upstream manifests")
    if manifest and (inputs != manifest["inputs"] or upstream != manifest["upstream"]):
        failed.append("upstream or input manifest mismatch")
    if set(files) & (set(inputs) | {stage["script"]}):
        failed.append("output overwrites input")
    case = attempt / "case"
    if manifest:
        try:
            _check_databases(case, stage.get("tsdb_roots", []), set(inputs) | set(files))
        except (OSError, ValueError, RuntimeError) as error:
            failed.append("changed TSDB inventory: " + str(error))

    def verify(root, name, expected, fresh=False):
        try:
            path = _file(root, name)
            digest = resources.digest(path)
            if not valid_sha(expected):
                missing.append("no generation digest: " + name)
            elif digest != expected:
                failed.append("changed " + name)
            elif not path.stat().st_size:
                missing.append("empty " + name)
            elif fresh and start and not start <= path.stat().st_mtime_ns < (end + 1) * 10**9:
                missing.append("stale " + name)
            else:
                proof["evidence_ids"].append(name + "#" + digest)
                return path
        except (OSError, ValueError, RuntimeError):
            missing.append("missing or unsafe " + name)

    def scan(path):
        with path.open(errors="replace", encoding="utf-8") as lines:
            return scan_lines(lines, code if type(code) is int else None, event_stats=True)

    verify(case, stage["script"], stage["script_sha256"])
    for name, expected in inputs.items():
        verify(case, name, expected)
    log = verify(attempt, "tool.log", receipt.get("log_sha256"), True)
    if log:
        proof["facts"] = scan(log)
    verified = {}
    for name, expected in files.items():
        path = verify(case, name, expected, True)
        if path:
            verified[name] = path
            if name in checks.get("transcripts", []):
                proof["transcripts"][name] = scan(path)
    for bench in checks.get("benches", []):
        if bench not in verified:
            missing.append("bench " + bench)
        fmt = checks.get("vector_format")
        if fmt == "single":
            if bench + ".0.vec" not in verified:
                missing.append("vector for " + bench)
        elif fmt == "cfg":
            cfg = verified.get(bench + ".cfg")
            names = [s.split()[0] for s in cfg.read_text(errors="replace").splitlines()
                     if s.strip()] if cfg else []
            if not names or any(not re.fullmatch(re.escape(Path(bench).name) + r"\.\d+\.vec", n)
                                or str(Path(bench).parent / n) not in verified for n in names):
                missing.append("cfg or vectors for " + bench)
    return proof
