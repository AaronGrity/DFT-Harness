"""Deterministic, invented inputs for static checks and display. No EDA results."""

import json

from dft_agent.core.resources import HOME
from dft_agent.project.stack import DIRECTORY, stack_flow

SSN = json.loads((HOME / "profiles/ssn.json").read_bytes())
NAMES = {"ssn": SSN["root"], "stack": DIRECTORY}


def synthetic(parent, name):
    """Generate text for the parser only. Nothing here is runnable EDA input."""
    root = parent / NAMES[name]
    root.mkdir()
    {"ssn": _ssn, "stack": _stack}[name](root)
    return root


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8")


def _ssn(root):
    _write(root / SSN["top"], "\n".join(f"{cell} {inst}();" for inst, cell in SSN["instances"].items()))
    for stage in SSN["stages"]:
        path = root / stage["script"]
        sid = stage["id"]
        text = ["# Static parser fixture", "set_current_design " + stage["design"]]
        if stage.get("mode"):
            text.append("set_current_mode " + stage["mode"])
        if sid == "fir.insert":
            text += ["add_clocks clk -period 2ns", "OnChipCompareMode"]
        if sid == "top.insert":
            text += [
                "output_bus_width : 2",
                "Multiplexer(fir_router) { DesignInstance(FIR_1) DesignInstance(FIR_2) }",
            ]
        if sid == "top.icl" or sid.startswith("top.retarget.fir.") and stage.get("tool") != "questa":
            _write(path.with_name("test.pdl"), "iProc route {} { iCall fir_router select_secondary_bus 0b1 }")
            text.append("source test.pdl")
            if sid == "top.icl":
                text.append("SSNContinuityVerify(iCall(route))")
            else:
                text += [
                    "set_test_setup_icall route",
                    "add_core_instances -instances {FIR_1 FIR_2} -core filter_unit -mode test",
                    "on_chip_compare_enable on",
                ]
        _write(path, "\n".join([*text, "check_design_rules", "exit"]))


def _stack(root):
    # A hub, a relay and a leaf. Deliberately give the second clock two bits.
    rtl = ["module tower;"]
    pins = {"tck": 1, "tdi": 1, "tdo": 1, "command": 8, "reply": 8}
    inputs = {name: name for name in pins}
    for i, (module, instance) in enumerate((("hub", "hub_i"), ("bridge", "relay"), ("leaf", "sensor"))):
        connections = [f".{pin}({wire})" for pin, wire in inputs.items()]
        if i < 2:
            for pin, width in pins.items():
                net = f"hop_{i}_{pin}"
                bits = 2 if net == "hop_1_tck" else width
                rtl.append(f"wire [{bits-1}:0] {net};")
                connections.append(f".next_{pin}({net})")
                inputs[pin] = net
        rtl.append(f"{module} {instance} ({', '.join(connections)});")
    _write(root / "design/stack.v", "\n".join(rtl + ["endmodule"]))
    for stage in stack_flow():
        design = stage["design"]
        lines = ["# Parser fixture", "set_current_design " + design]
        if stage["task"] == "synthesis":
            lines.append("# " + design + ".dc_script")
        if stage["mode"]:
            lines.append("set_current_mode " + stage["mode"])
        _write(root / "workspace/package" / ("RUNME" + stage["id"] + "_fixture"), "\n".join(lines))
