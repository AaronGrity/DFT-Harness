"""Discover and present the local DFT Harness host connection."""

import json
import re
from pathlib import Path

from dft_agent.mcp.tools import CAPABILITIES


SKILL_PATH = ".agents/skills/tessent-dft-assistant/SKILL.md"


def _file(root, name):
    path = root / name
    return path if path.is_file() and not path.is_symlink() else None


def _json_server(root, name):
    path = _file(root, name)
    if not path:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        server = data.get("mcpServers", {}).get("dft")
        return server if isinstance(server, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _codex_server(root):
    path = _file(root, ".codex/config.toml")
    if not path:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if "[mcp_servers.dft]" not in text:
        return None
    match = re.search(r"enabled_tools\s*=\s*(\[[^\]]*\])", text, re.S)
    tools = []
    if match:
        try:
            tools = json.loads(match[1])
        except ValueError:
            pass
    return {"tools": tools, "enabled": "enabled = true" in text}


def _skill(root):
    path = _file(root, SKILL_PATH)
    if not path:
        return dict(installed=False, name=None, description=None)
    name = description = None
    try:
        for line in path.read_text(encoding="utf-8").splitlines()[:12]:
            if line.startswith("name:"):
                name = line.partition(":")[2].strip()
            elif line.startswith("description:"):
                description = line.partition(":")[2].strip()
    except OSError:
        return dict(installed=False, name=None, description=None)
    return dict(installed=True, name=name, description=description)


def inspect(root=None):
    """Read only generated host metadata from one directory."""
    root = Path(root or Path.cwd()).resolve()
    servers = {
        "codex": _codex_server(root),
        "claude_code": _json_server(root, ".mcp.json"),
        "pi": _json_server(root, ".pi/mcp.json"),
    }
    configured = [name for name, value in servers.items() if value is not None]
    return dict(
        schema=1,
        product="DFT Harness",
        workspace=str(root),
        connected=bool(configured and _skill(root)["installed"]),
        hosts={name: dict(configured=value is not None, tools=(value or {}).get("tools", []))
               for name, value in servers.items()},
        skill=_skill(root),
        mcp=dict(configured=bool(configured), server="dft", tools=list(_tool_names(servers))),
        capabilities=[dict(item) for item in CAPABILITIES],
        safety=dict(read_only=True, execution_authorized=False, signoff_granted=False),
    )


def _tool_names(servers):
    names = set()
    for value in servers.values():
        for name in (value or {}).get("tools", []):
            if isinstance(name, str):
                names.add(name)
    return sorted(names)


def _mark(value):
    return "已配置" if value else "未发现"


def render(panel):
    hosts = panel["hosts"]
    lines = [
        "DFT Harness · Host Panel",
        "=" * 28,
        f"连接状态  {'已连接' if panel['connected'] else '未完成接入'}",
        f"工作目录  {panel['workspace']}",
        "",
        "宿主配置",
        f"  Codex        {_mark(hosts['codex']['configured'])}",
        f"  Claude Code  {_mark(hosts['claude_code']['configured'])}",
        f"  Pi           {_mark(hosts['pi']['configured'])}",
        f"  Skill        {_mark(panel['skill']['installed'])}  tessent-dft-assistant",
        f"  MCP          {_mark(panel['mcp']['configured'])}  dft",
        "",
        "可用能力",
    ]
    for item in panel["capabilities"]:
        lines.append(f"  {item['name']:<10} {item['entry']:<34} {item['detail']}")
    lines.extend([
        "",
        "安全边界",
        "  MCP 只读 · 不自动执行 EDA · 不自动修改设计 · 不授予签核",
        "",
        "下一步",
    ])
    if not panel["connected"]:
        lines.append("  在新目录运行 dft connect --example --out <host-dir>")
    else:
        lines.append("  Codex 使用 $tessent-dft-assistant，Claude Code 使用 /mcp 检查 dft")
        lines.append("  先调用 dft_recommend，再查看 dft_plan 或 dft_stage")
    return "\n".join(lines) + "\n"


def panel_document(source, names):
    """Return the visible markdown panel written into a generated host folder."""
    tools = ", ".join(names)
    rows = "\n".join(
        f"| {item['name']} | `{item['entry']}` | {item['detail']} |" for item in CAPABILITIES
    )
    return f"""# DFT Harness · Host Panel

This directory is a DFT Harness connection for Codex, Claude Code and Pi.
The connection source is **{source}**. The enabled MCP tools are `{tools}`.

## What is visible to the host

| Capability | Entry point | Purpose |
| --- | --- | --- |
{rows}

## Start here

1. Use the `tessent-dft-assistant` Skill for a DFT question.
2. Call `dft_recommend` first, then inspect `dft_plan` or `dft_stage`.
3. Use `dft_debug` only with a log selected for this project.
4. Use waveform tools only after an engineer binds the matching case, netlist and waveform.

## Safety boundary

MCP is read-only. It does not execute EDA, edit RTL, modify a run directory or grant signoff.
Execution and repair remain local CLI operations with separate engineer approval.

Run `dft host` in this directory to view the live connection panel.
"""


def instruction_document(host, names):
    """Return concise host instructions that are safe to load automatically."""
    tool_list = ", ".join(names)
    return f"""# DFT Harness connection

This workspace has a DFT Harness MCP connection for **{host}**.

- At the beginning of a new session, briefly say that DFT Harness is connected and offer the high-level capabilities from `DFT-HARNESS.md`.
- Open `DFT-HARNESS.md` when the user asks what this integration can do.
- Use the `tessent-dft-assistant` Skill for DFT architecture, Flow, debug and evidence review.
- Prefer `dft_recommend` first, then `dft_plan`, `dft_stage` or `dft_debug`.
- Enabled MCP tools: `{tool_list}`.
- MCP is read-only. Never claim that a plan ran, a repair was applied or signoff was granted without explicit evidence.
- Do not use host shell or file access to bypass the project disclosure boundary.
"""


def command(args):
    panel = inspect(args.path)
    if args.json:
        return panel
    return render(panel)
