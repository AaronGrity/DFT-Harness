"""Discover and present the local DFT Harness host connection."""

import json
import re
import unicodedata
from pathlib import Path

from dft_agent.advice.knowledge import pack_status
from dft_agent.cli import codex_config
from dft_agent.core.resources import ASSETS
from dft_agent.mcp.tools import capability_rows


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
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers"), dict):
            return None
        server = data["mcpServers"].get("dft")
        if (
            not isinstance(server, dict)
            or not isinstance(server.get("command"), str)
            or not isinstance(server.get("args"), list)
            or not all(isinstance(item, str) for item in server["args"])
        ):
            return None
        tools = server.get("tools", [])
        if not isinstance(tools, list) or not all(isinstance(item, str) for item in tools):
            return None
        enabled = server.get("enabled", True)
        if not isinstance(enabled, bool):
            return None
        return dict(server, tools=tools, enabled=enabled)
    except (OSError, ValueError, TypeError):
        return None


def _string_array(section, key):
    """Read the array written by setup, ignoring comments and other keys."""
    match = re.search(r"(?m)^\s*" + key + r"\s*=\s*", section)
    if match:
        try:
            value, _ = json.JSONDecoder().raw_decode(section[match.end():])
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                return value
        except ValueError:
            pass
    return []


def _codex_server(text, name):
    match = re.search(r"(?ms)^\[mcp_servers\." + name + r"\]\s*(.*?)(?=^\[|\Z)", text)
    if not match:
        return None
    section = match[1]
    if not re.search(r"(?m)^\s*command\s*=\s*.+$", section):
        return None
    tools = _string_array(section, "enabled_tools")
    args = _string_array(section, "args")
    enabled_match = re.search(r"(?m)^\s*enabled\s*=\s*(true|false)\s*(?:#.*)?$", section)
    enabled = enabled_match is None or enabled_match[1] == "true"
    mode = "unknown"
    if args and args[-1] in ("mcp-knowledge", "mcp-example"):
        mode = args[-1][4:]
    elif any(pair == ("mcp", "--strict-tools") for pair in zip(args, args[1:])):
        mode = "project"
    elif any(pair == ("flow", "serve") for pair in zip(args, args[1:])):
        mode = "flow"
    elif any(pair == ("flow", "runner") for pair in zip(args, args[1:])):
        mode = "runner"
    return {"tools": tools, "enabled": enabled, "mode": mode}


def _codex_at(path):
    if not path.is_file() or path.is_symlink():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    found = {name: item for name in ("dft", "dft_project", "dft_flow", "dft_runner")
             if (item := _codex_server(text, name))}
    if not found:
        return None
    active = {name: item for name, item in found.items() if item["enabled"]}
    modes = {item["mode"] for item in (active or found).values()}
    mode = next(label for label in ("unknown", "runner", "flow", "project", "example", "knowledge") if label in modes)
    managed = text.partition(codex_config.BEGIN.decode())[2].partition(codex_config.END.decode())[0]
    auto_check = "dft_flow" in active and "[[hooks.UserPromptSubmit.hooks]]" in managed
    return dict(enabled=bool(active), mode=mode, tools=_tool_names(active), auto_check=auto_check,
                servers={name: item["tools"] for name, item in active.items()})


def _codex(root):
    # Trust and organizational policy are resolved by Codex, never by this inspector.
    local, user = root / ".codex/config.toml", codex_config.user_config()
    personal = _codex_at(user)
    project = _codex_at(local) if local != user else None
    if project:
        other = personal["mode"] if personal and personal["enabled"] else None
        return dict(project, scope="project", other_global_mode=other)
    return dict(personal, scope="global") if personal else None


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
    except (OSError, UnicodeError):
        return dict(installed=False, name=None, description=None)
    return dict(installed=True, name=name, description=description)


def inspect(root=None):
    """Inspect local files and user defaults. Only Codex can confirm trust and live tools."""
    root = Path(root or Path.cwd()).resolve()
    knowledge = pack_status(ASSETS / "skills" / "tessent-dft-assistant" / "references")
    servers = {
        "codex": _codex(root),
        "claude_code": _json_server(root, ".mcp.json"),
        "pi": _json_server(root, ".pi/mcp.json"),
    }
    skill = _skill(root)
    if skill["installed"]:
        skill["scope"] = "project"
    else:
        skill = _skill(Path.home())
        skill["scope"] = "global" if skill["installed"] else None
    active = [name for name, value in servers.items()
              if value is not None and value.get("enabled", True) is not False]
    active_servers = {name: servers[name] for name in active}
    overview = {name: dict(configured=value is not None,
                           enabled=name in active, tools=(value or {}).get("tools", []))
                for name, value in servers.items()}
    codex = servers["codex"] or {}
    overview["codex"].update(auto_check=codex.get("auto_check", False), scope=codex.get("scope"), mode=codex.get("mode"),
                             servers=codex.get("servers", {}), other_global_mode=codex.get("other_global_mode"))
    tools = _tool_names(active_servers)
    return dict(
        schema=1,
        product="DFT Harness",
        workspace=str(root),
        connected=bool(active and skill["installed"]),
        runtime_verified=False,
        hosts=overview,
        skill=skill,
        knowledge=knowledge,
        mcp=dict(configured=bool(active), server="dft", tools=tools),
        capabilities=capability_rows(tools),
        safety=dict(read_only=not {"dft_flow_build", "dft_flow_prepare", "dft_flow_run"}.intersection(tools),
                    execution_authorized=False, signoff_granted=False),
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


def _pad(text, width):
    used = sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in text)
    return text + " " * max(0, width - used)


def _host_mark(item):
    if not item["configured"]:
        return "未发现"
    return "已配置" if item["enabled"] else "已禁用"


def render(panel):
    hosts = panel["hosts"]
    codex = hosts["codex"]
    location = {"global": "全局", "project": "工程目录"}.get(codex["scope"], "")
    mode = {"example": "合成示例", "project": "工程绑定", "knowledge": "仅离线知识", "flow": "工程盘点与规划",
            "runner": "单计划监督执行", "unknown": "自定义启动，范围待核对"}.get(codex["mode"], "")
    summary = " · ".join(filter(None, (_host_mark(codex), location, mode)))
    tools = panel["mcp"]["tools"]
    lines = [
        "DFT Harness · Host Panel",
        "=" * 28,
        f"接入文件  {'已配置' if panel['connected'] else '未完成接入'}",
        f"宿主会话  {'未验证' if not panel['runtime_verified'] else '已验证'}",
        f"工作目录  {panel['workspace']}",
        "",
        "宿主配置",
        f"  Codex        {summary}",
        "  提问时核对  " + ("已登记，请在 /hooks 核对信任" if codex["auto_check"] else "未登记"),
        f"  Claude Code  {_host_mark(hosts['claude_code'])}",
        f"  Pi           {_host_mark(hosts['pi'])}",
        f"  Skill        {_mark(panel['skill']['installed'])}  tessent-dft-assistant",
        f"  MCP          {_mark(panel['mcp']['configured'])}  {', '.join(codex['servers']) or 'dft'}",
        f"  知识包       {'已验证' if panel['knowledge']['ok'] else '异常'}  revision={panel['knowledge'].get('pack_revision') or '-'}  reviewed={panel['knowledge'].get('reviewed_count', 0)}",
        "",
        "配置中列出的 MCP 工具",
        "  " + (", ".join(tools) if tools else "未列出，请在宿主内用 /mcp 核对"),
    ]
    for item in panel["capabilities"]:
        lines.append(f"  {_pad(item['name'], 10)} {_pad(item['entry'], 34)} {item['detail']}")
    lines.extend([
        "",
        "安全边界",
        ("  仅可请求已绑定的单一计划 · 另需站点与操作员批准 · 不授予签核" if "dft_flow_run" in tools else
         "  DFT Harness MCP 只读 · 不自动执行 EDA · 不自动修改设计 · 不授予签核"
         if panel["safety"]["read_only"] else "  仅可写入预设的新目录 · EDA 执行需独立批准 · 不授予签核"),
        "",
        "下一步",
    ])
    if codex["other_global_mode"] and codex["other_global_mode"] != "knowledge":
        lines.append("  发现全局同名服务。工程配置取决于信任状态，请在 /mcp 中核实实际来源后再引用证据。")
    if codex["mode"] == "unknown":
        lines.append("  请先核对已有 dft 服务的来源与工程范围，使用 /mcp 检查本次会话实际可用的工具。")
    elif codex["enabled"] and codex["mode"] == "example":
        lines.append("  当前为合成案例，不会读取现场工程。请在工程根目录使用 dft setup codex --project。")
    elif not panel["connected"]:
        lines.append("  使用 dft setup codex --global，或在工程根目录使用 dft setup codex --project")
    else:
        lines.append("  在 Codex 中用 /mcp 检查服务，可用 $tessent-dft-assistant 选择 Skill")
        if "dft_lookup" in tools:
            lines.append("  试问「如何排查 C4 时钟负载违规？请引用离线知识卡片。」")
        if "dft_recommend" in tools:
            lines.append("  用 dft_recommend 结合已授权的证据定位下一项检查")
        if "dft_flow_discover" in tools:
            lines.append("  试问「请核对当前工程 rtl.drc 的输入和 scan_en 映射。」")
        if "dft_flow_window" in tools:
            lines.append("  用 dft_flow_window 核对已给定的 X 比较点或 Scan 有效沿，不读取波形文件。")
        if "dft_wave_review" in tools:
            lines.append("  试问「请核对已绑定的波形，指出首个异常、证据缺口和复验结果。」")
        if "dft_flow_job" in tools:
            lines.append("  先用 dft_flow_job 核对计划摘要与站点授权状态。")
    return "\n".join(lines) + "\n"


def panel_document(source, names):
    """Return the visible markdown panel written into a generated host folder."""
    tools = ", ".join(names)
    rows = "\n".join(
        f"| {item['name']} | `{item['entry']}` | {item['detail']} |" for item in capability_rows(names)
    )
    return f"""# DFT Harness · Host Panel

This directory is a DFT Harness connection for Codex, Claude Code and Pi.
The connection source is **{source}**. The configured MCP tools are `{tools}`.

## What is visible to the host

| Capability | Entry point | Purpose |
| --- | --- | --- |
{rows}

## Start here

1. Check the host's live tool list and call `dft_capabilities` if available.
2. Use the `tessent-dft-assistant` Skill and choose a supported tool from the table.
3. Cite only evidence returned for the selected project, stage and inputs.

## Safety boundary

MCP is read-only. It does not execute EDA, edit RTL, modify a run directory or grant signoff.
Execution and repair remain local CLI operations with separate engineer approval.

Run `dft host` in this directory to inspect configuration. Verify the session in your client.
"""


def instruction_document(host, names):
    """Return concise host instructions that are safe to load automatically."""
    tool_list = ", ".join(names)
    return f"""# DFT Harness connection

This workspace contains DFT Harness MCP settings for **{host}**.

- On the first DFT question, check the live tool list and call `dft_capabilities` if available.
- Open `DFT-HARNESS.md` when the user asks what this integration can do. Separate configured and available tools.
- Use the `tessent-dft-assistant` Skill for DFT architecture, Flow, debug and evidence review.
- Use only live tools from this configured list of MCP tools — `{tool_list}`.
- MCP is read-only. Never claim that a plan ran, a repair was applied or signoff was granted without explicit evidence.
- Do not use host shell or file access to bypass the project disclosure boundary.
"""


def command(args):
    panel = inspect(args.path)
    if args.json:
        return panel
    return render(panel)
