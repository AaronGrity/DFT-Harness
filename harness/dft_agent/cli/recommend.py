"""Select a check and return either the structured or text result."""

from dft_agent.inspection.navigator import explain, recommend


def register(sub):
    r = sub.add_parser("recommend", help="Select a DFT check by goal, symptom or available evidence")
    r.add_argument("question", nargs="?", default="")
    r.add_argument("--format", choices=("json", "text"), default="json")
    from dft_agent.cli.project import arguments

    arguments(r)


def run(args):
    from dft_agent.inspection.scene import project_scene

    scene = project_scene(args.project, args.root, args.run_dir, args.log, args.bundle)
    result = recommend(scene, args.question)
    return explain(result) if args.format == "text" else result
