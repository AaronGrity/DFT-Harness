"""Shared scalar cone, four-state operators, and masking witnesses."""

import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from dft_agent.wave.hdl import (
    Connectivity,
    Unknown,
    absolute,
    components,
    need,
)

BINARY = ("0", "1")
STOPS = ("register_output", "memory_output", "blackbox_output")
CONTROLLING = {"and": "0", "nand": "0", "or": "1", "nor": "1"}
NAME = re.compile(r"[a-zA-Z_$][a-zA-Z0-9_$]*")


@dataclass(frozen=True)
class Driver:
    kind: str
    inputs: tuple
    delay: int
    file: str
    line: int
    constant: str = ""


def logic(kind, values):
    """Scalar gate output. A port carries Z, a logic buffer converts Z to X."""
    if kind in ("port", "assign"):
        return values[0]
    if kind == "mux":
        sel, a, b = values
        if sel in BINARY:
            return a if sel == "1" else b
        return a if a == b else "x"
    if kind in ("and", "nand") and "0" in values:
        result = "0"
    elif kind in ("or", "nor") and "1" in values:
        result = "1"
    elif any(v not in BINARY for v in values):
        return "x"
    elif kind in ("xor", "xnor"):
        result = str(values.count("1") % 2)
    else:
        result = values[0]
    return str(1 - int(result)) if kind in ("nor", "nand", "xnor", "not") else result


class Cone(Connectivity):
    def operand(self, scope, expr, output, index, item):
        name = self.net(expr)
        if name:
            return scope + (name,)
        value = expr.constant if expr.constant is not None else getattr(expr, "value", None)
        match = re.fullmatch(r"1'b([01xz])", str(value).lower())
        need(expr.type.bitWidth == 1 and match, "unsupported scalar operand")
        # One location per literal use. Never ask a waveform reader for a constant.
        key = output[:-1] + (f"{output[-1]}#operand{index}",)
        sm = self.comp.sourceManager
        self.literals[absolute(key)] = Driver(
            "constant",
            (),
            0,
            Path(str(sm.getFileName(item.location))).name,
            sm.getLineNumber(item.location),
            match[1],
        )
        return key

    def assign(self, assignment):
        ast = self.ast
        rhs = assignment.assignment.right
        if isinstance(rhs, ast.NamedValueExpression) or rhs.constant is not None or hasattr(rhs, "value"):
            return "assign", [rhs]
        if isinstance(rhs, ast.UnaryExpression) and rhs.op == ast.UnaryOperator.BitwiseNot:
            return "not", [rhs.operand]
        if isinstance(rhs, ast.BinaryExpression):
            kind = {"BinaryAnd": "and", "BinaryOr": "or", "BinaryXor": "xor", "BinaryXnor": "xnor"}.get(
                rhs.op.name
            )
            if kind:
                return kind, [rhs.left, rhs.right]
        if (
            isinstance(rhs, ast.ConditionalExpression)
            and len(rhs.conditions) == 1
            and rhs.conditions[0].pattern is None
        ):
            return "mux", [rhs.conditions[0].expr, rhs.left, rhs.right]
        raise Unknown("unsupported continuous assignment")

    def gate_delay(self, scope, gate):
        if gate.delay is None:
            return 0
        match = re.fullmatch(r"\s*#\s*\(?\s*([0-9]+)\s*\)?\s*", str(gate.delay.syntax))
        scale = self.instance(scope).body.timeScale
        need(match and scale and str(scale.base) == "1ps", "unsupported delay or time unit")
        return int(match[1])

    def scalar(self, path, label):
        obj = self.instance(path[:-1]).body.find(path[-1])
        need(
            isinstance(obj, (self.ast.NetSymbol, self.ast.VariableSymbol)) and obj.type.bitWidth == 1,
            "missing or non-scalar HDL " + label,
        )
        return obj

    def describe(self, path):
        scope, net = path[:-1], path[-1]
        ast = self.ast
        obj = self.scalar(path, "net")
        cut = self.case.get("boundaries", {}).get(absolute(path))
        if cut is not None:
            need(cut in STOPS and scope, "invalid declared boundary")
            self.connection(scope, net, ast.ArgumentDirection.Out)
            sm = self.comp.sourceManager
            return Driver(
                cut, (), 0, Path(str(sm.getFileName(obj.location))).name, sm.getLineNumber(obj.location)
            )
        item, pin = self.driver(scope, net)
        inputs, delay = [], 0
        if isinstance(item, ast.PortSymbol) and item.direction == ast.ArgumentDirection.In:
            if not scope:
                kind = "primary_input"
            else:
                kind = "port"
                expr = self.connection(scope, pin, ast.ArgumentDirection.In)
                inputs = [self.operand(scope[:-1], expr, path, 0, item)]
        elif isinstance(item, ast.InstanceSymbol):
            child = scope + (item.name,)
            port = next(c.port for c in item.portConnections if c.port.name == pin)
            need(
                port.internalSymbol and port.internalSymbol.name == pin and port.type.bitWidth == 1,
                "unsupported module output",
            )
            kind, inputs = "port", [child + (pin,)]
        elif isinstance(item, ast.PrimitiveInstanceSymbol):
            kind = item.primitiveType.name
            pins = item.portConnections
            need(
                len(pins) >= 2
                and self.net(pins[0]) == net
                and (kind not in ("buf", "not") or len(pins) == 2),
                "unsupported primitive pins",
            )
            inputs = [self.operand(scope, expr, path, i, item) for i, expr in enumerate(pins[1:])]
            delay = self.gate_delay(scope, item)
        elif isinstance(item, ast.ContinuousAssignSymbol):
            kind, operands = self.assign(item)
            inputs = [self.operand(scope, expr, path, i, item) for i, expr in enumerate(operands)]
            delay = self.gate_delay(scope, item)
        else:
            raise Unknown("unsupported driver in X cone")
        loc = item.location
        sm = self.comp.sourceManager
        return Driver(
            kind,
            tuple(absolute(p) for p in inputs),
            delay,
            Path(str(sm.getFileName(loc))).name,
            sm.getLineNumber(loc),
        )

    def build(self, target):
        graph, stack = {}, set()
        self.literals = {}

        def visit(key):
            need(key not in stack, "combinational cycle")
            if key in graph:
                return
            need(len(graph) < 48, "cone exceeds 48 signals")
            if key in self.literals:
                graph[key] = self.literals[key]
                return
            parts = components(key)
            need(
                absolute(parts) == key and all(NAME.fullmatch(p) for p in parts),
                "unsupported hierarchy or waveform alias",
            )
            stack.add(key)
            graph[key] = self.describe(parts)
            for child in graph[key].inputs:
                visit(child)
            stack.remove(key)

        visit(target)
        need(set(self.case.get("boundaries", {})).issubset(graph), "boundary outside selected cone")
        return graph


def held(rows, t):
    """Window origin is a sample. It is never evidence of an onset."""
    i = bisect_right(rows, (t, "~")) - 1
    need(i >= 0, "need earlier waveform history")
    return rows[i]


def mask_witness(key, gate, i, values, observed, t):
    if gate.kind == "mux":
        indices = [0] if values[0] in BINARY else [1, 2]
    else:
        indices = [j for j, v in enumerate(values) if v == CONTROLLING.get(gate.kind)]
    return dict(
        input=gate.inputs[i],
        input_index=i,
        input_level=values[i],
        at_ps=t,
        blockers={gate.inputs[j]: values[j] for j in indices},
        kind=gate.kind,
        output=key,
        output_level=observed,
        output_ps=t + gate.delay,
    )
