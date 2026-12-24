"""Local UI entry points. All model and job operations remain separate CLI commands."""

import argparse
import os
import sys
from pathlib import Path

from dft_agent.cli.project import arguments
from dft_agent.console.views import EXAMPLES, VIEWS
from dft_agent.core.errors import InputError, require

ACTIONS = ("ui", "tui", "gui")


def normalize(argv):
    # Preserve the original non-interactive JSON/HTML exporter only when requested.
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version")):
        return ["ui", *argv]
    if argv[0] == "workbench" and not any(x.split("=", 1)[0] in ("--out", "--format") for x in argv[1:]):
        return ["ui", "--full", *argv[1:]]
    return argv


def register(sub):
    for name, aliases, desc in (
        ("ui", ["tui"], "轻量终端问答，适合 SSH 和 tmux，支持管道"),
        ("gui", [], "原生桌面窗口，需要 Tk 与图形显示"),
    ):
        cmd = sub.add_parser(
            name,
            aliases=aliases,
            help=desc,
            description=desc,
            epilog="直接运行 dft 输入问题。完整 TUI 使用 dft workbench。可用 dft --root DIR 指定工作目录，或 dft --log LOG -q C27 排查日志。",
        )
        cmd.console_help = name
        arguments(cmd)
        cmd.add_argument("--example", choices=EXAMPLES, help="显式选择演示，不指定输入时浏览当前目录")
        cmd.add_argument("-q", "--query", default="", help="输入症状、阶段或实例")
        cmd.add_argument("--view", choices=VIEWS, help="指定初始页面")
        cmd.add_argument("--select", help="指定该页面上的项目 ID")
        cmd.add_argument(
            "--index", type=Path, help="配合 -p 草稿目录/dft.project.json 显示本地作业核对结果"
        )
        cmd.add_argument("--wave", type=Path, help="读取本地诊断结果 JSON，独立显示")
        if name == "ui":
            cmd.add_argument("--full", action="store_true", help=argparse.SUPPRESS)
            cmd.add_argument("--mouse", action="store_true", help="开启可选的终端鼠标操作，按 m 切换")
            cmd.add_argument("--plain", action="store_true", help="输出无颜色纯文本后退出")
            cmd.add_argument("--export", type=Path, help="导出复核单到新文件，随后退出")


def _interactive():
    return (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb", "unknown")
    )


def run(args):
    from dft_agent.console.workspace import Source, Workspace

    if args.action == "gui":
        require(
            os.environ.get("DISPLAY"),
            "未检测到 DISPLAY。SSH 终端请直接运行 ./dft ，原生窗口需桌面或 X11 转发。",
        )
    inline = (
        args.action != "gui"
        and not (args.full or args.mouse or args.plain)
        and args.view is None
        and args.select is None
        and args.export is None
        and _interactive()
    )
    w = Workspace(
        Source(
            args.project,
            args.root,
            args.run_dir,
            args.log,
            args.bundle,
            args.example,
            args.wave,
            args.index,
        ),
        args.query,
        args.view,
        args.select,
        check_files=inline,
    )
    if args.action == "gui":
        try:
            import tkinter as tk

            from dft_agent.console.desktop import desktop
        except ImportError:
            raise InputError(
                "当前 Python 缺少 Tk。可用 DFT_PYTHON 指向带 Tk 的 Python，或运行 ./dft 使用终端。"
            ) from None
        try:
            desktop(w)
        except tk.TclError:
            raise InputError(
                "无法初始化 Tk 窗口。请检查 DISPLAY、X11 和字体，或直接运行 ./dft 。"
            ) from None
    elif args.plain or args.export is not None or not _interactive():
        if args.export is not None:
            w.export(args.export)
        from dft_agent.console.present import plain

        return plain(w)
    else:
        if inline:
            from dft_agent.console.tty import interactive

            from dft_agent.cli.environment import banner

            print(banner(), flush=True)
            w = interactive(w)
            if w is None:
                return
        try:
            import curses

            from dft_agent.console.terminal import terminal
        except ImportError:
            raise InputError("当前 Python 缺少 curses。可运行 ./dft --plain 。") from None
        try:
            terminal(w, mouse=args.mouse)
        except curses.error:
            raise InputError(
                "无法初始化终端。请检查 TERM 和 UTF-8 语言环境，或运行 ./dft --plain 。"
            ) from None
