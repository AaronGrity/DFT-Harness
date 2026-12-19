"""Explicitly create a project draft or save one requested plan."""

import json
import os
from pathlib import Path

from dft_agent.flow.planning import plan_view
from dft_agent.project.profiles import ID


def initialize(args):
    """Create a non-executable schema 2 starting point, with no inferred design facts."""
    from dft_agent.core.errors import require

    for value in (args.top, args.name, args.version):
        if value is not None:
            require(bool(ID.fullmatch(value)), "expected a simple identifier, e.g. soc_top or rev_2")
    base = Path.cwd().resolve()
    out = args.out
    definition = dict(id=args.top)
    if args.version:
        definition["version"] = args.version
    draft = dict(
        schema=2,
        name=args.name or args.top,
        root="." if out.parent.resolve() == base else str(base),
        top=args.top,
        input=args.input,
        manufacture=args.manufacture,
        definitions=[definition],
        instances=[dict(path=args.top, definition=args.top)],
        capabilities=[],
        paths=[],
        sources=[],
        scripts=[],
        intent=dict(schema=1, goals=[]),
    )
    plan = plan_view(base, draft)
    raw = json.dumps(draft, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with os.fdopen(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(raw.encode("utf-8"))
    return dict(
        project=draft["name"],
        profile=str(out),
        missing=[v["field"] for v in plan["missing_inputs"]],
        executable=False,
        signoff_granted=False,
        next_check="按设计版本补齐实例、测试目标、访问路径和独立观测，用 dft plan -p 复核。",
    )


def plan_command(base, data, args):
    result = plan_view(base, data, args.stage, intent_file=args.intent)
    if args.debug_case:
        from dft_agent.diagnostics import debug_case

        case, stamp = debug_case.load(args.debug_case)
        debug_case.verify_links(case)
        debug_case.require_link(case, "advice")
        result["debug_case_sha256"] = stamp
    if any(v is not None for v in (args.baseline, args.policy, args.run_id)):
        from dft_agent.checks import freeze

        if not all((args.out, args.baseline, args.policy, args.run_id)):
            raise ValueError("freeze requires --out --baseline --policy --run-id")
        result["run_id"] = args.run_id
        raw = freeze.encode(result, freeze.load(args.baseline), freeze.load(args.policy))
        with args.out.open("xb") as out:
            out.write(raw)
        return json.loads(raw)
    if args.out:
        with args.out.open("x", encoding="utf-8") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
            out.write("\n")
    return result


def arguments(cmd):
    cmd.add_argument("-p", "--project", help="ssn, stack or a profile JSON")
    cmd.add_argument("--root", type=Path)
    cmd.add_argument("--run-dir", type=Path)
    cmd.add_argument("--log", type=Path)
    cmd.add_argument("--bundle", type=Path)


def command(args):
    from dft_agent.project.engineering import draft
    from dft_agent.project.profiles import profile

    action = args.action
    base, data = profile(args.project, args.root)
    if action == "plan":
        return plan_command(base, data, args)
    if action == "review":
        from dft_agent.flow.planning import review_view

        return review_view(base, data)
    if action == "draft":
        if data.get("flow_draft"):
            from dft_agent.flow.draft import preview

            if args.period_ns is not None or args.drc_only or args.report_rule:
                raise ValueError("update the design and rebuild this draft using flow build")
            return preview(base, data, args.stage)
        return draft(base, data, args.stage, args.drc_only, args.period_ns, args.report_rule)
    raise ValueError("unsupported project command")
