"""CLI presentation for immutable Debug Case manifests."""

from dft_agent.diagnostics import debug_case


def command(args):
    if args.operation == "show":
        case, stamp = debug_case.load(args.case)
        debug_case.verify_links(case)
        return debug_case.summary(case, stamp)
    if args.operation == "link":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        result = debug_case.link(args.case, args.kind, args.file, args.out)
        return debug_case.summary(result["case"], result["sha256"])
    raise ValueError("unsupported case command")
