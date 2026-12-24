"""One binding and validation path for local queries, host preflight and stdio."""

from dft_agent.advice import disclosure as policy
from dft_agent.mcp import tools as queries
from dft_agent.project.profiles import profile


def dispatch(args, *, inspect_tools=False):
    action = args.action
    if action not in ("mcp", "query") or (inspect_tools and (action != "mcp" or not args.strict_tools)):
        raise ValueError("invalid MCP startup")
    base, data = profile(args.project, args.root)
    snapshot = x_view = pattern_view = wave_view = None
    strict = action == "mcp" and args.strict_tools
    if strict:
        from dft_agent.inspection.scene import from_profile
        from dft_agent.mcp import hosts as host_setup

        host_rules = host_setup.scoped_rules(args.disclosure, data["name"], args.policy_sha256, args)
        from_profile(base, data, args.project, args.run_dir, args.log, args.delivery)
    elif action == "mcp" and (args.policy_sha256 or args.context_sha256):
        raise PermissionError("digest requires strict tools")
    if not args.pattern_case and not args.wave_case and (
        args.reference or (args.sdf and not args.x_case) or args.recheck or args.recheck_log
    ):
        raise ValueError("pattern options require --pattern-case")
    if args.wave_case:
        from dft_agent.wave.experiment import public_view, review

        if (args.case or args.x_case or args.pattern_case or args.sdf or args.reference
                or args.recheck_log or not args.disclosure or not args.wave or not args.netlist):
            raise ValueError("incomplete or mixed wave review")
        grant = host_rules if strict else policy.bind(args.disclosure, data["name"])
        policy.authorize_tool(grant, data["name"], "dft_wave_review")
        wave_view = public_view(review(args, args.wave_case, project_id=data["name"]))
    elif args.pattern_case:
        from dft_agent.wave.pattern_trace import diagnose, public_view

        if (
            args.case
            or args.x_case
            or not args.disclosure
            or not args.log
            or not args.netlist
            or not args.wave
        ):
            raise ValueError("incomplete or mixed pattern investigation")
        grant = policy.bind(args.disclosure, data["name"])
        if "dft_diagnose_mismatch" not in policy.permitted_tools(grant):
            raise PermissionError("pattern diagnosis not authorized")
        log = queries.facts("dft_debug", {}, dict(log=args.log))
        pattern_view = public_view(diagnose(args, args.pattern_case, log, project_id=data["name"]))
        snapshot = dict(log=log, investigation=None)
    elif args.x_case:
        from dft_agent.wave.xtrace import inspect_x, public_view

        if args.case or not args.disclosure or not args.netlist or not args.wave:
            raise ValueError("incomplete or mixed investigations")
        grant = policy.bind(args.disclosure, data["name"])
        if "dft_trace_x" not in policy.permitted_tools(grant):
            raise PermissionError("X trace not authorized")
        result = inspect_x(args, args.x_case, project_id=data["name"])
        if result.get("project_id") != data["name"]:
            raise ValueError("unbound X investigation")
        x_view = public_view(result)
    elif args.case or args.netlist or args.library or args.wave:
        from dft_agent.wave.c27_trace import investigate

        if not args.log or not args.disclosure:
            raise ValueError("case requires an authorized log")
        log = queries.facts("dft_debug", {}, dict(log=args.log))
        case = investigate(args, log, project_id=data["name"])
        if case.get("project_id") != data["name"]:
            raise ValueError("unbound investigation")
        snapshot = dict(log=log, investigation=case)
    if action == "mcp":
        from dft_agent.mcp.stdio import serve

        rules = (
            host_rules
            if strict
            else (policy.bind(args.disclosure, data["name"]) if args.disclosure else None)
        )
        return serve(
            base,
            data,
            args.docs,
            args.log,
            rules=rules,
            run_dir=args.run_dir,
            profile=args.project,
            snapshot=snapshot,
            x_view=x_view,
            wave_view=wave_view,
            pattern_view=pattern_view,
            delivery=args.delivery,
            strict=strict,
            inspect_tools=inspect_tools,
        )
    if action == "query":
        arg = (
            "finding_id"
            if args.tool in queries.FINDING_TOOLS
            else "stage"
            if args.tool == "dft_stage"
            else "query"
        )
        params = {} if args.value is None else {arg: args.value}
        return queries.query(
            args.tool,
            params,
            dict(
                base=base,
                data=data,
                docs=args.docs,
                log=args.log,
                run_dir=args.run_dir,
                profile=args.project,
                snapshot=snapshot,
                x_view=x_view,
                wave_view=wave_view,
                pattern_view=pattern_view,
                delivery=args.delivery,
                rules=policy.bind(args.disclosure, data["name"]),
            ),
        )
