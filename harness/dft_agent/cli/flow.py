"""Local flow authoring, offline handoff and separately selected supervised services."""

from contextlib import nullcontext
from pathlib import Path

from dft_agent.cli.flow_input import collect
from dft_agent.core.errors import require


def _expert_options(cmd):
    cmd.add_argument("--require-review", action="append", default=[], metavar="ROLE=RULE",
                     help="准备和绑定前要求特定信号通过强制审核，可重复，如 scan_en=SIG-03")
    cmd.add_argument("--expert-review", type=Path, help="由站点明确指定的本地审阅记录")
    cmd.add_argument("--expert-sha256", help="站点独立核对的审阅记录摘要")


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
    cmd.add_argument("--discover", action="store_true", help="读取本地 RTL、清单和约束，核对顶层和时钟")
    cmd.add_argument("--filelist", help="相对工程根目录的 RTL 清单，支持 -f 和 -F")
    cmd.add_argument("--filelist-base", choices=("root", "list"), help="首份清单内相对路径基准，默认工程根目录")
    cmd.add_argument("--recipe", help="从已选 .do/.tcl 读入脚本中提取字面值，不执行")
    cmd.add_argument("--sdc-unit", choices=("ns", "ps"), help="已确认的 SDC 时间单位")
    cmd.add_argument("--no-auto-sdc", action="store_true", help="跳过自动选择 SDC，显式核对 --clock")
    cmd.add_argument("--unit", help="盘点 --spec 中的一份设计定义，例如单个裸片名")
    cmd.add_argument("--method-card", type=Path, action="append", default=[], help="站点审阅的 RTL DRC 方法卡，可重复")
    _expert_options(cmd)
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
    _options(modes.add_parser("discover", help="只读盘点当前 RTL 工程，报告事实、来源和冲突"))
    _options(modes.add_parser("plan", help="只读预览，不创建目录"))
    build = modes.add_parser("build", help="生成独立的工程草稿与脚本，不运行 EDA")
    _options(build)
    build.add_argument("--out", type=Path, required=True, help="全新目录")
    build.add_argument("--proposal-sha256", help="比对 flow plan --discover 的方案摘要")
    bind = modes.add_parser("bind", help="将已复核的脚本、输入输出和验收条件绑定到单一目标，不运行工具")
    bind.add_argument("directory", type=Path, help="flow build 生成的审阅目录")
    bind.add_argument("--root", type=Path, required=True, help="含源输入和已复核脚本的工程目录")
    bind.add_argument("--stage", required=True, help="只绑定该目标及其前置阶段")
    bind.add_argument("--bindings", type=Path, help="经复核的 config/bindings.json 副本，相对当前目录解析")
    bind.add_argument("--manifest-sha256", help="比对另存的清单摘要")
    bind.add_argument("--out", type=Path, required=True, help="新的独立工程配置 JSON 文件")
    bind.add_argument("--format", choices=("text", "json"), default="text")
    prep = modes.add_parser("prepare", help="复制已核对的 Tessent dofile 和对应输入，生成独立待审作业")
    prep.add_argument("directory", type=Path, help="flow build 生成的目录")
    prep.add_argument("--root", required=True, type=Path, help="原设计工程根目录")
    prep.add_argument("--stage", required=True, help="目标阶段及依赖")
    prep.add_argument("--bindings", type=Path, help="经复核的文件与验收清单")
    prep.add_argument("--manifest-sha256", required=True, help="已核对的生成清单摘要")
    prep.add_argument("--out", type=Path, required=True, help="独立的新作业目录，包含受保护的设计输入")
    prep.add_argument("--format", choices=("text", "json"), default="text")
    for option in (bind, prep):
        _expert_options(option)
    freeze = modes.add_parser("freeze", help="按站点策略冻结已准备的作业，保留独立审批")
    freeze.add_argument("job", type=Path, help="flow prepare 的作业目录")
    freeze.add_argument("--profile-sha256", required=True, help="待审工程文件的摘要")
    freeze.add_argument("--policy", required=True, type=Path, help="站点提供的单次受控作业策略")
    freeze.add_argument("--run-id", required=True, help="新的唯一运行标识")
    freeze.add_argument("--out", required=True, type=Path, help="新的计划文件")
    runner = modes.add_parser("runner", help="为隔离的执行账号启动单一计划的受控执行 MCP")
    runner.add_argument("--plan", required=True, type=Path)
    runner.add_argument("--plan-sha256", required=True, help="站点独立核对的计划摘要")
    serve = modes.add_parser("serve", help="为指定 RTL 工程提供 MCP 盘点和可选的受限生成入口")
    _options(serve)
    assist = modes.add_parser("assist", help="为本次提问只读核对工程，或输出宿主接入配置", allow_abbrev=False)
    assist.add_argument("--root", required=True, type=Path, help="明确授权的工程根目录")
    assist.add_argument("--spec", type=Path, help="已确认的设计声明")
    assist.add_argument("--method-card", type=Path, action="append", default=[])
    assist.add_argument("--unit", help="固定的有源设计定义")
    assist.add_argument("--stage", default="rtl.drc", help="固定目标，默认 rtl.drc")
    _expert_options(assist)
    source = assist.add_mutually_exclusive_group(required=True)
    source.add_argument("--question", help="本地检查问题，返回 JSON")
    source.add_argument("--hook", action="store_true", help="从标准输入接收 UserPromptSubmit")
    source.add_argument("--emit-hook", choices=("claude", "pi"), help="仅输出配置或扩展，不修改宿主")
    for service in (serve, assist):
        service.add_argument("--spec-sha256", help="指定设计需求文件摘要")
        service.add_argument("--method-sha256", action="append", default=[], help="按顺序指定方法卡摘要")
        service.add_argument("--out", type=Path, help="登记草稿目录，assist 仅核对状态")
        service.add_argument("--job-out", type=Path, help="登记作业目录，assist 仅核对状态")
        service.add_argument("--bindings", type=Path, help="与单目标草稿对应的站点复核绑定")
        service.add_argument("--bindings-sha256", help="复核过的绑定文件摘要")
    serve.add_argument("--window-checks", action="store_true", help="启用无需访问文件的本地采样计算工具")
    window = modes.add_parser("window", help="对单窗口采样执行 X 敏感性或 Scan 有效沿核对")
    window.add_argument("--record", type=Path, required=True, help="本地 JSON，包含 kind、complete、rows 与 unit 或 edge")
    wave = modes.add_parser("wave", help="从绑定的 VCD/FST 和网表定位 X 或 Scan 异常并复验")
    wave.add_argument("--case", type=Path, required=True, help="受审的波形调查清单，包含输入摘要与采样条件")
    wave.add_argument("--netlist", type=Path, required=True, help="自包含的门级网表")
    wave.add_argument("--library", type=Path, action="append", default=[], help="按清单顺序重复提供单元库")
    wave.add_argument("--wave", type=Path, required=True, help="原始波形切片")
    wave.add_argument("--recheck", type=Path, help="修复后相同条件下的波形切片")
    wave.add_argument("--backend", choices=("wellen", "wave-mcp", "both"), default="both")
    wave.set_defaults(sdf=None)
    investigate = modes.add_parser("investigate", help="本地只读核对原始违规、受审对照与下游复验")
    for option in (assist, window, wave, investigate):
        option.add_argument("--format", choices=("json", "openui"), default="json",
                            help="默认输出 JSON，openui 只输出本地只读卡片")
    for name, description in (
        ("case", "调试档案"), ("before", "原始运行目录"), ("after", "复验运行目录"),
        ("comparison", "站点复核的对照记录"), ("expert-review", "站点复核的规则记录"),
    ):
        investigate.add_argument("--" + name, required=True, type=Path, help=description)
    investigate.add_argument("--comparison-sha256", required=True, help="独立核准的对照记录摘要")
    investigate.add_argument("--expert-sha256", required=True, help="独立核准的规则记录摘要")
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


def _read_only(args, result):
    if getattr(args, "format", None) != "openui":
        return result
    from dft_agent.cli.openui import render

    return render(args.operation, result)


def command(args):
    from dft_agent.core.watch import observe_inputs, unchanged
    from dft_agent.flow.files import verify
    from dft_agent.flow.publish import publish
    from dft_agent.flow.report import bundle, summary

    mode = getattr(args, "operation", "plan")
    if mode == "wave":
        from dft_agent.wave.experiment import review

        return review(args, args.case)
    if mode == "window":
        from dft_agent.cli.window import local

        return _read_only(args, local(args.record))
    if mode == "investigate":
        from dft_agent.advice.investigation_review import review_case

        return _read_only(args, review_case(args))
    if mode == "assist":
        import argparse

        from dft_agent.cli.prompt import assist

        # Reuse server defaults without accepting prompt-supplied design overrides.
        defaults = argparse.ArgumentParser(add_help=False)
        _options(defaults)
        require(args.format != "openui" or args.question is not None, "卡片只支持 --question")
        return _read_only(args, assist(defaults.parse_args([], namespace=args)))
    if mode == "serve":
        from dft_agent.cli.flow_service import serve

        return serve(args)
    if mode in ("freeze", "runner"):
        from dft_agent.cli import flow_runner

        return flow_runner.freeze_job(args) if mode == "freeze" else flow_runner.serve(args)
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
    if mode in ("bind", "prepare"):
        from dft_agent.core.text import clean
        from dft_agent.flow.binding import bind

        if mode == "prepare":
            from dft_agent.flow.binding import prepare

            result = prepare(args)
        else:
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
    with (observe_inputs() if getattr(args, "expert_review", None) is not None else nullcontext()) as inputs:
        doc, spec, scripts, source = collect(args)
    if mode == "discover":
        if args.format == "json":
            return doc
        if "active_units" in doc:
            return "有源设计    " + "  ".join(doc["active_units"]) + "\n" + doc["next"] + "\n"
        lines = ["DFT  /  工程盘点    只读静态分析，未运行 EDA"]
        lines.append(f"输入端口    显示 {len(doc['input_ports'])} / {doc['input_port_count']}    {doc['signal_scope']}")
        lines.extend(f"{k}    {v}" for k, v in doc["facts"].items())
        for key, items in doc["candidates"].items():
            lines.append(f"候选 {key}    " + "  ".join(items))
        if doc["top_candidates"]:
            lines.append("候选顶层    " + "  ".join(doc["top_candidates"]))
        if doc["suggested_rtl"]:
            lines.append("候选编译顺序，待核对    " + "  ".join(doc["suggested_rtl"]))
        for item in doc["edge_inputs"][:16]:
            lines.append(f"边沿线索    {item['edge']} {item['pin']}    {item['path']} L{item['line']}")
        lines.extend(f"待核对    {i['code']}    {i['action']}" for i in doc["issues"])
        lines.append("用 dft flow plan --discover 结合目标和已确认的设计事实生成方案。")
        return "\n".join(lines) + "\n"
    if mode == "build":
        if "discovery" in doc:
            require(not doc["discovery"]["issues"], "存在工程盘点冲突，请先用 flow plan --discover 核对")
            require(args.proposal_sha256 in (None, doc["proposal_sha256"]),
                    "工程输入或方案已变化，请重新盘点并复核")
        if "expert" in doc or "review_policy" in doc:
            require(args.proposal_sha256 == doc["proposal_sha256"], "请提交核对过的方案摘要")
        if "expert" in doc:
            require(not doc["expert"]["holds"]["build"], "当前阶段缺少生成草稿的必需证据")
        files = bundle(doc, spec, scripts, source)
        require(unchanged(inputs), "盘点或站点材料已变化，请重新核对")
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
        if "expert" in doc or "review_policy" in doc:
            lines.append("复核后沿用相同参数执行 dft flow build，另加 --proposal-sha256 方案摘要和 --out 新目录。")
        else:
            lines.append("将相同参数用于 dft flow build，并加 --out 新目录。")
    return "\n".join(lines) + "\n"
