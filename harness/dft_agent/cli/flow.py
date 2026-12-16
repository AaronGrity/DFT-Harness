"""dft architect and dft flow. No model, shell invocation or execution flags."""

import re
from pathlib import Path

from dft_agent.core.errors import require


def _options(cmd):
    from dft_agent.flow.spec import TOPOLOGIES
    from dft_agent.project.intent import INPUTS, MANUFACTURE

    cmd.add_argument("-q", "--brief", default="", help="中英文需求简述，识别受支持的术语与计数")
    src = cmd.add_mutually_exclusive_group()
    src.add_argument(
        "--spec", type=Path, help="需求文件相对当前目录解析，文件中的设计路径以 --root 或当前目录为准"
    )
    src.add_argument("-p", "--project", help="接入已有工程描述，或 ssn / stack")
    cmd.add_argument("--root", type=Path, help="输入文件所在工程根目录")
    cmd.add_argument("--stage", help="仅选一个目标及其依赖")
    cmd.add_argument("--top", help="顶层设计名")
    cmd.add_argument("--project-name", help="工程标识，默认取设计顶层名")
    cmd.add_argument("--tsdb", help="已有的 TSDB 相对目录，适用于 scanned 或 post_layout")
    cmd.add_argument("--design-id", help="已交付的 Tessent design_id")
    cmd.add_argument("--scan-mode", help="实际扫描模式名称")
    cmd.add_argument("--mode", action="append", help="故障模型=ATPG模式名，可重复")
    cmd.add_argument("--site", action="append", help="现场方法=相对 Tcl 路径，可重复，详见 FLOW.md")
    cmd.add_argument("--signal", action="append", help="DFT 信号=端口或引脚，可重复")
    cmd.add_argument("--repair-mode", choices=("soft", "hard"))
    cmd.add_argument("--version", help="设计版本")
    cmd.add_argument("--release", help="现场 Tessent 版本，支持 2026.1 模板与限定的 2025.4 flat RTL 实验")
    cmd.add_argument("--input", choices=INPUTS)
    cmd.add_argument("--level", choices=("chip", "physical_block"))
    cmd.add_argument("--manufacture", choices=MANUFACTURE)
    cmd.add_argument("--topology", type=str.lower, choices=TOPOLOGIES)
    cmd.add_argument(
        "--features", action="append", help="逗号分隔 boundary_scan,mbist,repair,ijtag,edt,occ,ssn,scan,atpg"
    )
    cmd.add_argument("--faults", action="append", help="逗号分隔 stuck,transition")
    cmd.add_argument("--clock", action="append", help="引脚=周期，单位 ns，可重复")
    for flag, dest in (
        ("rtl", "rtl"),
        ("lib", "libraries"),
        ("netlist", "netlist"),
        ("memory-lib", "memory_libraries"),
        ("sim-lib", "simulation_libraries"),
        ("sdc", "sdc"),
        ("timing-lib", "timing_libraries"),
    ):
        cmd.add_argument("--" + flag, dest=dest, action="append", help="工程内相对路径，可重复")
    cmd.add_argument("--format", choices=("text", "json"), default="text")


def register(sub):
    cmd = sub.add_parser("architect", help="预览 DFT 架构、缺件和阶段，等价于 flow plan")
    _options(cmd)
    cmd = sub.add_parser("flow", help="从需求或已有工程搭建可复核的 DFT 流程")
    modes = cmd.add_subparsers(dest="operation", required=True)
    _options(modes.add_parser("plan", help="只读预览，不创建目录"))
    build = modes.add_parser("build", help="生成独立的工程草稿与脚本，不运行 EDA")
    _options(build)
    build.add_argument("--out", type=Path, required=True, help="全新目录")
    bind = modes.add_parser("bind", help="将已复核的脚本、输入输出和验收条件绑定到单一目标，不运行工具")
    bind.add_argument("directory", type=Path, help="flow build 生成的审阅目录")
    bind.add_argument("--root", type=Path, required=True, help="含源输入和已复核脚本的工程目录")
    bind.add_argument("--stage", required=True, help="只绑定该目标及其前置阶段")
    bind.add_argument("--bindings", type=Path, help="经复核的 config/bindings.json 副本，相对当前目录解析")
    bind.add_argument("--manifest-sha256", help="比对另存的清单摘要")
    bind.add_argument("--out", type=Path, required=True, help="新的独立工程配置 JSON 文件")
    bind.add_argument("--format", choices=("text", "json"), default="text")
    capture = modes.add_parser("index", help="根据显式指定的作业记录本地日志和产物摘要，生成新的核对索引")
    capture.add_argument("directory", type=Path, help="flow build 生成的审阅目录")
    capture.add_argument(
        "--job",
        nargs=3,
        action="append",
        required=True,
        metavar=("ID", "ROOT", "LOG"),
        help="阶段 ID、独立作业目录、同次原始日志。可重复，路径相对索引所在目录",
    )
    capture.add_argument("--manifest-sha256", help="比对另存的清单摘要")
    capture.add_argument("--out", required=True, type=Path, help="全新索引文件，放在审阅目录之外")
    capture.add_argument("--format", choices=("text", "json"), default="text")
    audit = modes.add_parser("audit", help="只读核对独立作业目录、生成脚本、定名产物和原生日志")
    audit.add_argument("directory", type=Path, help="flow build 生成的审阅目录")
    audit.add_argument("--stage", help="单次作业的阶段 ID，配合 --index 时仅查该阶段及其前置阶段")
    audit.add_argument("--index", type=Path, help="按工程的作业索引核对多阶段及上游交付文件")
    audit.add_argument("--job-root", type=Path, help="保留脚本相对路径的独立作业根目录")
    audit.add_argument("--log", type=Path, help="同次工具日志，退出码从同名 .exit 读取")
    audit.add_argument("--patterns-log", type=Path, help="仿真阶段用于对照的同版 ATPG 工具日志")
    audit.add_argument(
        "--patterns-root", type=Path, help="可选的上游 ATPG 作业根目录，逐文件对照 testbench 和向量"
    )
    audit.add_argument("--manifest-sha256", help="比对另存的校验清单摘要")
    audit.add_argument("--format", choices=("text", "json"), default="text")
    chains = modes.add_parser("chains", help="对比两份 Tessent 追链日志中报告的 MASTER 单元和链序")
    chains.add_argument("left", type=Path, help="含 report_scan_cells -all 的第一份完整日志")
    chains.add_argument("right", type=Path, help="含 report_scan_cells -all 的第二份完整日志")
    chains.add_argument("--limit", type=int, default=12, help="最多显示多少条变化的链和单元样本")
    chains.add_argument("--names", action="store_true", help="在可信终端列出链名和实例路径")
    chains.add_argument("--format", choices=("text", "json"), default="text")
    faults = modes.add_parser("faults", help="把本地故障清单与同次统计表核对，再按实例定位 AU 或中止故障")
    faults.add_argument(
        "faults_file", type=Path, help="TSDB 中指定的 .faults.gz 或明文 FaultInformation 文件"
    )
    faults.add_argument("--log", type=Path, required=True, help="同次 ATPG 日志，须有同名 .exit")
    faults.add_argument(
        "--class",
        dest="category",
        default="AU.Unclassified",
        help="默认 AU.Unclassified，也可选 AU、AU.SEQ、AAB、EAB 等",
    )
    faults.add_argument("--depth", type=int, default=1, help="在选定前缀下再分几层，1 至 16")
    faults.add_argument("--prefix", default="/", help="按实例路径前缀定位，如 /core")
    faults.add_argument("--limit", type=int, default=12, help="显示 1 至 100 个分组")
    faults.add_argument("--sort", choices=("count", "ratio"), default="count")
    faults.add_argument("--min-faults", type=int, default=1, help="每组至少多少个 FU 故障才显示")
    faults.add_argument("--names", action="store_true", help="在本地列出实例路径，默认省略")
    faults.add_argument("--format", choices=("text", "json"), default="text")
    check = modes.add_parser("check", help="检查草稿是否变化，可比对源输入")
    check.add_argument("directory", type=Path)
    check.add_argument("--root", type=Path, help="显式比对指定工程目录下的源输入")
    check.add_argument("--manifest-sha256", help="比对生成时另存的清单摘要")
    check.add_argument("--format", choices=("text", "json"), default="text")


def _params(args):
    from dft_agent.flow.spec import FILES

    fields = (
        "top",
        "version",
        "release",
        "input",
        "level",
        "manufacture",
        "topology",
        "tsdb",
        "design_id",
        "scan_mode",
        "repair_mode",
        *FILES,
    )
    given = {k: getattr(args, k) for k in fields if getattr(args, k) is not None}
    if args.project_name is not None:
        given["project"] = args.project_name
    for name, dest in (("mode", "modes"), ("site", "site"), ("signal", "signals")):
        for value in getattr(args, name) or []:
            k, sep, v = value.partition("=")
            table = given.setdefault(dest, {})
            require(sep and k and v and k not in table, "请使用唯一的 --" + name + " 名称=值")
            table[k] = v
    for k in ("features", "faults"):
        value = getattr(args, k)
        if value:
            require(len(value) == 1, f"{k} 请一次列完并用逗号分隔")
            given[k] = [x.strip().lower() for x in value[0].split(",")]
    for pair in args.clock or []:
        name, sep, n = pair.partition("=")
        table = given.setdefault("clocks", {})
        require(
            sep and name not in table and re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", n),
            "请使用唯一的 --clock 引脚=周期，单位 ns",
        )
        table[name] = float(n) if "." in n else int(n)
    return given


def _collect(args):
    from dft_agent.core.files import read_json
    from dft_agent.flow.draft import compile_design, import_design
    from dft_agent.project.profiles import profile

    facts = _params(args)
    root = (args.root or Path.cwd()).resolve(strict=True)
    require(root.is_dir(), "工程根目录不可用")
    source = None
    if args.project is not None:
        if args.project not in ("ssn", "stack"):
            read_json(Path(args.project), 8 * 2**20)
        root, original = profile(args.project, args.root)
        if original.get("schema") == 2 and not original.get("intent", {}).get("goals"):
            require(
                not original.get("synthetic")
                and len(original.get("instances", [])) == 1
                and not any(
                    original.get(k)
                    for k in ("assembly", "sources", "scripts", "paths", "stages", "observations")
                )
                and len(original["definitions"]) == 1
                and original.get("name")
                and original["instances"][0] == {"path": original["top"], "definition": original["top"]}
                and original["definitions"][0]["id"] == original["top"],
                "请先完善现有工程目标，或通过 --spec 提供独立需求",
            )
            defaults = {k: original.get(k) for k in ("top", "input", "manufacture")}
            defaults.update(
                project=original["name"],
                version=original["definitions"][0].get("version"),
                features=original.get("capabilities"),
            )
            for k, v in defaults.items():
                if v:
                    require(k not in facts or facts[k] == v, "与现有工程字段冲突")
                    facts[k] = v
        else:
            require(not facts and not args.brief, "导入既有流程时不改写架构或阶段，请另建需求文件")
            source = original
            return (*import_design(root, source, args.stage, args.project), source)
    if args.spec is not None:
        base = read_json(args.spec)
        require(isinstance(base, dict), "--spec 需要 JSON 对象")
        for k in ("modes", "signals", "clocks", "site"):
            if k in facts and isinstance(base.get(k), dict):
                require(
                    all(name not in base[k] or base[k][name] == v for name, v in facts[k].items()),
                    "与 --spec 中的 " + k + " 冲突，请更新需求副本",
                )
                facts[k] = {**base.pop(k), **facts[k]}
        require(
            all(base.get(k) in (None, [], {}, v) for k, v in facts.items()),
            "命令行与 --spec 冲突，请更新需求副本",
        )
        facts = {**base, **facts}
    require(facts or args.brief.strip(), "请用 --top、-q、--spec 或 -p 指定搭建需求")
    return (*compile_design(root, facts, args.brief, args.stage), source)


def command(args):
    from dft_agent.flow.files import verify
    from dft_agent.flow.publish import publish
    from dft_agent.flow.report import bundle, summary

    mode = getattr(args, "operation", "plan")
    if mode == "chains":
        from dft_agent.audit.chains import compare, render

        result = compare(args)
        return result if args.format == "json" else render(result)
    if mode == "faults":
        from dft_agent.audit.faults import localize, render

        result = localize(args)
        return result if args.format == "json" else render(result)
    if mode == "index":
        from dft_agent.audit.index import capture

        result = capture(args)
        if args.format == "json":
            return result
        return (
            f"已记录 {len(result['stages'])} 个指定作业的本地摘要，索引 SHA-256 {result['index_sha256']}\n"
            "请用 dft flow audit 核对整个目标及前置交付。未认证来源、未运行 EDA、未签核。\n"
        )
    if mode == "audit":
        from dft_agent.audit.jobs import audit

        return audit(args)
    if mode == "bind":
        from dft_agent.core.text import clean
        from dft_agent.flow.binding import bind

        result = bind(args)
        if args.format == "json":
            return result
        return (
            f"待审工程    {clean(result['profile'])}    目标 {result['target']}    {len(result['stages'])} 个阶段\n"
            "请用 dft plan -p 工程文件 --stage " + result["target"] + " 复核。未冻结、未批准、未运行。\n"
        )
    if mode == "check":
        result = verify(args.directory, args.root, args.manifest_sha256)
        if args.format == "json":
            return result
        comparison = (
            f"核对源文件 {result['verified_inputs']}，仅检查存在性的目录 {result['directories_only']}，未就绪输入 {result['unresolved_inputs']}。"
            if args.root
            else "未指定 --root，未比对源输入。"
        )
        return f"生成文件校验通过 {result['files']} 项。{comparison}未执行 EDA，未签核。\n"
    doc, spec, scripts, source = _collect(args)
    if mode == "build":
        files = bundle(doc, spec, scripts, source)
        doc["manifest_sha256"] = publish(args.out, files)
    if args.format == "json":
        return doc
    lines = list(summary(doc))
    if mode == "build":
        from dft_agent.core.text import clean

        lines += [
            "",
            "新目录    " + clean(str(args.out)),
            "在该目录执行    dft -p dft.project.json --view stages",
            "清单 SHA-256    " + doc["manifest_sha256"],
        ]
    else:
        lines += ["将相同参数用于 dft flow build，并加 --out 新目录。"]
    return "\n".join(lines) + "\n"
