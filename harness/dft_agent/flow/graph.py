"""Compile explicit design requirements to a dependency graph, without granting execution."""

from dft_agent.core.errors import require
from dft_agent.flow.spec import AUX_INPUTS, PACKAGES, TAP, drc_only_2025_4, estimates, resolve_features
from dft_agent.project.profiles import ordered

# ID-independent contracts. These are review obligations, never observations.
WORK = {
    "insert": ("DFT 插入", "源脚本声明的测试结构与设计视图", "核对设计版本、插入对象和上下游交付。"),
    "hierarchy": ("核级接入", "实例清单、wrapper 与核交付矩阵", "核对每个实例使用的定义、版本、访问路径。"),
    "rtl_drc": ("RTL 规则检查", "设计与时钟清单、DRC 报告", "核对当前设计、库、黑盒、时钟定义及逐条 DRC。"),
    "access": (
        "仪器与访问插入",
        "TSDB、ICL、TCD、配置报告",
        "按配置核对仪器清单、访问控制和实际连接。",
    ),
    "mbist": (
        "MBIST 插入",
        "存储器控制器、TSDB、ICL、TCD、配置报告",
        "核对存储器模型、控制器分组、时钟与仪器访问。",
    ),
    "boundary_scan": (
        "边界扫描插入",
        "边界单元、TAP 连接、配置报告与接口描述",
        "对照 PAD 和封装引脚，检查边界单元、排除项、TAP 和指令。",
    ),
    "ijtag": (
        "IJTAG 仪器接入",
        "仪器网络、ICL、TCD 与配置报告",
        "确认 SIB、控制入口、复位与返回路径，逐项核对目标仪器。",
    ),
    "icl": (
        "ICL 提取与复核",
        "ICL 与仪器连通性记录",
        "核对访问层级、实例、接口和返回路径。",
    ),
    "icl_verify": (
        "ICL 图样验证",
        "ICL 图样与仿真记录",
        "核对同版设计和仪器网络，检查实际运行的图样、仿真数和比较结果。",
    ),
    "writeback": (
        "TSDB 回写",
        "更新的数据库与版本记录",
        "核对输入版本、设计视图、目标数据库与回读结果。",
    ),
    "retarget_sim": (
        "重定向图样仿真",
        "重定向后的图样、仿真及比较记录",
        "按实例和模式核对图样来源、仿真次数、比较结果和首错。",
    ),
    "residual_atpg": (
        "顶层剩余逻辑 ATPG",
        "顶层图样与故障分类",
        "区分核内图样与剩余逻辑，复核覆盖率范围和分母。",
    ),
    "logic": (
        "逻辑测试插入",
        "逻辑测试 TSDB、ICL、TCD、接口",
        "核对 EDT 链与通道、OCC 拦截点、SSH 和动态控制。",
    ),
    "access_sim": (
        "仪器验证",
        "仪器图样、仿真汇总与失败明细",
        "要求正的实际仿真数，核对每份结果并保留完整失败记录。",
    ),
    "repair": (
        "修复复验",
        "冗余映射、BIRA 结果、BISR 加载与复测记录",
        "分别证明可修复性、实际加载和复测，永久存储另审。",
    ),
    "synthesis": (
        "综合与交接",
        "综合网表、SDC、映射与形式验证报告",
        "核对逻辑保护、black box、时钟和 TSDB 版本。",
    ),
    "scan": ("Scan 插入", "gate TSDB、链和扫描单元报告", "分模式复核链数、长度、时序、旁路与跨域 lockup。"),
    "verify": ("门级检查", "Scan mode 与门级 DRC 报告", "确认同版网表、元数据、时钟与模式，核对未扫描单元。"),
    "layout": ("版图后复验", "映射报告、更新的视图与链序", "核对 ECO、布局后链重排、模式和版图后 SDC。"),
    "continuity": (
        "SSN 连通性",
        "配置 PDL、连续性和 loopback 结果",
        "按实际数据通路复核使能、带宽、时钟、返回和对照结果。",
    ),
    "model": ("选择故障模型", "故障模型和 ATPG 模式清单", "确认故障模型、捕获策略、覆盖率分母与约束。"),
    "patterns": (
        "ATPG",
        "图样、testbench、覆盖率与故障分类",
        "检查故障模型、模式、有效图样数、分母和排除项。",
    ),
    "simulation": (
        "图样仿真",
        "并行与串行仿真记录、比较汇总",
        "核对图样来源、模拟库、执行范围、比较次数与首错。",
    ),
    "handoff": (
        "核级交付",
        "TSDB、ICL、TCD、graybox、模式与图样清单",
        "核对内部图样、外部链、版本与实例可见性。",
    ),
    "assembly": (
        "装配与访问核对",
        "构型、KGD、连通性、ICL 与封装接口清单",
        "分开核对每颗裸片及装配后的访问、端点、隔离和返回。",
    ),
    "interconnect": (
        "裸片互连图样",
        "分组端点、位序对照与互连图样",
        "对照独立连接清单，核对端点方向和驱动、采样可见性。",
    ),
    "retarget": (
        "核图样重定向",
        "实例级重定向图样和模式记录",
        "只使用同版本内部图样，核对被选实例、移位通路与比较链。",
    ),
    "signoff": (
        "交付复核",
        "同版交付清单、DRC、覆盖率、仿真、STA 与例外记录",
        "逐目标复核原始记录。该节点不授予签核。",
    ),
}


def closure(stages, target=None):
    require(len(stages) <= 1500, "单次流程超过 1500 个阶段，请拆分核级规划")
    require(len({r["id"] for r in stages}) == len(stages), "阶段名称冲突，请检查核与实例名")
    require(
        target is None or any(r["id"] == target for r in stages),
        "找不到目标阶段，请先用 flow plan 查看阶段 ID",
    )
    try:
        return ordered(dict(stages=stages), target)
    except (ValueError, RecursionError):
        raise ValueError("目标阶段不存在或依赖关系无效") from None


def propagate(stages):
    blocked = set()
    for s in stages:
        s["missing"] = list(dict.fromkeys(s["missing"]))
        s["blocked_by"] = [dep for dep in s["needs"] if dep in blocked]
        if s["missing"] or s["blocked_by"]:
            blocked.add(s["id"])
    return stages


def _missing(doc, names):
    return [k for k in names if not doc.get(k)]


def _logic(unit, features):
    issues = []
    if "edt" in features:
        edt = unit.get("edt", {})
        issues.extend(
            "edt." + k for k in _missing(edt, ["chains", "min_length", "max_length", "inputs", "outputs"])
        )
        if "ssn" not in features:
            issues.extend("edt." + k for k in _missing(edt, ["input_pins", "output_pins"]))
    if "occ" in features and not unit.get("occ"):
        issues.append("occ")
    if "ssn" in features:
        if not unit.get("ssn", {}).get("width"):
            issues.append("ssn.width")
        if not all(k in unit.get("site", {}) for k in ("ssn_setup", "ssn_spec")):
            issues.append("ssn.datapath")
    else:
        needed = ["scan_en", "test_clock"] + (["edt_update"] if "edt" in features else [])
        issues.extend("signals." + k for k in _missing(unit.get("signals", {}), needed))
    return issues


def _base(unit, features, entry):
    fields = ["libraries", "clocks", "rtl" if entry == "rtl" else "netlist"]
    if "mbist" in features:
        fields.append("memory_libraries")
    return _missing(unit, fields)


def _access(unit, features, drc=False):
    site = unit.get("site", {})
    issues = []
    if "boundary_scan" in features:
        issues += ["signals." + k for k in _missing(unit.get("signals", {}), TAP)]
        if not site.get("pad_setup"):
            issues.append("pad_policy")
        if not drc and unit.get("edt", {}).get("use_auxiliary_pins"):
            issues.extend("signals." + k for k in _missing(unit.get("signals", {}), AUX_INPUTS))
            issues.extend("edt." + k for k in _missing(unit["edt"], ("input_pins", "output_pins")))
    if "repair" in features and not drc:
        issues += _missing(unit, ["repair_mode"])
        if not site.get("repair_spec"):
            issues.append("repair_map")
    if "mbist" not in features and "boundary_scan" not in features and not site.get("instrument_setup"):
        issues.append("instrument_icl")
    return issues


def design_units(spec):
    top = spec.get("top") or "UNBOUND"
    units = {top: dict(spec, name=top, root=True)}
    for block in spec.get("blocks", []):
        require(block["name"] != top, "请为顶层与子模块指定不同名称")
        units[block["name"]] = dict(block, level="physical_block", root=False)
    return units


class _Builder:
    def __init__(self, spec, arch):
        self.spec, self.arch = spec, arch
        self.top = spec.get("top") or "UNBOUND"
        self.stages = []

    def add(self, key, task, needs=(), missing=(), *, unit=None, title=None, **meta):
        name, deliver, verify = WORK[task]
        if task == "access":
            selected = set(meta.get("features", ()))
            if {"mbist", "boundary_scan"} <= selected:
                name = "MBIST 与边界扫描插入"
                verify = "核对存储器模型、控制器分组、PAD、边界单元和 TAP 连接。"
            else:
                instrument = next((k for k in ("mbist", "boundary_scan", "ijtag") if k in selected), task)
                name, deliver, verify = WORK[instrument]
        self.stages.append(
            dict(
                id=key,
                task=task,
                title=title or name,
                design=unit or self.top,
                needs=list(dict.fromkeys(needs)),
                missing=list(missing),
                blocked_by=[],
                deliverables=deliver,
                verify=verify,
                **meta,
            )
        )
        return key

    def design(self, unit, prereqs):
        """A definition owns process passes. Instance selection belongs to retargeting."""
        name = unit["name"]
        root = unit["root"]
        entry = unit.get("input")
        features = resolve_features(unit, self.spec["exclude"])
        prefix = "" if root else name + "."
        needs = list(prereqs)
        initial = _missing(unit, ["input", "version", "level"])
        risks = self.arch["risks"] if root else estimates(unit, features, {})[1]
        logic_risks = [k for k in risks if k.startswith(("edt.", "budget."))]
        if root:
            initial += [
                k
                for k in self.arch["missing"]
                if k not in ("faults", "links", "blocks", "active", *logic_risks)
            ]
        else:
            initial += _missing(self.spec, ["release", "manufacture"])
            if "tool_release" in self.arch["risks"]:
                initial.append("tool_release")
            if not features:
                initial.append("features")

        def step(sid, task, missing=(), **kw):
            key = self.add(prefix + sid, task, needs, [*initial, *missing], unit=name, **kw)
            needs[:] = [key]
            initial.clear()
            return key

        handoff = None
        scanned = entry in ("scanned", "post_layout")
        if not scanned:
            rtl = entry != "synthesized"
            family = "rtl" if rtl else "gate"
            base = _base(unit, features, family)
            access = [k for k in features if k in ("mbist", "repair", "boundary_scan")]
            logic = [k for k in features if k in ("edt", "occ", "ssn")]
            if "ijtag" in features and (access or not logic):
                access.append("ijtag")
            if rtl:
                if access:
                    base += _access(unit, access, drc=True)
                step("rtl.drc", "rtl_drc", base, design_id="rtl1", features=access or logic)
                if root and drc_only_2025_4(self.spec, features):
                    initial.append("tool_release")
            else:
                initial += base
            for kind, selected in (("access", access), ("logic", logic)):
                if not selected:
                    continue
                did = family + ("2" if handoff else "1")
                gaps = _access(unit, selected) if kind == "access" else _logic(unit, features) + logic_risks
                if not rtl:
                    gaps.append("gate_mapping")
                if root and self.spec.get("blocks"):
                    gaps.append("child_views")
                step(f"{family}.{kind}", kind, gaps, features=selected, design_id=did, previous_id=handoff)
                handoff = did
                if not rtl:
                    mapped = step(f"gate.{kind}.map", "synthesis", ["gate_mapping"], previous_id=did)
                step(kind + ".verify", "access_sim", _missing(unit, ["simulation_libraries"]), design_id=did)
                if kind == "access" and "repair" in features:
                    step("repair.verify", "repair", ["repair_evidence"], design_id=did)
                if not rtl:
                    needs.append(mapped)  # The next pass consumes the mapped netlist as well as the review.
            if rtl and ("scan" in features or logic):
                step(
                    "synthesis", "synthesis", _missing(unit, ["timing_libraries", "sdc"]), previous_id=handoff
                )
            if "scan" in features:
                gaps = _missing(unit, ["scan_mode"])
                if "edt" not in features:
                    gaps.extend(
                        "signals." + k
                        for k in _missing(
                            unit.get("signals", {}), ("scan_in", "scan_out", "scan_en", "test_clock")
                        )
                    )
                if not root:
                    gaps.append("wrapper_mode")
                step("scan.insert", "scan", gaps, previous_id=handoff, design_id="gate")
        if "scan" in features or scanned:
            gaps = _missing(unit, ["scan_mode"])
            if scanned:
                gaps += logic_risks
                gaps += _missing(unit, ["libraries", "tsdb", "netlist", "design_id"])
            did = unit.get("design_id") if scanned else "gate"
            if entry == "post_layout":
                step("layout.verify", "layout", gaps + ["layout_mapping"], design_id=did)
            else:
                step("gate.verify", "verify", gaps, design_id=did)
            if unit.get("verify_gate_instruments"):
                step(
                    "gate.instruments",
                    "access_sim",
                    _missing(unit, ["simulation_libraries"]),
                    design_id=did,
                    title="门级仪器复验",
                )
        if "ssn" in features:
            step("ssn.continuity", "continuity", ["ssn.pdl"])
        if not needs or initial:
            step("input.review", "hierarchy", ["features"])
        entry_deps = needs[:]
        delivered = []
        if ("scan" in features or "atpg" in features) and not unit["faults"]:
            delivered.append(step("atpg.review", "model", ["faults"]))
        for fault in unit["faults"]:
            gaps = [] if unit.get("modes", {}).get(fault) else ["modes." + fault]
            if fault == "transition":
                if not any(k in unit.get("site", {}) for k in ("capture_setup", "capture_analysis")):
                    gaps.append("capture_procedure")
                if "ssn" in features:
                    gaps += _missing(unit, ["capture_ns"])
            if "ssn" in features:
                gaps.append("ssn.pdl")
            target = self.add(
                prefix + "atpg." + fault,
                "patterns",
                entry_deps,
                gaps,
                fault=fault,
                unit=name,
                design_id=did,
                title="ATPG · " + fault,
            )
            delivered.append(self.simulation(prefix + "sim." + fault, [target], unit, fault))
        if not root:
            missing = ["wrapper_mode"] if unit.get("role", "core") == "core" else ["kgd"]
            finish = self.add(prefix + "handoff", "handoff", delivered or needs, missing, unit=name)
            return [finish], [finish]
        return entry_deps, delivered or needs

    def simulation(self, key, needs, unit, fault=None, instance=None):
        scopes = unit.get("bench_tops", {}).get(fault, {}) if fault and not instance else {}
        gaps = _missing(unit, ["simulation_libraries"])
        if not (scopes.get("parallel") and scopes.get("serial")):
            gaps.append("bench_scope")
        return self.add(key, "simulation", needs, gaps, unit=unit["name"], fault=fault, instance=instance)

    def build(self):
        spec, arch = self.spec, self.arch
        package = arch["topology"] in (*PACKAGES, "package")
        units = design_units(spec)
        root = units[self.top]
        children = [b for b in list(units.values())[1:] if b.get("role") != "passive"]
        deps, selected = [], []
        for block in children:
            _, output = self.design(block, [])
            deps += output
        if not children and arch["topology"] == "hierarchical":
            deps.append(self.add("hierarchy.review", "hierarchy", missing=["blocks"]))
        if package:
            gaps = [k for k in arch["missing"] if k not in ("input", "features", "faults")]
            assembly = self.add("assembly.verify", "assembly", deps, [*gaps, "access_map"])
            deps = [assembly]
        if not package or spec.get("active"):
            entry, selected = self.design(root, deps)
        else:
            entry = selected = deps
        terminals = list(selected)
        if package:
            for link in spec.get("links", []):
                missing = ["external_mode"] + ([] if link.get("map") else ["link_map"])
                k = "d2d." + link["id"]
                pattern = self.add(k, "interconnect", entry, missing, link=link["id"])
                terminals.append(self.simulation("sim." + k, [pattern], root))
        for b in children:
            for instance in b["instances"]:
                for fault in b["faults"]:
                    key = "retarget." + instance + "." + fault
                    path = self.top + "/" + instance
                    dest = self.add(
                        key,
                        "retarget",
                        [*entry, b["name"] + ".handoff"],
                        ["instance_access"],
                        instance=path,
                        core=b["name"],
                        fault=fault,
                    )
                    terminals.append(self.simulation("sim." + key, [dest], root, fault, path))
        self.add("signoff", "signoff", terminals, ["signoff_evidence"])
        return propagate(closure(self.stages))


def _methods(stage, unit):
    site = unit.get("site", {})
    selected = []
    task, features = stage["task"], stage.get("features", [])
    if "boundary_scan" in features:
        selected.append("pad_setup")
    if "ijtag" in features:
        selected.append("instrument_setup")
    if "repair" in features and task == "access":
        selected.append("repair_spec")
    if "ssn" in features:
        selected.append("ssn_setup")
        if task == "logic":
            selected.append("ssn_spec")
    if task in ("logic", "rtl_drc") and any(f in features for f in ("edt", "occ", "ssn")):
        selected.append("logic_setup")
    if task in ("patterns", "verify", "layout"):
        selected.append("pattern_setup")
    if task == "patterns" and stage["fault"] == "transition":
        selected += ["capture_setup", "capture_analysis"]
    stage["site"] = {k: site[k] for k in selected if k in site}


def _databases(stage, units):
    """One writer per output TSDB. Later passes open each declared producer separately."""
    u = units[stage["design"]]
    task = stage["task"]
    did, previous = stage.get("design_id"), stage.get("previous_id")
    fault = stage.get("fault")
    imported = u.get("input") in ("scanned", "post_layout")

    def db(name, role):
        return f"tsdb/{name}.{role}.tsdb"

    def gate(unit):
        return (
            unit.get("tsdb") if unit.get("input") in ("scanned", "post_layout") else db(unit["name"], "gate")
        )

    output = None
    reads = []
    if task == "rtl_drc":
        output = "drc"
    if task in ("access", "logic", "synthesis", "scan"):
        if task != "synthesis":
            output = did
        if previous:
            reads.append(db(u["name"], previous))
    if task == "access_sim":
        reads.append(db(u["name"], did))
        output = "verify_" + did
    if task in ("verify", "layout", "patterns"):
        reads.append(gate(u))
        output = fault or "check"
    if task == "simulation" and fault and not stage.get("instance") and not imported:
        reads.append(gate(u))
    if task == "retarget":
        child = units[stage["core"]]
        reads = [gate(u), gate(child), db(child["name"], fault)]
        output = "rt_" + stage["instance"].split("/")[-1] + "_" + fault
    stage["tsdb_reads"] = list(dict.fromkeys(p for p in reads if p))
    if output:
        stage["tsdb_output"] = db(u["name"], output)


def _artifacts(stage, unit):
    """Fixed filenames from generated commands. TSDB tree membership remains a site input."""
    task = stage["task"]
    name = unit["name"]
    prev = stage.get("previous_id")
    did = stage.get("design_id")
    root = stage.get("tsdb_output")
    reads, writes = [], []
    if task in ("access", "logic") and unit.get("input") == "rtl":
        writes.append(f"results/{name}_{did}_import.tcl")
        writes.append(f"{root}/dft_inserted_designs/{name}_{did}.dft_inserted_design/{name}.sdc")
    if task == "synthesis":
        if unit.get("input") == "synthesized":
            writes.append(f"results/{name}_{prev}_mapped.vg")
        else:
            if prev:
                reads.append(f"results/{name}_{prev}_import.tcl")
            writes.append(f"results/{name}_synthesized.vg")
    if task == "scan":
        if unit.get("input") == "rtl":
            reads.append(f"results/{name}_synthesized.vg")
        elif prev:
            reads.append(f"results/{name}_{prev}_mapped.vg")
        writes.append(f"{root}/dft_inserted_designs/{name}_gate.dft_inserted_design/{name}.vg")
    if task in ("patterns", "simulation") and stage.get("fault") and not stage.get("instance"):
        files = reads if task == "simulation" else writes
        for kind in ("parallel", "serial"):
            files.append(f"results/{name}_{stage['fault']}_{kind}.v")
            if task == "simulation":
                writes.append(f"results/{stage['id']}.{kind}.log")
    stage["read_artifacts"] = reads
    stage["write_artifacts"] = writes


def derive(spec, arch):
    stages = _Builder(spec, arch).build()
    units = design_units(spec)
    # A later inserted view and DC import can refer to files left in any older pass.
    # Remember input order (immediate parent first) without pulling in verification DBs.
    ancestry = {}
    for row in stages:
        unit = units[row["design"]]
        if row["task"] in ("scan", "verify", "layout", "patterns") and unit.get("scan_mode"):
            row["scan_mode"] = unit["scan_mode"]
        if row["task"] == "patterns":
            mode = unit.get("modes", {}).get(row["fault"])
            if mode:
                row["atpg_mode"] = mode
        _methods(row, unit)
        _databases(row, units)
        if row["task"] != "simulation":
            row["tsdb_reads"] = list(
                dict.fromkeys(path for db in row["tsdb_reads"] for path in (db, *ancestry.get(db, ())))
            )
        if row.get("tsdb_output"):
            ancestry[row["tsdb_output"]] = row["tsdb_reads"]
        _artifacts(row, unit)
    return stages
