"""Recreate all the workbench traces from synthetic installation fixtures.

Run with the optional Python 3.10 或 3.11 environment, a trusted VCD2FST_BIN, and a
fresh output path. No EDA, model or user-selected design files are used.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

VIEWER = Path(__file__).resolve().parents[1] / "integrations/wave-mcp/viewer/render.py"
BASE = [sys.executable, "-I", "-B", "dft.pyz"]


def run(deploy, out):
    if not __debug__:
        raise SystemExit("Enable result checks by running without -O")
    out.mkdir(mode=0o700)
    results = out / "results"
    results.mkdir()
    assert deploy.is_dir()
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=deploy, check=True, capture_output=True)
    for key in ["pattern", "xtrace", "reset"]:
        shutil.copytree(deploy / key, out / key)

    def emit(name, *args):
        data = json.loads(
            subprocess.check_output([*BASE, *args, "--backend", "both"], cwd=deploy, timeout=90)
        )
        if "investigation" in data:
            assert data["investigation"]["window"]["readers_agree"] is True
        else:
            assert data["readers_agree"] is True
        (results / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(name, "dual readers agree", flush=True)

    for case in ("overlap", "control"):
        emit(
            case + "-result",
            "debug",
            "reset/synthetic.log",
            "--netlist",
            "reset/chip.sv",
            "--case",
            f"reset/{case}.json",
            "--wave",
            f"reset/{case}.vcd",
        )
    for case in ("single", "multi", "masked", "highz", "select"):
        rtl = "select" if case == "select" else "chip"
        emit(
            "x-" + case,
            "trace-x",
            "--case",
            f"xtrace/{case}.json",
            "--wave",
            f"xtrace/{case}.vcd",
            "--netlist",
            f"xtrace/{rtl}.sv",
        )
    emit(
        "x-cross",
        "trace-x",
        "--case",
        "pattern/cross.json",
        "--wave",
        "pattern/unknown.vcd",
        "--netlist",
        "pattern/chip.sv",
        "--sdf",
        "pattern/scan.sdf",
    )
    for case in (
        "unknown",
        "multi",
        "wrong",
        "enable",
        "se_x",
        "reset",
        "clock",
        "mainclock",
        "timing",
        "min",
        "max",
        "recheck",
    ):
        log = "unknown" if case in ("min", "max", "recheck") else case
        wave = "unknown" if case == "recheck" else case
        flags = [] if case in ("min", "max") else ["--reference", "pattern/good.vcd"]
        if case == "recheck":
            flags += ["--recheck", "pattern/replay.vcd", "--recheck-log", "pattern/replay.log"]
        emit(
            "pattern-" + case,
            "diagnose-pattern",
            f"pattern/{log}.log",
            "--case",
            f"pattern/{case}.json",
            "--wave",
            f"pattern/{wave}.vcd",
            "--netlist",
            "pattern/chip.sv",
            "--sdf",
            "pattern/scan.sdf",
            *flags,
        )
    compiled = out / "waves.json"
    subprocess.run([sys.executable, "-I", "-B", VIEWER, out, "--json", compiled], check=True)
    with zipfile.ZipFile(deploy / "dft.pyz") as app:
        assert json.loads(app.read("workbench/waves.json")) == json.loads(compiled.read_bytes())
    assert len(list(results.iterdir())) == 20
    verify_tools(deploy, out)
    print("All 20 scenarios match the packaged wave viewer. Three independent MCP tools verified.")


def verify_tools(deploy, out):
    """Test permitted projections from the installed stdio tool across all three backends."""
    for name, tool, flags in (
        (
            "reset",
            "dft_inspect_window",
            [
                "--log",
                "reset/synthetic.log",
                "--case",
                "reset/overlap.json",
                "--wave",
                "reset/overlap.vcd",
                "--netlist",
                "reset/chip.sv",
            ],
        ),
        (
            "xtrace",
            "dft_trace_x",
            ["--x-case", "xtrace/single.json", "--netlist", "xtrace/chip.sv", "--wave", "xtrace/single.vcd"],
        ),
        (
            "pattern",
            "dft_diagnose_mismatch",
            [
                "--log",
                "pattern/clock.log",
                "--pattern-case",
                "pattern/clock.json",
                "--netlist",
                "pattern/chip.sv",
                "--wave",
                "pattern/clock.vcd",
                "--sdf",
                "pattern/scan.sdf",
                "--reference",
                "pattern/good.vcd",
            ],
        ),
    ):
        disclosure = json.loads((deploy / name / "disclosure.example.json").read_text())
        assert disclosure["project_id"] == "flat"
        disclosure["expires_at"] = int(time.time()) + 600
        case = out / (name + "-only.json")
        case.write_text(json.dumps(disclosure))
        dest = out / (name + "-host")
        status = json.loads(
            subprocess.check_output(
                [
                    *BASE,
                    "connect",
                    "-p",
                    "examples/flat.json",
                    "--out",
                    dest,
                    "--disclosure",
                    case,
                    "--backend",
                    "wellen",
                    *flags,
                ],
                cwd=deploy,
                timeout=60,
            )
        )
        assert tool in status["tools"]
        cmd = json.loads((dest / ".pi/mcp.json").read_text())["mcpServers"]["dft"]
        messages = [
            dict(id=0, method="initialize"),
            dict(method="notifications/initialized"),
            dict(
                id=1,
                method="tools/call",
                params=dict(name=tool, arguments={"finding_id": "C27@7"} if name == "reset" else {}),
            ),
        ]
        text = "".join(json.dumps({"jsonrpc": "2.0", **v}) + "\n" for v in messages)
        res = subprocess.run(
            [cmd["command"], *cmd["args"]],
            cwd=dest,
            input=text,
            text=True,
            timeout=60,
            check=True,
            capture_output=True,
        )
        final = json.loads(res.stdout.splitlines()[-1])["result"]
        assert not final["isError"]
        data = json.loads(final["content"][0]["text"])
        assert data["origin"] == "synthetic" and str(deploy) not in str(data)
        if name == "reset":
            assert data["q_transition_ps"] == 1053 and data["observed_delay_ps"]["release"] == 15
        if name == "xtrace":
            assert data["x_onset_ps"] == 515
        if name == "pattern":
            assert data["first"]["time_ps"] == 340


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("deploy", type=Path)
    args.add_argument("--out", type=Path, required=True)
    params = args.parse_args()
    run(params.deploy.resolve(), params.out.resolve())
