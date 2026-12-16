"""Only the trusted installation may identify site-reviewed evidence.

The operator reviews project semantics, EDA identity and replay reports externally.
A run directory, including a complete published.json, has no authority by itself.
"""
import hashlib
import os
import platform
import re
import sys
from pathlib import Path

from dft_agent.checks.freeze import load
from dft_agent.core.resources import ASSETS, HOME, digest
from dft_agent.project.profiles import ID
from dft_agent.runs.history import read_run

SSN_STAGES = ["core."+s for s in ("insert", "dc", "scan", "icl", "stuck", "transition", "sim")]
REPLAYS = {"tam", "chiplet", "hybrid", "retarget-pass", "simulation-incomplete"}
FULL = {
    "flat": ["insert", "synthesis", "scan", "atpg", "simulation"],
    "ssn": ["other_cores", "top", "continuity", "retarget"],
    "tam": ["core", "top_atpg", "instance1", "instance2"],
    "chiplet": ["die1", "die2", "assembly", "directional_patterns", "simulation"],
    "stack": ["cross_layer", "simulation", "internal_patterns", "internal_retarget"],
    "hybrid": ["horizontal", "vertical", "returns", "simulation"],
}
UNVERIFIED = "未完成真实 EDA 验证"


def installed_engine():
    # Installation and its checksum are provisioned by the trusted operator.
    app = HOME
    if not app.is_file() or app.name != "dft.pyz":
        raise ValueError("install the paired dft.pyz and dft-supervisor")
    engine = app.with_name("dft-supervisor")
    checksum = engine.with_suffix(".sha256")
    if (engine.is_symlink() or checksum.is_symlink() or not engine.is_file()
            or engine.stat().st_mode & 0o022 or checksum.stat().st_mode & 0o022
            or checksum.read_text().split() != [hashlib.sha256(engine.read_bytes()).hexdigest(), engine.name]):
        raise ValueError("missing or mismatched supervisor")
    return engine


def safe_install_file(path):
    return (not path.is_symlink() and path.is_file() and not path.stat().st_mode & 0o022
            and path.stat().st_uid in (0, os.getuid()))


def pair(engine):
    marker = ASSETS / "paired-engine.sha256"
    if not marker.exists() or marker.read_text() != digest(engine):
        raise ValueError("unpaired supervisor")
    manifest = engine.parent / "versions.json"
    checksum = engine.with_suffix(".sha256")
    if (not all(safe_install_file(p) for p in (HOME, engine, manifest, checksum)) or not os.access(engine, os.X_OK)
            or checksum.read_text().split() != [digest(engine), engine.name]
            or b"DFT_TEST_CONTROL" in engine.read_bytes()):
        raise ValueError("unsafe installation")
    versions = load(manifest)
    if (versions["schema"] != 1 or versions["rule_version"] != 1
            or versions["checker_sha256"] != digest(HOME) or versions["engine_sha256"] != digest(engine)
            or versions["platform"] != platform.system() or versions["machine"] != platform.machine()
            or sys.version_info < (3, 9)):
        raise ValueError("incompatible pair")
    return versions


def _review():
    path = HOME.parent / "site-review.json"
    if (HOME.name != "dft.pyz" or not safe_install_file(path) or HOME.parent.stat().st_mode & 0o022):
        return None
    versions = pair(HOME.parent / "dft-supervisor")
    review = load(path)
    if (set(review) != {"schema", "checker_sha256", "engine_sha256", "runs", "replays"}
            or type(review["schema"]) is not int or review["schema"] != 1
            or any(review[k] != versions[k] for k in ("checker_sha256", "engine_sha256"))):
        return None
    # Reviewed, sanitized reports are kept outside the public distribution.
    if len(set(review["replays"].values())) != len(review["replays"]):
        return None
    for key, sha in review["replays"].items():
        if key not in REPLAYS:
            return None
        report = HOME.parent / (key + ".review.md")
        if not safe_install_file(report) or not report.stat().st_size or digest(report) != sha:
            return None
    return review


def _sim(row, count=None):
    sims = row["simulations"]
    return (len(sims) == 1 and sims == [[0, 0, 0, sims[0][3], 0]]
            and sims[0][3] > 0 and (count is None or sims[0][3] == count))


def _pilot(category, review, plan, rows):
    stages = {s["id"]: s for s in plan["stages"]}
    if category not in {"flat", "ssn", "stack"}:
        return False
    # The site reviewer supplies design-specific pins independently of the case.
    pins = review.get("pilot_inputs")
    if not isinstance(pins, dict) or not isinstance(pins.get("design"), str) or not pins["design"].strip():
        return False
    if category == "flat":
        if set(pins) != {"design", "script", "script_sha256", "icl"}:
            return False
        for key in ("script", "icl"):
            name = pins[key]
            if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts:
                return False
        if (not pins["icl"].endswith(".icl") or not isinstance(pins["script_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", pins["script_sha256"])):
            return False
        row, stage = rows["flat.insert"], stages["flat.insert"]
        # Only the installed, separately reviewed record can pin an original site path.
        # Compare recorded text without opening an arbitrary historical directory.
        source = review.get("source_root")
        if not isinstance(source, str) or not source.startswith("/") or source.startswith("//"):
            return False
        path = Path(source)
        if not path.name or ".." in path.parts or str(path) != source or not source.isprintable():
            return False
        return (plan["baseline"]["root"] == source and stage["script"] == pins["script"]
                and stage["script_sha256"] == pins["script_sha256"] and stage["tool"] in ("tessent", "dofile")
                and row["stage_design"] == pins["design"]
                and row["checked_drc"] is True and pins["icl"] in row["artifacts"]
                and pins["icl"][:-3]+"tcd" in row["artifacts"] and _sim(row))
    if category == "stack":
        if set(pins) != {"design", "simulations"} or not isinstance(pins["simulations"], dict):
            return False
        counts = pins["simulations"]
        return (set(counts) == {"01", "02"} and "01" in stages["02"]["needs"]
                and all(type(n) is int and n > 0 and _sim(rows[k], n) for k, n in counts.items())
                and all(stages[k]["tool"] in ("tessent", "dofile") and rows[k]["stage_design"] == pins["design"]
                        for k in ("01", "02")))
    if category == "ssn":
        if set(pins) != {"design", "modes", "simulations"} or not isinstance(pins["modes"], dict):
            return False
        counts = pins["simulations"]
        if (not isinstance(counts, dict) or set(counts) != {"core.insert", "core.icl", "core.sim"}
                or not all(type(n) is int and n > 0 for n in counts.values())):
            return False
        modes = pins["modes"]
        if (set(modes) != {"stuck", "transition"} or modes["stuck"] == modes["transition"]
                or not all(isinstance(mode, str) and mode.strip() for mode in modes.values())):
            return False
        return (review["library"] in plan["input_manifest"]
                and review["library"] in stages["core.dc"]["reads"]
                and all(a in stages[b]["needs"] for a, b in zip(SSN_STAGES, SSN_STAGES[1:]))
                and stages["core.dc"]["tool"] == "dc" and stages["core.sim"]["tool"] == "questa"
                and all(stages[k]["tool"] in ("tessent", "dofile")
                        and rows[k]["stage_design"] == pins["design"]
                        for k in SSN_STAGES if k not in ("core.dc", "core.sim"))
                and rows["core.dc"]["artifacts"] and _sim(rows["core.insert"], counts["core.insert"])
                and _sim(rows["core.icl"], counts["core.icl"]) and _ssn_patterns(stages, rows, modes)
                and len(rows["core.sim"]["transcripts"]) == counts["core.sim"])
    return False


def _vectors(stage, row):
    """Read all verified bench/config/vector names from the generation attempt."""
    benches = stage["checks"].get("benches", [])
    if stage["tool"] not in ("tessent", "dofile") or not benches or row.get("vector_hash_origin") != "generation":
        return set()
    files = row["artifacts"]
    names = set(benches)
    for bench in benches:
        vecs = {p for p in files if re.fullmatch(re.escape(bench) + r"\.\d+\.vec", p)}
        if bench not in files or not vecs:
            return set()
        if stage["checks"].get("vector_format") == "cfg":
            names.add(bench+".cfg")
        names.update(vecs)
    return names if names <= files.keys() else set()


def _consumes(stage, row, producer, files):
    # evidence_ids comes from the rehashed attempt case, not the review.
    return bool(files) and all(
        p in stage["reads"] and p+"#"+producer["artifacts"][p] in row["evidence_ids"]
        for p in files)


def _ssn_patterns(stages, rows, modes):
    seen = set()
    for fault in ("stuck", "transition"):
        sid, mode = "core." + fault, modes[fault]
        stage, row = stages[sid], rows[sid]
        names = _vectors(stage, row)
        if (stage["checks"].get("mode") != mode or stage["checks"].get("fault_model") != fault
                or row.get("mode") != mode or row.get("fault_model") != fault
                or not row.get("atpg_test_patterns") or seen.intersection(names)
                or not _consumes(stages["core.sim"], rows["core.sim"], row, names)):
            return False
        seen.update(names)
    return True


# Edges require a verified artifact transfer, not just ordering in the plan.
# @ names refer to a stage already checked in the pilot.
TRANSFERS = {
    "flat": [("insert", "synthesis"), ("synthesis", "scan"), ("scan", "atpg"), ("atpg", "simulation")],
    "ssn": [("other_cores", "top"), ("@core.scan", "top"), ("top", "continuity"),
            ("top", "retarget"), ("@core.stuck", "retarget"), ("@core.transition", "retarget")],
    "tam": [("core", "top_atpg"), ("core", "instance1"), ("core", "instance2")],
    "chiplet": [("die1", "assembly"), ("die2", "assembly"), ("assembly", "directional_patterns"),
                ("directional_patterns", "simulation")],
    "stack": [("@02", "cross_layer"), ("cross_layer", "simulation"),
              ("@02", "internal_patterns"), ("internal_patterns", "internal_retarget")],
    "hybrid": [("horizontal", "returns"), ("vertical", "returns"), ("returns", "simulation"),
               ("horizontal", "simulation"), ("vertical", "simulation")],
}
PATTERNS = {
    "flat": ("atpg",), "ssn": ("continuity", "retarget"),
    "tam": ("core", "top_atpg", "instance1", "instance2"),
    "chiplet": ("directional_patterns",), "stack": ("cross_layer", "internal_patterns", "internal_retarget"),
    "hybrid": ("horizontal", "vertical", "returns"),
}
DIRECTIONS = {"chiplet": ("directional_patterns",), "stack": ("cross_layer",),
              "hybrid": ("horizontal", "vertical", "returns")}


def _full(category, review, result, rows, stages):
    roles = review.get("roles", {})
    if not result["complete"] or set(roles) != set(FULL[category]):
        return False
    ids = set(roles.values())
    if len(ids) != len(roles) or not rows.keys() >= ids:
        return False
    reserved = {"ssn": SSN_STAGES, "stack": ["01", "02"]}.get(category, [])
    if ids.intersection(reserved) or any(
            s["checks"].get(k) or k in rows[sid].get("risks", [])
            for sid, s in stages.items() for k in ("sampled", "fault_injection")):
        return False
    config = review.get("configuration")
    if (not isinstance(config, str) or not config.strip() or config == "unknown"
            or any(stages[sid].get("configuration") != config or not rows[sid]["artifacts"] for sid in ids)):
        return False
    directions = review.get("directions", {})
    if not isinstance(directions, dict) or set(directions) != set(DIRECTIONS.get(category, ())):
        return False
    for endpoints in directions.values():
        if (not isinstance(endpoints, list) or len(endpoints) != 2 or endpoints[0] == endpoints[1]
                or not all(isinstance(v, str) and v.strip() and v != "unknown" for v in endpoints)):
            return False
    if len(set(map(tuple, directions.values()))) != len(directions):
        return False
    if category == "tam":
        instances = review.get("instances")
        if (not isinstance(instances, dict) or set(instances) != {"instance1", "instance2"}
                or len(set(instances.values())) != 2
                or not all(isinstance(v, str) and v.strip() for v in instances.values())):
            return False
    if category == "flat" and (roles["insert"] != "flat.insert" or stages[roles["synthesis"]]["tool"] != "dc"):
        return False
    if "simulation" in roles:
        row = rows[roles["simulation"]]
        if not (_sim(row) or row["transcripts"]):
            return False
    for role in PATTERNS[category]:
        sid = roles[role]
        if not _vectors(stages[sid], rows[sid]):
            return False
        if role in ("atpg", "top_atpg") and not rows[sid].get("atpg_test_patterns"):
            return False
    ancestors = {}
    for sid, stage in stages.items():
        ancestors[sid] = set(stage["needs"]).union(*(ancestors[p] for p in stage["needs"]))
    for src, dst in TRANSFERS[category]:
        parent, child = src[1:] if src.startswith("@") else roles[src], roles[dst]
        if parent not in ancestors[child]:
            return False
        if src in PATTERNS[category] or src in ("@core.stuck", "@core.transition"):
            files = _vectors(stages[parent], rows[parent])
        else:
            files = set(stages[parent]["checks"]["outputs"]).intersection(
                rows[parent]["artifacts"], stages[child]["reads"])
        if not _consumes(stages[child], rows[child], rows[parent], files):
            return False
    return True


def _check(folder, review, checker, release):
    if (set(review) - {"run_id", "category", "release", "plan_sha256", "published_sha256",
                       "library", "roles", "configuration", "directions", "instances", "source_root", "pilot_inputs"}
            or review["category"] not in FULL
            or ("pilot_inputs" in review and review["category"] not in ("ssn", "stack", "flat"))
            or ("source_root" in review and review["category"] != "flat")
            or folder.is_symlink() or folder.name != review["run_id"] or review["release"] != release
            or not ID.fullmatch(folder.name) or digest(folder/"plan.json") != review["plan_sha256"]
            or digest(folder/"published.json") != review["published_sha256"]):
        return None
    plan, result = load(folder/"plan.json"), read_run(folder)
    if (plan["schema"] != 1 or plan["synthetic"] is not False or plan["checker_sha256"] != checker
            or result["run_id"] != folder.name or result["plan_sha256"] != review["plan_sha256"]
            or result["job_state"] != "finished" or result["differences"] or not result["request"]["complete"]
            or result["attempts"] != result["stages"]):
        return None
    rows = {row["id"]: row for row in result["stages"]}
    if len(rows) != len(result["stages"]) or list(rows) != [s["id"] for s in plan["stages"]]:
        return None
    if not any(s["tool"] in ("tessent", "dofile") for s in plan["stages"]):
        return None
    for stage in plan["stages"]:
        row = rows[stage["id"]]
        if (row["status"] != "PASS" or row["recorded"] != "PASS" or row["exit"] != 0
                or stage["tool"] in ("tessent", "dofile") and row["tessent"] != release):
            return None
    category = review["category"]
    pilot = bool(_pilot(category, review, plan, rows))
    full = _full(category, review, result, rows, {s["id"]: s for s in plan["stages"]})
    return dict(category=category, run_id=folder.name, plan_sha256=review["plan_sha256"],
                pilot=pilot, scope={k: review[k] for k in ("configuration", "directions", "instances") if k in review},
                full=full and (category not in ("flat", "ssn", "stack") or pilot))


def matrix(records: list[dict], release: str) -> dict:
    """Inputs are schema 1 directory references, never serialized verdicts."""
    result = dict(schema=1, release=release, pilot=False, evidence=[], replays=[])
    result.update({key+"_full": False for key in FULL})
    for key in ("flat", "ssn", "stack"):
        result[key+"_pilot"] = False
    result["2.5D"] = UNVERIFIED
    errors = (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, RuntimeError)
    try:
        review = _review()
        if not review or not re.fullmatch(r"[0-9]+[.][0-9]+[\w.+-]*", release):
            return result
        approved = {r["run_id"]: r for r in review["runs"]}
        if len(approved) != len(review["runs"]):
            return result
        folders = [Path(r["directory"]) for r in records if set(r) == {"schema", "directory"}
                   and type(r["schema"]) is int and r["schema"] == 1]
        if len({p.name for p in folders}) != len(folders):
            return result
        result["replays"] = sorted(review["replays"])
    except errors:
        return result
    for folder in sorted(folders):
        try:
            row = _check(folder, approved[folder.name], review["checker_sha256"], release)
        except errors:
            continue
        if row:
            result["evidence"].append(row)
            key = row["category"]
            if row["pilot"]:
                result[key+"_pilot"] = True
            if row["full"]:
                result[key+"_full"] = True
    result["pilot"] = (set(result["replays"]) == REPLAYS
                       and all(result[k+"_pilot"] for k in ("flat", "ssn", "stack")))
    if result["chiplet_full"]:
        result["2.5D"] = "仅限已审核构型与方向"
    return result
