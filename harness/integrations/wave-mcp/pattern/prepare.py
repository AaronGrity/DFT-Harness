"""Rebind synthetic sample digests after a local testbench replay."""
from pathlib import Path
from hashlib import sha256
import json

root = Path(__file__).resolve().parent


def digest(name):
    return sha256((root / name).read_bytes()).hexdigest()


model = dict(q="Q", d="D", si="SI", se="SE", ck="CK", reset="R", edge="posedge",
             se_active="1", reset_active="1", reset_value="0")
compare = dict(pattern=7, cycle=41, point="so", expected="1", enabled=True, time_ps=340,
               target="/so", chain="serial0", shift_cycle=2, unload_cells=["/ff2", "/ff1", "/ff0"])
for test in ("unknown", "multi", "wrong", "reset", "clock", "enable", "timing", "se_x", "mainclock"):
    record = dict(schema=1, origin="synthetic", project_id="flat", design="chip", dut="tb.dut",
                  mode="capture_shift", pattern_set="demo-7", assembly="single", clock="/clk",
                  start_ps=15, end_ps=350, netlist_sha256=digest("chip.sv"), library_sha256=[],
                  log_sha256=digest(test+".log"), wave_sha256=digest(test+".vcd"),
                  reference_sha256=digest("good.vcd"), compare=compare, models={"scan_ff": model},
                  registers={f"/ff{i}": "scan_ff" for i in range(3)}, corner="typ", sdf_sha256=digest("scan.sdf"))
    (root / (test+".json")).write_text(json.dumps(record, indent=2)+"\n")

for corner in ("min","max"):
    record = json.loads((root/"unknown.json").read_text())
    record.update(corner=corner, wave_sha256=digest(corner+".vcd"))
    del record["reference_sha256"]
    (root/(corner+".json")).write_text(json.dumps(record,indent=2)+"\n")
record = json.loads((root/"unknown.json").read_text())
if digest("replay.vcd") == record["reference_sha256"]:
    raise ValueError("independent replay required")
record.update(recheck_sha256=digest("replay.vcd"), recheck_log_sha256=digest("replay.log"))
(root/"recheck.json").write_text(json.dumps(record,indent=2)+"\n")
record = json.loads((root/"unknown.json").read_text())
for key in ("compare","reference_sha256","log_sha256"):
    del record[key]
record.update(target="/so")
(root/"cross.json").write_text(json.dumps(record,indent=2)+"\n")
