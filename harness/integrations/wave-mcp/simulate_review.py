"""Generate original, isolated review fixtures with Icarus Verilog. No project inputs."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

CHIP = """`timescale 1ps/1ps
module sdff(input wire CK, SE, SI, D, output reg Q);
  initial Q = 0;
  always @(posedge CK) Q <= #2 SE ? SI : D;
endmodule
module chip(input wire ck, en, data, side, se, din, da, db, output wire y, so);
  wire q0, mid, q1;
  and (y, data, side);
  sdff a(.CK(ck), .SE(se), .SI(din), .D(da), .Q(q0));
  buf (mid, q0);
  sdff b(.CK(ck), .SE(se), .SI(mid), .D(db), .Q(q1));
  buf (so, q1);
endmodule
"""

BENCH = """`timescale 1ps/1ps
module tb;
  reg ck=0, en=1, data=0, side=1, se=1, din=1, da=0, db=1;
  wire y, so;
  chip dut(.*);
  initial begin
    $dumpfile("dump.vcd");
    $dumpvars(0,tb);
    #7;
    if ($test$plusargs("fail")) begin
      data=1'bx;
      force dut.mid=1;
    end
    if ($test$plusargs("disable")) en=0;
    if ($test$plusargs("wrong")) data=1;
    #3 ck=1;
    #6 release dut.mid;
    #4 ck=0;
    #1 din=0; da=1; db=0; data=1;
    if ($test$plusargs("late")) data=1'bx;
    #9 ck=1;
    #10 ck=0;
    #1 $finish;
  end
endmodule
"""


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def generate(folder):
    folder.mkdir()
    chip = folder / "chip.sv"
    chip.write_text(CHIP)
    (folder / "tb.sv").write_text(BENCH)
    subprocess.run(
        ["iverilog", "-g2012", "-s", "tb", "-o", "sim", "chip.sv", "tb.sv"],
        cwd=folder,
        check=True,
        timeout=20,
    )
    for mode in ("fail", "fixed", "wrong", "late", "disable"):
        subprocess.run(["vvp", "sim", "+" + mode], cwd=folder, check=True, timeout=20)
        (folder / "dump.vcd").rename(folder / (mode + ".vcd"))
    (folder / "sim").unlink()
    common = dict(
        schema=1,
        origin="synthetic",
        project_id="flat",
        design="chip",
        mode="shift",
        pattern_set="shift-two",
        assembly="single",
        dut="tb.dut",
        clock="/ck",
        edge="posedge",
        strobe_ps=4,
        start_ps=1,
        end_ps=40,
        netlist_sha256=digest(chip),
        library_sha256=[],
        wave_sha256=digest(folder / "fail.vcd"),
        recheck_sha256=digest(folder / "fixed.vcd"),
    )
    model = dict(q="Q", si="SI", d="D", se="SE", se_active="1", ck="CK", cq_ps=2, edge="posedge")
    for case in (
        dict(common, kind="x", target="/y", enable="/en", expected="01"),
        dict(
            common,
            kind="scan",
            target="/so",
            scan_in="/din",
            models={"sdff": model},
            registers={"/a": "sdff", "/b": "sdff"},
        ),
    ):
        (folder / (case["kind"] + ".json")).write_text(json.dumps(case, indent=2) + "\n")


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
