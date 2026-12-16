"""Rebind only this synthetic fixture to a newly generated set of Icarus dumps."""
from hashlib import sha256
import json
from pathlib import Path


def digest(name):
    return sha256(Path(name).read_bytes()).hexdigest()


for variant in ("single", "masked", "multi", "highz"):
    case = dict(schema=1, project_id="flat", origin="synthetic", design="chip", mode="shift",
                dut="tb.dut", target="/scan_out", clock="/clk", start_ps=50, end_ps=1000,
                netlist_sha256=digest("chip.sv"), library_sha256=[],
                wave_sha256=digest(variant + ".vcd"))
    Path(variant + ".json").write_text(json.dumps(case, indent=2) + "\n")

select = dict(case, design="wrapper", dut="select_tb.dut", end_ps=500,
              netlist_sha256=digest("select.sv"), wave_sha256=digest("select.vcd"),
              boundaries={"/u_state/Q": "register_output"})
Path("select.json").write_text(json.dumps(select, indent=2) + "\n")
