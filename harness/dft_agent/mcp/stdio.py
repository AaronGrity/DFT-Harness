"""Stdio transport and read-only MCP servers. Optional authoring services live in cli."""

import json
import sys

from dft_agent.advice import disclosure as policy
from dft_agent.mcp import tools as queries

PROTOCOL = "2025-06-18"


def tool(name, description, arg=None, *, read_only=True, open_world=False):
    schema = dict(type="object", properties={}, additionalProperties=False)
    if arg:
        schema["properties"][arg] = dict(type="string", minLength=1, maxLength=600)
        schema["required"] = [arg]
    return dict(
        name=name,
        description=description,
        inputSchema=schema,
        annotations=dict(readOnlyHint=read_only, destructiveHint=False, openWorldHint=open_world),
    )


def _visible_tools(tools, current):
    """Keep the static catalog visible only while a real tool is authorized."""
    if current is None:
        return list(tools)
    if not any(name != "dft_capabilities" for name in current):
        return []
    return [t for t in tools if t["name"] == "dft_capabilities" or t["name"] in current]


def _knowledge_specs():
    return [
        tool("dft_capabilities", "Show the DFT Harness capability catalog and safety boundary."),
        tool("dft_lookup", "Search reviewed offline DFT knowledge when a question is version-sensitive, concerns Tessent Shell semantics, DRC/C4, waveform X, first miscompare, ATPG/coverage, MBIST, IJTAG/SSN, multi-die, or handoff/signoff. Return bounded citations and excerpts. A missing hit is a knowledge gap, not evidence.", "query"),
    ]


def serve_knowledge():
    """Serve static guidance in any working directory without constructing a project."""
    return session(
        _knowledge_specs(), queries.knowledge_query,
        instructions=(
            "For DFT or Tessent questions, use dft_lookup for reviewed offline guidance. "
            "Cite card IDs and versions. This server cannot read projects or run EDA. "
            "Only separately authorized project tools can supply project evidence. "
            "Never treat guidance or a missing result as signoff."
        ),
    )


def serve(base, data, docs=None, log=None, stdin=None, stdout=None, rules=None,
          run_dir=None, profile=None, snapshot=None, x_view=None, pattern_view=None, delivery=None,
          strict=False, inspect_tools=False, wave_view=None):
    tools = _knowledge_specs() + [
        tool("dft_plan", "List DFT stage IDs, tools and prerequisites in this project."),
        tool("dft_stage", "Inspect one stage and its dependency order without running it.", "stage"),
        tool("dft_review", "Review clocks, links, SSN widths, TSDB handoffs and DRC exceptions."),
    ]
    if "dft_recommend" in policy.permitted_tools(rules):
        tools.append(tool("dft_recommend","Choose a DFT investigation from the goal and bound evidence. Read only.","query"))
    if log:
        tools.append(
            tool("dft_debug", "Summarize the startup-selected EDA log, including failure line numbers.")
        )
        allowed = policy.permitted_tools(rules)
        for name, description in queries.FINDING_TOOLS.items():
            if name not in allowed or (name != "dft_explain_rule" and not (snapshot and snapshot["investigation"])):
                continue
            if name == "dft_inspect_window" and "window" not in snapshot["investigation"]:
                continue
            tools.append(tool(name, description, "finding_id"))

    if pattern_view is not None and "dft_diagnose_mismatch" in policy.permitted_tools(rules):
        tools.append(tool("dft_diagnose_mismatch", "Inspect the bound compare failure and candidate causes. Cite local evidence IDs and keep the case open."))
    if delivery and "dft_delivery" in policy.permitted_tools(rules):
        tools.append(tool("dft_delivery", "Read scoped block readiness and receiving gaps. No personnel data or approval."))
    if x_view is not None and "dft_trace_x" in policy.permitted_tools(rules):
        tools.append(tool("dft_trace_x", "Inspect the bound first X episode. Candidates are observations, never proof of a root cause."))
    if wave_view is not None and "dft_wave_review" in policy.permitted_tools(rules):
        tools.append(tool("dft_wave_review", "Use for the registered X or scan window, repair guidance and waveform recheck. Report gaps. A matching window leaves root cause and signoff open."))
    if strict:
        allowed = policy.permitted_tools(rules)
        tools = [t for t in tools if t["name"] == "dft_capabilities" or t["name"] in allowed]
        if not any(t["name"] != "dft_capabilities" for t in tools):
            raise PermissionError("no authorized tools")
    if inspect_tools:
        return [t["name"] for t in tools]
    bound = dict(base=base, data=data, docs=docs, log=log, rules=rules,
                 run_dir=run_dir, profile=profile, snapshot=snapshot, x_view=x_view, pattern_view=pattern_view,
                 delivery=delivery, wave_view=wave_view)
    def query(name, args):
        if name == "dft_capabilities":
            current = policy.permitted_tools(rules) if strict else None
            visible = _visible_tools(tools, current)
            return queries.capabilities([entry["name"] for entry in visible])
        return queries.query(name, args, bound)

    return session(tools, query, stdin, stdout, rules, strict)


def _valid(spec, args):
    if not spec or not isinstance(args, dict):
        return False
    schema = spec["inputSchema"]
    fields = schema["properties"]
    return (set(schema.get("required", [])) <= args.keys() <= fields.keys()
            and all(isinstance(v, str) and 0 < len(v) <= 600 and v in fields[k].get("enum", [v])
                    for k, v in args.items()))


def session(tools, query, stdin=None, stdout=None, rules=None, strict=False, instructions=None):
    ready = initialized = False
    for line in stdin or sys.stdin:
        reply = dict(jsonrpc="2.0", id=None)
        try:
            msg = json.loads(line)
            if (
                not isinstance(msg, dict)
                or msg.get("jsonrpc") != "2.0"
                or not isinstance(msg.get("method"), str)
            ):
                raise ValueError("invalid request")
            method = msg["method"]
            if "id" not in msg:
                if initialized and method == "notifications/initialized":
                    ready = True
                continue
            if type(msg["id"]) not in (int, str):
                raise ValueError("invalid id")
            reply["id"] = msg["id"]
            params = msg.get("params", {})
            if not isinstance(params, dict):
                reply["error"] = dict(code=-32602, message="invalid params")
            elif method == "initialize":
                initialized = True
                reply["result"] = dict(
                    protocolVersion=PROTOCOL,
                    capabilities={"tools": {"listChanged": False}},
                    serverInfo=dict(name="tessent-dft-local", version="1.0"),
                )
                if instructions:
                    reply["result"]["instructions"] = instructions
            elif method == "ping":
                reply["result"] = {}
            elif not ready:
                reply["error"] = dict(code=-32002, message="not initialized")
            elif method == "tools/list":
                current = policy.permitted_tools(rules) if strict else None
                reply["result"] = dict(tools=_visible_tools(tools, current))
            elif method == "tools/call":
                name, args = params.get("name"), params.get("arguments", {})
                spec = next((t for t in tools if t["name"] == name), None)
                if not _valid(spec, args):
                    reply["error"] = dict(code=-32602, message="invalid tool or arguments")
                else:
                    try:
                        content = json.dumps(query(name, args), ensure_ascii=False)
                        error = False
                    except Exception:
                        content, error = "Tool failed. Check stage or local inputs.", True
                    reply["result"] = dict(content=[dict(type="text", text=content)], isError=error)
            else:
                reply["error"] = dict(code=-32601, message="method not found")
        except json.JSONDecodeError:
            reply["error"] = dict(code=-32700, message="parse error")
        except (ValueError, RecursionError):
            reply["error"] = dict(code=-32600, message="invalid request")
        print(json.dumps(reply), file=stdout or sys.stdout, flush=True)
