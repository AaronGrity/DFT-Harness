"""Static review of the declared flow and local generation of reviewable Tcl drafts."""

import re
from collections import Counter, defaultdict

from dft_agent.core import resources
from dft_agent.project.profiles import local, ordered


def ssn_paths(base, data, scripts, flag):
    """Cross-check simple literal SSN mux/PDL and repeated-core declarations."""
    routes, verifications, retarget, hosts = [], {}, [], set()
    for sid, (s, body) in scripts.items():
        if "OnChipCompareMode" in body:
            hosts.add(s["design"])
        if not data.get("top"):
            continue
        for m in re.finditer(r"Multiplexer\((\w+)\)\s*\{((?:[^{}]|\{[^{}]*\})*)\}", body):
            members = re.findall(r"DesignInstance\((\w+)\)", m[2])
            if members:
                routes.append(dict(stage=sid, mux=m[1], instances=members))
        procs = {}
        for path in re.findall(r"^\s*source\s+([.\w/-]+\.pdl)\s*$", body, re.M):
            pdl = (base / s["script"]).parent / path
            if base not in pdl.resolve().parents or not pdl.is_file():
                flag("PDL_SOURCE", "review", s["script"], "找不到项目内的 PDL 文件 " + path)
                continue
            text = re.sub(r"^\s*#.*$", "", pdl.read_text(), flags=re.M)
            for m in re.finditer(r"iProc\s+(\w+)\s*\{\}\s*\{([^{}]*)\}", text):
                procs[m[1]] = re.findall(r"iCall\s+(\S+)\s+select_secondary_bus\s+(\S+)", m[2])
        if "SSNContinuityVerify(" in body:
            for proc in re.findall(r"\biCall\((\w+)\)", body):
                if procs.get(proc):
                    verifications[sid] = dict(procedure=proc, selections=procs[proc])
        for names, core, mode in re.findall(
            r"add_core_instances\s+-instances\s+\{([^}]+)\}\s+-core\s+(\w+)\s+-mode\s+(\w+)", body
        ):
            instances = names.split()
            if any(data.get("instances", {}).get(i) != core for i in instances):
                flag("RETARGET_INSTANCE", "review", s["script"], "目标实例和工程中声明的模块不一致。")
            occomp = bool(re.search(r"\bon_chip_compare_enable\s+on\b", body))
            if occomp and core not in hosts:
                flag(
                    "OCCOMP_HOST",
                    "review",
                    s["script"],
                    "启用了片上比较，但在上游插入中未发现 OnChipCompareMode。",
                )
            calls = re.findall(r"^\s*set_test_setup_icall\s+(\w+)", body, re.M)
            retarget.append(
                dict(stage=sid, instances=instances, mode=mode, on_chip_compare=occomp, setup=calls)
            )
            ancestors = {p["id"] for p in ordered(data, sid)[:-1]}
            for route in routes:
                if not set(instances).intersection(route["instances"]):
                    continue
                matches = [
                    v
                    for key, v in verifications.items()
                    if key in ancestors
                    and v["procedure"] in calls
                    and procs.get(v["procedure"]) == v["selections"]
                    and any(route["mux"] in inst for inst, _ in v["selections"])
                ]
                if not matches:
                    flag(
                        "MUX_SETUP",
                        "review",
                        s["script"],
                        "未找到与已声明 continuity 路径一致的 mux 选择 " + route["mux"],
                    )
    # These are literal setup declarations. Only runtime evidence can measure continuity.
    return dict(muxes=routes, continuity=verifications, retarget=retarget,
                measured_continuity=None)


def review(base, data):
    findings = []

    def flag(code, level, source, message):
        findings.append(dict(code=code, level=level, source=source, message=message))

    for width in data.get("width_warnings", []):
        flag(
            "NET_WIDTH",
            "review",
            "design/stack.v",
            f"{width['net']} 声明 {width['declared_bits']} 位，接口预期 {width['expected_bits']} 位。",
        )
    if data.get("top"):
        path = data["top"]
        rtl = re.sub(r"//[^\n]*|/\*.*?\*/", "", local(base, path).read_text(), flags=re.S)
        for name, cell in data.get("instances", {}).items():
            if len(re.findall(r"\b" + re.escape(cell) + r"\s+" + re.escape(name) + r"\s*\(", rtl)) != 1:
                flag("INSTANCE", "review", path, f"未找到唯一的直接实例 {cell} {name}，核对 RTL 和配置。")
    clocks, waivers, widths, dependencies = {}, defaultdict(list), {}, {}
    consumers, producers = [], defaultdict(set)
    tasks = data["stages"]
    scripts = {}
    for s in tasks:
        sid, path = s["id"], s["script"]
        if s["tool"] not in ("tessent", "dofile"):
            continue
        script = local(base, path)
        body = re.sub(r"^\s*#.*$", "", script.read_text(), flags=re.M)
        for rule in re.findall(r"^\s*set_drc_handling\s+(\w+)\s+ignore", body, re.M):
            waivers[rule].append(sid)
        for val in re.findall(r"output_bus_width\s*:\s*(\d+)", body):
            widths.setdefault(sid, []).append(int(val))
        clk = re.findall(r"^\s*add_clocks[ \t]+(.+)$", body, re.M)
        if clk:
            clocks[sid] = list(dict.fromkeys(clk))[:5]
        if re.search(r"^\s*process_dft_specification\b", body, re.M):
            if "check_design_rules" not in body.split("process_dft_specification")[0]:
                flag("DRC_ORDER", "review", path, "插入前未看见直接 DRC 调用，核对被 source 的脚本。")
            if "ScanHost" in body and "run_testbench_simulations" not in body:
                flag("CONTINUITY", "review", path, "核实另一个阶段是否验证了 ICLNetwork 和 SSN。")
        if (
            s.get("mode")
            and s.get("task") != "verify"
            and not re.search(r"\bset_current_mode\s+" + re.escape(s["mode"]) + r"\b", body)
        ):
            flag("MODE", "review", path, "核对 mode 名称和 Tcl 变量展开。")
        for command, target in re.findall(
            r"^\s*(open_tsdb|set_tsdb_output_directory)\s+([.\w/-]+)", body, re.M
        ):
            db = (script.parent / target).resolve()
            if command == "open_tsdb":
                consumers.append((sid, db, path))
            else:
                producers[db].add(sid)
        if "add_core_instances" in body or "open_tsdb" in body:
            entries = re.findall(r"^\s*(?:add_core_instances|open_tsdb)\s+(.+)$", body, re.M)
            dependencies[sid] = entries[:8]
        scripts[sid] = s, body
    for sid, db, path in consumers:
        deps = {s["id"] for s in ordered(data, sid)[:-1]}
        if not producers[db] & deps and not db.is_dir():
            flag("TSDB_ORDER", "review", path, "找不到在先的 TSDB 生产者或现有输入目录 " + db.name)
    for rule, ids in waivers.items():
        flag("IGNORED_DRC", "review", ",".join(ids), f"{rule} 被显式忽略，核实适用版本、原因和豁免范围。")
    repeated = {k: n for k, n in Counter(data.get("instances", {}).values()).items() if n > 1}
    if repeated:
        flag(
            "REPEATED_INSTANCES",
            "check",
            data.get("top", "design/stack.v"),
            "检查重复实例的寻址、重定向模式、比较掩码和失败归属。",
        )
    for task in tasks:
        if task["tool"] == "dc":
            for library in task.get("reads", []):
                if library.endswith(".db") and not local(base, library).is_file():
                    flag("LIBRARY_BUILD", "check", library, "缺少声明的综合库。请核对来源、编译退出状态和独立读回结果。")
    access = ssn_paths(base, data, scripts, flag)
    return dict(
        scope="static",
        project=data["name"],
        stage_count=len(tasks),
        tessent_scripts=len(scripts),
        ssn_access=access,
        instances=data.get("instances", {}),
        repeated=repeated,
        links=len(data.get("links", [])),
        clocks=clocks,
        ssn_widths=widths,
        handoffs=dependencies,
        findings=findings,
    )


def draft(base, data, target, drc_only=False, period=None, rule=None):
    sequence = ordered(data, target)
    stage = sequence[-1]
    if stage["tool"] not in ("tessent", "dofile"):
        raise ValueError("choose a Tessent stage")
    path = local(base, stage["script"])
    src = path.read_text()
    header = re.match(r"\s*#![^\n]*\n#\\\s*\nexec tessent [^\n]*\n", src)
    if header:
        src = src[header.end() :]
    elif src.lstrip().startswith("#!"):
        raise ValueError("unknown shell launcher")
    if rule is not None and not re.fullmatch(r"[A-Z]{1,6}[0-9]{1,5}", rule):
        raise ValueError("expected a rule ID such as C27")
    if drc_only or rule:
        cut = re.search(r"^check_design_rules[ \t]*$", src, re.M)
        if not cut or re.search(
            r"^(?:process_dft_specification|write_design|create_patterns)\b", src[: cut.start()], re.M
        ):
            raise ValueError("no supported early DRC boundary")
        report = f"\nreport_drc_rules {rule} -verbose" if rule else ""
        src = src[: cut.end()] + report + "\nexit\n"
    if period is not None:
        if not re.fullmatch(r"\d{1,5}(?:\.\d{1,6})?", period) or float(period) <= 0:
            raise ValueError("positive decimal period in ns required")
        src, n = re.subn(
            r"^(add_clocks[ \t]+[^\n#]*?-period\s+)\d+(?:\.\d+)?ns\b",
            lambda m: m[1] + period + "ns",
            src,
            flags=re.M,
        )
        if n != 1:
            raise ValueError("period override requires exactly one literal ns clock")
    return (
        f"# DRAFT, review before use. Work in an isolated copy at {path.parent.relative_to(base)}\n"
        f"# Source SHA256 {resources.digest(path)}\n"
        f"# Required stages: {', '.join(s['id'] for s in sequence[:-1]) or 'none'}\n" + src.strip() + "\n"
    )


def rtl_drc(spec):
    """Small first-pass RTL DRC generator for projects without example scripts."""
    if spec["level"] not in ("physical_block", "chip"):
        raise ValueError("invalid design level")

    def word(s):
        if not re.fullmatch(r"[a-zA-Z_][\w/]*", s, re.ASCII):
            raise ValueError("unsupported Tcl identifier")
        return s

    def file_arg(s):
        if not re.fullmatch(r"[A-Za-z0-9_./][A-Za-z0-9_./+-]*", s):
            raise ValueError("unsupported Tcl file name")
        return "{" + s + "}"

    if not spec["rtl"] or not spec["libraries"] or not spec["clocks"]:
        raise ValueError("provide RTL, libraries and clocks")
    lines = [
        "# DRAFT. Review paths and clocks in a clean working directory.",
        "set_context dft -rtl -design_id rtl1",
        "set_tsdb_output_directory ./tsdb_outdir",
    ]
    lines += ["read_cell_library " + file_arg(p) for p in spec["libraries"]]
    lines += ["read_verilog " + file_arg(p) for p in spec["rtl"]]
    lines += ["set_current_design " + word(spec["design"]), "set_design_level " + spec["level"]]
    for pin, period in spec["clocks"].items():
        if not re.fullmatch(r"\d+(?:\.\d+)?", str(period)) or float(period) <= 0:
            raise ValueError("invalid period")
        lines.append(f"add_clocks {word(pin)} -period {period}ns")
    if spec.get("logic_test"):
        lines.append("set_dft_specification_requirements -logic_test on")
    return "\n".join(lines + ["check_design_rules", "exit", ""])
