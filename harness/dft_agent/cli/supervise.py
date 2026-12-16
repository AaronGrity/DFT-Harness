"""The explicit handoff to the paired Rust job supervisor."""

import os

from dft_agent.runs.qualification import installed_engine


def execute(args):
    engine = installed_engine()
    from dft_agent.core.resources import ASSETS

    if (ASSETS / "paired-engine.sha256").exists():
        from dft_agent.runs.qualification import pair

        pair(engine)
    cmd = [str(engine), args.action]
    if args.action in ("approve", "run"):
        cmd.extend(["--plan", str(args.plan)])
    if getattr(args, "directory", None):
        cmd.append(str(args.directory))
    if args.action == "trial":
        cmd.extend(["--candidate", str(args.candidate)])
    os.execv(engine, cmd)
