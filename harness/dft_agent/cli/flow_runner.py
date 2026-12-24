"""Explicit freeze and a single-plan MCP runner. Only Rust may authorize or launch a tool."""

import hashlib
import os
import re
import subprocess
from pathlib import Path

from dft_agent.checks.freeze import encode
from dft_agent.cli.supervise import engine_path
from dft_agent.core.errors import InputError, require
from dft_agent.core.files import read, read_json
from dft_agent.core.records import parse, valid_sha
from dft_agent.core.resources import HOME, digest
from dft_agent.flow.planning import plan_view
from dft_agent.mcp.stdio import session, tool
from dft_agent.project.profiles import ID

GATES = {
    "SITE": "站点或隔离账号未就绪，请由操作员检查 site.json、权限和主机。",
    "GRANT": "未找到有效的操作员批准记录。",
    "EXPIRED": "批准已过期，请交由操作员重新审核。",
    "PLAN": "计划内容已变化或不可读取，请重新核对摘要。",
    "INPUT": "待运行的源文件或 dofile 与冻结清单不符，请复核交付后重新准备和冻结。",
    "CLOCK": "请检查站点系统时间。",
    "POLICY": "计划与站点、工具或批准范围不一致。",
    "CHECKER": "检查器与冻结版本不匹配。",
    "USED": "此运行标识已使用，请用 dft_flow_result 核对已有记录。",
    "READY": "当前满足启动前的批准检查，真正运行时仍须重新核验。",
    "UNAVAILABLE": "监督器预检不可用，请检查安装与站点状态。",
}


def _engine():
    try:
        return engine_path()
    except (OSError, ValueError) as exc:
        raise InputError("请使用已安装的 Linux 配套包，并核对 dft.pyz 与 dft-supervisor") from exc


def _pinned(path, expected):
    require(valid_sha(expected), "请提供 SHA-256 摘要")
    raw = read(path.parent.resolve(strict=True), path.name, 64 * 2**20)
    require(hashlib.sha256(raw).hexdigest() == expected, "文件与复核时的摘要不一致")
    record = parse(raw.decode("utf-8"))
    require(isinstance(record, dict), "冻结文件需要 JSON 对象")
    return record


def freeze_job(args):
    """Build baseline from a pinned binding. Site limits and tool selection stay external."""
    _engine()
    require(ID.fullmatch(args.run_id), "运行标识需要简单且唯一的名称")
    root = args.job.resolve(strict=True)
    job = _pinned(root / "job.dft.json", args.profile_sha256)
    require(job.get("flow_binding") and job.get("root") == ".", "请选择 flow prepare 的独立作业目录")
    require(root not in args.out.resolve().parents, "请将计划文件放在作业目录之外")
    target = job["flow_binding"]["target"]
    view = plan_view(root, job, target)
    policy = read_json(args.policy)
    require(
        isinstance(policy, dict)
        and policy.get("project_id") == view["project"]
        and policy["stages"] == view["run"]
        and policy["host"] == os.uname().nodename
        and not policy["allowed_changes"]
        and set(policy["tools"]) == {"dofile"},
        "请核对本机、工程名与完整的目标阶段列表。仅支持 dofile，不允许候选修改",
    )
    exe = policy["tools"]["dofile"]
    path = Path(exe["path"])
    require(
        path.is_absolute()
        and path.resolve(strict=True) == path
        and os.access(path, os.X_OK)
        and read(path.parent, path.name)[1] == exe["sha256"],
        "站点工具路径或摘要不匹配",
    )
    baseline = dict(
        schema=1,
        root=str(root),
        revision=job["definitions"][0]["version"],
        scripts={s["script"]: s["binding"]["script_sha256"] for s in view["stages"]},
        tsdb_roots=view["flow_binding"]["tsdb_roots"],
        checker_sha256=digest(HOME),
    )
    raw = encode(dict(view, run_id=args.run_id), baseline, policy)
    plan = parse(raw)
    with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as dest:
        dest.write(raw)
    return dict(
        schema=1,
        run_id=args.run_id,
        target=target,
        plan_sha256=hashlib.sha256(raw).hexdigest(),
        baseline_sha256=plan["baseline_sha256"],
        policy_sha256=plan["policy_sha256"],
        checker_sha256=plan["checker_sha256"],
        execution_authorized=False,
        signoff_granted=False,
        next="站点独立检查计划、工具与预算。仅操作员能在可信终端批准。",
    )


def _rule_window(row):
    events = row.get("rule_events")
    if not isinstance(events, list):
        return [], dict(coverage="restricted", next="review_original_check")

    stats = row.get("event_stats")
    if not isinstance(stats, dict):
        stats = {}
    total, retained = stats.get("events"), stats.get("retained")
    if type(total) is not int or total < len(events) or type(retained) is not int or retained != len(events):
        total = None

    limit = 12
    shown = events[:limit]
    rules = [
        dict(rule=e["rule"], line=e["line"], occurrences=e["occurrences"])
        for e in shown
        if isinstance(e, dict)
        and isinstance(e.get("rule"), str)
        and re.fullmatch(r"(?:DFT_)?[A-Z]{1,12}[0-9]{1,8}", e["rule"])
        and type(e.get("line")) is int and e["line"] > 0
        and type(e.get("occurrences")) is int and e["occurrences"] >= 0
    ]
    return rules, dict(
        events=total,
        returned=len(rules),
        filtered=len(shown) != len(rules),
        truncated=total > limit if total is not None else len(events) > limit or None,
        coverage="observed_only",
        next="review_original_check",
    )


def _stage(row: dict) -> dict:
    """Never echo site paths, commands, free-form diagnostics or log text to the client."""
    rules, window = _rule_window(row)
    mismatches = [
        k
        for k in ("design", "mode", "scan_mode", "atpg_mode", "fault_model", "tessent")
        if "expected " + k in row.get("reasons", [])
    ]
    logs = [ref.partition("#")[2] for ref in row.get("evidence_ids", []) if ref.startswith("tool.log#")]
    release = row.get("tessent") or ""
    reasons = set(row.get("reasons", []))
    gaps = {
        "missing or invalid manifest.json": "manifest",
        "output inventory": "output_inventory",
        "input inventory": "input_inventory",
        "upstream manifests": "upstream",
        "check_design_rules": "drc",
        "verified log": "tool_log",
        "normal exit or declared design": "completion",
        "simulation counts": "simulation_counts",
        "no valid native exit": "exit",
    }
    return dict(
        id=row["id"],
        status=row.get("status"),
        exit=row.get("exit"),
        attempt=row.get("attempt"),
        release=release if re.fullmatch(r"\d{4}\.\d{1,2}(?:\.\d{1,6})?", release) else None,
        log_sha256=logs[0] if len(logs) == 1 and valid_sha(logs[0]) else None,
        artifact_count=len(row.get("artifacts", {})),
        evidence_gaps=[code for label, code in gaps.items() if label in reasons],
        checked_drc=row.get("checked_drc", False),
        rules=rules,
        rule_window=window,
        mismatches=mismatches,
        blocking_rules=[
            s.split()[-1]
            for s in row.get("reasons", [])
            if re.fullmatch(r"blocking rule [A-Z]{1,12}[0-9]{1,8}", s)
        ][:64],
        error_count=row.get("error_count"),
        warning_count=row.get("warning_count"),
        error_lines=[e["line"] for e in row.get("first_errors", [])[:4] if type(e.get("line")) is int],
    )


def _next(stages, target):
    first = next((s for s in stages if s["status"] != "PASS"), None)
    if not first:
        return dict(
            lookup="handoff.signoff.evidence", stage=target, action="复核本目标的告警、交付物与下游条件。"
        )
    lookup = "debug.drc.playbook"
    action = "先核对首个失败阶段、规则与行号，保留原始记录。"
    if first["mismatches"]:
        lookup = "tessent.shell.session-basics"
        action = "先核对实际工具版本、设计和模式是否与冻结条件一致。"
    elif not first["exit"] and not first["blocking_rules"] and not first["error_count"]:
        if {"output_inventory", "input_inventory", "manifest", "upstream"} & set(first["evidence_gaps"]):
            lookup = "handoff.block.delivery"
            action = "核对本次输入输出清单、TSDB、上游交付及缺失的产物。"
        elif first["status"] == "BLOCKED" or "completion" in first["evidence_gaps"]:
            lookup = "tessent.shell.session-basics"
            action = "核对工具启动与退出记录、前置阶段和当前运行状态。"
    return dict(lookup=lookup, action=action, stage=first["id"])


class _Runner:
    def __init__(self, path, pin):
        self.path = path.parent.resolve(strict=True) / path.name
        self.pin = pin
        self.engine = _engine()
        plan = _pinned(self.path, self.pin)
        require(
            ID.fullmatch(plan["run_id"])
            and ID.fullmatch(plan["target"])
            and plan["synthetic"] is False
            and 0 < len(plan["stages"]) <= 128
            and all(
                s["tool"] == "dofile" and ID.fullmatch(s["id"]) and not s.get("args") for s in plan["stages"]
            ),
            "限于已冻结的单一 Tessent dofile 计划",
        )
        self.job = dict(
            run_id=plan["run_id"],
            target=plan["target"],
            plan_sha256=self.pin,
            stages=[s["id"] for s in plan["stages"]],
            signoff_granted=False,
        )
        self.process = None

    def readiness(self):
        try:
            probe = subprocess.run(
                [self.engine, "readiness", "--plan", self.path, "--plan-sha256", self.pin],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=True,
            )
            gate = parse(probe.stdout)["gate"]
            require(gate in GATES, "预检结果不可用")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            gate = "UNAVAILABLE"
        return dict(
            self.job, gate=gate, can_start=gate == "READY", next=GATES[gate], requires_operator_grant=True
        )

    def _read(self, action):
        p = subprocess.run(
            [self.engine, action, self.job["run_id"]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=90,
        )
        data = parse(p.stdout)
        require(
            data["run_id"] == self.job["run_id"] and data["plan_sha256"] == self.pin,
            "发布结果与冻结计划不一致",
        )
        require(p.returncode in ((0,) if action == "status" else (0, 1, 2)), "执行证据不可用")
        return data

    def result(self):
        blocked = dict(
            self.job,
            state="BLOCKED",
            verified=False,
            next="尚无可核验结果。请由操作员核对站点、计划、批准和运行状态。",
        )
        if self.process and self.process.poll() is None:
            return dict(self.job, state="RUNNING", verified=False, next="dft_flow_result")
        try:
            # The journal authenticates the publication. The checker replays acceptance
            # against that run's own immutable inputs, receipt, artifacts and log.
            self._read("status")
            verified = self._read("verify")
            stages = [_stage(s) for s in verified["stages"]]
            require(
                [s["id"] for s in stages] == self.job["stages"] and not verified["differences"],
                "阶段或独立复核结果不一致",
            )
        except (ValueError, KeyError, OSError, TypeError, subprocess.TimeoutExpired):
            return blocked
        state = "INCOMPLETE"
        if any(s["status"] == "FAIL" for s in stages):
            state = "FAIL"
        elif verified["request"]["complete"] and all(s["status"] == "PASS" for s in stages):
            state = "PASS"
        elif any(s["status"] == "BLOCKED" for s in stages) and all(
            s["status"] in ("PASS", "BLOCKED") for s in stages
        ):
            state = "BLOCKED"
        return dict(
            self.job,
            state=state,
            stages=stages,
            verified=True,
            next=_next(stages, self.job["target"]),
        )

    def query(self, name, args):
        if name == "dft_flow_job":
            return self.readiness()
        if name == "dft_flow_run":
            if args["plan_sha256"] != self.pin:
                return dict(state="REJECTED", verified=False, signoff_granted=False)
            if self.process is None:
                ready = self.readiness()
                if not ready["can_start"]:
                    return dict(ready, state="BLOCKED", verified=False)
                self.process = subprocess.Popen(
                    [self.engine, "run", "--plan", self.path, "--plan-sha256", self.pin],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
        return self.result()


def _tools():
    return [
        tool("dft_flow_job", "Inspect the single pinned run, stage IDs and digest. This grants no approval."),
        tool(
            "dft_flow_run",
            "Start only this approved Tessent plan on explicit user instruction. May consume licenses.",
            "plan_sha256",
            read_only=False,
            open_world=True,
        ),
        tool(
            "dft_flow_result", "Check supervisor publication and independently verify this run. No raw logs."
        ),
    ]


def runner_registration(path, pin):
    runner = _Runner(path, pin)
    return (
        ["flow", "runner", "--plan", str(runner.path), "--plan-sha256", pin],
        [t["name"] for t in _tools()],
    )


def serve(args):
    runner = _Runner(args.plan, args.plan_sha256)
    return session(
        _tools(),
        runner.query,
        instructions=(
            "Inspect dft_flow_job and obtain a direct instruction to run that plan. Never approve a job. "
            "Poll dft_flow_result after launch. Use dft_lookup on the returned review topic. "
            "A verified stage result is limited to the requested job and never grants signoff."
        ),
    )
