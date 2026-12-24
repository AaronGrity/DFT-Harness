"""Read-only checks on an independently run draft. No grant, receipt import or site verdict."""

import hashlib
import re
from pathlib import Path

from dft_agent.audit.benches import inspect_benches
from dft_agent.audit.comparison import indexed
from dft_agent.audit.metrics import render_index
from dft_agent.checks.acceptance import check_log
from dft_agent.core.errors import require
from dft_agent.core.files import read, stable_stream
from dft_agent.core.records import parse
from dft_agent.core.text import clean
from dft_agent.diagnostics.logs import exit_file, scan_lines
from dft_agent.flow.contracts import binding_info, required_checks, tool_for
from dft_agent.flow.files import verify
from dft_agent.flow.graph import design_units
from dft_agent.flow.inventory import source_status
from dft_agent.flow.spec import propose, relative


def _log(base, name, code):
    digest = hashlib.sha256()
    comparisons, chains, tops, finishes, writes = [], [], [], [], []
    port_misses, cell_misses = [], []
    current_design = None
    numbered = None
    loaded = set()
    success = False

    def lines(f):
        nonlocal current_design, success, numbered
        while True:
            raw = f.readline(2**20 + 1)
            if not raw:
                return
            require(len(raw) <= 2**20, "日志单行超过 1 MiB，需先核对原始文本格式")
            digest.update(raw)
            line = raw.decode("utf-8", errors="replace")
            if "miscompares" in line:
                match = re.fullmatch(r"#?\s*Number of (scan cell )?miscompares\s*=\s*(\d{1,18})\s*", line)
                if match:
                    (cell_misses if match[1] else port_misses).append(int(match[2]))
            if "0/1 compares" in line:
                match = re.fullmatch(r"#?\s*Number of 0/1 compares\s*=\s*(\d{1,18})\s*", line)
                if match:
                    comparisons.append(int(match[1]))
            if "scan chain compares" in line:
                match = re.fullmatch(r"#?\s*Number of scan chain compares\s*=\s*(\d{1,18})\s*", line)
                if match:
                    chains.append(int(match[1]))
            if line.startswith("# vsim "):
                m = re.match(
                    r'# vsim\s+-L\s+(\w+)\s+\1\.(\w+)\s+-onfinish stop(?:\s+("?)\+CHAINTEST=1\3\s+\3\+STARTPAT=0\3)?\s*$',
                    line,
                )
                tops.append(m[2] if m else None)
            if "Simulated pattern" in line or "Skipped pattern" in line:
                observed = re.fullmatch(r"#\s*Simulated pattern\s+(\d{1,18})\s*", line)
                if observed:
                    current = numbered or 0
                    numbered = current + 1 if int(observed[1]) == current else -1
                elif re.match(r"#\s*(?:Simulated|Skipped) pattern\s", line):
                    numbered = -1
            if line.startswith("# Loading ") and line.rstrip().endswith(".vec") and len(loaded) < 8192:
                loaded.add(Path(line[10:].strip()).name)
            if line.startswith("# ** Note: $finish"):
                m = re.fullmatch(r"# \*\* Note: \$finish\s*:\s*(\S+)\(\d+\)\s*", line)
                if m:
                    finishes.append(m[1])
            if line.startswith("# No error between simulated and expected patterns"):
                success = True
            if line.startswith("Current design is "):
                m = re.match(r"Current design is (?:now )?'(\w+)'\.", line)
                current_design = m[1] if m else None
            if line.startswith("write -format verilog -hierarchy -output "):
                writes.append(line.split()[-1])
            yield line

    with stable_stream(base, name) as src:
        facts = scan_lines(lines(src), code)
        size = src.tell()
    return dict(
        facts,
        sha256=digest.hexdigest(),
        bytes=size,
        port_compares=comparisons,
        chain_compares=chains,
        port_miscompares=port_misses,
        cell_miscompares=cell_misses,
        finished_benches=finishes,
        launched_tops=tops,
        numbered_scan_patterns=numbered,
        loaded_vectors=sorted(loaded),
        no_error_summary=success,
        dc_design=current_design,
        dc_writes=writes,
    )


def _native(path):
    root = path.parent.resolve(strict=True)
    try:
        text = read(root, exit_file(path).name, 64).decode("ascii").strip()
        require(re.fullmatch(r"-?[0-9]{1,3}", text), "同次 .exit 需要包含一个整数")
        code = int(text)
    except FileNotFoundError:
        code = None
    return _log(root, path.name, code)


class _Audit:
    def __init__(self, root):
        require(root.is_dir() and not root.is_symlink(), "请指定作业根目录")
        self.root = root.resolve(strict=True)
        self.failed, self.missing, self.risks = [], [], []
        self.files = {}
        self.logs = {}
        self.benches = {}

    def inspect(self, path, *, directory=False, expected=None, role="file"):
        if path not in self.files:
            self.files[path] = source_status(self.root, path, directory)
        item = self.files[path]
        if item["status"] not in ("present", "directory_only"):
            self.missing.append(f"{role} {path}")
            return False
        if expected and item.get("sha256") != expected:
            self.failed.append(f"changed {role} {path}")
        return True

    def native(self, path, stage, unit, key="job"):
        info = _native(path)
        if not info["bytes"]:
            self.missing.append(key + " empty log")
        if info["exit"] is None:
            self.missing.append(key + " .exit")
        elif info["exit"] != 0:
            self.failed.append(f"{key} exit {info['exit']}")
        session = dict(stage, tool=tool_for(stage), writes=stage["write_artifacts"])
        checks = required_checks(stage, unit)
        check_log(session, checks, info, self.failed, self.missing, self.risks)
        self.logs[key] = {
            k: info[k]
            for k in (
                "sha256",
                "tessent",
                "stage_design",
                "scan_mode",
                "fault_model",
                "atpg_mode",
                "scan_chains",
                "fast_capture",
                "scan_trace",
                "dc_design",
                "fault_classes",
                "fault_subclasses",
                "exit",
                "error_count",
                "warning_count",
                "dc_unresolved_reports",
                "timing_slack",
                "simulations",
                "atpg_test_patterns",
                "saved_chain_patterns",
                "coverage_pct",
                "faults",
                "filtered_exports",
                "sampled_export",
            )
        }
        if tool_for(stage) == "dofile" and unit.get("release"):
            if not info["tessent"]:
                self.missing.append(key + " Tessent release")
            elif info["tessent"] != unit["release"]:
                self.failed.append(key + " Tessent release")
        if stage["task"] == "patterns" and unit.get("scan_mode"):
            fast = "on" if stage["fault"] == "transition" else "off"
            if info["fast_capture"] != fast:
                (self.failed if info["fast_capture"] else self.missing).append(key + " fast_capture " + fast)
        if stage["task"] == "patterns" and stage["fault"] == "stuck" and unit.get("serial_chain_test"):
            saved = set(info["saved_chain_patterns"])
            if len(saved) != 1 or min(saved) <= 0:
                self.missing.append(key + " saved chain pattern count")
        if tool_for(stage) == "dc":
            if info["dc_design"] != stage["design"]:
                (self.failed if info["dc_design"] else self.missing).append("DC design")
            if info["dc_writes"] != stage["write_artifacts"]:
                (self.failed if info["dc_writes"] else self.missing).append("DC output command")
        return info

    def simulation(self, step, producer, unit, patterns, benches):
        expected = None
        saved = []
        if patterns:
            facts = self.native(patterns, producer, unit, "patterns")
            expected = facts["atpg_test_patterns"]
            saved = facts["saved_chain_patterns"]
        else:
            self.missing.append("--patterns-log")
        transcripts = step["write_artifacts"]
        require(len(transcripts) == 2 and len(set(transcripts)) == 2, "需要并行和串行两份记录")
        digests = set()
        for kind, f in zip(("parallel", "serial"), transcripts):
            if not self.inspect(f):
                continue
            info = _log(self.root, f, None)
            require(info["sha256"] == self.files[f]["sha256"], "仿真日志在检查中发生变化")
            if info["sha256"] in digests:
                self.failed.append("duplicate transcript " + f)
            digests.add(info["sha256"])
            row = benches[kind]
            if info["launched_tops"] != [row["top"]]:
                (self.failed if info["launched_tops"] else self.missing).append("simulation top " + f)
            if info["finished_benches"] != [row["bench"]]:
                (self.failed if info["finished_benches"] else self.missing).append("simulation $finish " + f)
            if set(info["loaded_vectors"]) != set(row["vectors"]):
                (self.failed if info["loaded_vectors"] else self.missing).append("loaded vectors " + f)
            if not info["no_error_summary"]:
                self.missing.append("completion summary " + f)
            want_chain = kind == "serial" and step["fault"] == "stuck" and unit.get("serial_chain_test")
            chain = info["simulated_chain_patterns"]
            if want_chain:
                if len(chain) != 1 or chain[0] <= 0:
                    self.missing.append("one positive chain pattern count " + f)
                elif saved and set(saved) != set(chain):
                    self.failed.append("chain pattern count mismatch " + f)
            elif chain:
                self.failed.append("unexpected chain pattern count " + f)
            counts = info["simulated_scan_patterns"]
            if info["numbered_scan_patterns"] is not None and [info["numbered_scan_patterns"]] != counts:
                self.failed.append("numbered pattern sequence " + f)
            if info["error_count"] or any(info["miscompares"]):
                self.failed.append("simulation errors " + f)
            # Parallel scan checks have two independent counters. Never let a positive
            # port count stand in for an absent scan-cell comparison summary.
            ports, cells = info["port_compares"], info["chain_compares"]
            if (
                not info["compare_summary"]
                or len(ports) != 1
                or len(info["port_miscompares"]) != len(ports)
                or (kind == "serial" and not ports[0])
                or (kind == "parallel" and (len(cells) != 1 or not cells[0]))
                or len(info["cell_miscompares"]) != len(cells)
                or len(info["miscompares"]) != len(ports) + len(cells)
            ):
                self.missing.append("compare summary " + f)
            if len(counts) != 1 or counts[0] <= 0:
                self.missing.append("one positive pattern count " + f)
            elif expected and counts[0] != expected:
                self.failed.append("pattern count mismatch " + f)
            self.logs[f] = {
                k: info[k]
                for k in (
                    "sha256",
                    "simulated_scan_patterns",
                    "simulated_chain_patterns",
                    "numbered_scan_patterns",
                    "port_compares",
                    "chain_compares",
                    "miscompares",
                    "port_miscompares",
                    "cell_miscompares",
                    "launched_tops",
                    "finished_benches",
                    "loaded_vectors",
                )
            }


def audit(args, *, candidate=None, source_lines=None):
    """Check declared inputs, named outputs and log consistency without asserting provenance."""
    checked = verify(args.directory, expected=args.manifest_sha256)
    folder = args.directory.resolve(strict=True)

    def doc(name):
        return parse(read(folder, name, 32 * 2**20).decode("utf-8"))

    plan = doc("flow.json")
    require(plan.get("origin") == "requirements", "audit 仅支持从需求生成的流程")
    spec, _ = propose(doc("config/design.json"))
    stages = {s["id"]: s for s in plan["stages"]}
    require(len(stages) == len(plan["stages"]), "重复的阶段 ID")

    def inspect(params):
        return _one(params, folder, checked, doc, plan, spec, stages, source_lines)

    if args.index:

        result = indexed(args, checked, stages, inspect, candidate)
    else:
        require(
            args.stage and args.job_root and args.log,
            "请指定 --stage、--job-root 和 --log，或用 --index 核对多个阶段",
        )
        result = inspect(args)
    require(verify(folder, expected=checked["manifest_sha256"])["intact"], "流程在检查时变化")
    return result


def _inspect_script(result, folder, checked, step):
    """A prepared dofile moves, but its bytes must still match the reviewed draft."""
    draft = relative(step["script"])
    expected = read(folder, draft)[1]
    try:
        raw = read(result.root, "job.dft.json", 8 * 2**20)
    except FileNotFoundError:
        result.inspect(draft, expected=expected, role="script")
        return
    job = parse(raw.decode("utf-8"))
    info = binding_info(job)
    require(info.get("manifest_sha256") == checked["manifest_sha256"]
            and info.get("flow_sha256") == read(folder, "flow.json")[1],
            "作业与所审阅的 manifest 不符")
    sid = step["id"]
    script = relative(sid + ".do")
    rows = job.get("stages")
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), "无效的作业阶段")
    selected = [row for row in rows if row.get("id") == sid]
    require(job.get("schema") == 2 and job.get("root") == "." and len(selected) == 1
            and tool_for(step) == selected[0].get("tool") == "dofile"
            and selected[0].get("script") == script and selected[0].get("design") == step["design"]
            and isinstance(selected[0].get("binding"), dict)
            and selected[0]["binding"].get("script_sha256") == expected, "作业与审阅阶段或脚本不符")
    result.inspect(script, expected=expected, role="script")


def _one(args, folder, checked, doc, plan, spec, stages, source_lines=None):
    step = stages.get(args.stage)
    require(step and step["status"] == "draft", "只能核对已具备输入和命令草稿的阶段")
    require(step == doc(relative(step["directory"]) + "/stage.json"), "阶段与流程清单不符")
    require(not args.patterns_log or step["task"] == "simulation", "--patterns-log 仅用于 scan 图样仿真")
    unit = dict(design_units(spec)[step["design"]], release=spec.get("release"))
    require(not args.patterns_root or args.patterns_log, "--patterns-root 应与 --patterns-log 一起使用")
    result = _Audit(args.job_root)
    _inspect_script(result, folder, checked, step)
    sources = {x["path"]: x for x in plan["inputs"]}
    for path in step["source_inputs"]:
        item = sources[path]
        directory = item["kind"] == "directory"
        result.inspect(path, directory=directory, expected=item.get("sha256"), role="source")
    for path in step["tsdb_reads"]:
        result.inspect(path, directory=True, role="TSDB")
        for prior in stages.values():
            if prior.get("tsdb_output") == path:
                for f in prior["write_artifacts"]:
                    if f.startswith(path + "/"):
                        result.inspect(f, role="TSDB artifact")
    for path in step["read_artifacts"] + step["write_artifacts"]:
        result.inspect(path)
    if step["task"] in ("access", "logic", "scan", "patterns", "access_sim"):
        result.inspect(step["tsdb_output"], directory=True, role="output TSDB")
    info = result.native(args.log, step, unit)
    if source_lines is not None:
        # Private display references must come from the audited bytes, never a second read.
        source_lines[step["id"]] = {
            k: info["source_lines"][k]
            for k in ("test_coverage", "fault_coverage", "faults", "fault_subclasses.AU.Unclassified")
            if k in info["source_lines"]
        }
    if step["task"] in ("patterns", "simulation"):
        benches = inspect_benches(result, step, unit, args.patterns_root)
        if step["task"] == "simulation":
            result.simulation(step, stages[step["needs"][0]], unit, args.patterns_log, benches)
    return dict(
        schema=1,
        stage=step["id"],
        status="FAIL" if result.failed else "INCOMPLETE" if result.missing else "REVIEW",
        missing=list(dict.fromkeys(result.missing)),
        failed=list(dict.fromkeys(result.failed)),
        risks=list(dict.fromkeys(result.risks)),
        logs=result.logs,
        bench_tops=result.benches,
        producer_files_compared=bool(args.patterns_root),
        files=list(result.files.values()),
        manifest_sha256=checked["manifest_sha256"],
        manifest_pinned=bool(args.manifest_sha256),
        scope="local_files_only",
        site_verified=False,
        signoff_granted=False,
        execution_authorized=False,
    )


def render(report):

    if "stages" in report:

        return render_index(report)
    status = {"FAIL": "发现不一致", "INCOMPLETE": "记录不完整", "REVIEW": "定名文件与记录待复核"}[
        report["status"]
    ]
    files = report["files"]
    n = sum(f["status"] == "present" for f in files)
    roots = sum(f["status"] == "directory_only" for f in files)
    log = report["logs"]["job"]
    lines = [
        f"DFT  /  {report['stage']}  /  {status}",
        f"非空文件 {n}  ·  仅检查存在性的目录 {roots}  ·  原生退出 {log['exit'] if log['exit'] is not None else '未知'}",
    ]
    for key, label in (("failed", "异常"), ("missing", "缺件"), ("risks", "复核")):
        for item in report[key]:
            lines.append(label + "  " + clean(item))
    for key, item in report["logs"].items():
        if "simulated_scan_patterns" in item:
            parts = []
            for field, label in (
                ("simulated_scan_patterns", "扫描图样"),
                ("simulated_chain_patterns", "链测试图样"),
                ("port_compares", "端口比较"),
                ("chain_compares", "扫描链比较"),
                ("port_miscompares", "端口错配"),
                ("cell_miscompares", "扫描单元错配"),
            ):
                if item[field]:
                    parts.append(label + " " + " / ".join(map(str, item[field])))
            lines.append(clean(key) + "  " + "  ".join(parts))
        if item.get("atpg_test_patterns"):
            lines.append(f"ATPG 报告图样 {item['atpg_test_patterns']}")
        if item.get("saved_chain_patterns"):
            lines.append("ATPG 保存的链测试图样 " + " / ".join(map(str, item["saved_chain_patterns"])))
    for fault, tops in report["bench_tops"].items():
        for kind, top in tops.items():
            lines.append(f"从测试台读取  bench_tops.{fault}.{kind}  {top}")
    if report["producer_files_compared"]:
        lines.append("已对照上游目录中同名的测试台和向量文件。")
    lines.append("本地单阶段检查，未核实运行来源、上游完整性或整个 TSDB。未执行 EDA，未签核。")
    return "\n".join(lines) + "\n"
