"""Tessent DFT assistant. Only ask, suggest, benchmark and owner decision agent can call a model with --send."""

import argparse
from pathlib import Path


def register_focus(sub):
    from dft_agent.eda.store import TOOLS

    cmd = sub.add_parser("focus", help="供已安装的本地 EDA 适配器使用，参见 EDA.md")
    cmd.add_argument("tool", choices=TOOLS)
    cmd.add_argument("operation", choices=("register", "consume", "discard", "cancel"))
    bind = sub.add_parser("wave-record", help="为已结束的 WLF 和同次仿真的标记生成定位记录，参见 EDA.md")
    for name in ("project", "revision", "job", "dut", "wave", "log", "out"):
        bind.add_argument("--" + name, required=True)
    bind.add_argument("--window", nargs=2, type=int, required=True, metavar=("START", "END"))
    bind.add_argument("--unit", choices=("s", "ms", "us", "ns", "ps", "fs"), required=True)
    bind.add_argument("--reference", help="独立参考文件。缺少时仅收录已报告的错配。")


def register_hosts(sub):
    from dft_agent.mcp.hosts import FILES

    parser = sub.add_parser(
        "connect", help="Create a new local Codex / Pi / Claude Code work directory with shared DFT skills"
    )
    parser.add_argument("--out", type=Path, required=True, help="new directory, never an existing project")
    parser.add_argument("--example", action="store_true", help="use only the fixed synthetic TAM case")
    parser.add_argument("-p", "--project", help="ssn, stack or a local project profile")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--disclosure", type=Path, help="approved MCP fields for this project")
    for name in FILES:
        parser.add_argument("--" + name.replace("_", "-"), type=Path)
    parser.add_argument("--library", type=Path, action="append", default=[])
    parser.add_argument("--backend", choices=("wave-mcp", "wellen", "both"))
    sub.add_parser("mcp-example", help="Serve only the built-in synthetic TAM case over stdio")
    host = sub.add_parser("host", help="显示 Codex、Claude Code 和 Pi 的 DFT Harness 接入面板")
    host.add_argument("--path", type=Path, default=Path.cwd(), help="宿主接入目录，默认当前目录")
    host.add_argument("--json", action="store_true", help="输出机器可读的连接状态")


def register_knowledge(sub):
    command = sub.add_parser("knowledge", help="检查、列出和检索离线 DFT 知识卡片")
    operations = command.add_subparsers(dest="operation", required=True)
    for name in ("check", "list", "search"):
        operation = operations.add_parser(name)
        operation.add_argument("--docs", type=Path, help="显式知识卡片目录")
        operation.add_argument("--include-draft", action="store_true")
        operation.add_argument("--include-deprecated", action="store_true")
        if name == "search":
            operation.add_argument("query")


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        hint = getattr(self, "console_help", None)
        if hint:
            self.exit(2, f"DFT · 选项或参数无效。请运行 ./dft {hint} --help 查看可用参数。\n")
        self.exit(2, '{"error":"invalid arguments, see --help"}\n')


def parser():
    cli = SafeParser(
        prog="dft",
        description=__doc__,
        epilog="./dft 进入轻量问答，./dft workbench 打开完整 TUI，./dft gui 启动原生桌面窗口，./dft ui --help 查看界面选项。",
    )
    sub = cli.add_subparsers(dest="action", required=True)
    from dft_agent.cli.owner import register

    register(sub)
    from dft_agent.cli import recommend

    recommend.register(sub)
    from dft_agent.cli import console as console_cli

    console_cli.register(sub)
    register_focus(sub)
    from dft_agent.cli import export as workbench

    workbench.register(sub)
    register_hosts(sub)
    register_knowledge(sub)
    case = sub.add_parser("case", help="查看或串联一个不可变 Debug Case 清单")
    case_ops = case.add_subparsers(dest="operation", required=True)
    show_case = case_ops.add_parser("show", help="显示 Debug Case 当前状态")
    show_case.add_argument("case", type=Path)
    link_case = case_ops.add_parser("link", help="将建议、计划、运行或验证文件串联到新清单")
    link_case.add_argument("case", type=Path)
    link_case.add_argument("--kind", choices=("advice", "proposal", "plan", "run", "verification", "signoff"), required=True)
    link_case.add_argument("--file", type=Path, required=True)
    link_case.add_argument("--out", type=Path, required=True)
    from dft_agent.cli import flow as flow_cli

    flow_cli.register(sub)
    from dft_agent.project.intent import INPUTS, MANUFACTURE

    init = sub.add_parser("init", help="从当前目录的顶层设计创建工程描述草稿，不执行作业")
    init.add_argument("--top", required=True, help="顶层名，作为首个实例和定义的标识")
    init.add_argument("--name", help="项目名，默认使用顶层名")
    init.add_argument("--version", help="已确认的顶层版本")
    init.add_argument("--input", choices=INPUTS, help="设计输入阶段")
    init.add_argument("--manufacture", choices=MANUFACTURE, help="制造或装配阶段")
    init.add_argument(
        "--out", type=Path, default=Path("dft.project.json"), help="新文件，默认 dft.project.json"
    )
    from dft_agent.cli.environment import TOOLS as checks

    doctor = sub.add_parser("doctor", help="Check local availability without starting tools or contacting a model")
    doctor.add_argument("--text", action="store_true", help="显示本机环境和修复建议")
    doctor.add_argument("--require", choices=(*checks, "ai", "wave", "vcd", "knowledge"), action="append", default=[],
                        help="指定本机检查项，可重复。缺项返回 2，不验证许可证或网络")
    qualify = sub.add_parser("qualify", help="Recheck reviewed site snapshots offline")
    qualify.add_argument("--records", type=Path, required=True)
    qualify.add_argument("--release", required=True)
    experience = sub.add_parser("experience", help="Curate project investigations")
    operations = experience.add_subparsers(dest="operation", required=True)
    draft = operations.add_parser("draft")
    draft.add_argument("--scope", type=Path, required=True)
    inputs = draft.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--report", type=Path)
    inputs.add_argument("--run-dir", type=Path)
    draft.add_argument("--stage")
    for name in ("publish", "reuse", "export"):
        op = operations.add_parser(name)
        op.add_argument("--store", required=True, type=Path)
        if name == "publish":
            op.add_argument("--item", required=True, type=Path)
        else:
            op.add_argument("--publication", required=True)
        if name == "export":
            op.add_argument("--disclosure", required=True, type=Path)
            op.add_argument("--output", required=True, type=Path)
            op.add_argument("--preview-sha256")
        else:
            op.add_argument("--approval", required=True, type=Path)
    for name, desc in [
        ("guide", "Show offline deployment guide"),
        ("benchmark", "Preview or run smoke questions or engineering holdouts"),
        ("plan", "Inspect dependencies"),
        ("review", "Static architecture review"),
        ("draft", "Generate a dofile to stdout"),
        ("approve", "Review and grant a frozen plan on the operator terminal"),
        ("run", "Execute an approved frozen plan"),
        ("propose", "Convert cited advice into a typed candidate for review"),
        ("trial", "Recheck one approved repair of a failed template"),
        ("export", "Print the verified data change for manual integration"),
        ("resume", "Reconcile an existing run"),
        ("cancel", "Request cancellation"),
        ("status", "Read published job state"),
        ("verify", "Recheck a run"),
        ("lookup", "Search local references"),
        ("debug", "Analyze one log"),
        ("diagnose-pattern", "Trace the first reported compare failure across scan captures"),
        ("trace-x", "Trace the first observed X through a local scalar gate cone"),
        ("suggest", "Review scoped project evidence and request structured advice"),
        ("ask", "Preview an API prompt or request advice"),
        ("query", "Query the same disclosure-limited view as MCP"),
        ("mcp", "Serve read-only tools over stdio"),
        ("rtl-drc", "Generate an RTL DRC dofile from JSON"),
        ("export-profile", "Print the SSN profile"),
    ]:
        cmd = sub.add_parser(name, help=desc)
        if name in ("plan", "review", "draft", "verify", "mcp", "query", "ask", "suggest"):
            cmd.add_argument(
                "-p",
                "--project",
                required=name not in ("ask", "verify"),
                help="stack, ssn or an explicit JSON profile",
            )
            cmd.add_argument("--root", type=Path, help="override source directory")
        if name in ("lookup", "ask", "mcp", "query"):
            cmd.add_argument("--docs", type=Path, help="explicit local document or directory")
        if name in ("lookup", "ask", "suggest"):
            cmd.add_argument("question")
        if name in ("mcp", "query", "ask"):
            cmd.add_argument("--log", type=Path)
        if name == "mcp":
            cmd.add_argument("--strict-tools", action="store_true", help="use the limited host tool set")
            cmd.add_argument("--policy-sha256", help="pin a connect-generated policy digest")
            cmd.add_argument("--context-sha256", help="pin the project and receipt descriptors")
        if name in ("plan", "ask", "draft"):
            cmd.add_argument("--stage", required=name == "draft", help="stage ID (e.g. fir.insert or 01)")
        if name == "plan":
            cmd.add_argument("--intent", type=Path)
            cmd.add_argument("--out", type=Path)
            cmd.add_argument("--baseline", type=Path)
            cmd.add_argument("--policy", type=Path)
            cmd.add_argument("--run-id")
            cmd.add_argument("--debug-case", type=Path, help="绑定已串联 advice 的 Debug Case 清单")
        if name in ("approve", "run", "propose"):
            cmd.add_argument("--plan", type=Path, required=True)
        if name == "run":
            cmd.add_argument("directory", type=Path, nargs="?")
        if name == "propose":
            cmd.add_argument("--advice", type=Path, required=True)
            cmd.add_argument("--debug-case", type=Path, help="验证 advice 属于指定 Debug Case")
        if name == "trial":
            cmd.add_argument("--candidate", type=Path, required=True)
        if name in ("trial", "export", "resume", "cancel", "status", "verify"):
            cmd.add_argument("directory", type=Path)
        if name in ("debug", "diagnose-pattern"):
            cmd.add_argument("log", type=Path)
        if name == "debug":
            cmd.add_argument("--pattern-case", type=Path, help="pattern mismatch investigation manifest")
            cmd.add_argument("--x-case", type=Path, help="X propagation investigation manifest")
            cmd.add_argument("--format", choices=("json", "text"), default="json")
            cmd.add_argument("--session", action="store_true", help="include the unified evidence session in JSON output")
            cmd.add_argument("--out", type=Path, help="write the unified JSON session report to a new file")
            cmd.add_argument("--case-out", type=Path, help="write a new immutable Debug Case manifest")
            cmd.add_argument("--question", help="prepare an evidence-bound AI review question")
            cmd.add_argument("--disclosure", type=Path, help="approved model disclosure policy for --send")
            cmd.add_argument("--project-id", default="local", help="disclosure project ID, default local")
            cmd.add_argument("--preview-sha256", help="confirm the exact AI request preview before --send")
            cmd.add_argument("--send", action="store_true", help="send the confirmed AI review request")
            for flag in ("sdf", "reference", "recheck", "recheck-log"):
                cmd.add_argument("--" + flag, type=Path)
        if name == "trace-x":
            cmd.add_argument("--sdf", type=Path)
        if name in ("diagnose-pattern", "mcp", "query"):
            for flag in ("sdf", "reference", "recheck", "recheck-log"):
                cmd.add_argument("--" + flag, type=Path)
        if name in ("debug", "mcp", "query", "trace-x", "diagnose-pattern"):
            x_mode = name in ("trace-x", "diagnose-pattern")
            cmd.add_argument("--case", type=Path, required=x_mode, help="local investigation manifest")
            cmd.add_argument("--netlist", type=Path, required=x_mode, help="inserted Verilog netlist")
            cmd.add_argument(
                "--library",
                type=Path,
                action="append",
                default=[],
                help="Verilog cell library, repeat in manifest order",
            )
            cmd.add_argument("--wave", type=Path, required=x_mode, help="bound VCD or single-file FST")
            cmd.add_argument("--backend", choices=("wave-mcp", "wellen", "both"), default="both")
        if name == "draft":
            cmd.add_argument("--drc-only", action="store_true")
            cmd.add_argument("--period-ns")
            cmd.add_argument("--report-rule", help="stop after the first DRC and report a specific rule")
        if name == "rtl-drc":
            cmd.add_argument("spec", type=Path)
        if name in ("suggest", "ask", "benchmark", "query", "mcp"):
            cmd.add_argument("--disclosure", type=Path, required=name == "query")
        if name == "benchmark":
            cmd.add_argument("--cases", type=Path)
            cmd.add_argument("--answers", type=Path)
            cmd.add_argument("--ratings", type=Path)
        if name == "query":
            cmd.add_argument("tool")
            cmd.add_argument("value", nargs="?")
        if name in ("ask", "benchmark", "suggest"):
            cmd.add_argument("--preview-sha256")
            cmd.add_argument(
                "--send", action="store_true", help="send question and evidence to DFT_API_URL"
            )
        if name in ("ask", "query", "mcp"):
            cmd.add_argument(
                "--run-dir", type=Path, help="verify a bound snapshot for advice or dft_review"
            )
        if name in ("query", "mcp"):
            cmd.add_argument("--delivery", type=Path, help="bind an offline block handoff for dft_delivery")
            cmd.add_argument("--pattern-case", type=Path, help="bind a local compare failure at startup")
            cmd.add_argument("--x-case", type=Path, help="bind a local X trace at startup")
        if name == "suggest":
            cmd.add_argument(
                "--task", required=True, choices=("architecture", "atpg", "interconnect", "debug")
            )
            cmd.add_argument("--docs", type=Path, help="trusted schema 1 project catalog")
            cmd.add_argument("--debug-case", type=Path, help="use bounded evidence from a Debug Case")
            for field in ("release", "object", "assembly"):
                cmd.add_argument("--" + field, required=True)
        if name == "ask":
            cmd.add_argument(
                "--include-docs", action="store_true", help="allow selected local excerpts in prompt"
            )
    return cli
