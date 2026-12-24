"""Build a reproducible, single-file zipapp from an explicit allowlist."""

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import zipfile
from pathlib import Path


def debug_examples():
    """Synthetic fixtures only. Never copy arbitrary project HDL or evidence."""
    yield from ("DEBUG.md", "PATTERN.md", "XTRACE.md", "REVIEW.md", "requirements.txt")
    for folder in ("reset", "pattern", "xtrace"):
        for name in ("chip.sv", "tb.sv", "disclosure.example.json", "prepare.py"):
            yield folder + "/" + name
    for name in (
        "synthetic.exit",
        "synthetic.log",
        "trace.json",
        "control.json",
        "control.vcd",
        "overlap.json",
        "overlap.vcd",
    ):
        yield "reset/" + name
    for name in ("logic_tb.sv", "select.sv", "select_tb.sv"):
        yield "xtrace/" + name
    for case in ("single", "multi", "masked", "highz", "select"):
        for suffix in (".vcd", ".json"):
            yield "xtrace/" + case + suffix
    for name in ("cross.json", "recheck.json", "scan.sdf"):
        yield "pattern/" + name
    for case in (
        "unknown",
        "multi",
        "wrong",
        "enable",
        "se_x",
        "clock",
        "mainclock",
        "reset",
        "timing",
        "good",
        "replay",
        "min",
        "max",
    ):
        yield "pattern/" + case + ".vcd"
        if case not in ("min", "max"):
            yield "pattern/" + case + ".log"
            yield "pattern/" + case + ".exit"
        if case not in ("replay", "good"):
            yield "pattern/" + case + ".json"


def manual(name):
    """Deployment puts the synthetic labs next to the guide and excludes site archives."""
    content = (base / name).read_text(encoding="utf-8")
    content = content.replace("](integrations/wave-mcp/", "](")
    if name == "QUICKSTART.md":
        content = content.replace("示例在 integrations/wave-mcp/", "示例在 ")
    return content.encode("utf-8")


base = Path(__file__).resolve().parent


def example_manifest():
    """Cover raw fixtures as well as the derived workbench views."""
    files = {"flow.csv", "workbench/projects.json", "workbench/waves.json"}
    for folder in ("examples", "profiles", "integrations/wave-mcp"):
        for item in (base / folder).rglob("*"):
            if item.is_symlink():
                raise SystemExit("example links are not allowed: " + item.name)
            if item.is_file() and item.suffix not in {".md", ".py", ".pyc", ".html", ".txt"}:
                files.add(item.relative_to(base).as_posix())
    for name in sorted(files):
        path = base / name
        if path.resolve(strict=True) != path:
            raise SystemExit("example links are not allowed: " + name)
        yield hashlib.sha256(path.read_bytes()).hexdigest() + "  " + name


def check_examples():
    """Reject mislabeled example inputs before opening the output path."""
    def read(rel):
        path = base / rel
        if path.resolve(strict=True) != path:
            raise SystemExit("example links are not allowed: " + rel)
        return json.loads(path.read_bytes())

    scenes = read("workbench/projects.json")
    expected = ["ssn", "flat", "tam", "chiplet", "stack", "hybrid"]
    if [s["kind"] for s in scenes] != expected or any(
        s.get("origin") != "synthetic" or "archive" in s
        or any(f.get("origin") != "synthetic" for f in s["facts"]) for s in scenes
    ):
        raise SystemExit("workbench examples must be synthetic")
    for file in ("profiles/ssn.json", "examples/flat.json", "examples/tam.json",
                 "examples/chiplet.json", "examples/hybrid.json"):
        if read(file).get("synthetic") is not True:
            raise SystemExit("expected a synthetic example: " + file)
    for file in ("examples/owner/budget.json", "examples/owner/rehearsal.json"):
        if read(file).get("origin") != "exercise":
            raise SystemExit("expected an exercise: " + file)
    for file in debug_examples():
        if file.endswith(".json") and not file.endswith("disclosure.example.json"):
            if read("integrations/wave-mcp/" + file).get("origin") != "synthetic":
                raise SystemExit("expected a synthetic waveform: " + file)

    approved = (base / "examples.sha256").read_text(encoding="utf-8").splitlines()
    if list(example_manifest()) != approved:
        raise SystemExit("unexpected example content, check examples.sha256 before packaging")


def package_files():
    """Only explicitly reviewed Python files are eligible for a distribution."""
    entries = (base / "modules.txt").read_text(encoding="utf-8").splitlines()
    package = base / "dft_agent"
    expected = {str(p.relative_to(base)) for p in package.rglob("*.py")}
    if not entries or entries != sorted(expected):
        diff = sorted(set(entries) ^ expected)
        raise SystemExit("update modules.txt (sorted, unique): " + ", ".join(diff))
    for name in entries:
        item = base / name
        if (
            not re.fullmatch(r"dft_agent/(?:[a-z][a-z0-9_]*/)?[a-z_][a-z0-9_]*\.py", name)
            or item.resolve() != item
            or not item.is_file()
            or item.name.startswith("test_")
        ):
            raise SystemExit("unexpected module: " + name)
    return entries


def check_knowledge_manifest(entries):
    prefix = "skills/tessent-dft-assistant/references/"
    declared = {name[len(prefix):] for name in entries if name.startswith(prefix)}
    ordered = [name[len(prefix):] for name in entries if name.startswith(prefix)]
    root = base / prefix
    actual = {path.relative_to(root).as_posix() for path in root.rglob("*.md")}
    extra = sorted(actual - declared)
    missing = sorted(declared - actual)
    if extra or missing:
        detail = []
        if extra:
            detail.append("unlisted knowledge reference: " + ", ".join(extra))
        if missing:
            detail.append("missing knowledge reference: " + ", ".join(missing))
        raise SystemExit("; ".join(detail))
    root_entries = [name for name in ordered if "/" not in name and name != "index.md"]
    if root_entries != sorted(root_entries):
        raise SystemExit("knowledge root references must be sorted")
    if ordered.index("index.md") != len(root_entries):
        raise SystemExit("knowledge index must follow root references")
    for domain in ("tessent", "methodology", "debug", "handoff"):
        domain_entries = [name for name in ordered if name.startswith(domain + "/")]
        if domain_entries != sorted(domain_entries):
            raise SystemExit("knowledge %s references must be sorted" % domain)


files = package_files() + [
    "HOSTS.md",
    "workbench/functions.json",
    "workbench/projects.json",
    "workbench/waves.json",
    "workbench/index.html",
    "workbench/design.css",
    "workbench/app.js",
    "workbench/diagram.js",
    "workbench/wave.js",
    "workbench/agent.js",
    "examples/tam.json",
    "examples/owner/budget.json",
    "examples/owner/rehearsal.json",
    "OWNER.md",
    "integrations/wave-mcp/c27.py",
    "QUICKSTART.md",
    "flow.csv",
    "profiles/ssn.json",
]
files += [
    "skills/tessent-dft-assistant/" + s
    for s in [
        "SKILL.md",
        "agents/openai.yaml",
        "references/chiplet.md",
        "references/commands.md",
        "references/owner.md",
        "references/single-die.md",
        "references/ssn.md",
        "references/stack.md",
        "references/index.md",
        "references/tessent/commands.md",
        "references/tessent/common-errors.md",
        "references/tessent/shell-basics.md",
        "references/tessent/versions.md",
        "references/methodology/atpg.md",
        "references/methodology/edt.md",
        "references/methodology/ijtag.md",
        "references/methodology/mbist.md",
        "references/methodology/multi-die.md",
        "references/methodology/occ.md",
        "references/methodology/scan.md",
        "references/methodology/ssn.md",
        "references/debug/chain-debug.md",
        "references/debug/coverage.md",
        "references/debug/debug-playbooks.md",
        "references/debug/drc.md",
        "references/debug/first-miscompare.md",
        "references/debug/waveform-x.md",
        "references/handoff/block-delivery.md",
        "references/handoff/eco-recheck.md",
        "references/handoff/signoff-checklist.md",
    ]
]
check_knowledge_manifest(files)
parser = argparse.ArgumentParser()
parser.add_argument("--out", type=Path, required=True, help="new archive file")
parser.add_argument(
    "--engine", type=Path, help="trusted native Linux release, --out becomes a new directory"
)
parser.add_argument(
    "--cli-only", action="store_true", help="Ship only command-line, TUI and native GUI interfaces"
)
args = parser.parse_args()
check_examples()
if args.cli_only:
    files = [name for name in files if not name.endswith((".html", ".js", ".css"))]
project_license = (base.parent / "LICENSE").read_bytes()
out = args.out
if args.engine:
    notices = (base.parent / "THIRD_PARTY_NOTICES.txt").read_bytes()
    engine = args.engine.read_bytes()
    if not engine.startswith(b"\x7fELF") or b"DFT_TEST_CONTROL" in engine:
        parser.error("expected a Linux release binary")
    dest = out
    dest.mkdir(parents=True, mode=0o755)
    out = dest / "dft.pyz"
out.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out, "x") as app:

    def write(name, content):
        app.writestr(zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED)

    write("LICENSE", project_license)
    if args.engine:
        write("paired-engine.sha256", hashlib.sha256(engine).hexdigest())
    write("integrations/__init__.py", "")
    write("integrations/wave-mcp/__init__.py", "")
    write(
        "__main__.py",
        """import sys
if sys.argv[1:] == ["--worker"]:
    from dft_agent.checks.worker import main
    main()
else:
    from dft_agent.cli.main import main
    sys.exit(main())
""",
    )
    for name in files:
        write(name, manual(name) if name == "QUICKSTART.md" else (base / name).read_bytes())
digest = hashlib.sha256(out.read_bytes()).hexdigest()
with out.with_suffix(".pyz.sha256").open("x", encoding="utf-8") as checksum:
    print(f"{digest}  {out.name}", file=checksum)
print(digest, out)

if args.engine:

    def put(name, data, mode=0o644):
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
        path.chmod(mode)

    out.chmod(0o644)
    out.with_suffix(".pyz.sha256").chmod(0o644)
    engine_hash = hashlib.sha256(engine).hexdigest()
    put("LICENSE", project_license)
    put("THIRD_PARTY_NOTICES.txt", notices)
    put("dft", (base.parent / "dft").read_bytes(), 0o755)
    for script in ("common.tcl", "tessent.tcl", "questa.tcl"):
        put("eda/" + script, (base / "eda" / script).read_bytes())
    put("CONSOLE.md", (base / "CONSOLE.md").read_bytes())
    put("FLOW.md", (base / "FLOW.md").read_bytes())
    put("EDA.md", (base / "EDA.md").read_bytes())
    for item in ("DroidSansFallbackFull.ttf", "LICENSE-APACHE", "NOTICE", "console-fonts.conf"):
        put("fonts/" + item, (base / "fonts" / item).read_bytes())
    put("dft-supervisor", engine, 0o755)
    put("dft-supervisor.sha256", f"{engine_hash}  dft-supervisor\n".encode())
    for name in (
        "QUICKSTART.md",
        "VALIDATION.md",
        "README.md",
        "HOSTS.md",
        "examples/flat.json",
        "examples/chiplet.json",
        "examples/chiplet-netlist.csv",
        "examples/hybrid.json",
        "examples/tam.json",
        "OWNER.md",
        "examples/owner/budget.json",
        "examples/owner/rehearsal.json",
    ):
        put(name, manual(name) if name.endswith(".md") else (base / name).read_bytes())
    for name in files:
        if name.startswith("skills/"):
            put(name, (base / name).read_bytes())
    for name in debug_examples():
        put(name, (base / "integrations/wave-mcp" / name).read_bytes())
    put("requirements-py310.txt", (base / "integrations/wave-mcp/requirements-py310.txt").read_bytes())
    if not args.cli_only:
        page = dest / "workbench.html"
        subprocess.run(
            [sys.executable, "-I", "-B", out, "workbench", "--out", page],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        page.chmod(0o644)
    version = dict(
        schema=1,
        rule_version=1,
        platform="Linux",
        machine=platform.machine(),
        python_min="3.9",
        checker_sha256=digest,
        engine_sha256=engine_hash,
        example_origin="synthetic",
    )
    put("versions.json", (json.dumps(version, sort_keys=True, indent=2) + "\n").encode())
    sums = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(dest)}\n"
        for p in sorted(dest.rglob("*"))
        if p.is_file()
    )
    put("SHA256SUMS", sums.encode())
