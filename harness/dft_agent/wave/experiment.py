"""Bound VCD/FST review and local recheck. No script, simulator or arbitrary MCP paths."""

import json
import re
import sys
from hashlib import sha256
from importlib.util import find_spec

from dft_agent.wave.gates import NAME, Cone
from dft_agent.wave.hdl import Unknown, compile_netlist, need
from dft_agent.wave.pattern_trace import (
    Circuit,
    annotations,
    canonical,
    read_levels,
    unique,
)
from dft_agent.wave.review import compare, sample
from dft_agent.wave.scan_window import scan_chain

_COMMON = set(
    """schema origin kind project_id design dut mode pattern_set assembly target clock edge
              start_ps end_ps strobe_ps netlist_sha256 library_sha256 wave_sha256""".split()
)
_REQUIRED = {"x": {"enable", "expected"}, "scan": {"registers", "models", "scan_in"}}
_FIX = {
    "COMPARE_X": "沿候选路径查找初始化、隔离或驱动缺失。核实上游行为后修正来源，保留比较使能和原期望值。",
    "COMPARE_Z": "核对三态驱动和方向，在规定的比较相位恢复唯一有效驱动。",
    "WRONG_VALUE": "对照同一图样的参考值，先核对图样编号、装载顺序和比较相位。",
    "LINK_MISMATCH": "核对上一级 Q 到本级 SI 的连接、强制驱动和链序，修正经确认的错接或仿真注入。",
    "CAPTURE_MISMATCH": "核实本级 SE 极性、局部时钟、异步控制与时序违例，再检查单元模型和采样延迟。",
    "NOT_SHIFTING": "核对 SE 有效极性和进入移位的时序，再核实当前模式。",
    "OUTPUT_MISMATCH": "从末级 Q 查到 SO，核对输出端口映射、缓冲路径和比较相位。",
    "AMBIGUOUS_SELECTION": "补充 SI 与 D 可区分的移位激励，再建立新的对照。",
    "LOCAL_CLOCK": "核对本级时钟和参考时钟的相位及门控，选择同一时钟段。",
    "Q_TIMING": "核对时钟到 Q 的延时与采样相位，复杂时序请用带 SDF 的图样调查。",
    "RESET_ACTIVE": "核对异步复位极性和释放窗口，再选择稳定的移位段。",
    "UNKNOWN_DRIVER": "补采起始链状态与前级驱动，追溯上一级 Q 首次出现 X 或 Z 的时刻。",
    "UNSTABLE_INPUT": "检查输入与有效沿同刻变化的原因，补采可区分采样顺序的波形。",
    "COMPARE_ENABLE": "核对比较使能、期望掩码和采样相位。",
    "STROBE_RACE": "目标与比较点同刻发生变化，核对仿真事件顺序和采样相位。",
    "UNRESOLVED_CONE": "补齐门级波形、边界模型和时序，保留未决状态。",
}
_STATUS = {
    "NOT_RUN": "未提供复验",
    "WINDOW_MATCHES": "复验窗口一致",
    "STILL_FAILING": "复验仍有异常",
    "INCONCLUSIVE": "复验证据不足",
    "SCOPE_CHANGED": "复验条件变化",
    "NO_BASELINE": "缺少基线失败",
}


def _manifest(raw, args, project_id):
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    need(
        type(doc) is dict
        and type(doc.get("schema")) is int
        and doc["schema"] == 1
        and doc.get("kind") in ("x", "scan"),
        "expected wave case schema 1",
    )
    kind = doc["kind"]
    required = _COMMON | _REQUIRED[kind]
    allowed = required | {"timescale", "recheck_sha256"}
    if kind == "x":
        allowed.add("boundaries")
    need(required <= doc.keys() <= allowed, "missing or unexpected case fields")
    need(
        doc["origin"] in ("synthetic", "simulation")
        and all(
            type(doc[k]) is str and doc[k].strip()
            for k in ("project_id", "design", "mode", "dut", "assembly", "pattern_set")
        ),
        "invalid case scope",
    )
    need(project_id is None or project_id == doc["project_id"], "project mismatch")
    need(all(NAME.fullmatch(p) for p in doc["dut"].split(".")), "invalid simulation hierarchy")
    names = [doc["clock"], doc["target"], doc["enable" if kind == "x" else "scan_in"]]
    need(all(canonical(n) for n in names) and len(set(names)) == 3, "ambiguous signal mapping")
    need(
        doc["edge"] in ("posedge", "negedge")
        and all(type(doc[k]) is int for k in ("start_ps", "end_ps", "strobe_ps"))
        and 0 <= doc["start_ps"] < doc["end_ps"] < 2**63
        and 0 < doc["strobe_ps"] < doc["end_ps"],
        "invalid edge, window or strobe offset",
    )
    need(bool(args.recheck) == ("recheck_sha256" in doc), "bind recheck file and digest together")
    need(
        type(doc["library_sha256"]) is list
        and len(doc["library_sha256"]) == len(args.library)
        and all(
            type(s) is str and re.fullmatch("[0-9a-f]{64}", s)
            for s in [
                doc["wave_sha256"],
                doc["netlist_sha256"],
                *doc["library_sha256"],
                doc.get("recheck_sha256", doc["wave_sha256"]),
            ]
        ),
        "invalid input digests",
    )
    if kind == "x":
        expected = doc["expected"]
        need(
            type(expected) is str and re.fullmatch("[01-]{1,256}", expected) and expected.strip("-"),
            "declare expected bits and at least one enabled comparison",
        )
    else:
        need(
            type(doc["registers"]) is dict
            and 0 < len(doc["registers"]) <= 32
            and type(doc["models"]) is dict,
            "invalid register mapping",
        )
    return doc


def _build(case, args):
    comp, top, _ = compile_netlist(args, case)
    if case["kind"] == "scan":
        mapped = dict(case, compare={"target": case["target"]})
        cone = Circuit(comp, top, mapped, annotations(args, case))
        cone.links = scan_chain(cone)
    else:
        cone = Cone(comp, top, case)
        cone.graph = cone.build(case["target"])
        for field in ("enable", "clock"):
            cone.scalar(canonical(case[field]), field)
        keys = [case["target"], case["clock"], case["enable"]]
        cone.keys = keys + sorted(cone.graph.keys() - cone.literals.keys() - set(keys))
    return cone


def _summary(result):
    before = result["before"]
    event = before["first_failure"] or before["first_gap"]
    code = event["code"] if event else "NO_FAILURE"
    status = result["recheck"]["status"]
    where = f" · {event['at_ps']} ps" if event else ""
    if event and result["kind"] == "scan":
        where += f" · 有效沿 {event['edge_ps']} ps"
    action = _FIX.get(code, "保留当前观察，核对其他图样和采样窗口。")
    candidates = before.get("trace", {}).get("candidates", [])
    if code in ("COMPARE_X", "COMPARE_Z") and candidates:
        if len(candidates) > 1:
            action = "保留全部候选，逐支路核对屏蔽释放和有效驱动，单独修正并对照每次重放。"
        elif candidates[0]["level"] == "z":
            action = _FIX["COMPARE_Z"]
        elif candidates[0]["kind"] == "primary_input":
            action = "核对该输入首次变为 X 前的激励、初始化和驱动时序。恢复约定的二值激励，保留原比较使能与期望。"
        elif candidates[0]["kind"] == "constant":
            action = "复核网表中的未知常量及其测试模式约束。网表修订后另建基线。"
        else:
            action = "候选停在声明的边界上。补采边界内部的初始化、时钟、复位与使能，再判断是否需要修复。"
    next_check = {
        "WINDOW_MATCHES": "仅该窗口的复验符合预期。核对完整回归、日志和下游结果。",
        "SCOPE_CHANGED": "恢复原时钟、激励、初态和比较条件后重放。条件变化时不能直接比较。",
        "INCONCLUSIVE": "补齐缺失证据，重新核对完整的波形窗口。",
        "NO_BASELINE": "先取得能复现异常的有效基线。",
        "STILL_FAILING": "按复验波形中首个异常继续定位，保留基线。",
        "NOT_RUN": "用相同输入和检查条件重新仿真，登记新波形摘要后以 --recheck 复验。",
    }[status]
    result.update(
        finding=code,
        repair_hint=action,
        next_check=next_check,
        decision_summary=f"{code}{where} · {_STATUS[status]}",
    )
    return result


def review(args, manifest, project_id=None):
    """Resolve both inputs before making any claim. Preserve a valid baseline on replay errors."""
    out = dict(
        disposition="OPEN",
        root_cause_confirmed=False,
        signoff_granted=False,
        execution_authorized=False,
        recheck=dict(status="NOT_RUN"),
    )
    try:
        need(
            not manifest.is_symlink() and manifest.is_file() and manifest.stat().st_size <= 2**20,
            "expected a regular wave case up to 1 MiB",
        )
        raw = manifest.read_bytes()
        case = _manifest(raw, args, project_id)
        for path in (args.wave, args.netlist, *args.library, args.recheck):
            need(path is None or (not path.is_symlink() and path.is_file()), "expected regular input files")
        packages = ["pyslang"]
        if args.backend != "wellen":
            packages.extend(("mcp", "wave_mcp"))
        if args.backend != "wave-mcp":
            packages.append("pywellen")
        need(
            sys.version_info >= (3, 10) and all(find_spec(name) for name in packages),
            "需要 Python 3.10 或 3.11 和对应的波形依赖。请运行 dft doctor --require wave。",
        )
        cone = _build(case, args)
        bad, versions, _ = read_levels(cone, args, args.wave, case["wave_sha256"])
        before = sample(cone, bad)
        out.update({k: case[k] for k in sorted(_COMMON)})
        out.update(
            manifest_sha256=sha256(raw).hexdigest(),
            readers=versions,
            readers_agree=True if len(versions) == 2 else None,
            before=before,
        )
        if args.recheck:
            out["recheck_sha256"] = case["recheck_sha256"]
            fixed, other, _ = read_levels(cone, args, args.recheck, case["recheck_sha256"])
            need(other == versions, "reader versions changed")
            after = sample(cone, fixed)
            out.update(after=after, recheck=compare(cone, bad, before, fixed, after))
    except (
        Unknown,
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        ImportError,
        RuntimeError,
        OverflowError,
    ) as exc:
        detail = str(exc) if isinstance(exc, Unknown) else type(exc).__name__
        out.update(error=detail, recheck=dict(status="INCONCLUSIVE"))
        if "before" not in out:
            return dict(
                out,
                finding="INCONCLUSIVE",
                decision_summary="无法核验波形",
                next_check="检查依赖版本、输入摘要、映射和波形覆盖范围。",
            )
    return _summary(out)


def public_view(result):
    """Project only generated codes, counts and suggestions. Never send paths or raw traces."""
    need("before" in result and "error" not in result, "unbound wave review")
    before = result["before"]
    event = before["first_failure"] or before["first_gap"] or {}
    return dict(
        kind=result["kind"],
        origin=result["origin"],
        disposition="OPEN",
        finding=result["finding"],
        at_ps=event.get("at_ps"),
        edge_ps=event.get("edge_ps"),
        edge_count=before["edge_count"],
        gap=bool(before["first_gap"]),
        candidate_count=len(before.get("trace", {}).get("candidates", [])),
        readers_agree=result["readers_agree"],
        recheck_status=result["recheck"]["status"],
        repair_hint=result["repair_hint"],
        next_check=result["next_check"],
        root_cause_confirmed=False,
        execution_authorized=False,
        signoff_granted=False,
    )
