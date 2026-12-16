"""Local, report-directed C27 tracing. Never infer a floating net from a missing edge."""
import json
from hashlib import sha256
from importlib.metadata import version

from dft_agent.wave.hdl import (
    SIMPLE,
    Connectivity,
    Unknown,
    absolute,
    compile_netlist,
    components,
    need,
)


class Netlist(Connectivity):
    def primitives(self, source, pin):
        """Independently inspect simple gate primitives inside the reported cell."""
        seen, stack, gates = set(), set(), []

        def visit(net):
            need(net not in stack, "cyclic primitive cone")
            if net in seen:
                return
            seen.add(net)
            item, _ = self.driver(source, net)
            if isinstance(item, self.ast.PortSymbol) and item.direction == self.ast.ArgumentDirection.In:
                return
            need(isinstance(item, self.ast.PrimitiveInstanceSymbol), "unresolved primitive cone")
            kind = item.primitiveType.name
            pins = [self.net(expr) for expr in item.portConnections]
            need(kind in SIMPLE and all(pins) and len(gates) < 32 and pins[0] == net
                 and (kind not in ("buf", "not") or len(pins) == 2), "unsupported primitive cone")
            gates.append(dict(kind=kind, output=net, inputs=pins[1:],
                              line=self.comp.sourceManager.getLineNumber(item.location)))
            stack.add(net)
            for child in pins[1:]:
                visit(child)
            stack.remove(net)

        visit(pin)
        need(gates, "missing primitive driver")
        return gates

    def trace_load(self, row, load, source, output):
        ast = self.ast
        path = components(load["path"])
        cell = self.instance(path).definition.name
        spec = self.case["sequential"].get(cell)
        need(spec and spec["kind"] == row["port"] and spec["active"] in ("0", "1"),
             "unmapped sequential cell or control")
        net = self.pin(path, spec["port"], ast.ArgumentDirection.In)
        q = self.connection(path, spec["q"], ast.ArgumentDirection.Out)
        # Only validate the Q pin. We never use a bit-selected Q as a net key.
        need(isinstance(q, ast.AssignmentExpression) and q.left.type.bitWidth == 1 and
             isinstance(q.left, (ast.NamedValueExpression, ast.ElementSelectExpression)),
             "unsupported Q connection")
        scope, seen, steps, inversions = path[:-1], set(), [], 0
        while True:
            need((scope, net) not in seen and len(seen) < 128, "loop or depth limit")
            seen.add((scope, net))
            item, pin = self.driver(scope, net)
            if scope == source[:-1] and item.name == source[-1] and pin == output:
                break
            point = scope + (item.name,)
            if isinstance(item, ast.PortSymbol):
                need(scope and item.direction == ast.ArgumentDirection.In, "path ends at other input")
                upstream = self.pin(scope, pin, ast.ArgumentDirection.In)
                scope = scope[:-1]
                kind, invert = "port", False
            elif isinstance(item, ast.PrimitiveInstanceSymbol):
                kind, pins = item.primitiveType.name, item.portConnections
                need(kind in ("buf", "not") and len(pins) == 2, "unsupported primitive on path")
                upstream, invert = self.net(pins[1]), kind == "not"
                need(upstream, "unsupported primitive input")
            else:
                need(isinstance(item, ast.InstanceSymbol), "unsupported driver on path")
                kind = item.definition.name
                link = self.case["through"].get(kind)
                need(link and pin == link["output"] and type(link["invert"]) is bool,
                     "unmapped cell on path")
                upstream, invert = self.pin(point, link["input"], ast.ArgumentDirection.In), link["invert"]
                gates = self.primitives(point, pin)
                need(len(gates) == 1 and gates[0]["kind"] == ("not" if invert else "buf")
                     and gates[0]["inputs"] == [link["input"]], "cell polarity or pin mismatch")
            steps.append(dict(path=absolute(point), kind=kind, input_net=upstream, output_net=net,
                              inverted=invert, line=self.comp.sourceManager.getLineNumber(item.location)))
            inversions += int(invert)
            net = upstream
        return dict(**load, cell=cell, control=absolute(path + (spec["port"],)),
                    q=absolute(path + (spec["q"],)), active_level=spec["active"],
                    source_active_level=str(int(spec["active"]) ^ (inversions % 2)),
                    inversions=inversions, steps=steps[::-1])

    def trace(self, row):
        target = components(row["pin"])
        need(len(target) >= 2, "expected instance output")
        source, pin = target[:-1], target[-1]
        cell = self.instance(source)
        net = self.pin(source, pin, self.ast.ArgumentDirection.Out)
        info = dict(pin=row["pin"], cell=cell.definition.name, net=net,
                    line=self.comp.sourceManager.getLineNumber(cell.location),
                    primitives=self.primitives(source, pin))
        paths, unresolved = [], []
        for load in row["loads"]:
            try:
                paths.append(self.trace_load(row, load, source, pin))
            except Unknown as err:
                unresolved.append(dict(**load, reason=str(err)))
        return dict(id=row["id"], mode=row["mode"], source=info, reported_loads=row["affected_elements"],
                    matched_loads=len(paths), paths=paths, unresolved=unresolved)


def investigate(args, report, project_id=None):
    out = dict(status="INCONCLUSIVE", disposition="OPEN", traces=[])
    try:
        need(args.case and args.netlist, "case and netlist required")
        raw = args.case.read_bytes()
        case = json.loads(raw)
        if project_id is not None:
            need(case.get("project_id") == project_id, "project mismatch")
        need(type(case["schema"]) is int and case["schema"] == 1 and
             case["origin"] in ("synthetic", "netlist", "simulation"), "manifest schema")
        need(case["log_sha256"] == report["log_sha256"], "log digest mismatch")
        need(not report["drc_truncated"], "truncated details")
        rows = []
        for target in case["targets"]:
            hits = [r for r in report["drc_findings"] if r["id"] == target["id"]]
            need(len(hits) == 1 and hits[0]["rule"] == "C27", "unknown C27 detail")
            row = hits[0]
            need(row["complete"] and row["design"] == case["design"]
                 and all(row[k] == target[k] for k in ("pin", "mode")), "incomplete or mismatched detail")
            need(row not in rows and len({components(x["path"]) for x in row["loads"]})
                 == row["affected_elements"], "duplicate finding or load")
            rows.append(row)
        need(rows, "empty investigation")
        comp, top, diagnostics = compile_netlist(args, case)
        out.update(origin=case["origin"], design=case["design"], project_id=case.get("project_id"),
                   manifest_sha256=sha256(raw).hexdigest(),
                   netlist_sha256=case["netlist_sha256"], library_sha256=case["library_sha256"],
                   pyslang=version("pyslang"), diagnostics=diagnostics, scope="reported_loads_only")
        netlist = Netlist(comp, top, case)
        out["traces"] = [netlist.trace(row) for row in rows]
        need(not any(x["unresolved"] for x in out["traces"]), "unresolved loads")
        if "window" in case or args.wave:
            from dft_agent.wave.control_window import observe
            need(args.wave and "window" in case and case["origin"] in ("synthetic", "simulation"),
                 "wave and matching simulation manifest required")
            window = observe(netlist, out["traces"], case["window"], args.wave, args.backend)
            out["window"] = window
            need(window["observation"] != "INCONCLUSIVE", window.get("reason"))
            out["status"] = "WINDOW_OBSERVED"
        else:
            out["status"] = "PATHS_MATCHED"
    except Unknown as err:
        out["reason"] = str(err)
    except Exception as err:
        out["reason"] = type(err).__name__
    return out
