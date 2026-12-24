"""The explicit handoff to the paired Rust job supervisor."""

import os

from dft_agent.runs.qualification import installed_engine


def engine_path():
    engine = installed_engine()
    from dft_agent.core.resources import ASSETS

    if (ASSETS / "paired-engine.sha256").exists():
        from dft_agent.runs.qualification import pair

        pair(engine)
    return engine


def execute(args):
    engine = engine_path()
    cmd = [str(engine), args.action]
    if args.action in ("approve", "run"):
        cmd.extend(["--plan", str(args.plan)])
    if args.action == "run" and args.plan_sha256 is not None:
        cmd.extend(["--plan-sha256", args.plan_sha256])
    if getattr(args, "directory", None):
        cmd.append(str(args.directory))
    if args.action == "trial":
        cmd.extend(["--candidate", str(args.candidate)])
    os.execv(engine, cmd)
