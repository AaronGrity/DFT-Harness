"""Bind a reviewed dependency closure to an offline job profile, never to a grant."""

import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import SimpleNamespace

from dft_agent.checks.acceptance import CHECKS, simulation_gate
from dft_agent.checks.freeze import stage_inputs
from dft_agent.checks.mapping import project_review
from dft_agent.checks.review_input import load_review
from dft_agent.core.errors import require
from dft_agent.core.files import read, read_json
from dft_agent.core.records import fields, names, number, parse, same_json, schema, sha, valid_sha
from dft_agent.core.watch import observe_inputs, unchanged
from dft_agent.flow.contracts import required_checks, tool_for
from dft_agent.flow.discovery import verify_ports
from dft_agent.flow.draft import compile_design
from dft_agent.flow.files import verify
from dft_agent.flow.graph import closure, derive, design_units
from dft_agent.flow.inventory import source_status
from dft_agent.flow.planning import plan_view
from dft_agent.flow.publish import new_directory
from dft_agent.flow.review_policy import evaluate, requirements
from dft_agent.flow.spec import relative, resolve_features
from dft_agent.project.profiles import ID

_TSDB_WRITERS = ("access", "logic", "scan", "patterns")


def proposal_digest(doc, design, script_pins):
    """Hash the exact saved configuration, including editable defaults and all draft scripts."""
    plan = {k: v for k, v in doc.items() if k != "proposal_sha256"}
    return sha(dict(plan=plan, spec=design, scripts=script_pins))


def _verify_proposal(folder, saved, design):
    """Check consistency with the proposal. A trusted manifest is still needed for approval."""
    discovery = saved.get("discovery", {})
    markers = {"signal_scope", "required_signals", "input_ports_returned", "input_ports_truncated"}
    if "review_mode" not in saved and "expert" not in saved and markers.isdisjoint(discovery):
        return  # Legacy discovery and drafts compiled without discovery predate this contract.
    require(saved.get("review_mode") == ("expert" if "expert" in saved else "unbound")
            and markers <= discovery.keys(), "盘点审阅模式与当前方案不符")
    scripts = {s["script"]: read(folder, s["script"])[1] for s in saved["stages"] if s.get("script")}
    require(saved.get("proposal_sha256") == proposal_digest(saved, design, scripts),
            "审阅方案或设计配置已变化，请重新规划")


def review_scope(doc: dict, spec: dict, instance: str) -> dict:
    """Only the site record can select an instance, within the inventoried design."""
    name = doc["discovery"].get("unit") or spec.get("top")
    units = design_units(spec)
    require(name in units, "请先核对盘点的设计定义")
    unit = units[name]
    require(instance in ([name] if unit["root"] else unit["instances"]), "审核实例不在所选定义中")
    ids = [s["id"] for s in derive(spec, doc["architecture"]) if s["design"] == name]
    return dict(unit=unit, release=spec.get("release"), topology=spec.get("topology"),
                stage_ids=ids, instance=instance)


def preparation_gaps(doc, reviewed_outputs=False):
    """Classify limits of the generated bindings before the host offers to prepare a job."""
    gaps = ["required." + pair for pair in doc.get("review_policy", {}).get("missing", ())]
    if "expert" in doc:
        for action in ("build", "prepare"):
            gaps.extend(f"expert.{action}.{rule}" for rule in doc["expert"]["holds"][action])
    if not doc["target"]:
        return [*gaps, "single_target"]
    rows = doc["stages"]
    if any(s["status"] != "draft" for s in rows):
        gaps.append("stage_inputs")
    if len({s["design"] for s in rows}) != 1:
        gaps.append("separate_designs")
    if any(tool_for(s) != "dofile" for s in rows):
        gaps.append("site_wrapper")
    if any(item["kind"] == "directory" for item in doc["inputs"]):
        gaps.append("tsdb_inputs")
    if not reviewed_outputs and any(s["task"] in _TSDB_WRITERS for s in rows):
        gaps.append("tsdb_outputs")
    return gaps


def _vector_suggestions(benches):
    """Suggest ordinary cfg bundles. Actual filenames and split vectors need site review."""
    for bench in benches:
        for suffix in (".cfg", ".0.vec", ".po.name"):
            yield bench + suffix
        if bench.endswith("_parallel.v"):
            yield bench + ".chain.name"


def _site_rules(doc, stage):
    discovery = doc["discovery"]
    if stage["task"] == "rtl_drc" and stage["design"] == discovery["facts"].get("top"):
        return discovery["fail_on_rules"]
    return []


def template(doc, spec, files):
    """Suggest filenames and gates. Never imply a complete TSDB output inventory."""
    units = design_units(spec)
    dirs = {r["path"] for r in doc["inputs"] if r["kind"] == "directory"}
    stages = []
    for s in doc["stages"]:
        if s["status"] != "draft":
            continue
        sid = s["id"]
        u = units[s["design"]]
        tool = tool_for(s)
        checks = required_checks(s, u)
        digest = None
        if s.get("tsdb_output"):
            dirs.add(s["tsdb_output"])
        reads = [p for p in s["source_inputs"] if p not in dirs] + s["read_artifacts"]
        writes = list(s["write_artifacts"])
        if writes:
            checks["outputs"] = writes.copy()
        if tool == "dofile":
            digest = hashlib.sha256(files[s["script"]]).hexdigest()
            if "discovery" in doc:
                checks["tessent"] = spec["release"]
                if required := _site_rules(doc, s):
                    checks["fail_on_rules"] = required
        elif tool == "questa":
            reads.extend(_vector_suggestions(s["read_artifacts"]))
            checks["transcripts"] = writes.copy()
        if s["task"] == "patterns":
            benches = writes
            checks.update(benches=benches, vector_format="cfg")
            writes = [*benches, *_vector_suggestions(benches)]
        script = sid + {"dc": ".sh", "questa": ".csh", "dofile": ".do"}[tool]
        stages.append(
            dict(
                id=sid,
                tool=tool,
                script=script,
                script_sha256=digest,
                reads=sorted(set(reads)),
                writes=writes,
                checks=checks,
            )
        )
    return dict(
        schema=1,
        flow_sha256=hashlib.sha256(files["flow.json"]).hexdigest(),
        tsdb_roots=sorted(dirs),
        stages=stages,
    )


def _paths(paths, field):
    require(names(paths) and len(paths) <= 50000, field + " 必须是唯一文件名的列表")
    for p in paths:
        relative(p, field)
    return set(paths)


def _checks(row, stage, unit):
    sid = row["id"]
    tool, task = row["tool"], stage["task"]
    c = row["checks"]
    require(isinstance(c, dict) and c and set(c) <= CHECKS, sid + " 请提供有效的 checks")
    for k in ("design", "mode", "scan_mode", "atpg_mode", "fault_model", "tessent"):
        if k in c:
            require(isinstance(c[k], str) and ID.fullmatch(c[k]), sid + " 验收字段无效 " + k)
    for k in ("coverage", "require_drc", "sampled", "fault_injection"):
        require(type(c.get(k, False)) is bool, sid + " 验收开关应为布尔值")
    for k in ("tests", "fail_on_rules"):
        require(names(c.get(k, [])) and all(ID.fullmatch(n) for n in c.get(k, [])), sid + " 检查项无效 " + k)
    if "chain_transcript" in c:
        require(
            tool == "questa" and c["chain_transcript"] in c.get("transcripts", []),
            sid + " 需要串行链测试记录",
        )
    for k in ("transcripts", "outputs", "benches"):
        require(_paths(c.get(k, []), k) <= set(row["writes"]), sid + " 验收文件需要列入 writes")
    for k in ("faults", "scan_chains", "scope", "min_coverage"):
        require(isinstance(c.get(k, {}), dict), sid + " 需要验收对象 " + k)
    for k, m in c.get("scope", {}).items():
        require(
            k in ("design", "mode", "scan_mode", "atpg_mode", "fault_model")
            and isinstance(m, str)
            and ID.fullmatch(m)
            and m == c.get(k, m),
            sid + " 覆盖率比较范围冲突",
        )
    require(c.get("denominator", "total") in ("relevant", "total"), sid + " 覆盖率分母无效")
    for k, m in c.get("min_coverage", {}).items():
        require(
            re.fullmatch(r"(test|fault)_coverage\.(relevant|total)", k)
            and number(m)
            and 0 <= m <= 100
            and k.endswith("." + c.get("denominator", k.split(".")[-1])),
            sid + " 覆盖率阈值无效",
        )
    for k, v in c.get("scan_chains", {}).items():
        require(ID.fullmatch(k) and type(v) is int and 0 < v < 2**32, sid + " 链数无效")
    for k, v in c.get("faults", {}).items():
        require(k in ("total", "relevant") and type(v) is int and 0 <= v < 2**64, sid + " 故障数无效")
    if task in ("simulation", "access_sim") or "sims" in c:
        require(
            simulation_gate(tool, c) and (c["sims"] == "reported" or c["sims"] < 2**32),
            sid + " 需要正的仿真数量或可信的工具汇总",
        )
    for k, v in required_checks(stage, unit).items():
        if k == "sims":
            require(v == "reported" or c["sims"] >= v, sid + " 需要独立的并行及串行仿真记录")
        else:
            require(c.get(k) == v, sid + " 不允许省略或改写验收条件 " + k)
    if task in ("access", "logic", "scan", "synthesis"):
        require(c.get("outputs"), sid + " 请列明实际交付文件 writes 和 checks.outputs")
    benches = c.get("benches", [])
    if task == "patterns":
        require(len(benches) >= 2, sid + " 需分别绑定并行和串行 testbench")
    if benches or "vector_format" in c:
        fmt = c.get("vector_format")
        require(benches and fmt in ("single", "cfg"), sid + " 请指定向量格式与 testbench")
        writes = set(row["writes"])
        for bench in benches:
            if fmt == "single":
                require(bench + ".0.vec" in writes, sid + " 缺少单文件向量")
            else:
                require(
                    bench + ".cfg" in writes
                    and any(re.fullmatch(re.escape(bench) + r"\.\d+\.vec", w) for w in writes),
                    sid + " 缺少 cfg 或分片向量",
                )


def _select(form, wanted, allowed):
    schema(form)
    fields(form, ["schema", "flow_sha256", "tsdb_roots", "stages"])
    items = form["stages"]
    require(isinstance(items, list) and len(items) <= 1500, "绑定阶段清单无效")
    by_id = {}
    for item in items:
        fields(item, ["id", "tool", "script", "script_sha256", "reads", "writes", "checks"])
        sid = item["id"]
        require(isinstance(sid, str) and sid in allowed and sid not in by_id, "绑定清单包含未知或重复阶段")
        by_id[sid] = item
    rows = []
    for stage in wanted:
        sid = stage["id"]
        require(sid in by_id, sid + " 缺少脚本绑定")
        row = by_id[sid]
        require(tool_for(stage) == row["tool"], sid + " 工具类型不符")
        require(isinstance(row["script"], str) and ID.fullmatch(row["script"]), sid + " 脚本应位于工程根目录")
        require(valid_sha(row["script_sha256"]), sid + " 请审查现场脚本，并填写 script_sha256")
        _paths(row["reads"], "reads")
        _paths(row["writes"], "writes")
        rows.append(dict(row, needs=stage["needs"]))
    return rows


def _tsdb_handoff(stage, writes, databases):
    if stage["task"] in _TSDB_WRITERS:
        target = stage["tsdb_output"]
        require(
            target in databases
            and any(f.startswith(target + "/") for f in set(writes) - set(stage["write_artifacts"])),
            stage["id"] + " 须在固定产物之外逐项提供 TSDB 输出与元数据，请复核 --bindings",
        )


def _binding_bytes(path, pin):
    raw = read(path.parent.resolve(strict=True), path.name, 32 * 2**20)
    digest = hashlib.sha256(raw).hexdigest()
    require(pin in (None, digest), "已登记的作业绑定发生变化")
    form = parse(raw.decode("utf-8"))
    require(isinstance(form, dict), "作业绑定需要 JSON 对象")
    return form, digest


def review_outputs(directory, path, pin=None):
    """Register one operator-provided inventory for the existing single-target review."""
    verify(directory)
    raw = read(directory, "flow.json", 64 * 2**20)
    doc = parse(raw.decode("utf-8"))
    require(isinstance(doc, dict), "无效的流程文件")
    form, digest = _binding_bytes(path, pin)
    require(
        doc["target"] and doc.get("discovery") and not preparation_gaps(doc, True)
        and form.get("flow_sha256") == hashlib.sha256(raw).hexdigest(),
        "请使用此工程单目标草稿对应的作业绑定",
    )
    wanted = doc["stages"]
    rows = _select(form, wanted, {s["id"] for s in wanted})
    databases = _paths(form["tsdb_roots"], "tsdb_roots")
    for stage, row in zip(wanted, rows):
        _tsdb_handoff(stage, row["writes"], databases)
    return digest


def _files(root, rows, dbs, wanted, unit, catalog):
    """Apply the supervisor's single-writer and immutable input rules before freeze."""
    databases = _paths(dbs, "tsdb_roots")
    scripts = {s["script"] for s in rows}
    pinned = {}
    owners = {}
    for row in rows:
        for name in row["writes"]:
            require(name not in owners, "同一文件只能由一个阶段生成")
            owners[name] = row["id"]
    grouped = {}
    result = []
    tasks = {}
    for (row, external, writes), stage in zip(stage_inputs(rows), wanted):
        sid = row["id"]
        task = stage["task"]
        _checks(row, stage, unit)
        require(
            source_status(root, row["script"]).get("sha256") == row["script_sha256"],
            sid + " 请将审核过且摘要相符的脚本放在工程根目录",
        )
        reads = set(row["reads"])
        require(
            not reads.intersection(writes) and not reads.intersection(scripts),
            sid + " 输入不能与输出或阶段脚本重叠",
        )
        for p in stage["source_inputs"]:
            item = catalog[p]
            if item["kind"] == "directory":
                require(
                    p in databases and any(f.startswith(p + "/") for f in external),
                    sid + " 请在 reads 逐文件声明 TSDB，在 tsdb_roots 标明根目录",
                )
            else:
                require(p in external, sid + " 缺少已登记的工程输入")
        for p in external:
            require(p not in owners, sid + " 存在越过依赖或与输出重叠的输入")
            if p not in pinned:
                info = source_status(root, p)
                require(
                    info["status"] == "present" and (p not in catalog or info == catalog[p]),
                    sid + " 源输入缺失、为空或已发生变化",
                )
                pinned[p] = info["sha256"]
        sources = set(reads) - set(external)
        require(set(stage["read_artifacts"]) <= sources, sid + " 未声明脚本所需的上游交付文件")
        require(set(stage["write_artifacts"]) <= set(writes), sid + " 固定输出未完整列入 writes")
        _tsdb_handoff(stage, writes, databases)
        for db in stage["tsdb_reads"]:
            if db in catalog:
                continue
            entries = {p for p in owners if p.startswith(db + "/")}
            require(
                db in databases and entries and entries <= sources, sid + " 须逐项声明完整的上游 TSDB 文件"
            )
        if task == "simulation":
            producer = tasks["patterns"]
            benches = producer["checks"]["benches"]
            vectors = set(benches) | {
                f for f in producer["writes"] if any(f.startswith(b + ".") for b in benches)
            }
            require(vectors <= sources, sid + " 请声明全部 testbench 和向量输入")
        tasks[task] = row
        pins = {p: pinned[p] for p in external}
        binding = dict(script_sha256=row["script_sha256"], inputs=pins)
        result.append(
            dict(
                id=sid,
                task="simulation" if task == "access_sim" else task,
                needs=stage["needs"],
                design=stage["design"],
                script=row["script"],
                tool=row["tool"],
                reads=row["reads"],
                writes=writes,
                checks=row["checks"],
                binding=binding,
            )
        )
    paths = set(owners) | scripts | set(pinned)
    require(not (scripts & set(owners) or scripts & set(pinned)), "脚本与输入输出重叠")
    for f in paths:
        ancestors = {p.as_posix() for p in Path(f).parents}
        require(
            not (ancestors & paths or (f in scripts and (ancestors | {f}) & databases)),
            "文件与目录或数据库边界重叠",
        )
        require(f not in databases, "TSDB 根目录不能作为普通文件")
        db = databases & ancestors
        require(len(db) <= 1 and (db or not f.startswith("tsdb/")), "需声明独立且不重叠的 TSDB 根目录")
        if db:
            name = db.pop()
            require(grouped.setdefault(name, owners.get(f)) == owners.get(f), "同一 TSDB 不能混用不同来源")
    for name in databases:
        require(not {p.as_posix() for p in Path(name).parents} & (paths | databases), "TSDB 路径冲突")
    return result, sorted(grouped)


def _recheck_expert(args, root, saved, doc, spec):
    path = getattr(args, "expert_review", None)
    pin = getattr(args, "expert_sha256", None)
    required = requirements(getattr(args, "require_review", ()))
    policy = saved.get("review_policy")
    require((policy is None and not required) or
            (required and isinstance(policy, dict) and required == policy.get("required")),
            "请沿用规划时登记的全部 --require-review 条件")
    if "expert" not in saved and path is None and pin is None:
        require(not required, "必需的站点审阅记录未绑定")
        return
    expert = saved.get("expert")
    require(saved["target"] == args.stage and path is not None and args.manifest_sha256
            and isinstance(expert, dict) and pin is not None and expert.get("pin") == pin,
            "需复核原目标与站点材料")
    review = load_review(path, pin)
    # Use the newly compiled closure with the verified, pinned discovery sources.
    current = dict(doc, discovery=saved["discovery"])
    scope = review_scope(current, spec, review["subject"]["instance"])
    verify_ports(root, scope["unit"], saved["discovery"])
    require(same_json(saved["discovery"]["selection"].get("signals", {}), scope["unit"].get("signals", {})),
            "信号映射已变化")
    checked = project_review(current, scope, review, pin)
    require(same_json(checked, expert), "决策或证据已变化")
    if required:
        verified = evaluate(required, review, checked, current)
        require(same_json(verified, policy) and not verified["missing"], "所选端口未通过全部必需审核")
    require(not any(checked["holds"][action] for action in ("build", "prepare")), "当前阶段仍缺必需证据")


def _load_selected(args, root, job_root=None):
    """Regenerate the requested closure. A self-written checksum cannot un-block a draft."""
    folder = args.directory
    verified = verify(folder, expected=args.manifest_sha256)
    raw = read(folder, "flow.json", 64 * 2**20)
    saved = parse(raw.decode("utf-8"))
    require(
        saved.get("origin") == "requirements" and saved["synthetic"] is False,
        "仅可绑定设计需求生成的草稿。既有流程请从原始工程配置提交审核",
    )
    original = closure(saved["stages"], args.stage)
    for stage in original:
        require(stage["status"] == "draft", stage["id"] + " 缺少已复核的输入或现场专用方法，不能绑定")
    spec = read_json(folder / "config/design.json", 8 * 2**20)
    _verify_proposal(folder, saved, spec)
    doc, spec, scripts = compile_design(root, spec, target=args.stage)
    require(
        doc["name"] == saved["name"]
        and doc["architecture"] == saved["architecture"]
        and len(original) == len(doc["stages"]),
        "设计需求已变化，请重新搭建",
    )
    catalog = {r["path"]: r for r in saved["inputs"]}
    for item in saved.get("discovery", {}).get("sources", []):
        require(catalog.get(item["path"]) == item == source_status(root, item["path"]),
                "盘点依据已变化，请重新搭建")
    require(all(catalog.get(item["path"]) == item for item in doc["inputs"]), "工程输入已变化，请重新搭建")
    for a, b in zip(original, doc["stages"]):
        require(
            b.get("script")
            and dict(b, directory=a["directory"], script=a["script"]) == a
            and read(folder, a["script"], 4 * 2**20) == scripts[b["script"]].encode(),
            "草稿阶段或脚本与现有需求不一致，请重新搭建",
        )
    _recheck_expert(args, root, saved, doc, spec)
    form, _ = _binding_bytes(args.bindings or folder / "config/bindings.json",
                             getattr(args, "bindings_sha256", None))
    require(form.get("flow_sha256") == hashlib.sha256(raw).hexdigest(), "绑定清单与流程摘要不符")
    rows = _select(form, original, {s["id"] for s in saved["stages"] if s["status"] == "draft"})
    if "discovery" in saved:
        for row, step in zip(rows, original):
            if row["tool"] == "dofile":
                checks = row["checks"]
                require(isinstance(checks, dict) and checks.get("tessent") == spec["release"]
                        and set(_site_rules(saved, step)) <= set(checks.get("fail_on_rules", [])),
                        "请保留盘点时指定的 Tessent 版本及站点 DRC 验收")
    names = {s["design"] for s in original}
    require(len(names) == 1, "跨定义交付需要独立的现场集成工程")
    unit = design_units(spec)[names.pop()]
    if job_root is not None:
        from dft_agent.flow.staging import materialize

        materialize(root, folder, job_root, rows, original, catalog)
        root = job_root
    stages, dbs = _files(root, rows, form["tsdb_roots"], original, unit, catalog)
    return (
        doc,
        spec,
        unit,
        stages,
        dict(
            schema=1,
            flow_sha256=form["flow_sha256"],
            manifest_sha256=verified["manifest_sha256"],
            target=args.stage,
            tsdb_roots=dbs,
        ),
    )


def _bound_profile(args, root, out, job_root):
    doc, spec, u, stages, info = _load_selected(args, root, job_root)
    if job_root is not None:
        root = job_root
    top = u["name"]
    require(ID.fullmatch(doc["name"]), "请指定满足监督器要求的 --project-name，以字母或数字开头")
    goal = dict(id=args.stage, stage=args.stage, kind="custom", instance=top)
    profile = dict(
        schema=2,
        name=doc["name"],
        root="." if root == out.parent else str(root),
        top=top,
        manufacture=spec["manufacture"],
        input=u["input"],
        synthetic=False,
        capabilities=resolve_features(u),
        definitions=[dict(id=top, version=u["version"])],
        instances=[dict(path=top, definition=top)],
        paths=[],
        sources=[],
        scripts=[dict(id=s["id"], path=s["script"], tool=s["tool"]) for s in stages],
        stages=stages,
        intent=dict(schema=1, goals=[goal]),
    )
    profile["flow_binding"] = dict(info, profile_sha256=sha(dict(profile, flow_binding=info)))
    plan = plan_view(root, profile, args.stage)
    require(
        not plan["blockers"] and not plan["missing_inputs"] and plan["run"] == [s["id"] for s in stages],
        "绑定的工程仍缺少必要条件",
    )
    raw = (json.dumps(profile, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    return raw, info["manifest_sha256"], dict(
        schema=1,
        project=doc["name"],
        profile=str(args.out),
        target=args.stage,
        stages=plan["run"],
        profile_sha256=hashlib.sha256(raw).hexdigest(),
        tsdb_roots=info["tsdb_roots"],
        executable=False,
        execution_authorized=False,
        signoff_granted=False,
    )


def bind(args, *, job_root=None):
    root = args.root.resolve(strict=True)
    require(root.is_dir(), "请选择有效的输入工程目录")
    folder = args.directory.resolve(strict=True)
    out = args.out.parent.resolve(strict=True) / args.out.name
    require(out != folder and folder not in out.parents, "绑定配置须存放在审阅目录之外")
    with NamedTemporaryFile(dir=out.parent, prefix=".dft-bind-") as staged:
        with observe_inputs() as inputs:
            raw, manifest_pin, result = _bound_profile(args, root, out, job_root)
            staged.write(raw)
            staged.flush()
            verify(folder, expected=manifest_pin)
        require(unchanged(inputs), "站点材料或工程输入已变化，请重新核对")
        os.link(staged.name, out)
    return result


def prepare(args):
    folder = args.directory.resolve(strict=True)
    dest = args.out.parent.resolve(strict=True) / args.out.name
    require(folder not in dest.parents and dest != folder, "作业目录须独立于审阅目录")
    with new_directory(dest) as work:
        profile = work / "job.dft.json"
        request = SimpleNamespace(**dict(vars(args), out=profile))
        with observe_inputs() as inputs:
            result = bind(request, job_root=work)
            verify(folder, expected=args.manifest_sha256)
        require(unchanged(inputs), "站点材料或工程输入已变化，请重新核对")
        result["profile"] = str(dest / profile.name)
    return result
