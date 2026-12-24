"""Offline DFT architecture proposals. Counts are never treated as a netlist."""

import re
import unicodedata
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from math import ceil

from dft_agent.core.errors import require
from dft_agent.core.records import number
from dft_agent.project.intent import INPUTS, MANUFACTURE

FEATURES = ("boundary_scan", "mbist", "repair", "ijtag", "edt", "occ", "ssn", "scan", "atpg")
TOPOLOGIES = ("flat", "hierarchical", "2.5d", "3d", "hybrid")
PACKAGES = TOPOLOGIES[2:]
FAULTS = ("stuck", "transition")
FILES = ("rtl", "libraries", "memory_libraries", "simulation_libraries", "timing_libraries", "netlist", "sdc")
TAP = ("tck", "tdi", "tms", "trst", "tdo")
SIGNALS = (*TAP, "scan_en", "test_clock", "edt_update", "scan_in", "scan_out", "reset")
COUNTS = ("gates", "clock_domains", "memories", "repeated_cores", "dies")
EDT = ("scan_cells", "min_length", "max_length", "chains", "inputs", "outputs")
BUDGET = ("test_pins", "shift_hz", "patterns")
SSN = ("width", "bus_hz")
# Keep design names safe for Tcl objects, stage IDs, filenames and graph labels.
NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]{0,47}")
PORT = re.compile(r"[A-Za-z_]\w*(?:\[\d+\])?(?:/[A-Za-z_]\w*(?:\[\d+\])?)*", re.ASCII)
SITE_SCRIPTS = (
    "pad_setup",
    "logic_setup",
    "pattern_setup",
    "repair_spec",
    "ssn_setup",
    "ssn_spec",
    "instrument_setup",
    "capture_setup",
    "capture_analysis",
)
UNIT_FIELDS = {
    "site",
    "input",
    "features",
    "version",
    "faults",
    "edt",
    "ssn",
    "clocks",
    "access_clocks",
    "boundary_segment_length",
    "verify_gate_instruments",
    "serial_chain_test",
    "signals",
    "occ",
    "modes",
    "bench_tops",
    "scan_mode",
    "capture_ns",
    "tsdb",
    "repair_mode",
    "design_id",
    *FILES,
}
ROOT_FIELDS = {
    "schema",
    "project",
    "top",
    "level",
    "manufacture",
    "topology",
    "active",
    "release",
    "exclude",
    "counts",
    "budget",
    "blocks",
    "links",
    *UNIT_FIELDS,
}

WORDS = {
    "boundary_scan": r"boundary[ _-]?scan|bscan|边界扫描",
    "repair": r"repair|bisr|bira|修复|修理",
    "mbist": r"mbist|memory[ _-]?bist|存储器自测",
    "ijtag": r"ijtag|1687",
    "edt": r"edt|testkompress|压缩扫描|扫描压缩",
    "occ": r"occ|片上时钟控制器?",
    "ssn": r"ssn|流式扫描网络",
    "scan": r"scan|扫描链",
    "atpg": r"atpg|自动测试向量生成",
    "stuck": r"stuck(?:[ _-]?at)?|固定型?|静态故障",
    "transition": r"transition|tdf|跳变|转换故障",
}
LAYOUTS = {
    "flat": r"flat|平坦式?",
    "hierarchical": r"hierarchical|层次化|分层",
    "2.5d": r"2\.5\s*d",
    "3d": r"3\s*d",
    "hybrid": r"hybrid|混合装配",
}
NEGATE = re.compile(
    r"不需要|不要|不使用|不做|不用|不插入|不加入|不开启|无需|禁用|关闭|排除|不启用|\b(?:no|not|without|exclude|disable)\b",
    re.I,
)
ENABLE = re.compile(r"需要|启用|采用|使用|保留|\b(?:use|include|enable|with)\b", re.I)


def match_terms(text, patterns):
    # One match consumes the entire phrase (e.g. boundary scan does not imply scan).
    keys = list(patterns)
    exp = "|".join(f"({pattern})" for pattern in patterns.values())
    for match in re.finditer(r"(?<![a-zA-Z0-9_])(?:" + exp + r")(?![a-zA-Z0-9_])", text, re.I):
        yield keys[match.lastindex - 1], match


def _capture(d, key, value):
    require(d.get(key) in (None, value), f"{key} 有冲突，请显式指定唯一值")
    d[key] = value


def add_goal(spec, text):
    """Use only recognized phrases. Do not save free-form requests as project data."""
    require(isinstance(text, str) and len(text) <= 4096, "需求说明最多 4096 字符")
    text = unicodedata.normalize("NFKC", text)
    for layout, _ in match_terms(text, LAYOUTS):
        _capture(spec, "topology", layout)
    units = {
        "gates": r"(?:gates?\b|门)",
        "clock_domains": r"(?:clock(?:\s*domains?|s)?\b|时钟域)",
        "memories": r"(?:s?rams?\b|memories\b|存储器)",
        "repeated_cores": r"(?:(?:重复使用的?|可?复用的?|repeated\s+|reused\s+)(?:\s*[A-Za-z0-9_-]+\s*)?\s*(?:核|cores?\b))",
        "dies": r"(?:dies?\b|裸片)",
    }
    for key, noun in units.items():
        exp = (
            r"(?<![a-zA-Z0-9_.+-])(\d{1,12}(?:\.\d+)?|[一二三四五六七八九十两])\s*([Mk万]?)\s*(?:个|颗)?\s*"
            + noun
        )
        for m in re.finditer(exp, text, re.I):
            raw, mult = m.groups()
            han = "一二三四五六七八九十"
            value = Decimal(han.index(raw) + 1 if raw in han else 2 if raw == "两" else raw)
            value *= {"m": 1000000, "k": 1000, "万": 10000, "": 1}[mult.lower()]
            require(value == int(value), f"{key} 需要整数")
            _capture(spec.setdefault("counts", {}), key, int(value))
    for clause in re.split(r"[,;。！？\n]", text):
        disabled, end = False, 0
        for key, match in match_terms(clause, WORDS):
            prefix = clause[end : match.start()]
            end = match.end()
            if NEGATE.search(prefix):
                disabled = True
            elif ENABLE.search(prefix):
                disabled = False
            if key in FAULTS:
                require(not disabled, "请在 faults 中明确需要的故障模型")
                field = "faults"
            else:
                field = "exclude" if disabled else "features"
            values = spec.setdefault(field, [])
            if key not in values:
                values.append(key)


def _keys(doc, allowed, group):
    require(isinstance(doc, dict) and doc.keys() <= set(allowed), f"{group} 需要对象且不能含未知字段")


def _item(value, pattern, key):
    require(isinstance(value, str) and len(value) <= 256 and pattern.fullmatch(value), f"请检查 {key} 名称")


def _items(values, key, choices=None, limit=512):
    require(
        isinstance(values, list)
        and len(values) <= limit
        and all(isinstance(v, str) and v and (choices is None or v in choices) for v in values)
        and len(set(values)) == len(values),
        f"{key} 列表包含无效或重复条目",
    )
    return values


def relative(value, group="路径"):
    require(
        isinstance(value, str)
        and 0 < len(value) <= 512
        and all(
            re.fullmatch(r"(?:[A-Za-z0-9_][A-Za-z0-9_.+ -]{0,159}|\.tsdb_info)", part)
            and not part.endswith(" ")
            for part in value.split("/")
        ),
        f"{group} 需要工程内的普通相对路径",
    )
    return value


def _numbers(d, keys, group, zero=False):
    _keys(d, keys, group)
    for k, v in d.items():
        require(type(v) is int and (0 if zero else 1) <= v <= 10**12, f"{group}.{k} 需要有效整数")


def _period(n):
    require(
        number(n) and 0 < n <= 10**9 and Decimal(str(n)).as_tuple().exponent >= -6,
        "时钟周期以 ns 为单位，须为正数且最多六位小数",
    )


AUX_INPUTS = ("test_clock", "edt_update", "scan_en")


def _passes(s, edt):
    """Validate relationships that change the first pass, before any scripts are emitted."""
    features = set(s.get("features", ()))
    bscan = "boundary_scan" in features
    require(type(s.get("verify_gate_instruments", False)) is bool, "verify_gate_instruments 需要布尔值")
    require(type(s.get("serial_chain_test", False)) is bool, "serial_chain_test 需要布尔值")
    if s.get("serial_chain_test"):
        require("stuck" in s.get("faults", ()), "串行链测试需要声明 stuck 故障模型")
    if s.get("verify_gate_instruments"):
        resolved = set(resolve_features(s))
        require(
            s.get("input") == "rtl"
            and "scan" in resolved
            and resolved.intersection(("boundary_scan", "mbist")),
            "门级仪器复验要求从 RTL 插入边界扫描或 MBIST 后完成 Scan",
        )
    if "boundary_segment_length" in s:
        require(bscan, "boundary_segment_length 需要 boundary_scan")
        _numbers({"length": s["boundary_segment_length"]}, ("length",), "boundary_scan")
    if "access_clocks" in s:
        clocks = _items(s["access_clocks"], "access_clocks", s.get("clocks", {}))
        require(
            clocks
            and features.intersection(("boundary_scan", "mbist", "repair"))
            and features.intersection(("edt", "occ", "ssn")),
            "access_clocks 需要两遍插入和非空的首遍时钟清单",
        )
    require(type(edt.get("use_auxiliary_pins", False)) is bool, "edt.use_auxiliary_pins 需要布尔值")
    if edt.get("use_auxiliary_pins"):
        require(
            bscan and "edt" in features and "ssn" not in features,
            "辅助引脚复用需要 boundary_scan 与独立 EDT 通道",
        )
        ports = [*edt.get("input_pins", []), *edt.get("output_pins", [])]
        signals = s.get("signals", {})
        ports.extend(signals[k] for k in (*TAP, *AUX_INPUTS) if k in signals)
        require(len(ports) == len(set(ports)), "TAP、EDT 通道与测试控制不能复用同一个辅助引脚")


def _unit(s):
    for k in ("features", "faults"):
        _items(s.setdefault(k, []), k, FEATURES if k == "features" else FAULTS)
    require(s.get("input") in (None, *INPUTS), "请指定有效的 input")
    require(s.get("repair_mode") in (None, "soft", "hard"), "repair_mode 仅支持 soft 或 hard")
    if s.get("version") is not None:
        _item(s["version"], re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"), "version")
    for k in FILES:
        for path in _items(s.get(k, []), k):
            relative(path, k)
    site = s.get("site", {})
    _keys(site, SITE_SCRIPTS, "site")
    for role, filename in site.items():
        relative(filename, "site." + role)
        require(filename.endswith((".tcl", ".do")), "现场方法需要 .tcl 或 .do 文件")
    if s.get("tsdb") is not None:
        relative(s["tsdb"], "tsdb")
    for k in ("design_id", "scan_mode"):
        if s.get(k) is not None:
            _item(s[k], NAME, k)
    for k in ("occ", "clocks", "signals", "modes"):
        table = s.get(k, {})
        require(isinstance(table, dict) and len(table) <= 256, f"{k} 需要对象")
        if k in ("signals", "modes"):
            _keys(table, SIGNALS if k == "signals" else FAULTS, k)
        for name, val in table.items():
            _item(name, PORT if k == "clocks" else NAME, k)
            if k == "clocks":
                _period(val)
            else:
                _item(val, NAME if k == "modes" else PORT, k)
        if k in ("modes", "occ"):
            require(len(set(table.values())) == len(table), f"{k} 不能复用同一目标")
    benches = s.get("bench_tops", {})
    _keys(benches, FAULTS, "bench_tops")
    for bench in benches.values():
        _keys(bench, ("serial", "parallel"), "bench_tops")
        for value in bench.values():
            _item(value, NAME, "testbench top")
    if "capture_ns" in s:
        _period(s["capture_ns"])
    edt = s.get("edt", {})
    pin_keys = ("input_pins", "output_pins")
    _keys(edt, (*EDT, *pin_keys, "use_auxiliary_pins"), "edt")
    _numbers({k: v for k, v in edt.items() if k in EDT}, EDT, "edt")
    require(edt.get("min_length", 1) <= edt.get("max_length", 10**12), "EDT 链长区间倒置")
    for k, count in zip(pin_keys, ("inputs", "outputs")):
        pins = _items(edt.get(k, []), k)
        for v in pins:
            _item(v, PORT, k)
        require(not pins or len(pins) == edt.get(count), f"{k} 数量与通道不一致")
    require(
        not (set(edt.get("input_pins", [])) & set(edt.get("output_pins", []))),
        "EDT 同时移位的输入与输出不能使用相同的独占引脚",
    )
    _passes(s, edt)
    _numbers(s.get("ssn", {}), SSN, "ssn")


def _validate(spec):
    _keys(spec, ROOT_FIELDS, "design")
    require(type(spec.setdefault("schema", 1)) is int and spec["schema"] == 1, "需要架构需求 schema 1")
    if spec.get("project") is not None:
        _item(spec["project"], re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}"), "project")
    if spec.get("top") is not None:
        _item(spec["top"], NAME, "top")
    if spec.get("release") is not None:
        _item(spec["release"], re.compile(r"\d{4}\.\d{1,2}(?:[._-][A-Za-z0-9]+)*"), "release")
    require(spec.get("level") in (None, "chip", "physical_block"), "无效的设计层级")
    require(spec.get("manufacture") in (None, *MANUFACTURE), "无效的制造阶段")
    require(spec.get("topology") in (None, *TOPOLOGIES), "无效的拓扑")
    require(type(spec.get("active", False)) is bool, "active 需要布尔值")
    _unit(spec)
    _items(spec.setdefault("exclude", []), "exclude", FEATURES)
    _numbers(spec.setdefault("counts", {}), COUNTS, "counts", zero=True)
    _numbers(spec.get("budget", {}), BUDGET, "budget")
    blocks = spec.get("blocks", [])
    require(isinstance(blocks, list) and len(blocks) <= 64, "blocks 最多支持 64 个设计定义")
    names, used = {spec.get("top")}, set()
    for b in blocks:
        _keys(b, {"name", "instances", "role", *UNIT_FIELDS}, "blocks")
        name = b.get("name")
        _item(name, NAME, "blocks.name")
        require(name not in names, "顶层和子模块定义需有唯一名称")
        names.add(name)
        require(b.get("role", "core") in ("core", "die", "bridge", "passive"), "未知 block 角色")
        instances = _items(b.get("instances"), "instances")
        require(instances and len(used) + len(instances) <= 256, "请声明 1 至 256 个实例")
        for inst in instances:
            _item(inst, NAME, "instance")
            require(inst not in used, "实例路径重复")
            used.add(inst)
        _unit(b)
    links = spec.get("links", [])
    require(isinstance(links, list) and len(links) <= 128, "links 应为链路组列表，最多 128 组")
    linked = set()
    for link in links:
        _keys(link, {"id", "from", "to", "map"}, "links")
        _item(link.get("id"), NAME, "links.id")
        require(link["id"] not in linked, "链路组重复")
        linked.add(link["id"])
        a, b = (link.get(k) for k in ("from", "to"))
        require(a in used and b in used and a != b, "链路端点应为不同的已声明实例")
        if link.get("map") is not None:
            relative(link["map"], "links.map")
    require(
        sum(len(d.get(k, [])) for d in [spec, *blocks] for k in FILES) <= 4096,
        "单个规划最多支持 4096 个输入文件",
    )


def resolve_features(unit, exclude=()):
    selected = set(unit["features"])
    if unit.get("faults"):
        selected.add("atpg")
    for option, dependencies in (
        ("repair", ("mbist",)),
        ("atpg", ("scan",)),
        ("edt", ("scan",)),
        ("mbist", ("ijtag",)),
        ("ssn", ("ijtag",)),
        ("occ", ("ijtag",)),
        ("edt", ("ijtag",)),
    ):
        if option in selected:
            selected.update(dependencies)
    clash = selected.intersection(exclude)
    require(not clash, "选定方案依赖已排除项 " + ", ".join(sorted(clash)))
    return [k for k in FEATURES if k in selected]


def estimates(unit, features, budget):
    metrics, risks = {}, {}
    edt = unit.get("edt", {}) if "edt" in features else {}
    ssn = unit.get("ssn", {}) if "ssn" in features else {}
    cells, chains, length = (edt.get(k) for k in ("scan_cells", "chains", "max_length"))
    if cells and length:
        metrics["min_chains"] = ceil(Fraction(cells, length))
        if chains and cells > chains * length:
            risks["edt.capacity"] = "链数乘以最大链长小于扫描单元数，需增加链数或复核长度约束。"
    if cells and chains:
        floor = metrics["min_longest_chain"] = ceil(Fraction(cells, chains))
        if all(k in budget for k in ("patterns", "shift_hz")):
            metrics["shift_lower_bound_ns"] = ceil(
                Fraction(floor * budget["patterns"] * 10**9, budget["shift_hz"])
            )
        if chains > cells:
            risks["edt.empty"] = "链数多于已声明的扫描单元，请核对链统计和保留通道。"
    if "ssn" in features:
        if ssn.get("bus_hz") and ssn.get("width"):
            metrics["bus_raw_bps"] = ssn["bus_hz"] * ssn["width"]
    elif edt.get("inputs") and edt.get("outputs"):
        pins = metrics["data_pins"] = edt["inputs"] + edt["outputs"]
        if "test_pins" in budget and pins > budget["test_pins"]:
            risks["budget.test_pins"] = "独占输入输出数据脚已超出预算，核对复用、减少通道或评估 SSN。"
    return metrics, risks


def drc_only_2025_4(spec, features):
    """The flat RTL reader has a narrower release contract than insertion."""
    return (
        spec.get("release") == "2025.4"
        and spec.get("topology") == "flat"
        and spec.get("input") == "rtl"
        and spec.get("level") == "chip"
        and set(features) - {"atpg"} == {"scan"}
    )


def propose(data, brief=""):
    """Return editable explicit facts and a separate derived proposal."""
    spec = deepcopy(data)
    _validate(spec)
    if brief:
        add_goal(spec, brief)
        _validate(spec)
    counts = spec["counts"]
    blocks = spec.get("blocks", [])
    features = resolve_features(spec, spec["exclude"])
    for block in blocks:
        resolve_features(block, spec["exclude"])
    repeated = counts.get("repeated_cores", 0) > 1 or any(len(b["instances"]) > 1 for b in blocks)
    topology = spec.get("topology")
    if not topology:
        if (
            spec.get("links")
            or counts.get("dies", 0) > 1
            or any(b.get("role") in ("die", "bridge", "passive") for b in blocks)
        ):
            topology = "package"  # Explicit assembly type is still required.
        else:
            topology = "hierarchical" if repeated or blocks else "flat"
    package = topology in (*PACKAGES, "package")
    require(
        package
        or (
            counts.get("dies", 0) <= 1
            and not any(b.get("role") in ("die", "bridge", "passive") for b in blocks)
        ),
        "多裸片或中介层交付请使用 2.5d、3d 或 hybrid 拓扑",
    )
    require(package or not spec.get("links"), "跨裸片链路需要 2.5d、3d 或 hybrid 拓扑")
    require(package or "active" not in spec, "active 只用于指定装配顶层是否含有源逻辑")
    require(not blocks or topology != "flat", "flat 拓扑与独立子模块交付冲突")
    assumptions, decisions = [], []

    def choose(key, proposal, why, verify):
        decisions.append(dict(id=key, recommendation=proposal, reason=why, verify=verify))

    missing = [
        k for k in ("top", "input", "version", "manufacture", "release", "topology") if not spec.get(k)
    ]
    if not spec.get("topology"):
        assumptions.append("建议按 " + topology + " 评估，待确认设计拓扑。")
    if not spec.get("input"):
        assumptions.append("暂按 RTL 入口预览，请确认真实输入阶段。")
    if not spec.get("release"):
        assumptions.append("命令草稿按 Tessent 2026.1 编写，需核对现场版本。")
    if not features and not package and not blocks:
        missing.append("features")
    if ("scan" in features or "atpg" in features) and not spec.get("faults"):
        assumptions.append("故障模型未选定，先预留 ATPG 评审位置。")
        missing.append("faults")
    if not blocks and (package or topology == "hierarchical"):
        missing.append("blocks")
    if package:
        for key in ("active", "links"):
            if spec.get(key) is None or (key == "links" and not spec[key]):
                missing.append(key)
        choose(
            "assembly",
            "分开复核单裸片、装配后内部重定向和 D2D 外部测试。",
            "不同装配状态的可达性和隔离条件不同。",
            "核对 KGD、封装构型、端点位序、访问返回路径和使能。",
        )
        if not spec.get("active"):
            choose(
                "wire",
                "仅集成和验证连线，保留每个有源裸片的独立交付。",
                "尚未声明顶层有源逻辑，不安排封装顶层插入。",
                "有源中介层须单列为 bridge，确认有源顶层才设 active。",
            )
    if topology == "hierarchical" or blocks:
        choose(
            "hierarchy",
            "按设计定义和版本交付一次，逐实例复核访问与重定向。",
            "复用硬件不保证每条访问路径都相同。",
            "确认 wrapper、实例路径、外部模式和 graybox 与核级 TSDB 对应。",
        )
    elif not package:
        choose(
            "flat",
            "从单个设计边界检查输入，按实际入口延续 TSDB。",
            "当前没有下层独立交付。",
            "如有独立核，请补齐定义、版本和实际实例。",
        )
    if "mbist" in features:
        choose(
            "mbist",
            "按兼容存储器、时钟、电源域及物理位置评估控制器分组。",
            "SRAM 数量不能决定控制器数量。",
            "对照 TCD、实例清单、测试算法、并发电流和仿真报告。",
        )
    if "repair" in features:
        choose(
            "repair",
            "将冗余分析、软修复加载和永久存储复核分开。",
            "MBIST 通过不能证明冗余可用或修复已生效。",
            "核对 spare 映射、BIRA/BISR、每裸片 OTP 归属和修复后复测。",
        )
    if "ijtag" in features:
        choose(
            "ijtag",
            "为仪器声明控制入口，插入后提取 ICL 并验证 PDL。",
            "仪器硬件和访问控制需要分别核验。",
            "逐级验证 TAP、SIB、复位状态和返回路径。",
        )
    if "boundary_scan" in features:
        choose(
            "boundary_scan",
            "按封装绑定选择边界单元和 TAP 交付。",
            "层级边界与芯片 PAD 不是同一对象。",
            "核对 PAD 模型、差分与排除清单、BSDL 或 tcd_bscan。",
        )
    if "edt" in features:
        choose(
            "edt",
            "按实际 scan cells 与链长上限估算最少链数，再核通道。",
            "门数不能推断链数。下界以均匀分链、每图样完整移位为假设。",
            "核对跨域链分配、锁存单元、布线、功耗与覆盖率。移位估算未含装卸重叠以外的协议开销。",
        )
    if "occ" in features:
        choose(
            "occ",
            "按捕获关系和拦截点分组评估 OCC。",
            "时钟域数量不等于 OCC 数量。",
            "核对自由运行分支、同步分频关系、快慢时钟与捕获窗口。",
        )
    if "ssn" in features:
        choose(
            "ssn",
            "将 ScanHost、总线和核内 EDT 分开规划。",
            "总线宽度与 EDT 通道数可独立选择，带宽估算按每拍一字。",
            "核对 IJTAG 控制、CTS 跨区、并发、带宽分配、连续性和 loopback。",
        )
    if "scan" in features:
        choose(
            "scan",
            "已有 Scan 网表先验证链和模式，其他入口按交付进度插入。",
            "重插 Scan 会改变已交付链序。",
            "逐模式核对链数、最长链、使能、时钟和压缩旁路。",
        )
    if "atpg" in features or spec["faults"]:
        choose(
            "atpg",
            "每个故障模型独立生成图样并验证。",
            "不同模式、分母和捕获条件的覆盖率不能混算。",
            "按目标阈值核对 test coverage、排除项、并行及串行仿真。",
        )
    metrics, risks = estimates(spec, features, spec.get("budget", {}))
    if "clock_domains" in counts and counts["clock_domains"] != len(spec.get("clocks", {})):
        risks["clock_map"] = "时钟域数与已列时钟数不一致，核对域映射，不自动补时钟。"
    if "memories" in counts and not counts["memories"] and "mbist" in features:
        risks["memory_count"] = "明确声明无存储器，需确认 MBIST 对象。"
    if repeated and topology == "flat":
        risks["reuse_scope"] = "请确认复用核已展平且无需核级交付。"
    if counts.get("repeated_cores") and not any(
        len(b["instances"]) == counts["repeated_cores"] for b in blocks
    ):
        risks["core_map"] = "复用数量尚未对应到同一份核定义的实例清单。"
    if counts.get("dies") and counts["dies"] != sum(
        len(b["instances"]) for b in blocks if b.get("role") == "die"
    ):
        risks["die_map"] = "裸片数量与独立 die 实例数不一致。"
    release = spec.get("release")
    if (
        release == "2025.4"
        and spec.get("topology") == "flat"
        and spec.get("input") == "rtl"
        and spec.get("level") == "chip"
        and set(features) - {"atpg"} == {"boundary_scan", "mbist", "ijtag", "edt", "occ", "scan"}
        and spec.get("edt", {}).get("use_auxiliary_pins")
    ):
        assumptions.append(
            "2025.4 实验范围限于 flat 芯片 RTL、边界扫描辅助脚、MBIST、EDT、OCC 与 Scan。现场仍需复核。"
        )
    elif drc_only_2025_4(spec, features):
        assumptions.append("2025.4 单片基础 Scan 仅支持 rtl.drc。综合及后续阶段仍需适配现场版本。")
    elif release and not re.fullmatch(r"2026\.1(?:[._-][A-Za-z0-9]+)*", release):
        risks["tool_release"] = "当前版本或结构超出 2026.1 模板与 2025.4 单芯片实验范围，需核对现场命令。"
    return spec, dict(
        topology=topology,
        features=features,
        counts=counts,
        missing=missing + list(risks),
        implied=[f for f in features if f not in spec["features"]],
        assumptions=assumptions,
        decisions=decisions,
        metrics=metrics,
        risks=risks,
    )
