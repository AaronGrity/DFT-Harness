"""Build explicit advisory requests, including historical and benchmark contexts."""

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

        _, data = profile(args.project, args.root)
        scope = dict(
            schema=1,
            project_id=data["name"],
            release=args.release,
            object=args.object,
            assembly=args.assembly,
        )
        rules = policy.bind(args.disclosure, data["name"]) if args.disclosure else None
        return consultation(
            args.question,
            args.task,
            scoped(args.question, scope, args.docs),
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
