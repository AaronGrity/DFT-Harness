"""Update test fixture hashes for a fresh local simulation of this synthetic example."""
from hashlib import sha256
import json
from pathlib import Path

def digest(name):
    return sha256(Path(name).read_bytes()).hexdigest()

def write(name, data):
    Path(name).write_text(json.dumps(data, indent=2) + "\n")

case = json.loads(Path("trace.json").read_text())
case["netlist_sha256"] = digest("chip.sv")
case["log_sha256"] = digest("synthetic.log")
case["sequential"]["ff"]["clock"] = "CK"
write("trace.json", case)
for run in ("overlap", "control"):
    window = dict(id="C27@7", load="/right/state/", dut="tb.dut", start_ps=250, end_ps=2000,
                  wave_sha256=digest(run+".vcd"), max_delay_ps=25, marker_ps=1200)
    write(run+".json", dict(case, window=window))
