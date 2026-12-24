"""Tessent DFT assistant. Only ask, suggest, benchmark and owner decision agent can call a model with --send."""

import json
import os
import platform
import shutil
import sys

from dft_agent.cli.arguments import parser
from dft_agent.core.resources import HARNESS_VERSION, HOME
from dft_agent.diagnostics.logs import read_log
from dft_agent.project.engineering import rtl_drc


def optional_components(paired):
    """Report discoverable dependencies without loading EDA tools or reader plugins."""
    from importlib import metadata, util

    def present(module):
        try:
            return util.find_spec(module) is not None
        except (ImportError, ValueError):
            return False

    readers = {}
    for package in ("wave-mcp", "mcp", "pywellen", "pyslang"):
        try:
            readers[package] = metadata.version(package) if present(package.replace("-", "_")) else None
        except metadata.PackageNotFoundError:
            readers[package] = None
    converter = os.getenv("VCD2FST_BIN") or "vcd2fst"
    tk = present("tkinter") and present("_tkinter")
    display = bool(os.getenv("DISPLAY"))
    hints = []
    if not tk or not display:
        hints.append("GUI 需要当前解释器的 Tkinter 和可用的 X11 DISPLAY。")
    if not all(readers.values()):
        hints.append("原始波形分析可用 Python 3.10 或 3.11 运行 ./install.sh --wave，或安装对应锁定的波形依赖。")
    if not shutil.which(converter):
        hints.append("Wave MCP 读取 VCD 需要 GTKWave 的 vcd2fst，可设置 VCD2FST_BIN。")
    if not paired:
        hints.append("离线规划和日志分析可用。执行作业需要配套 Linux 包或 make build-console。")
    if not os.access("/usr/bin/python3.9", os.X_OK):
        hints.append("执行受控作业的站点需要 /usr/bin/python3.9。")
    return dict(tkinter=tk, display_configured=display, waveform_packages=readers,
                vcd2fst=bool(shutil.which(converter)), hints=hints)


def run(args):
    action = args.action
    if action == "wave-record":
        from dft_agent.eda.questa import publish

        return publish(args)
    if action in ("ui", "tui", "gui"):
        from dft_agent.cli import console as console_cli

        return console_cli.run(args)
    if action == "connect":
        from dft_agent.cli import connect

        return connect.run(args)
    if action == "setup":
        from dft_agent.cli import codex

        return codex.setup(args)
    if action == "host":
        from dft_agent.cli import host

        return host.command(args)
    if action == "mcp-example":
        from dft_agent.mcp.hosts import serve_example

        return serve_example()
    if action == "mcp-knowledge":
        from dft_agent.mcp.stdio import serve_knowledge

        return serve_knowledge()
    if action == "case":
        from dft_agent.cli import case

        return case.command(args)
    if action in ("mcp", "query"):
        from dft_agent.mcp.startup import dispatch

        return dispatch(args)
    if action == "workbench":
        from dft_agent.cli import export as workbench

        return workbench.run(args)
    if action == "recommend":
        from dft_agent.cli import recommend

        return recommend.run(args)
    if action == "owner":
        from dft_agent.cli.owner import command

        return command(args)
    if action == "experience":
        from dft_agent.advice.experience import command

        return command(args)
    if action == "knowledge":
        from dft_agent.cli.knowledge import command

        return command(args)
    if action == "propose":
        from dft_agent.advice import changes
        from dft_agent.checks import freeze

        advice = freeze.load(args.advice)
        # ``dft debug --question ... --out`` stores the complete report.  The
        # proposal reader accepts that envelope as well as a direct advice
        # record, while the case link still pins the complete report bytes.
        if isinstance(advice.get("advice"), dict):
            advice = advice["advice"]
        return changes.propose(advice, freeze.load(args.plan), args.debug_case, args.advice)
    if action in ("approve", "run", "trial", "export", "resume", "status", "cancel"):
        from dft_agent.cli.supervise import execute

        return execute(args)
    if (
        action == "verify"
        and not args.directory.exists()
        and not args.project
        and len(args.directory.parts) == 1
        and HOME.is_file()
    ):
        from dft_agent.cli.supervise import execute

        return execute(args)
    if action == "qualify":
        from dft_agent.runs.qualification import matrix

        return matrix(
            [dict(schema=1, directory=str(p)) for p in args.records.iterdir() if p.is_dir()], args.release
        )
    if action in ("architect", "flow"):
        from dft_agent.cli.flow import command

        return command(args)
    if action == "init":
        from dft_agent.cli.project import initialize

        return initialize(args)
    if action == "doctor":
        from dft_agent.cli.environment import discover
        from dft_agent.runs.qualification import installed_engine, pair
        from dft_agent.advice.knowledge import pack_status
        from dft_agent.core.resources import ASSETS

        paths, checks = discover()

        try:
            versions = pair(installed_engine())
        except (OSError, ValueError, KeyError, TypeError):
            versions = None
        optional = optional_components(bool(versions))
        knowledge = pack_status(ASSETS / "skills" / "tessent-dft-assistant" / "references")
        checks["knowledge"] = dict(
            label="DFT knowledge pack",
            purpose="离线 DFT 知识卡片",
            ok=knowledge["ok"],
            missing=[] if knowledge["ok"] else ["knowledge pack"],
            hint="; ".join(knowledge["errors"]) if not knowledge["ok"] else "",
        )
        missing = [name for name, version in optional["waveform_packages"].items() if not version]
        for key, purpose in (("wave", "FST 读取"), ("vcd", "VCD 转换及读取")):
            gaps = missing + (["vcd2fst"] if key == "vcd" and not optional["vcd2fst"] else [])
            checks[key] = dict(label="Wave MCP", purpose=purpose, ok=not gaps, missing=gaps,
                               hint="缺少 " + ", ".join(gaps) if gaps else "")
        return dict(
            harness_version=HARNESS_VERSION,
            platform=platform.system(),
            machine=platform.machine(),
            versions=versions,
            pair_compatible=bool(versions),
            worker_available=os.access("/usr/bin/python3.9", os.X_OK),
            python=sys.version.split()[0],
            python_supported=sys.version_info >= (3, 9),
            executables=paths,
            capabilities=checks,
            api_configured=bool(os.getenv("DFT_API_URL") and os.getenv("DFT_API_MODEL")),
            api_key_present=bool(os.getenv("DFT_API_KEY")),
            optional=optional,
            knowledge=knowledge,
            live_checks=False,
        )
    if action == "guide":
        from dft_agent.core.resources import ASSETS

        return (ASSETS / "QUICKSTART.md").read_text(encoding="utf-8")
    if action == "export-profile":
        from dft_agent.core.resources import ASSETS

        return json.loads((ASSETS / "profiles" / "ssn.json").read_text())
    if action == "diagnose-pattern":
        from dft_agent.wave.pattern_trace import diagnose

        return diagnose(args, args.case, read_log(args.log, verbose=True))
    if action == "trace-x":
        from dft_agent.wave.xtrace import inspect_x

        return inspect_x(args, args.case)
    if action == "debug":
        from dft_agent.console.debug_session import analyze

        return analyze(args)
    if action == "lookup":
        from dft_agent.advice.reference import lookup

        if not 0 < len(args.question) <= 600:
            raise ValueError("invalid tool or arguments")
        return lookup(args.question, args.docs)
    if action == "rtl-drc":
        return rtl_drc(json.loads(args.spec.read_text()))
    if action == "verify":
        from dft_agent.runs.history import read_run

        return read_run(args.directory, args.project)
    if action in ("benchmark", "ask", "suggest"):
        from dft_agent.cli.advice import command

        return command(args)
    if action in ("plan", "review", "draft"):
        from dft_agent.cli.project import command

        return command(args)
    raise ValueError("unsupported action")


def main():
    from dft_agent.cli import console as console_cli

    argv = console_cli.normalize(sys.argv[1:])
    cli = parser()
    if argv[0] in console_cli.ACTIONS:
        cli.console_help = argv[0]
    args = cli.parse_args(argv)
    try:
        if args.action == "focus":
            from dft_agent.eda.bridge import bridge

            return bridge(args)
        result = run(args)
        if args.action == "debug" and args.question:
            from dft_agent.cli.advice import debug_session

            result = dict(result, advice=debug_session(result, args))
        if args.action == "debug" and args.case_out:
            from dft_agent.diagnostics import debug_case

            case = debug_case.create(result["debug_session"], args.project_id, args.log)
            args.case_out.parent.mkdir(parents=True, exist_ok=True)
            stamp = debug_case.write(case, args.case_out)
            result = dict(result, debug_case=debug_case.summary(case, stamp))
        if args.action == "flow" and args.operation == "audit":
            from dft_agent.audit.jobs import render

            if args.format == "text":
                print(render(result), end="")
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            return {"FAIL": 1, "INCOMPLETE": 2, "REVIEW": 0}[result["status"]]
        if args.action == "flow" and args.operation == "wave":
            if args.format == "openui":
                from dft_agent.cli.openui import render

                print(render("wave", result), end="")
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            status = result["recheck"]["status"]
            if status == "NOT_RUN":
                return {"matched": 0, "failed": 1, "unknown": 2}[result["before"]["state"]]
            return {"WINDOW_MATCHES": 0, "STILL_FAILING": 1}.get(status, 2)
        if args.action == "doctor":
            from dft_agent.cli.environment import render

            missing = [key for key in args.require if not result["capabilities"][key]["ok"]]
            if args.require:
                result["missing_required"] = missing
            if args.text:
                print(render(result), end="")
                if missing:
                    print("未满足指定检查项 · " + ", ".join(missing))
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2 if missing else 0
        if args.action == "debug":
            from dft_agent.console.debug_session import render_text

            if args.out:
                if args.out.exists():
                    raise ValueError("debug report already exists")
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if args.format == "text":
                print(render_text(result), end="")
            elif not args.out:
                payload = result if args.session else {k: v for k, v in result.items() if k != "debug_session"}
                print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif isinstance(result, str):
            print(result, end="")
        elif result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.action in ("trace-x", "diagnose-pattern") and result["observation"] == "INCONCLUSIVE":
            return 2
        if args.action in ("run", "verify", "debug"):
            states = [s["status"] for s in result.get("stages", [])] + [result.get("log_status")]
            if "FAIL" in states:
                return 1
            if args.action == "debug" and result.get("debug_session", {}).get("decision") == "BLOCKED":
                return 2
            if (
                None in states[:-1]
                or "BLOCKED" in states
                or "INCOMPLETE" in states
                or result.get("unrecorded_log")
                or result.get("request", {}).get("complete") is False
                or result.get("investigation", {}).get("status") == "INCONCLUSIVE"
            ):
                return 2
    except KeyboardInterrupt:
        if args.action in console_cli.ACTIONS:
            return 130
        raise
    except Exception as err:
        if getattr(args, "send", False) and args.action in ("ask", "suggest", "benchmark", "owner"):
            from dft_agent.cli.environment import model_hint

            hint = model_hint()
            if hint:
                print(json.dumps(dict(error="请求失败，请检查 AI API 配置及发送授权", hint=hint), ensure_ascii=False), file=sys.stderr)
                return 1
        if args.action in console_cli.ACTIONS:
            from dft_agent.console.messages import problem

            print("DFT · " + problem(err), file=sys.stderr)
            return 1
        if args.action in (
            "owner",
            "recommend",
            "workbench",
            "connect",
            "setup",
            "host",
            "mcp-example",
            "mcp-knowledge",
            "init",
            "architect",
            "flow",
            "wave-record",
            "case",
        ):
            from dft_agent.core.errors import error_message

            print(
                json.dumps(dict(error=error_message(err, args.action)), ensure_ascii=False), file=sys.stderr
            )
            return 1
        if args.action in ("experience", "suggest", "ask", "benchmark", "mcp", "query"):
            print('{"error":"request failed or disclosure not authorized"}', file=sys.stderr)
            return 1
        if not isinstance(err, (ValueError, OSError, KeyError, TypeError)):
            raise
        print(json.dumps(dict(error=str(err)), ensure_ascii=False), file=sys.stderr)
        return 1
    return 0
