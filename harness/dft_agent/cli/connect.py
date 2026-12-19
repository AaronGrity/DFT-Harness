"""Create project-local Codex, Pi and Claude Code connections without installing or starting an agent.

The host chooses the LLM, prompts and session policy. This process owns the
read-only DFT tool boundary. A separate path handles all native execution.
"""

import json
import os
import sys
from pathlib import Path

from dft_agent.advice import disclosure as policy
from dft_agent.cli.arguments import parser
from dft_agent.cli import host as host_panel
from dft_agent.core import resources
from dft_agent.core.errors import require
from dft_agent.mcp.hosts import EXAMPLE_TOOLS, FILES, context_files
from dft_agent.mcp.startup import dispatch

SKILL = "skills/tessent-dft-assistant"
SKILL_FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/commands.md",
    "references/stack.md",
    "references/ssn.md",
    "references/single-die.md",
    "references/chiplet.md",
    "references/owner.md",
)


def _server(args):
    from dft_agent.project.profiles import profile

    values = [(k, getattr(args, k)) for k in FILES if getattr(args, k)]
    if args.example:
        require(
            not any((args.project, args.root, args.disclosure, args.library, args.backend, values)),
            "the fixed example cannot use other inputs",
        )
        return ["mcp-example"], sorted(EXAMPLE_TOOLS)
    require(
        args.project and args.disclosure, "provide a project and approved MCP disclosure or use --example"
    )
    source = (
        args.project if args.project in ("stack", "ssn") else str(Path(args.project).resolve(strict=True))
    )
    base, data = profile(source, args.root)
    # The policy is operator-owned. Do not copy it or generate live authorizations.
    rules = policy.bind(args.disclosure, data["name"])
    metadata, _ = policy.grant(rules, "mcp")
    argv = [
        "mcp",
        "--strict-tools",
        "--policy-sha256",
        metadata["policy_sha256"],
        "--context-sha256",
        policy.context_digest(context_files(args)),
        "-p",
        source,
        "--root",
        str(base),
        "--disclosure",
        str(args.disclosure.absolute()),
    ]
    for name, path in values + [("library", p) for p in args.library]:
        require(
            path.is_dir() if name == "run_dir" else path.is_file(), "missing or invalid local DFT input"
        )
        argv.extend(["--" + name.replace("_", "-"), str(path.absolute())])
    if args.backend:
        require(args.wave, "backend requires a waveform")
        argv.extend(["--backend", args.backend])
    # Reuse the exact startup path for the intended server, without starting
    # a child process, invoking EDA, contacting a client or calling a model.
    check = parser().parse_args(argv)
    require(check.action == "mcp" and check.strict_tools, "expected strict MCP startup")
    names = dispatch(check, inspect_tools=True)
    require(
        any(name != "dft_capabilities" for name in names),
        "no approved DFT tool has the required inputs",
    )
    return argv, sorted(names)


def _content(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _files(argv, names):
    # Keep venv's interpreter path even when it is a symlink to a system Python.
    python = os.path.abspath(sys.executable)
    if resources.HOME.is_file():
        cmd = ["-I", "-B", str(resources.HOME), *argv]
    else:
        cmd = ["-E", "-s", "-B", str(resources.HOME / "agent.py"), *argv]
    require(
        all(all(c.isprintable() for c in s) for s in [python, *cmd]), "control characters in client paths"
    )
    server = {"command": python, "args": cmd, "exposure": "direct", "timeout": 120}
    settings = {"autoEnableCodemode": False, "mcpServers": {"dft": server}}
    # A JSON array of ordinary printable strings is also a TOML array.
    toml = (
        "\n".join(
            [
                "[mcp_servers.dft]",
                "command = " + json.dumps(python, ensure_ascii=False),
                "args = " + json.dumps(cmd, ensure_ascii=False),
                "enabled = true",
                "enabled_tools = " + json.dumps(names),
                "startup_timeout_sec = 120",
                "tool_timeout_sec = 120",
            ]
        )
        + "\n"
    )
    models = {
        "providers": {
            "intranet": {
                "baseUrl": "https://replace.invalid/v1",
                "api": "openai-completions",
                "apiKey": "$DFT_INTRANET_KEY",
                "models": [
                    {
                        "id": "replace-with-site-qwen-id",
                        "name": "Qwen / intranet",
                        "input": ["text"],
                        "reasoning": False,
                        "contextWindow": 32768,
                        "maxTokens": 4096,
                    }
                ],
            }
        }
    }
    # Claude Code's project-level schema is intentionally kept to its
    # documented stdio fields. Pi's private settings retain the host-specific
    # exposure and timeout controls above.
    claude_settings = {"mcpServers": {"dft": {"type": "stdio", "command": python, "args": cmd}}}
    output = {
        ".pi/mcp.json": _content(settings),
        ".mcp.json": _content(claude_settings),
        ".codex/config.toml": toml,
        "models.example.json": _content(models),
        ".agents/" + SKILL + "/LICENSE": resources.project_license(),
    }
    for name in SKILL_FILES:
        output[".agents/" + SKILL + "/" + name] = (resources.ASSETS / SKILL / name).read_text(
            encoding="utf-8"
        )
    intro = (
        "合成 TAM 示例。只读发行包自带的双实例案例，不连接现场资料。"
        if argv == ["mcp-example"]
        else ("现场接入模板。绑定的是生成时选定的本地输入与披露文件摘要。文件授权变化后，请重新生成目录。")
    )
    output["HOSTS.md"] = (
        "# DFT 宿主接入\n\n"
        + intro
        + "\n\n已配置的工具为 "
        + "、".join(names)
        + "。\n\n"
        + (resources.ASSETS / "HOSTS.md").read_text(encoding="utf-8")
    )
    source = "合成 TAM 示例" if argv == ["mcp-example"] else "现场项目绑定"
    output["DFT-HARNESS.md"] = host_panel.panel_document(source, names)
    output["AGENTS.md"] = host_panel.instruction_document("Codex", names)
    output["CLAUDE.md"] = host_panel.instruction_document("Claude Code", names)
    return output


def run(args):
    require(not os.path.lexists(args.out), "destination already exists, choose a new directory")
    argv, names = _server(args)
    files = _files(argv, names)
    # Create an exclusive, private directory only after all validation succeeds.
    args.out.mkdir(mode=0o700)
    for name, content in files.items():
        path = args.out / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
        ) as f:
            f.write(content)
    return {
        "schema": 1,
        "source": "example" if args.example else "project",
        "tools": names,
        "files": sorted(files),
        "panel": "DFT-HARNESS.md",
        "next": "运行 dft host 查看接入面板，或打开 DFT-HARNESS.md",
        "execution_authorized": False,
        "signoff_granted": False,
    }
