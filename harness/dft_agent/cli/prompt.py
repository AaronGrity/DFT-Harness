"""Read-only input adapters for Codex, Claude Code and Pi. No conversation storage."""

import json
import re
import shlex
import sys
from pathlib import Path

from dft_agent.advice.flow_assist import blocked, decision_fields, guidance, route
from dft_agent.cli import flow_service
from dft_agent.core import resources
from dft_agent.core.errors import require
from dft_agent.core.records import parse

LIMIT = 256 * 1024
EVENT = "UserPromptSubmit"


def _command(registered, stage, unit):
    require(registered[:2] == ["flow", "serve"], "需要受控的工程服务参数")
    # The optional sample calculator is a server capability, never a prompt action.
    options = registered[2:-1] if registered[-1] == "--window-checks" else registered[2:]
    argv = ["flow", "assist", "--hook", *options]
    for key, value in (("--stage", stage), ("--unit", unit)):
        if value is not None:
            require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", value), "请核对自动检查范围")
            argv.extend([key, value])
    python, command = resources.invocation(argv)
    return [python, *command]


def codex_hook(registered, stage, unit):
    cmd = shlex.join(_command(registered, stage, unit))
    return (
        "\n[[hooks.UserPromptSubmit]]\n[[hooks.UserPromptSubmit.hooks]]\n"
        'type = "command"\ncommand = ' + json.dumps(cmd, ensure_ascii=False) + "\ntimeout = 20\n"
    )


def _export(args):
    root = args.root.resolve(strict=True)
    require(root.is_dir() and root.parent != root, "请指定单个工程目录")
    require(not (args.spec_sha256 or args.method_sha256 or args.bindings_sha256),
            "输出接入配置时直接固定选定文件的摘要，不能覆盖已有摘要")
    argv, _ = flow_service.registration(
        root, args.spec, args.out, args.job_out, args.method_card, args.bindings,
        require_review=args.require_review, expert_review=args.expert_review, expert_sha256=args.expert_sha256,
    )
    command = _command(argv, args.stage, args.unit)
    if args.emit_hook == "claude":
        hook = dict(type="command", command=shlex.join(command), timeout=20)
        return dict(hooks={EVENT: [dict(hooks=[hook])]})
    # Pi loads this plain ECMAScript module as a .ts extension. No shell or prompt in argv.
    return """import { spawnSync } from "node:child_process"
const [program, ...args] = """ + json.dumps(command) + """
export default function (pi) {
  pi.on("before_agent_start", (event, ctx) => {
    if (typeof event.prompt !== "string") return
    const input = JSON.stringify({hook_event_name:"UserPromptSubmit", cwd:ctx.cwd, prompt:event.prompt})
    const run = spawnSync(program, args, {input, cwd:ctx.cwd, encoding:"utf8", timeout:20000})
    if (run.status !== 0) {
      ctx.ui?.notify("DFT Harness check unavailable", "warning")
      return
    }
    if (!run.stdout.trim()) return
    const content = JSON.parse(run.stdout).hookSpecificOutput?.additionalContext
    if (content) return {message:{customType:"dft-check", content, display:true}}
  })
}
"""


def _event(root):
    raw = sys.stdin.buffer.read(LIMIT + 1)
    if len(raw) > LIMIT:
        return None
    try:
        event = parse(raw.decode("utf-8"))
        if (not isinstance(event, dict) or event.get("hook_event_name") != EVENT
                or not isinstance(event.get("prompt"), str) or not isinstance(event.get("cwd"), str)):
            return None
        # Never use a path in the event as the root. A copied hook must stay inert.
        if not root.is_absolute() or Path(event["cwd"]) != root or Path.cwd() != root:
            return None
        return event["prompt"]
    except (ValueError, OSError, RecursionError):
        return None


def _hook(result):
    if result["kind"] == "unrelated":
        return ""
    message = result["summary"]
    lines = [message]
    if result["kind"] == "guidance":
        note = "本轮仅给方法，不调用工程工具，不引用已有工程端口或证据。需要工程结论请先明确本轮授权和范围。"
    elif result["kind"] == "blocked":
        note = "核验失败，先停止并核对证据。不得沿用以往的推荐。"
    else:
        lines.append(json.dumps(decision_fields(result), ensure_ascii=False, separators=(",", ":")))
        note = ("先逐字保留上面的作业状态。selected_findings 仅评价已选端口，choices 单列唯一推荐，两者须分别报告。"
                "保留限制和缺件。单项支持不代表作业就绪。序号从 1 开始，同组内有效。"
                "如需改选、生成或准备，先用 dft_flow_plan 核对同一范围，不能据此执行。")
    context = "\n".join([*lines, *result["next"], note])
    return dict(systemMessage=message, hookSpecificOutput=dict(hookEventName=EVENT, additionalContext=context))


def assist(args):
    if args.emit_hook:
        return _export(args)
    question = _event(args.root) if args.hook else args.question
    if question is None:
        return ""
    require(len(question) <= LIMIT, "问题过长")
    result = route(question, args.stage)
    if result["kind"] == "plan":
        try:
            require(not args.hook or (
                (args.spec is None or args.spec_sha256)
                and len(args.method_card) == len(args.method_sha256)
                and (args.bindings is None or args.bindings_sha256)), "自动检查需要固定输入")
            answer = flow_service.preflight(args)
            answer["topics"] = result["topics"]
            answer["next"] = guidance(answer)
            result = answer
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            result = blocked()
    return _hook(result) if args.hook else result
