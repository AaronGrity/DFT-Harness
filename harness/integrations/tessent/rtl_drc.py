"""Optional licensed 2025.4 lab. Run only the fixed synthetic circuit, outside CI."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


TOP = """module probe(input clk,d,output reg q);
  wire route;
  data_path u1(.a(d), .y(route));
  always @(posedge clk) q <= route;
endmodule
"""
DEFINITION = """module data_path(input a,output y);
  assign y=a;
endmodule
"""


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, base, fixed):
    src, review, job = base / "src", base / "review", base / "job"
    src.mkdir(parents=True)
    (src / "probe.v").write_text(TOP + (DEFINITION if fixed else ""), encoding="ascii")
    (src / "design.f").write_text("probe.v\n", encoding="ascii")
    shutil.copyfile(args.library, src / "cells.tcelllib")

    def cli(name, *command, code=0):
        proc = subprocess.run([args.dft, *command, "--format", "json"], cwd=base,
                              stdout=subprocess.PIPE, timeout=90)
        (base / (name + ".json")).write_bytes(proc.stdout)
        check(proc.returncode == code, f"Unexpected {name} exit {proc.returncode} in {base}")
        return json.loads(proc.stdout)

    plan = cli("plan", "flow", "build", "--root", src, "--filelist", "design.f", "--discover",
               "--lib", "cells.tcelllib", "--clock", "clk=10", "--input", "rtl", "--stage", "rtl.drc",
               "--release", "2025.4", "--version", "lab", "--topology", "flat", "--level", "chip",
               "--manufacture", "wafer", "--features", "scan", "--out", review)
    check(not plan["blockers"], "The stage is blocked")
    scope = [review, "--manifest-sha256", plan["manifest_sha256"], "--stage", "rtl.drc"]
    prepared = cli("prepared", "flow", "prepare", *scope, "--root", src, "--out", job)
    script = job / "rtl.drc.do"
    check(prepared["stages"] == ["rtl.drc"] and not prepared["execution_authorized"]
          and digest(script) == digest(review / plan["stages"][0]["script"])
          and (job / "probe.v").read_bytes() == (src / "probe.v").read_bytes()
          and digest(job / "cells.tcelllib") == digest(args.library), "Unexpected lab inputs")
    with (job / "native.stdout").open("xb") as out:
        proc = subprocess.run([args.tessent, "-shell", "-ignore_startup_file", "-logfile", "native.log",
                               "-dofile", script.name], cwd=job, timeout=120, stdin=subprocess.DEVNULL,
                              stdout=out, stderr=subprocess.STDOUT)
    (job / "native.exit").write_text(str(proc.returncode) + "\n", encoding="ascii")
    code = 0 if fixed else 1
    log = job / "native.log"
    audited = cli("audit", "flow", "audit", *scope, "--job-root", job, "--log", log, code=code)
    debug = cli("debug", "debug", log, "--session", code=code)
    session = debug["debug_session"]
    check(debug["tessent"] == "2025.4" and debug["stage_design"] == "probe"
          and debug["checked_drc"] and debug["clocks"] == ["clk"]
          and debug["exit"] == proc.returncode == audited["logs"]["job"]["exit"]
          and debug["log_sha256"] == audited["logs"]["job"]["sha256"] == digest(log)
          and not audited["signoff_granted"] and not audited["execution_authorized"],
          "Wrong release, scope or native evidence")
    if fixed:
        check(proc.returncode == 0 and debug["normal_exit"] and not debug["error_count"]
              and not debug["warning_count"] and not audited["risks"]
              and audited["status"] == session["decision"] == "REVIEW", "Unexpected recheck result")
    else:
        first = debug["first_errors"][0]
        check(proc.returncode > 0 and not debug["normal_exit"] and first["kind"] == "UNDEFINED_MODULE"
              and "'data_path'" in first["text"] and session["decision"] == "BLOCKED"
              and audited["status"] == "FAIL" and not any("script" in x for x in audited["missing"]),
              "The failure did not isolate the missing module")
    return dict(manifest_sha256=plan["manifest_sha256"], profile_sha256=prepared["profile_sha256"],
                script_sha256=digest(script), library_sha256=digest(job / "cells.tcelllib"),
                rtl_sha256=digest(job / "probe.v"), log_sha256=digest(log), exit=proc.returncode,
                errors=debug["error_count"], warnings=debug["warning_count"], audit=audited["status"],
                decision=session["decision"], first_error_line=None if fixed else first["line"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dft", "tessent", "library", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    for path in (args.dft, args.tessent, args.library):
        check(path.is_absolute() and path.is_file(), "Use absolute paths to the two programs and library")
    args.out = args.out.absolute()
    args.out.mkdir(mode=0o700)
    before = run(args, args.out / "before", False)
    after = run(args, args.out / "after", True)
    for key in ("script_sha256", "library_sha256"):
        check(before[key] == after[key], "Unexpected difference in " + key)
    for key in ("rtl_sha256", "manifest_sha256", "profile_sha256", "log_sha256"):
        check(before[key] != after[key], "Unexpected reuse of " + key)
    summary = dict(schema=1, stage="rtl.drc", release="2025.4", synthetic=True, site_verified=False,
                   signoff_granted=False, before=before, after=after)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="ascii")
    print("Undefined module reproduced and rechecked. Engineering review required.", args.out)


if __name__ == "__main__":
    main()
