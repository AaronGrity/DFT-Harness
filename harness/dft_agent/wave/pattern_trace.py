"""Read-only pattern diagnosis from a frozen first comparison and scalar waveforms."""
import json
from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from dft_agent.diagnostics.logs import read_log
from dft_agent.wave.gates import BINARY, NAME, Cone, Driver, held
from dft_agent.wave.hdl import Unknown, absolute, compile_netlist, components, need
from dft_agent.wave.scan_history import History
from dft_agent.wave.scan_sdf import parse


def canonical(name):
    parts = components(name)
    need(absolute(parts) == name and all(NAME.fullmatch(p) for p in parts), "unsupported hierarchy")
    return parts


def check_point(case, report):
    row = report["pattern_debug"]["first"]
    need(report["log_sha256"] == case["log_sha256"], "log digest mismatch")
    need(report["pattern_debug"]["first_bound"], "no unambiguous first reported mismatch")
    point = case["compare"]
    need(point["enabled"] is True and row["expected"] in ("0","1","z"), "masked or unknown expectation")
    for k in ("point", "expected", "pattern", "cycle", "chain", "shift_cycle"):
        need(type(row[k]) is type(point[k]) and point[k] == row[k], "compare mapping mismatch at "+k)
    if row["time_ps"] is None:
        unit = case.get("fail_time_unit_ps")
        need(type(unit) is int and unit > 0, "explicit .fail simulation time unit required")
        row = dict(row, time_ps=row["simulation_time"]*unit)
    start, t, end = case["start_ps"], point["time_ps"], case["end_ps"]
    need(all(type(v) is int for v in [start,t,end]) and 0 <= start < t <= end
         and row["time_ps"] == t, "mismatch time outside window or incorrect mapping")
    return row


class Circuit(Cone):
    """Cut only declared Q pins. Follow D/SI via bound instance port connections."""
    def __init__(self, comp, top, case, delays):
        super().__init__(comp, top, case)
        self.delays, self.graph, self.literals, self.controls = delays, {}, {}, set()
        self.models, self.outputs, self.pins = {}, {}, {}
        ast = self.ast
        for cell, celltype in case["registers"].items():
            path = canonical(cell)
            need(self.instance(path).body.definition.name == celltype, "register type mismatch")
            model = case["models"][celltype]
            self.models[cell] = model
            need(model["edge"] in ("posedge", "negedge"), "unsupported clock edge")
            roles = ["q","ck","d"]
            if "si" in model or "se" in model:
                roles += ["si","se"]
                need(model["se_active"] in BINARY, "scan enable polarity")
            if "reset" in model:
                roles += ["reset"]
                need(model["reset_active"] in BINARY and model["reset_value"] in BINARY, "reset behavior")
            need(len({model[r] for r in roles}) == len(roles), "duplicate register pin")
            for role in roles:
                pin = model[role]
                key = cell+"/"+pin
                self.scalar(canonical(key), role)
                self.connection(path, pin, ast.ArgumentDirection.Out if role=="q" else ast.ArgumentDirection.In)
                if role == "q":
                    self.outputs[key] = cell
                elif role in ("si","d"):
                    self.pins[key] = path, pin
                else:
                    self.controls.add(key)
        target = case["compare"]["target"]
        self.visit(target, set())
        for key in self.pins:
            self.visit(key, set())
        need(set(self.outputs).issubset(self.graph), "disconnected register mapping")
        need(set(case.get("boundaries", {})).issubset(self.graph) and
             not set(case.get("boundaries", {})).intersection(self.outputs), "invalid boundary")
        for key, (src, pair) in delays["wires"].items():
            driver = self.graph[key]
            need(self.direct(driver.inputs[0]) == src, "SDF interconnect disagrees with netlist")
            self.graph[key] = replace(driver, delay=pair)
        clock = case["clock"]
        self.scalar(canonical(clock), "reference clock")
        need(clock != target and clock not in self.literals, "invalid reference clock")
        signals = (set(self.graph) | self.controls) - self.literals.keys() - {target, clock}
        self.keys = [target, clock, *sorted(signals)]
        need(len(self.keys) <= 128, "narrow cone to 128 scalar signals")

    def visit(self, key, active):
        need(key not in active, "combinational cycle")
        if key in self.graph:
            return
        need(len(self.graph) < 128, "cone too large")
        if key in self.literals:
            entry = self.literals[key]
        elif key in self.pins or key in self.outputs:
            parts = canonical(key)
            obj = self.scalar(parts, "register pin")
            src = self.comp.sourceManager
            inputs = ()
            if key in self.pins:
                path, pin = self.pins[key]
                expr = self.connection(path, pin, self.ast.ArgumentDirection.In)
                inputs = (absolute(self.operand(path[:-1], expr, parts, 0, obj)),)
            entry = Driver("port" if inputs else "register", inputs, 0,
                           Path(str(src.getFileName(obj.location))).name, src.getLineNumber(obj.location))
        else:
            entry = self.describe(canonical(key))
        self.graph[key] = entry
        for child in entry.inputs:
            self.visit(child, active | {key})

    def direct(self, key):
        while self.graph[key].kind in ("port","assign","buf","not"):
            key = self.graph[key].inputs[0]
        return key

    def scan_cell(self, point):
        order = point.get("unload_cells")
        if order is None:
            return None
        index = point["shift_cycle"]
        need(point["chain"] and type(index) is int and 0 <= index < len(order)
             and isinstance(order, list) and len(set(order)) == len(order), "invalid scan index")
        key = point["target"]
        for i, name in enumerate(order):
            need(self.outputs.get(self.direct(key)) == name, "scan order not established by SI connectivity")
            if i+1 < len(order):
                need("si" in self.models[name], "missing scan input")
                key = name+"/"+self.models[name]["si"]
        return order[index]

    def read(self, args, path, digest):
        return read_levels(self, args, path, digest)


def read_levels(cone, args, path, digest):
    case = cone.case
    dut = case["dut"]
    need(all(NAME.fullmatch(p) for p in dut.split(".")), "invalid simulation scope")
    names = [dut+k.replace("/", ".") for k in cone.keys]
    probe = import_module("integrations.wave-mcp.c27")
    try:
        reading, versions, first = probe.capture(
            path, dict(case, signal=names[0], clock=names[1], wave_sha256=digest), args.backend, names[2:])
    except KeyError:
        raise Unknown("missing waveform signal") from None
    except Exception as exc:
        raise Unknown(probe.diagnostic(exc)) from None
    data, clk, samples, *others = reading
    need(probe.sample(data, clk) == samples, "clock samples disagree with raw transitions")
    levels = dict(zip(cone.keys, [data, clk, *others], strict=True))
    levels.update({k:[(case["start_ps"],v.constant)] for k,v in cone.literals.items()})
    return levels, versions, first


def annotations(args, case):
    if args.sdf:
        raw = args.sdf.read_bytes()
        need(sha256(raw).hexdigest() == case["sdf_sha256"], "SDF digest mismatch")
        return parse(raw.decode(), case["design"], case["corner"], case["registers"], case["models"])
    need("sdf_sha256" not in case and "corner" not in case, "missing SDF")
    arcs = {}
    for cell, celltype in case["registers"].items():
        model = case["models"][celltype]
        arcs[cell] = {}
        for key, field in (("ck","cq_ps"),("reset","reset_ps")):
            if key in model:
                n = model.get(field)
                need(type(n) is int and n >= 0, "declare clock and reset delays or supply SDF")
                arcs[cell][model[key]] = [(None,(n,n))]
    return dict(corner=None, arcs=arcs, wires={}, checks={})


def divergence(data, gold, until):
    if gold is None:
        return None
    times = {t for t,v in data+gold if t <= until}
    return next((t for t in sorted(times) if held(data,t)[1] != held(gold,t)[1]), None)


def replay(args, case, circuit):
    if not args.recheck:
        return dict(status="NOT_RUN")
    report = read_log(args.recheck_log, verbose=True)
    need(report["log_sha256"] == case["recheck_log_sha256"], "recheck log digest mismatch")
    levels, _, _ = circuit.read(args, args.recheck, case["recheck_sha256"])
    point = case["compare"]
    value = held(levels[point["target"]], point["time_ps"])[1]
    if case["recheck_sha256"] == case.get("reference_sha256"):
        state = "REFERENCE_ONLY"
    elif value != point["expected"] or report["log_status"] == "FAIL":
        state = "STILL_FAILING"
    elif (report["exit"] == 0 and report["compare_summary"] and not any(report["miscompares"])
          and report["log_status"] == "NO_ERROR_DETECTED"):
        state = "POINT_MATCHES"
    else:
        state = "INCOMPLETE"
    return dict(status=state, observed=value, counts=report["miscompares"], exit=report["exit"],
                wave_sha256=case["recheck_sha256"], log_sha256=report["log_sha256"])


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), "duplicate manifest key")
    return obj


def diagnose(args, manifest, report, project_id=None):
    out = dict(observation="INCONCLUSIVE", disposition="OPEN", first=report["pattern_debug"]["first"])
    try:
        raw = manifest.read_bytes()
        case = json.loads(raw, object_pairs_hook=unique)
        need(type(case["schema"]) is int and case["schema"] == 1 and
             case["origin"] in ("synthetic", "simulation", "injected"), "manifest schema")
        need(all(isinstance(case[k], str) and case[k].strip() for k in
                 ("project_id","design","mode","dut","pattern_set","assembly")), "unbound investigation")
        need(project_id is None or project_id == case["project_id"], "project mismatch")
        for k in ("reference","recheck","recheck_log"):
            need(bool(getattr(args,k)) == (k+"_sha256" in case), "unbound input "+k)
        need(bool(args.recheck) == bool(args.recheck_log), "provide recheck waveform and log together")
        row = check_point(case, report)
        point = case["compare"]
        target, t = point["target"], row["time_ps"]
        need(args.reference or row["actual"] in ("x","z"), "known data mismatch needs a reference")
        comp, top, count = compile_netlist(args, case)
        delays = annotations(args, case)
        circuit = Circuit(comp, top, case, delays)
        scan_cell = circuit.scan_cell(point)
        bad, versions, patched = circuit.read(args, args.wave, case["wave_sha256"])
        need(held(bad[target], t)[1] == row["actual"], "log and waveform differ at strobe")
        ref = None
        if args.reference:
            ref, _, _ = circuit.read(args, args.reference, case["reference_sha256"])
            need(held(ref[target], t)[1] == row["expected"], "reference differs from compare expectation")
            clk = case["clock"]
            common = set(bad[clk][1:]).intersection(ref[clk][1:])
            need(any(s < t and v in BINARY for s,v in common), "no common reference clock anchor")
        out.update({k:case[k] for k in ("origin","design","project_id","mode","pattern_set","assembly",
                   "log_sha256","netlist_sha256","library_sha256","wave_sha256","dut","clock")})
        out.update(first=row, target=target, scan_cell=scan_cell, manifest_sha256=sha256(raw).hexdigest(),
                   reference_sha256=case.get("reference_sha256"), sdf_sha256=case.get("sdf_sha256"),
                   window_ps=[case["start_ps"],case["end_ps"]], signal_count=len(circuit.keys),
                   readers=versions, readers_agree=True if len(versions)==2 else None, diagnostics=count,
                   mcp_first_edge_point_read_ps=patched, target_levels_ps=bad[target],
                   reference_levels_ps=ref[target] if ref else None,
                   first_divergence_ps=divergence(bad[target],ref[target] if ref else None,t))
        trace = History(circuit, bad, ref).trace(target, t)
        if ref:
            unmatched = sorted(item for item in set(bad[clk]) ^ set(ref[clk]) if item[0]<=t)
            if unmatched:
                # Accept a missing/extra pulse only at a verified differing local capture.
                edges = {h["at_ps"] for h in trace["hypotheses"] if h["kind"]=="CLOCK_EDGE"}
                need(len(unmatched)<=2 and unmatched[0][0] in edges
                     and (len(unmatched)==1 or unmatched[0][1]!=unmatched[1][1]),
                     "unexplained reference clock difference")
        recheck = replay(args, case, circuit)
        out.update(trace, recheck=recheck, observation="CANDIDATES")
    except Unknown as exc:
        out["reason"] = str(exc)
    except KeyError as exc:
        out["reason"] = "missing mapping or input field "+str(exc)[:68]
    except Exception as exc:
        out["reason"] = type(exc).__name__
    return out


def public_view(result):
    """Allow only generated vocabulary, numbers and scalar levels before policy projection."""
    need(result["observation"] == "CANDIDATES", "unbound investigation")
    fields = ("observation", "disposition", "origin", "window_ps", "readers_agree", "first_divergence_ps")
    out = {k:result[k] for k in fields}
    first = ("pattern","cycle","shift_cycle","time_ps","expected","actual")
    hypothesis = ("id","kind","actual","reference","at_ps","onset_ps","check","falsify","evidence")
    capture = ("evidence_id","role","edge_ps","q_ps","level","scan_enable","reset_assertion_ps")
    out.update(first={k:result["first"][k] for k in first},
               scan_cell_mapped=result["scan_cell"] is not None, reference_used=bool(result["reference_sha256"]),
               hypotheses=[{k:a[k] for k in hypothesis} for a in result["hypotheses"]],
               captures=[{k:c[k] for k in capture} for c in result["captures"]],
               opened_at_ps=[p["at_ps"] for p in result["opened_by"]],
               masked_count=len(result["masked"]), violation_count=len(result["timing"]["violations"]),
               recheck_status=result["recheck"]["status"])
    return out
