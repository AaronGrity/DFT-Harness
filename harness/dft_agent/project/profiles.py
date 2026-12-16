"""Trusted local project profiles. Stage scripts are selected by ID, never by a model."""

import hashlib
import json
import re
from pathlib import Path

from dft_agent.checks.acceptance import blocking_rules, metrics
from dft_agent.core import resources
from dft_agent.core.watch import resolve_input
from dft_agent.diagnostics.logs import analyze
from dft_agent.project import stack as stack_adapter

TOOLS = {"dc", "questa", "tessent", "dofile"}
SSN_PATTERN_COUNT = 4
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")


def local(root, rel):
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError("path outside project: " + str(p))
    resolved = resolve_input(root / p)
    if root not in resolved.parents:
        raise ValueError("path outside project: " + str(p))
    return root / p


def profile(name, root=None):
    if name == "stack":
        base = resolve_input(root if root is not None else stack_adapter.default_source())
        info = stack_adapter.preflight(base)
        steps = [
            dict(
                s,
                script=str(stack_adapter.PKG / s["script"]),
                needs=[f"{i:02d}"] if i else [],
                tool="dc" if s["task"] == "synthesis" else "tessent",
            )
            for i, s in enumerate(info["stages"])
        ]
        return base, dict(
            name="demo_tower", synthetic=True, notice="自造流程模板，仅供本地规划和测试。",
            stages=steps,
            instances=info["instances"],
            links=info["links"],
            width_warnings=info["width_warnings"],
        )
    path = resources.ASSETS / "profiles" / "ssn.json" if name == "ssn" else resolve_input(name)
    data = json.loads(path.read_text(encoding="utf-8"))
    parent = Path.cwd() if name == "ssn" else path.parent
    if data.get("schema") == 2:
        # Schema 2 describes a design and its intent. Stages are derived by the planner.
        base = resolve_input(root if root is not None else parent / data.get("root", "."))
        if not base.is_dir():
            raise ValueError("missing project root: " + str(base))
        return base, data
    base = resolve_input(root if root is not None else parent / data["root"])
    if not base.is_dir() or not data.get("stages"):
        raise ValueError("missing project root or stages: " + str(base))
    seen = set()
    for stage in data["stages"]:
        sid = stage["id"]
        if not ID.fullmatch(sid) or sid in seen:
            raise ValueError("invalid or duplicate stage ID: " + sid)
        seen.add(sid)
        src = local(base, stage["script"])
        if not src.is_file() or not src.stat().st_size:
            raise ValueError("missing script: " + str(src))
        tool = stage.setdefault("tool", "tessent")
        if tool not in TOOLS:
            raise ValueError("unsupported tool: " + tool)
        if not ID.fullmatch(src.name):
            raise ValueError("use a simple script filename: " + src.name)
        for key in ("needs", "args", "outputs", "tests", "fail_on_rules"):
            values = stage.get(key, [])
            if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
                raise ValueError(key + " must be an array of strings")
        for key in ("patterns", "coverage", "require_drc"):
            if type(stage.get(key, False)) is not bool:
                raise ValueError("expected boolean: " + key)
        if any(not re.fullmatch(r"[A-Z]{1,6}[0-9]{1,5}", x) for x in stage.get("fail_on_rules", [])):
            raise ValueError("expected rule IDs such as C27")
        sims = stage.get("sims", 0)
        if sims != "reported" and (type(sims) is not int or sims < 0):
            raise ValueError("sims must be an integer or reported")
        if tool == "questa" and (not sims or sims == "reported"):
            raise ValueError("Questa requires an explicit simulation count")
        if tool == "dc" and not stage.get("outputs"):
            raise ValueError("DC requires a netlist output")
        if not isinstance(stage.get("min_coverage", {}), dict) or not isinstance(
            stage.get("scan_chains", {}), dict
        ):
            raise ValueError("min_coverage and scan_chains must be objects")
        if tool not in ("tessent", "dofile") and any(
            stage.get(k)
            for k in (
                "min_coverage",
                "coverage",
                "scan_chains",
                "require_drc",
                "tests",
                "patterns",
                "mode",
                "fail_on_rules",
            )
        ):
            raise ValueError("Tessent gate on non-Tessent stage: " + sid)
        for count in stage.get("scan_chains", {}).values():
            if type(count) is not int or count < 1:
                raise ValueError("expected positive chain count")
        for metric, threshold in stage.get("min_coverage", {}).items():
            if (
                not re.fullmatch(r"(test_coverage|fault_coverage)\.(total|relevant)", metric)
                or type(threshold) not in (int, float)
                or not 0 <= threshold <= 100
            ):
                raise ValueError("invalid coverage gate: " + metric)
        if not any(
            stage.get(k)
            for k in ("outputs", "patterns", "sims", "require_drc", "min_coverage", "scan_chains")
        ):
            raise ValueError("no acceptance criteria: " + sid)
        for output in stage.get("outputs", []):
            local(base, output)
        if tool in ("tessent", "dofile") and not re.search(
            r"^\s*set_current_design\s+" + re.escape(stage["design"]) + r"\s", src.read_text() + "\n", re.M
        ):
            raise ValueError("design differs from script: " + sid)
    data["stages"] = ordered(data)
    return base, data


def ordered(data, target=None):
    stages = {s["id"]: s for s in data["stages"]}
    done, active, order = set(), set(), []

    def visit(sid):
        if sid in done:
            return
        if sid in active or sid not in stages:
            raise ValueError("unknown stage or dependency cycle: " + sid)
        active.add(sid)
        for dep in stages[sid]["needs"]:
            visit(dep)
        active.remove(sid)
        done.add(sid)
        order.append(stages[sid])

    for sid in [target] if target else stages:
        visit(sid)
    return order


def vector_files(case, benches, start, errors):
    """Validate the external-vector format used by the SSN example."""
    hashes = {}
    for bench in benches:
        cfg = Path(bench + ".cfg")
        manifest = local(case, cfg)
        if not manifest.is_file() or not manifest.stat().st_size or manifest.stat().st_mtime_ns < start:
            errors.append("missing, empty or stale: " + str(cfg))
            continue
        hashes[str(cfg)] = resources.digest(manifest)
        names = [s.split()[0] for s in manifest.read_text().splitlines() if s.strip()]
        if not names or not all(
            re.fullmatch(re.escape(Path(bench).name) + r"\.\d+\.vec", n) for n in names
        ):
            errors.append("invalid vector manifest: " + str(cfg))
            continue
        for name in names:
            rel = str(cfg.parent / name)
            vector = local(case, rel)
            if not vector.is_file() or not vector.stat().st_size or vector.stat().st_mtime_ns < start:
                errors.append("missing, empty or stale: " + rel)
            else:
                hashes[rel] = resources.digest(vector)
    return hashes


def assess(case, stage, log, code, start):
    info = analyze(log, code)
    errors, artifacts = [], {}
    tool = stage["tool"]
    for rule in blocking_rules(info, stage.get("fail_on_rules", [])):
        errors.append("configured blocking rule reported or ignored: " + rule)
    if info["log_status"] == "FAIL":
        errors.append("tool or simulation failure")
    if info["log_status"] == "INCOMPLETE" and code is not None:
        errors.append("incomplete simulation")
    src = local(case, stage["script"])
    outputs = list(stage.get("outputs", []))
    if tool in ("tessent", "dofile"):
        if not info["normal_exit"]:
            errors.append("missing normal exit")
        observed_design = info["design"] if stage.get("mode") else info["stage_design"]
        for field, observed in (("design", observed_design), ("mode", info["mode"])):
            if stage.get(field) and stage[field] != observed:
                errors.append("wrong or missing " + field)
        expected = stage.get("sims", 0)
        if expected == "reported":
            if len(info["started"]) != 1 or info["started"][0] <= 0:
                errors.append("missing simulation start")
            expected = sum(info["started"])
        if info["simulations"] != ([[0, 0, 0, expected, 0]] if expected else []):
            errors.append("unexpected simulation counts")
        for name in stage.get("tests", []):
            if not any(t["name"] == name and t["status"] == "pass" for t in info["tests"]):
                errors.append("missing test: " + name)
        compared = metrics(info, stage)
        errors.extend(compared["failed"] + compared["missing"])
        if stage.get("require_drc") and not info["checked_drc"]:
            errors.append("missing check_design_rules")
        for mode, expected_chains in stage.get("scan_chains", {}).items():
            if info["scan_chains"].get(mode) != expected_chains:
                errors.append(f"expected {expected_chains} scan chains in {mode}")
        if stage.get("patterns"):
            paths = re.findall(r"^write_patterns\s+(patterns/[\w.\-]+\.v)\s", src.read_text(), re.M)
            count = stage.get("pattern_count", SSN_PATTERN_COUNT)
            if type(count) is not int or count < 1 or len(set(paths)) < count:
                errors.append("incomplete pattern declarations")
            benches = [str(src.parent.relative_to(case) / p) for p in paths]
            outputs.extend(benches)
            info["vector_artifacts"] = vector_files(case, benches, start, errors)
            info["vector_hash_origin"] = "generation"
    elif tool == "dc":
        if not info["dc_exit"]:
            errors.append("missing DC completion")
    else:
        # The default retarget scripts have a separate intentional fault-injection branch.
        normal = re.split(r"^\s*else\s*$", src.read_text(), maxsplit=1, flags=re.M)[0]
        paths = re.findall(r"^\s*vsim\s+.*?\s-l\s+(logfiles/[\w.\-]+)", normal, re.M)
        if len(set(paths)) != stage["sims"]:
            errors.append("unexpected Questa transcript count")
        info["questa_compares"] = []
        for rel in paths:
            output = str(src.parent.relative_to(case) / rel)
            outputs.append(output)
            transcript = local(case, output)
            if transcript.is_file():
                text = transcript.read_text(errors="replace")
                summary = analyze(text, 0)
                info["questa_compares"].append(
                    dict(
                        log=rel,
                        miscompares=summary["miscompares"],
                        simulated_scan_patterns=summary["simulated_scan_patterns"],
                    )
                )
                if not summary["compare_summary"] or summary["error_count"]:
                    errors.append("simulation failed or no compare summary: " + rel)
    for rel in outputs:
        p = local(case, rel)
        if not p.is_file() or not p.stat().st_size or p.stat().st_mtime_ns < start:
            errors.append("missing, empty or stale: " + rel)
        else:
            artifacts[rel] = resources.digest(p)
    status = "FAIL" if errors else "INCOMPLETE" if code is None else "PASS"
    return dict(info, id=stage["id"], status=status, errors=errors, artifacts=artifacts)


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def dispatch(name, base, data, directory, target=None):
    raise ValueError("legacy and schema 2 execution require an approved frozen plan")
