"""Build explicit advisory requests, including historical and benchmark contexts."""

import json

from dft_agent.advice import disclosure as policy
from dft_agent.project.profiles import profile
from dft_agent.runs.history import run_project



def debug_session(result, args):
    """Preview or send a unified debug question through the existing disclosure gate."""
    from dft_agent.advice.advisor import advise, debug_pack

    if args.send and not args.disclosure:
        raise ValueError("debug --send requires --disclosure")
    rules = policy.bind(args.disclosure, args.project_id) if args.disclosure else None
    return advise(debug_pack(args.question, result["debug_session"]), args.send, rules,
                  args.preview_sha256)


def command(args):
    action = args.action
    if action == "benchmark":
        if args.rule_results is not None:
            from dft_agent.advice.benchmark import evaluate_rules
            from dft_agent.core.errors import require

            other = (args.preview_sha256, args.disclosure, args.cases, args.answers, args.ratings)
            require(not args.send and all(value is None for value in other), "规则评测仅允许本地评分")
            return evaluate_rules(args.rule_results)

        from dft_agent.advice.benchmark import benchmark, evaluate

        if args.cases or args.answers or args.ratings:
            return evaluate(args)

        rules = policy.bind(args.disclosure, "benchmark") if args.disclosure else None
        return benchmark(args.send, rules, args.preview_sha256)
    if action == "ask" and args.run_dir:
        from dft_agent.runs.history import read_run

        if args.log or args.docs:
            raise ValueError("historical preview uses the run alone")
        verified = read_run(args.run_dir, args.project)
        rules = None
        if args.disclosure:
            rules = policy.bind(args.disclosure, run_project(args.run_dir, verified))
        from dft_agent.advice.advisor import advise, pack

        return advise(
            pack(args.question, stage=args.stage, verified=verified), args.send, rules, args.preview_sha256
        )
    if action == "suggest":
        from dft_agent.advice.advisor import consultation
        from dft_agent.advice.reference import scoped
        from dft_agent.diagnostics import debug_case

        _, data = profile(args.project, args.root)
        scope = dict(
            schema=1,
            project_id=data["name"],
            release=args.release,
            object=args.object,
            assembly=args.assembly,
        )
        if args.debug_case and args.docs:
            raise ValueError("choose --debug-case or --docs")
        if not args.debug_case and not args.docs:
            raise ValueError("suggest requires --docs or --debug-case")
        if args.debug_case:
            case, _ = debug_case.load(args.debug_case)
            debug_case.verify_links(case)
            if case["project_id"] != data["name"]:
                raise ValueError("debug case project does not match profile")
            session = case["session"]
            facts = [{
                "schema": 1,
                "origin": "debug_case",
                "source": case["source"]["log"],
                "text": json.dumps({
                    "case_id": case["case_id"],
                    "evidence": session["evidence"],
                    "investigation": session.get("investigation"),
                    "decision": session.get("decision"),
                    "next_actions": session.get("next_actions", []),
                }, ensure_ascii=False, sort_keys=True),
            }]
        else:
            facts = scoped(args.question, scope, args.docs)
        rules = policy.bind(args.disclosure, data["name"]) if args.disclosure else None
        return consultation(
            args.question,
            args.task,
            facts,
            args.send,
            rules,
            args.preview_sha256,
        )
    if action == "ask":
        if (args.root or args.stage) and not args.project:
            raise ValueError("select --project when using --root or --stage")
        if args.docs and not args.include_docs:
            raise ValueError("use lookup for local search or --include-docs to add excerpts to the prompt")
        project = profile(args.project, args.root) if args.project else None
        project_id = project[1]["name"] if project else "local"
        rules = policy.bind(args.disclosure, project_id) if args.disclosure else None
        from dft_agent.advice.advisor import advise, pack

        return advise(
            pack(args.question, project, args.stage, args.log, args.docs),
            args.send,
            rules,
            args.preview_sha256,
        )
    raise ValueError("unsupported advisory command")
