"""Check direct named-port connections in a linear stack with a serial test path."""
import re


# Each hop has independent forward and return nets. Widths are in bits.
PORTS = (("tck", 1), ("tdi", 1), ("tdo", 1), ("command", 8), ("reply", 8))


def inspect_stack(text):
    """Small structural checker for the stack template, not a Verilog elaborator."""
    text = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
    wires = {}
    for a, b, name in re.findall(r"\bwire\s+(?:\[(\d+):(\d+)\]\s*)?(\w+)\s*;", text):
        if name in wires:
            raise ValueError("duplicate wire " + name)
        wires[name] = abs(int(a) - int(b)) + 1 if a else 1
    instances, ports = {}, {}
    for module, name, body in re.findall(r"\b(\w+)\s+(\w+)\s*\((.*?)\)\s*;", text, re.S):
        if module == "module":
            continue
        pins = {}
        for pin, wire in re.findall(r"\.(\w+)\s*\(\s*(\w*)\s*\)", body):
            if pin in pins:
                raise ValueError("duplicate port " + pin)
            pins[pin] = wire
        if not any(pin in pins for pin, _ in PORTS):
            continue
        if name in instances:
            raise ValueError("duplicate instance " + name)
        instances[name] = module
        ports[name] = pins
    roots = [k for k, pins in ports.items() if pins.get("tck") == "tck"]
    if len(roots) != 1 or len(ports) < 2:
        raise ValueError("expected one package TAP and at least two dice")
    parent = roots[0]
    if any(ports[parent].get(pin) != pin for pin, _ in PORTS):
        raise ValueError("broken package connection")
    remaining = set(instances) - {parent}
    links, warnings, used = [], [], set()
    while remaining:
        clock = ports[parent].get("next_tck")
        targets = [n for n in remaining if clock and ports[n].get("tck") == clock]
        if len(targets) != 1:
            raise ValueError("broken or branched clock after " + parent)
        child = targets[0]
        nets = {}
        for pin, width in PORTS:
            net = ports[parent].get("next_" + pin)
            if net not in wires or net in used or ports[child].get(pin) != net:
                raise ValueError(f"broken or shared net: {parent} -> {child}.{pin}")
            used.add(net)
            nets[pin] = net
            if wires[net] != width:
                warnings.append(dict(net=net, expected_bits=width, declared_bits=wires[net]))
        links.append(dict(parent=parent, child=child, nets=nets))
        remaining.remove(child)
        parent = child
    if any(ports[parent].get("next_" + pin) for pin, _ in PORTS):
        raise ValueError("unexpected link after the final die")
    return dict(instances=instances, links=links, width_warnings=warnings)
