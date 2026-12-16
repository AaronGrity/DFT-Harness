"""Local DFT investigations. Curators control approval inputs and the published store.

Drafts use private canonical JSON. Only the fixed investigation procedure and
typed observations may cross the review boundary. Digests detect substitution,
they do not authenticate an operator with write access to the store.
"""

import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from dft_agent.advice import disclosure as policy
from dft_agent.core.records import compact
from dft_agent.runs import history
from dft_agent.runs.history import run_project

METHOD = ("C27 排查。按模式运行 report_drc_rules C27 -verbose，核对完整层次节点、"
          "驱动和全部受影响单元。数量相同不足以去重。根因和修复均未验证。")


PROCEDURES = {
    "DFT": "DFT 排查。定位首个异常阶段，逐次核对输入、日志、退出回执和产物摘要，按原验收条件复验。",
    "ATPG": "ATPG 排查。核对故障模型、模式、覆盖率分母与图样数量，按相同条件重新生成并仿真。",
    "DRC": "DRC 排查。定位首条规则及对应实例，核对时钟和测试使能，在原模式下复查规则。",
    "SCAN": "SCAN 排查。逐模式核对链数、链长和移位路径，复验链连接及移位仿真。",
    "SIM": "SIM 排查。核对图样、测试平台和首个失配周期，复验比较计数和原生退出码。",
    "C27": METHOD,
}


def digest(item):
    return hashlib.sha256(compact(item)).hexdigest()


def _require(condition):
    if not condition:
        raise PermissionError("invalid investigation or review")


def _scope(scope):
    keys = {"project_id", "object", "assembly", "release"}
    _require(set(scope) == keys | {"schema"} and type(scope["schema"]) is int
             and scope["schema"] == 1 and all(isinstance(scope[k], str)
             and scope[k].strip() for k in keys))
    return dict(scope)


def _hierarchical(value):
    return isinstance(value, str) and re.fullmatch(r"(/[A-Za-z0-9_.$:\[\]-]+)+", value)


def _identity(scope, records):
    """Conflicting source identities cannot be overridden by an operator label."""
    identity = dict(scope)
    aliases = dict(design="object", stage_design="object", tessent="release",
                   stage="stage_id", id="stage_id", project="project_id", profile="project_id")
    for record in records:
        for src in (record, record.get("scope", {}), record.get("owner", {}), record.get("receipt", {})):
            _require(isinstance(src, dict))
            for key, value in src.items():
                key = aliases.get(key, key)
                if value is None or key not in (*scope, "stage_id", "run_id", "plan_sha256", "attempt", "token"):
                    continue
                if key in ("attempt", "schema"):
                    _require(type(value) is int and value > 0)
                else:
                    _require(isinstance(value, str) and value.strip())
                _require(identity.setdefault(key, value) == value)
    return identity


def _glitches(report):
    events = report.get("rule_events", [])
    rows = report.get("potential_glitches", [])
    for row in rows:
        # Historical diagnostics omitted the rule on individual glitch details.
        # Only the immediately applicable, unambiguous event can establish it.
        if "rule" not in row:
            prior = [e for e in events if e["line"] <= row["line"]]
            _require(prior and len(events) < 100)
            line = max(e["line"] for e in prior)
            nearest = [e for e in prior if e["line"] == line]
            _require(len(nearest) == 1 and nearest[0]["rule"] == "C27"
                     and nearest[0]["mode"] == row["mode"])
        else:
            _require(row["rule"] == "C27")
    return [dict(row, schema=1, rule="C27") for row in rows]


def _compare(rows):
    for row in rows:
        _require(type(row["schema"]) is int and row["schema"] == 1
                 and row.get("rule") == "C27" and _hierarchical(row.get("pin"))
                 and isinstance(row["mode"], str) and row["mode"].strip()
                 and all(type(row[k]) is int and row[k] > 0 for k in ("affected_elements", "line")))
    first = rows[0]
    pin = first["pin"] if all(r["pin"] == first["pin"] for r in rows) else None
    unique = None
    if (pin and _hierarchical(first.get("driver"))
            and all(r.get("driver") == first["driver"] and r.get("port") == first.get("port")
                    and isinstance(r.get("loads"), list) and all(map(_hierarchical, r["loads"]))
                    and len(set(r["loads"])) == len(r["loads"]) == r["affected_elements"]
                    and set(r["loads"]) == set(first["loads"]) for r in rows)):
        unique = first["affected_elements"]
    return pin, unique


def _family(report):
    if report.get("family") in PROCEDURES and report["family"] != "C27":
        return report["family"]
    if report.get("miscompares") or report.get("simulations"):
        return "SIM"
    if report.get("rule_events") or report.get("checked_drc"):
        return "DRC"
    if report.get("fault_model") or report.get("coverage_pct"):
        return "ATPG"
    if report.get("scan_chains"):
        return "SCAN"
    return "DFT"


def draft(rows: list[dict], scope: dict) -> dict:
    """Explicit C27 details from one attempt or ordered reports for one stage."""
    scope = _scope(scope)
    _require(isinstance(rows, list) and rows and all(
        type(r.get("schema")) is int and r["schema"] == 1 for r in rows))
    failed, risks = [], []
    result = "not rechecked"
    if any("pin" in r or "affected_elements" in r for r in rows):
        _identity(scope, rows)
        glitches = rows
    else:
        previous = 0
        common = {}
        for report in rows:
            identity = _identity(scope, [report, *report.get("rule_events", []),
                                          *report.get("potential_glitches", [])])
            for key in ("stage_id", "run_id", "plan_sha256"):
                if key in identity:
                    _require(common.setdefault(key, identity[key]) == identity[key])
            if len(rows) > 1:
                _require("stage_id" in identity and identity.get("attempt", 0) > previous)
                previous = identity["attempt"]
            result = report.get("status") or report.get("log_status")
            _require(result in ("PASS", "FAIL", "INCOMPLETE", "BLOCKED", "NO_ERROR_DETECTED"))
            if result == "FAIL":
                failed.append(report)
            risks.extend(report.get("risks", []))
        glitches = _glitches(rows[-1])
    pin, unique = None, None
    if glitches:
        pin, unique = _compare(glitches)
        family = "C27"
        risks.append("potential glitch")
    else:
        family = _family((failed or rows)[0])
        risks.append("stage outcome does not establish root cause")
    return dict(schema=1, visibility="private", scope=scope, phenomenon=family,
                evidence=rows, pin=pin, unique_loads=unique, hypothesis=None, failed_attempts=failed,
                verification=PROCEDURES[family], result=result, risks=risks, fixed=False)


@contextmanager
def _directory(path):
    """Pin the directory and reject links in every component."""
    path = path.absolute()
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            _require(part != "..")
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(fd, name):
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
        info = os.fstat(f.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        return f.read()


def _load(path):
    from dft_agent.core.records import unique_pairs
    with _directory(path.parent) as fd:
        return json.loads(_read(fd, path.name).decode(), object_pairs_hook=unique_pairs)


def _write(fd, name, body):
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "wb") as f:
        f.write(body)


def _record(fd, store, record):
    name = digest(record) + ".json"
    _write(fd, name, compact(record))
    return store / name


def _approval(approval, **expected):
    reviewer = approval.get("reviewer")
    _require(isinstance(reviewer, str) and reviewer.strip()
             and compact(approval) == compact(dict(schema=1, reviewer=reviewer, **expected)))


def publish(item: dict, approval: dict, store: Path) -> Path:
    scope = _scope(item["scope"])
    _approval(approval, kind="investigation", project_id=scope["project_id"], item_sha256=digest(item))
    checked = draft(item["evidence"], scope)
    for key in ("schema", "visibility", "phenomenon", "verification", "pin", "unique_loads", "fixed"):
        _require(compact(item[key]) == compact(checked[key]))
    public = dict(scope=scope, method=checked["verification"], fixed=False, pin=checked["pin"],
                  unique_loads=checked["unique_loads"])
    with _directory(store) as fd:
        return _record(fd, store, dict(schema=1, approval=approval, public=public))


def _fetch(fd, identity):
    _require(re.fullmatch("[0-9a-f]{64}", identity))
    raw = _read(fd, identity + ".json")
    _require(hashlib.sha256(raw).hexdigest() == identity)
    record = json.loads(raw.decode())
    _require(raw == compact(record) and type(record["schema"]) is int and record["schema"] == 1)
    return record


def _publication(fd, identity):
    record = _fetch(fd, identity)
    public, approval = record["public"], record["approval"]
    scope = _scope(public["scope"])
    _approval(approval, kind="investigation", project_id=scope["project_id"],
              item_sha256=approval["item_sha256"])
    _require(re.fullmatch("[0-9a-f]{64}", approval["item_sha256"])
             and set(public) == {"scope", "method", "fixed", "pin", "unique_loads"}
             and public["method"] in PROCEDURES.values() and public["fixed"] is False
             and (public["pin"] is None or _hierarchical(public["pin"]))
             and (public["unique_loads"] is None or type(public["unique_loads"]) is int
                  and public["unique_loads"] > 0))
    return public


def _reuse_target(fd, identity, approval):
    public = _publication(fd, identity)
    source = public["scope"]
    target = _scope(approval["target"])
    _require(source["project_id"] != target["project_id"])
    _approval(approval, kind="reuse", publication_sha256=identity, source=source, target=target)
    return target, public["method"]


def reuse(identity, approval, store):
    with _directory(store) as fd:
        _reuse_target(fd, identity, approval)
        return _record(fd, store, dict(schema=1, approval=approval))


def entries(store, scope):
    """Reuse only the reviewed method, never transfer project observations."""
    if scope.get("fixed", False) is not False:
        return
    with _directory(store) as fd:
        for name in sorted(os.listdir(fd)):
            if not re.fullmatch("[0-9a-f]{64}\\.json", name):
                continue
            identity = name[:-5]
            approval = _fetch(fd, identity)["approval"]
            if approval["kind"] == "reuse":
                target, method = _reuse_target(fd, approval["publication_sha256"], approval)
            else:
                public = _publication(fd, identity)
                target, method = public["scope"], public["method"]
            if all(scope.get(k) == v for k, v in target.items()):
                yield dict(target, visibility="project", origin="experience",
                           source=identity, text=method)


def _export(args):
    with _directory(args.store) as fd:
        public = _publication(fd, args.publication)
    rules = policy.bind(args.disclosure, public["scope"]["project_id"])
    ticket = policy.preview(public, "experience", rules)
    path = args.output.absolute()
    _require((ticket["recipient"], ticket["purpose"], ticket["model"]) == (str(path), "export", "")
             and ticket["body"] != "{}")
    view = policy.requests([ticket], rules, args.preview_sha256 is not None, args.preview_sha256)
    if args.preview_sha256 is None:
        return view
    with _directory(path.parent) as fd:
        _write(fd, path.name, policy.release(ticket, rules))
    return dict(exported=True)


def command(args):
    if args.operation == "draft":
        scope = _scope(_load(args.scope))
        prior = []
        if args.run_dir:
            run = history.read_run(args.run_dir)
            _require(run_project(args.run_dir, run) == scope["project_id"]
                     and run.get("job_state") != "uncertain")
            report, = [s for s in run["stages"] if s["id"] == args.stage]
            # The latest stage includes dependency re-evaluation. Do not replace
            # it with the provisional decision in the attempt list.
            prior = [r for r in run.get("attempts", []) if r["id"] == args.stage
                     and r.get("attempt") and r["attempt"] < report.get("attempt", 0)]
            bound = {k: run[k] for k in ("run_id", "plan_sha256") if k in run}
            for row in [*prior, report]:
                _identity(scope, [row, bound])
            prior = [dict(r, **bound) for r in prior]
            report = dict(report, **bound)
        else:
            report = _load(args.report)
            if args.stage:
                _identity(scope, [report, dict(stage_id=args.stage)])
                report = dict(report, stage_id=args.stage)
        rows = [dict(r, schema=r.get("schema", 1)) for r in [*prior, report]]
        item = draft(rows, scope)
        item.update(report_sha256=digest(report), stage=report.get("id", report.get("stage_id")),
                    attempt=report.get("attempt"), status=report.get("status"))
        return dict(item=item, item_sha256=digest(item))
    if args.operation == "export":
        return _export(args)
    approval = _load(args.approval)
    if args.operation == "publish":
        return dict(publication_sha256=publish(_load(args.item), approval, args.store).stem)
    return dict(reuse_sha256=reuse(args.publication, approval, args.store).stem)
