"""Read-only, four-state evidence for the first observed X at a selected signal."""

import json
from hashlib import sha256
from importlib import import_module
from importlib.metadata import version

from dft_agent.wave.gates import (
    BINARY,
    CONTROLLING,
    NAME,
    STOPS,
    Cone,
    held,
    logic,
    mask_witness,
)
from dft_agent.wave.hdl import (
    Unknown,
    absolute,
    compile_netlist,
    components,
    need,
)


def observed_masks(graph, levels, end):
    """First observed block per input and gate, even when the target never changes."""
    masks = {}
    for key, gate in graph.items():
        if len(gate.inputs) < 2:
            continue
        times = {t for p in gate.inputs for t, _ in levels[p] if t + gate.delay <= end}
        for t in sorted(times):
            values = [held(levels[p], t)[1] for p in gate.inputs]
            observed = held(levels[key], t + gate.delay)[1]
            if observed in BINARY and observed == logic(gate.kind, values):
                for i, value in enumerate(values):
                    if value not in BINARY:
                        masks.setdefault((key, i), mask_witness(key, gate, i, values, observed, t))
    return list(masks.values())


def explain(graph, levels, target, when):
    steps, masked, opened, sources = [], [], [], {}
    seen = set()

    def walk(key, t):
        if (key, t) in seen:
            return
        need(len(seen) < 256, "too many delayed paths")
        seen.add((key, t))
        gate = graph[key]
        since, v = held(levels[key], t)
        if gate.kind in ("primary_input", "constant") or gate.kind in STOPS:
            if v not in BINARY:
                sources[(key, since)] = dict(path=key, level=v, kind=gate.kind, observed_since_ps=since,
                                             file=gate.file, line=gate.line,
                                             onset_ps=since if since > levels[key][0][0] else None)
            return
        u = t - gate.delay
        data = [held(levels[p], u) for p in gate.inputs]
        values = [entry[1] for entry in data]
        need(logic(gate.kind, values) == v, "gate model and waveform disagree at " + key)
        if v not in BINARY and since == t and since > levels[key][0][0]:
            before = [held(levels[p], u-1)[1] for p in gate.inputs]
            need(logic(gate.kind, before) == held(levels[key], t-1)[1],
                 "input and output transition timing disagree at " + key)
        active = set(range(len(values))) if v not in BINARY else set()
        if gate.kind == "mux" and active:
            if values[0] in BINARY:
                active = {1 if values[0] == "1" else 2}
            elif values[1] == values[2]:
                active = {1, 2}
        uncertain = []
        for i, (child, val) in enumerate(zip(gate.inputs, values)):
            if val not in BINARY:
                if i in active:
                    uncertain.append(child)
                else:
                    masked.append(mask_witness(key, gate, i, values, v, u))
        if v in BINARY:
            for child, val in zip(gate.inputs, values):
                if val in BINARY:
                    walk(child, u)
            return
        steps.append(dict(output=key, at_ps=t, level=v, kind=gate.kind, input_ps=u, delay_ps=gate.delay,
                          inputs=dict(zip(gate.inputs, values)), file=gate.file, line=gate.line))
        blocker = CONTROLLING.get(gate.kind)
        for i, (child, (stamp, val)) in enumerate(zip(gate.inputs, data)):
            if (val in BINARY and stamp == u and stamp > levels[child][0][0]
                    and any(held(levels[p], u-1)[1] not in BINARY for p in uncertain)):
                prev = held(levels[child], u-1)[1]
                if prev == blocker or (gate.kind == "mux" and i == 0 and prev in BINARY):
                    opened.append(dict(path=child, at_ps=u, previous=prev, level=val, output=key))
            if i in active:
                walk(child, u)

    walk(target, when)
    return dict(steps=steps, candidates=sorted(sources.values(), key=lambda s: (s["observed_since_ps"], s["path"])),
                masked=masked, opened_by=opened)


def inspect_x(args, manifest, project_id=None):
    out = dict(observation="INCONCLUSIVE", disposition="OPEN")
    try:
        raw = manifest.read_bytes()
        case = json.loads(raw)
        need(type(case["schema"]) is int and case["schema"] == 1 and
             case["origin"] in ("synthetic", "simulation"), "manifest schema")
        need(all(isinstance(case[k], str) and case[k].strip()
                 for k in ("design", "mode", "project_id", "dut", "target", "clock")), "unbound case")
        need(project_id is None or case["project_id"] == project_id, "project mismatch")
        target, clock, dut = case["target"], case["clock"], case["dut"]
        start, end = case["start_ps"], case["end_ps"]
        need(type(start) is int and type(end) is int and 0 <= start < end, "invalid time window")
        need(args.wave and args.netlist and all(NAME.fullmatch(s) for s in dut.split(".")),
             "wave, netlist and simulation scope required")
        need(target != clock and all(NAME.fullmatch(s) for s in components(clock))
             and absolute(components(clock)) == clock, "invalid clock mapping")
        comp, top, diagnostics = compile_netlist(args, case)
        if "registers" in case:
            from dft_agent.wave.pattern_trace import Circuit, annotations
            from dft_agent.wave.scan_history import History
            need("compare" not in case, "use diagnose-pattern for mapped comparisons")
            cone = Circuit(comp,top,dict(case, compare=dict(target=target)),annotations(args,case))
            graph, keys = cone.graph, cone.keys
            out.update(sdf_sha256=case.get("sdf_sha256"))
        else:
            need(not getattr(args, "sdf", None) and "sdf_sha256" not in case, "SDF requires declared registers")
            cone = Cone(comp, top, case)
            cone.scalar(components(clock), "clock")
            graph = cone.build(target)
            keys = [target, clock, *(k for k in graph if k not in (target, clock) and k not in cone.literals)]
        names = [dut + k.replace("/", ".") for k in keys]
        probe = import_module("integrations.wave-mcp.c27")
        try:
            reading, versions, first = probe.capture(
                args.wave, dict(case, signal=names[0], clock=names[1]), args.backend, names[2:])
        except KeyError:
            raise Unknown("missing waveform signal") from None
        except Exception as exc:
            raise Unknown(probe.diagnostic(exc)) from None
        data, clk, samples, *others = reading
        need(probe.sample(data, clk) == samples, "clock samples disagree with transitions")
        levels = dict(zip(keys, [data, clk, *others], strict=True))
        levels.update({key: [(start, driver.constant)] for key, driver in cone.literals.items()})
        out.update(origin=case["origin"], project_id=case["project_id"], mode=case["mode"],
                   design=case["design"], manifest_sha256=sha256(raw).hexdigest(),
                   netlist_sha256=case["netlist_sha256"], library_sha256=case["library_sha256"],
                   wave_sha256=case["wave_sha256"], target=target, clock=clock, dut=dut,
                   window_ps=[start, end], readers=versions, readers_agree=True if len(versions) == 2 else None,
                   pyslang=version("pyslang"), diagnostics=diagnostics, signal_count=len(keys) if "registers" in case else len(graph)-len(cone.literals),
                   target_levels_ps=data, rising_samples_ps=samples, mcp_first_edge_point_read_ps=first,
                   clock_has_unknown=any(v not in BINARY for _, v in clk),
                   x_at_rising_edges_ps=[t for t, v in samples if v == "x"])
        i = next((i for i, (_, v) in enumerate(data) if v == "x"), None)
        if i is None:
            out.update(observation="Z_AT_TARGET" if any(v == "z" for _, v in data) else "NO_X_IN_WINDOW",
                       first_observed_x_ps=None, x_onset_ps=None, x_end_ps=None, candidates=[],
                       steps=[], opened_by=[], masked=observed_masks(graph, levels, end))
            return out
        when = data[i][0]
        out.update(first_observed_x_ps=when, x_onset_ps=when if i else None,
                   x_end_ps=data[i+1][0] if i+1 < len(data) else None)
        need(i > 0, "target already X at window start")
        if "registers" in case:
            trace = History(cone,levels,None).trace(target,when)
            sources = [dict(path=h["path"], kind=h["kind"], level=h["actual"],
                            observed_since_ps=held(levels[h["path"]],h["at_ps"])[0],
                            onset_ps=h["onset_ps"], hypothesis=h["id"]) for h in trace["hypotheses"]]
            out.update(trace, candidates=sources)
        else:
            out.update(explain(graph, levels, target, when))
        need(out["candidates"], "no verified X boundary")
        for idx, source in enumerate(out["candidates"], 1):
            source["evidence_id"] = f"X{idx}"
        out["observation"] = ("MULTIPLE_CANDIDATES" if len(out["candidates"]) > 1 else
                              "BOUNDARY_CANDIDATE" if out["candidates"][0]["kind"] in (*STOPS, "BOUNDARY") else
                              "HIGH_IMPEDANCE_CANDIDATE" if out["candidates"][0]["level"] == "z"
                              else "LITERAL_X_CANDIDATE" if out["candidates"][0]["kind"] == "constant"
                              else "SINGLE_CANDIDATE")
    except Unknown as exc:
        out["reason"] = str(exc)
    except Exception as exc:
        out["reason"] = type(exc).__name__
    return out


def public_view(result):
    """Strip all names, paths, digests and free text before field-level policy checks."""
    allowed = ("observation", "origin", "disposition", "window_ps", "x_onset_ps", "clock_has_unknown",
               "first_observed_x_ps", "x_end_ps", "readers_agree", "x_at_rising_edges_ps")
    public = {k: result[k] for k in allowed if k in result}
    if "candidates" in result:
        source_fields = ("evidence_id", "kind", "level", "observed_since_ps", "onset_ps")
        public.update(candidate_count=len(result["candidates"]), masked_count=len(result["masked"]),
                      opened_at_ps=[x["at_ps"] for x in result["opened_by"]],
                      candidates=[{k: item[k] for k in source_fields} for item in result["candidates"]])
    return public
