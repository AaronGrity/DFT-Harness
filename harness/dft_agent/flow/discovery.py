"""Explicit project intake. Keep derived facts, locations and unresolved choices distinct."""

import hashlib
import os
import re
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from pathlib import PurePosixPath

from dft_agent.core.errors import require
from dft_agent.core.files import open_input, read
from dft_agent.core.records import names
from dft_agent.flow import literals, rtl
from dft_agent.flow.spec import relative

_IGNORE = {
    "build",
    "out",
    "work",
    "runs",
    "logs",
    "results",
    "reports",
    "tsdb",
    "sim",
    "simulation",
    "tb",
    "testbench",
    "tests",
    "verification",
    "vendor",
    "node_modules",
    "__pycache__",
}
_KIND = {
    ".f": "filelists",
    ".flist": "filelists",
    ".sdc": "constraints",
    ".tcelllib": "libraries",
    ".tcd_memory": "memory_libraries",
    ".do": "recipes",
    ".tcl": "recipes",
    ".v": "rtl",
    ".sv": "rtl",
    ".vg": "netlists",
}
_ACTION = {
    "file.unavailable": "检查相对路径、权限、文件大小与编码，拒绝链接及特殊文件。",
    "filelist.ambiguous": "用 --filelist 选择一个编译入口，或用 --rtl 明确文件顺序。",
    "filelist.syntax": "请提供已展开的工程内 .v/.sv 路径清单，不能忽略宏、搜索目录或编译选项。",
    "filelist.cycle": "移除递归引用或重复展开的文件清单。",
    "filelist.duplicate": "检查源文件重复编译或清单环路。",
    "filelist.empty": "清单中未找到 RTL 源，请指定 --filelist 或 --rtl。",
    "filelist.conflict": "请核对显式 RTL 列表、既有读入脚本和文件清单的顺序。",
    "rtl.syntax": "请提供展开的 Verilog/SystemVerilog，或核对宏、include、参数和端口声明。",
    "rtl.duplicate": "同一模块有多个定义，请选择唯一的编译配置。",
    "rtl.order": "多个独立源文件需要 --filelist 或按编译顺序重复 --rtl。",
    "top.ambiguous": "用 --top 明确要实施 DFT 的模块，核对试验平台或独立交付边界。",
    "top.not_found": "所选顶层没有匹配的 RTL 定义，请核对文件清单及 --top。",
    "library.ambiguous": "有多个 Tessent 单元库，请按顺序明确 --lib。",
    "clock.ambiguous": "有多份 SDC，请用 --sdc 选择目标模式的约束或用 --clock 明确时钟。",
    "clock.unit": "SDC 未声明时间单位，请核对后指定 --sdc-unit ns 或 ps。",
    "clock.unit_conflict": "SDC 单位与指定值冲突或发生变化，请核对时间单位。",
    "clock.syntax": "存在复杂时钟或动态约束，请复核后用 --no-auto-sdc 和 --clock 显式指定时钟。",
    "clock.conflict": "同一时钟有不同周期，请核对模式及 SDC、既有脚本与显式映射。",
    "clock.not_input": "时钟不在选定顶层的可接收端口中，请核对名称、方向和层级。",
    "recipe.syntax": "只支持字面读入和设置命令，请整理静态加载片段或改用文件清单。",
    "recipe.conflict": "既有加载脚本与显式设计资料冲突，请核对版本和作用域。",
    "recipe.design_id": "当前 RTL 首遍模板使用 rtl1，请先复核既有 design_id 和 TSDB 交付。",
    "method.scope": "所选站点方法卡要求匹配的 Tessent 版本和设计拓扑，请核对适用范围。",
    **{
        "signal." + k: f"请用 --signal {k}=端口 指定当前设计可接收的输入端口。"
        for k in ("reset", "scan_en", "test_clock")
    },
}


def candidates(root, exclude=()):
    """Inventory regular names via directory descriptors. Do not follow directory links."""
    entries = {v: [] for v in sorted(set(_KIND.values()))}
    pending = [""]
    count = 0
    while pending:
        prefix = pending.pop()
        fd = (
            open_input(root, prefix, True)
            if prefix
            else os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        )
        try:
            with os.scandir(fd) as stream:
                for item in stream:
                    count += 1
                    require(count <= 30000, "工程目录过大，请缩小 --root 到目标设计")
                    if item.name.startswith("."):
                        continue
                    name = item.name if not prefix else prefix + "/" + item.name
                    low = item.name.lower()
                    if root / name in exclude:
                        continue
                    if item.is_dir(follow_symlinks=False):
                        if low not in _IGNORE and not low.endswith(".tsdb"):
                            require(name.count("/") < 16, "工程目录过深，请缩小 --root")
                            pending.append(name)
                    else:
                        kind = _KIND.get(PurePosixPath(low).suffix)
                        if kind and item.is_file(follow_symlinks=False):
                            try:
                                entries[kind].append(relative(name))
                            except ValueError:
                                continue
        finally:
            os.close(fd)
    return {k: sorted(v) for k, v in entries.items() if v}


class _Intake:
    def __init__(self, root, given):
        self.root = root
        self.facts = {
            k: deepcopy(v)
            for k, v in given.items()
            if v and k in ("top", "level", "input", "clocks", "rtl", "libraries", "memory_libraries")
        }
        self.issues = []
        self.evidence = []
        self.files = {}
        self.visited = set()
        self.unordered = []
        self.suggested = []
        self.edge_inputs = []
        self.input_ports = []
        self.remaining = 64 * 2**20

    def issue(self, code, path=None, line=None):
        item = dict(code=code, action=_ACTION[code])
        if path:
            item["path"] = path
        if line:
            item["line"] = line
        if len(self.issues) < 64 and item not in self.issues:
            self.issues.append(item)

    def note(self, field, path, line=None):
        if len(self.evidence) < 4096:
            self.evidence.append(dict(field=field, path=path, line=line))

    def text(self, path, limit=2**20):
        try:
            require(self.remaining > 0 and len(self.files) < 2048, "超出盘点范围")
            raw = read(self.root, relative(path), min(limit, self.remaining))
            require(raw and b"\0" not in raw, "请提供非空文本")
            self.remaining -= len(raw)
            value = dict(
                path=path,
                kind="file",
                status="present",
                bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
            require(self.files.setdefault(path, value) == value, "文件已变化")
            return raw.decode("utf-8-sig")
        except (OSError, ValueError):
            self.issue("file.unavailable", path)
            return ""

    def filelist(self, path, ordered, base="", depth=0):
        if path in self.visited or depth >= 16 or len(self.visited) >= 128:
            self.issue("filelist.cycle", path)
            return
        self.visited.add(path)
        for n, raw in enumerate(self.text(path).splitlines(), 1):
            line = re.sub(r"(^|\s)(?:#|//).*", "", raw).strip()
            if not line:
                continue
            words = line.split()
            nested = len(words) == 2 and words[0] in ("-f", "-F")
            try:
                require(nested or len(words) == 1, "不支持的文件清单选项")
                word = words[-1].removeprefix("./")
                name = relative(base + relative(word))
                if nested:
                    require(name.lower().endswith((".f", ".flist", ".lst")), "请使用源文件清单")
                    directory = name.rpartition("/")[0]
                    sub = directory + "/" if directory and words[0] == "-F" else ""
                    self.filelist(name, ordered, sub, depth + 1)
                elif name.lower().endswith((".sv", ".v")):
                    if name in ordered:
                        self.issue("filelist.duplicate", path, n)
                    elif len(ordered) < 512:
                        ordered.append(name)
                        self.note("rtl", path, n)
                    else:
                        self.issue("filelist.syntax", path, n)
                else:
                    self.issue("filelist.syntax", path, n)
            except ValueError:
                self.issue("filelist.syntax", path, n)

    def clock(self, path, pin, ns, n):
        if self.facts.setdefault("clocks", {}).setdefault(pin, ns) != ns:
            self.issue("clock.conflict", path, n)
        self.note("clocks." + pin, path, n)

    def load_recipe(self, path):
        lists = {}

        def fact(key, value, n):
            if key in ("rtl", "libraries"):
                lists.setdefault(key, []).append(value)
            elif self.facts.setdefault(key, value) != value:
                self.issue("recipe.conflict", path, n)
            self.note(key, path, n)

        literals.recipe(
            self.text(path),
            fact,
            lambda *args: self.clock(path, *args),
            lambda code, n: self.issue(code, path, n),
        )
        for key, values in lists.items():
            if (
                len(values) > 512
                or len(set(values)) != len(values)
                or self.facts.setdefault(key, values) != values
            ):
                self.issue("recipe.conflict", path)
                self.facts.pop(key, None)

    def sources(self, entries, selected, filelist_base):
        lists = entries.get("filelists", [])
        if not selected and not self.facts.get("rtl") and lists:
            if len(lists) > 1:
                self.issue("filelist.ambiguous")
                return
            selected = lists[0]
        if selected:
            ordered = []
            directory = selected.rpartition("/")[0]
            self.filelist(selected, ordered, directory + "/" if directory and filelist_base == "list" else "")
            if not ordered:
                self.issue("filelist.empty", selected)
            elif self.facts.setdefault("rtl", ordered) != ordered:
                self.issue("filelist.conflict", selected)
        elif "rtl" not in self.facts:
            files = entries.get("rtl", [])
            if len(files) == 1:
                self.facts["rtl"] = files
                self.note("rtl", files[0])
            elif len(files) > 1:
                self.issue("rtl.order")
                if len(files) <= 512:
                    self.unordered = files
        if (
            self.facts.get("rtl")
            and not self.facts.get("input")
            and all(p.lower().endswith(".sv") or "rtl" in p.lower().split("/") for p in self.facts["rtl"])
        ):
            self.facts["input"] = "rtl"

    def constraints(self, path, unit):
        literals.sdc(
            self.text(path),
            unit,
            lambda *args: self.clock(path, *args),
            lambda code, n: self.issue(code, path, n),
        )

    def index(self, required, signals):
        definitions, children = {}, set()
        dependencies = {}
        for path in self.facts.get("rtl", self.unordered):
            try:
                for name, line, ports, instances, edges in rtl.modules(self.text(path, 8 * 2**20)):
                    if name in definitions:
                        self.issue("rtl.duplicate", path, line)
                    require(len(definitions) < 8192, "模块数量超出盘点范围")
                    definitions[name] = (path, line, ports, edges)
                    children.update(instances)
                    dependencies.setdefault(path, set()).update(instances)
            except ValueError:
                self.issue("rtl.syntax", path)
        candidates = sorted(definitions.keys() - children)
        if self.unordered and len(dependencies) == len(self.unordered):
            graph = {
                path: sorted(
                    {
                        definitions[name][0]
                        for name in names
                        if name in definitions and definitions[name][0] != path
                    }
                )
                for path, names in dependencies.items()
            }
            try:
                self.suggested = list(TopologicalSorter(graph).static_order())
            except CycleError:
                self.issue("rtl.syntax")
        top = self.facts.get("top")
        if not top and len(candidates) == 1:
            self.facts["top"] = top = candidates[0]
        if top in definitions:
            path, line, ports, edges = definitions[top]
            self.note("top", path, line)
            self.input_ports = sorted(k for k, direction in ports.items() if direction in ("input", "inout"))
            self.edge_inputs = [
                dict(pin=pin, edge=edge, path=path, line=n)
                for (pin, edge), n in edges.items()
                if ports.get(pin) in ("input", "inout")
            ]
            for key in sorted(required):
                if ports.get(signals.get(key)) not in ("input", "inout"):
                    self.issue("signal." + key, path, line)
                else:
                    self.note("signals." + key, path, line)
            for pin in self.facts.get("clocks", {}):
                if ports.get(pin) not in ("input", "inout"):
                    self.issue("clock.not_input", path, line)
        elif self.facts.get("rtl"):
            self.issue("top.not_found" if top or not definitions else "top.ambiguous")
        return candidates

    def visible_ports(self):
        return [p for p in self.input_ports if len(p) <= 128][:256]


def verify_ports(root, unit, report):
    """Replay only the selected RTL. A saved port list cannot override declarations."""
    paths = unit.get("rtl")
    sources = {item["path"]: item for item in report["sources"]}
    required = report.get("required_signals")
    require(paths and set(paths) <= sources.keys() and paths == report["facts"].get("rtl")
            and unit["name"] == report["facts"].get("top")
            and names(required) and all("signal." + key in _ACTION for key in required),
            "请核对所选设计和盘点输入")
    intake = _Intake(root, dict(unit, top=unit["name"]))
    intake.index(required, unit.get("signals", {}))
    require(not intake.issues and all(sources[p] == row for p, row in intake.files.items())
            and report.get("input_port_count") == len(intake.input_ports)
            and report.get("input_ports") == intake.visible_ports(), "端口盘点依据已变化，请重新核对")


def discover(
    root,
    facts,
    *,
    filelist=None,
    filelist_base=None,
    recipe=None,
    sdc_unit=None,
    unit=None,
    no_auto_sdc=False,
    site_cards=(),
    exclude=(),
):
    """Populate only one design boundary. Other dies and assembly facts remain explicit."""
    data = deepcopy(facts)
    target = data
    if unit and unit != data.get("top"):
        target = next((b for b in data.get("blocks", []) if b["name"] == unit), None)
        require(target and target.get("role") != "passive", "请用 --unit 选择需求中已声明的有源设计定义")
    require(
        target.get("input") in (None, "rtl") and not target.get("netlist"),
        "自动盘点用于 RTL 入口，网表或已有 TSDB 请用 --spec 和 flow plan",
    )
    require(not (target is data and data.get("active") is False), "请指定有源裸片 --unit")
    entries = candidates(root, exclude)
    obj = _Intake(root, target if target is data else dict(target, top=unit, level="physical_block"))
    if recipe:
        require(recipe.lower().endswith((".do", ".tcl")), "请用 .do 或 .tcl 静态读入脚本")
        obj.load_recipe(relative(recipe))
    obj.sources(entries, relative(filelist) if filelist else None, filelist_base)
    libraries = entries.get("libraries", [])
    if not obj.facts.get("libraries"):
        if len(libraries) == 1:
            obj.facts["libraries"] = libraries
            obj.note("libraries", libraries[0])
        elif len(libraries) > 1:
            obj.issue("library.ambiguous")
    constraints = target.get("sdc", [])
    if not constraints and not no_auto_sdc:
        choices = entries.get("constraints", [])
        if len(choices) == 1:
            constraints = choices
        elif len(choices) > 1 and not obj.facts.get("clocks"):
            obj.issue("clock.ambiguous")
    for path in constraints:
        obj.constraints(path, sdc_unit)
    matched = {
        m["id"]: m["sha256"]
        for m in site_cards
        if data.get("release") in m["versions"] and data.get("topology") in m["design_types"]
    }
    if len(matched) != len(site_cards):
        obj.issue("method.scope")
    required = {k for c in site_cards if c["id"] in matched for k in c["required_signals"]}
    blocking = {k for c in site_cards if c["id"] in matched for k in c["fail_on_rules"]}
    tops = obj.index(required, target.get("signals", {}))
    for k, value in obj.facts.items():
        if target is data or k not in ("top", "level"):
            target[k] = value
    options = {k: v[:32] for k, v in entries.items() if k != "rtl" or "rtl" not in obj.facts}
    ports = obj.visible_ports()
    report = dict(
        schema=1,
        unit=unit,
        facts=obj.facts,
        selection={
            **{k: data[k] for k in ("topology", "manufacture", "release") if data.get(k)},
            **{k: target[k] for k in ("features", "faults", "version", "signals") if target.get(k)},
        },
        input_port_count=len(obj.input_ports),
        input_ports=ports,
        input_ports_returned=len(ports),
        input_ports_truncated=len(ports) < len(obj.input_ports),
        signal_scope="盘点仅记录端口声明和边沿线索，未核对信号语义。",
        top_candidates=tops[:64],
        candidates=options,
        suggested_rtl=obj.suggested,
        edge_inputs=obj.edge_inputs,
        methods=matched,
        required_signals=sorted(required),
        fail_on_rules=sorted(blocking),
        evidence=obj.evidence,
        issues=obj.issues,
        sources=[obj.files[p] for p in sorted(obj.files)],
        execution_authorized=False,
        signoff_granted=False,
    )
    return data, report
