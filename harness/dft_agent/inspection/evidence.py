"""Attach a reverified run or bound core handoff to an inspection."""

import time

from dft_agent.core.records import load
from dft_agent.inspection.facts import add_fact
from dft_agent.runs.binding import bind_run


def add_run(scene, profile, directory, plan):
    result, archive, affected = bind_run(directory, profile, scene["project_id"], plan)
    native = "plan_sha256" in result
    scene["sources"].append("run")
    scene["origin"] = "native" if native else "archive"
    scene["revision"] = result.get("revision")
    scene["facts"] = [r for r in scene["facts"] if r["ref"] != "plan.stages"]
    # Removing the placeholder must not reuse the ID of a retained SSN fact.
    for number, fact in enumerate(scene["facts"], 1):
        fact["id"] = f"E{number}"
    records = {s["id"]: s for s in result["stages"]}
    if not native or affected:
        scene["archive"] = archive
    if affected:
        scene["project_scope_sha256"] = None
        for field, label in (("script", "脚本"), ("input", "工程输入")):
            for sid in archive.get(field + "_mismatches", []):
                add_fact(
                    scene,
                    ("运行" if native else "归档") + label + "待核对",
                    f"阶段 {sid} 的{label}摘要与当前版本不一致或无法核实。该阶段及下游的历史结果不能证明当前版本通过。",
                    ["receipt", "eco"],
                    sid + "." + field + "_sha256",
                    92,
                    "warning",
                    stage=sid,
                    hint=f"比对阶段 {sid} 的当前{label}与原始运行副本，确认变更对下游的影响。",
                )
    for s in scene["stages"]:
        sid = s["id"]
        if sid not in records:
            s["state"] = "UNVERIFIED" if s["state"] == "PLANNED" else s["state"]
            continue
        row = records[sid]
        status = row["status"] or "UNVERIFIED"
        s.update(state=status, attempt=row.get("attempt"))
        ref = sid + "#" + (row.get("log_sha256") or row.get("manifest_sha256") or "unknown")[:16]
        if status in ("FAIL", "BLOCKED", "INCOMPLETE"):
            passed = sum(c[3] for c in row.get("simulations", []))
            detail = f"阶段 {sid} 为 {status}。" + (f"已有 {passed} 项仿真通过。" if passed else "")
            hint = None
            if row.get("exit") is None:
                detail += "缺同次原生退出记录。"
                hint = f"先核对阶段 {sid} 的原生退出记录，不能从其他运行借用。"
            else:
                detail += f"退出码 {row['exit']}。"
            add_fact(
                scene,
                "阶段未完成",
                detail,
                ["receipt", s["route"]],
                ref,
                100,
                "blocker",
                stage=sid,
                hint=hint,
            )
        if sid in affected:
            continue
        coverage = result["coverage"].get(sid, {})
        if "test_coverage" in coverage:
            test = coverage["test_coverage"]
            eff = coverage.get("atpg_effectiveness", {}).get("total")
            details = f"{sid} · test coverage 总体 {test.get('total', '?')}%，相关故障 {test.get('relevant', '?')}%。"
            if eff is not None:
                details += f" ATPG effectiveness 为 {eff}%。"
            scene["measurements"]["coverage"][sid] = dict(
                total=test.get("total"),
                relevant=test.get("relevant"),
                effectiveness=eff,
                faults={k: v for k, v in row.get("faults", {}).items() if k in ("total", "relevant")},
            )
            line = row.get("source_lines", {}).get("test_coverage")
            add_fact(
                scene,
                "覆盖率口径",
                details,
                ["coverage", "atpg"],
                ref + (f" L{line}" if line else ""),
                46,
                stage=sid,
            )
        chains = row.get("scan_chains")
        if chains:
            add_fact(
                scene,
                "报告链数",
                sid + " · " + " / ".join(f"{k} {v}" for k, v in chains.items()),
                ["scan", "edt"],
                ref,
                17,
                stage=sid,
            )
        if "C27" in row.get("risks", []):
            add_fact(
                scene,
                "C27 告警",
                sid + " 有结构告警，按模式核对复位负载与有效窗口。",
                ["c27", "drc"],
                ref,
                61,
                "warning",
                stage=sid,
            )
    from dft_agent.owner.evidence import comparisons

    for row in records.values():
        if row["id"] in affected:
            continue
        c = list(comparisons(row))
        if c:
            seen = []
            for name, obs in c:
                a = obs.get("simulated_scan_patterns", [])
                count = str(a[0]) if len(a) == 1 else "?"
                label = name.rsplit("/", 1)[-1]
                style = next(
                    (
                        v
                        for v in ("parallel", "loopback", "serial_chain", "scan")
                        if label.endswith("_" + v)
                    ),
                    "unknown",
                )
                mode = "transition" if "_tdf_" in label else "stuck-at" if "_stuck_" in label else "unknown"
                style = "serial_scan" if style == "scan" else style
                scene["measurements"]["compares"].append(
                    dict(
                        stage=row["id"],
                        mode=mode,
                        style=style,
                        patterns=a[0] if len(a) == 1 else None,
                        miscompares=obs.get("miscompares", []),
                    )
                )
                seen.append(mode + " " + style + " " + count)
            add_fact(
                scene,
                "仿真加载范围",
                f"{len(c)} 份比较记录，依次为 " + " / ".join(seen[:12]) + "。检查每种方式的抽样要求。",
                ["simulation", "pattern"],
                row["id"] + ".comparisons",
                50,
                stage=row["id"],
            )
    scene["counts"].update(
        passed=sum(s["state"] == "PASS" for s in scene["stages"]),
        recorded=len(records),
        request=result["request"]["complete"],
        full_flow=result["full_flow"]["complete"],
    )
    add_fact(
        scene,
        "工程范围",
        f"记录 {len(records)} 步，项目 {scene['counts']['total']} 步。上层接收仍须独立核验。",
        ["handoff", "receipt"],
        "verify.full_flow",
        28,
    )


def add_delivery(scene, path):
    from dft_agent.owner.delivery import bind_project, evaluate

    b = load(path)
    bind_project(scene, b)
    r = evaluate(b, int(time.time()), base=path.resolve().parent)
    scene["sources"].append("bundle")
    status = r["core"]["state"]
    scene["delivery"] = dict(
        state=status,
        site_verified=r["site_verified"],
        origin=r["origin"],
        snapshot=r["snapshot"],
        received=r["top"]["complete"],
        block=r["block"],
    )
    add_fact(
        scene,
        "核级材料",
        f"{r['block']} · {status} · {len(r['top']['pending'])} 项接收待复核。",
        ["handoff", "eco"],
        "delivery#" + r["delivery_sha256"][:16],
        88,
        "blocker" if status == "HOLD" else "observation",
        r["origin"],
    )
    for item in r["items"]:
        if item["state"] in ("FAIL", "BLOCKED", "INCOMPLETE"):
            route = {"atpg": "coverage", "architecture": "budget", "debug": "simulation"}.get(
                item["domain"], item["domain"]
            )
            add_fact(
                scene,
                "待复核条目",
                item["id"] + " · " + item["state"],
                ["handoff", route],
                "delivery.items",
                85,
                "blocker" if item["state"] != "INCOMPLETE" else "unknown",
                r["origin"],
            )
