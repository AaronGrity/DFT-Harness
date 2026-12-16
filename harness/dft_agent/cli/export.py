"""Produce an entirely offline DFT application or its limited, local data snapshot."""

import base64
import hashlib
import json
import os
from html import escape
from pathlib import Path

from dft_agent.cli.project import arguments
from dft_agent.core.errors import require
from dft_agent.core.records import parse
from dft_agent.core.resources import ASSETS, project_license
from dft_agent.inspection.navigator import COMMANDS, SCOPE_SYNTAX, catalog, recommend
from dft_agent.inspection.scene import SCHEMA, project_scene


def _read(name):
    return (ASSETS / "workbench" / name).read_text(encoding="utf-8")


def render(scenes, examples):
    data = dict(
        schema=SCHEMA,
        source="examples" if examples else "project",
        projects=scenes,
        primary=[recommend(s, "")["primary"] for s in scenes],
        catalog=catalog(),
        commands=COMMANDS,
        scopeSyntax=SCOPE_SYNTAX,
        waves=parse(_read("waves.json")) if examples else None,
    )
    payload = json.dumps(data, sort_keys=False, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    script = (
        "(()=>{\n'use strict';\n"
        + "\n".join(_read(n) for n in ("app.js", "diagram.js", "wave.js", "agent.js"))
        + "\nstart();\n})();"
    )
    code_hash = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode("ascii")
    # Substitute data last. A data string cannot introduce another template directive.
    return (
        _read("index.html")
        .replace("@@HASH@@", code_hash)
        .replace("@@CSS@@", _read("design.css"))
        .replace("@@APP@@", script)
        .replace("@@LICENSE@@", escape(project_license(), quote=False))
        .replace("@@DATA@@", payload)
    )


def register(sub):
    cmd = sub.add_parser(
        "workbench", help="Open the local TUI or export a project snapshot with --out"
    )
    arguments(cmd)
    cmd.add_argument("--out", type=Path, required=True, help="new file only")
    cmd.add_argument("--format", choices=("html", "json"), default="html")


def run(args):
    scene = project_scene(args.project, args.root, args.run_dir, args.log, args.bundle)
    examples = scene is None
    scenes = parse(_read("projects.json")) if examples else [scene]
    if args.format == "html":
        require((ASSETS / "workbench" / "index.html").is_file(),
                "this build has CLI, TUI and native GUI only, use --format json for snapshots")
        content = render(scenes, examples)
    else:
        content = (
            json.dumps(
                dict(schema=SCHEMA, source="examples" if examples else "project", projects=scenes),
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            )
            + "\n"
        )
    raw = content.encode("utf-8")
    require(len(raw) <= 8 * 1024 * 1024, "snapshot too large, narrow the profile to a reviewable block")
    with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(raw)
    return dict(
        schema=1,
        projects=len(scenes),
        source="examples" if examples else "project",
        format=args.format,
        bytes=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        execution_authorized=False,
        signoff_granted=False,
    )
