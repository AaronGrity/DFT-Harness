"""Compare an operator-bound failing window with a second capture of the same experiment."""

from dft_agent.wave.gates import BINARY, STOPS, held
from dft_agent.wave.hdl import Unknown, need
from dft_agent.wave.scan_history import edges, value
from dft_agent.wave.scan_window import scan_samples, scan_scope
from dft_agent.wave.xtrace import explain


def _points(case, waves):
    clock = waves[case["clock"]]
    need(all(v in BINARY for _, v in clock), "unknown clock")
    ticks = edges(clock, case["edge"])
    need(ticks, "no effective clock edge")
    points = [(t, t + case["strobe_ps"]) for t in ticks]
    need(
        all(s < nxt for (_, s), nxt in zip(points, ticks[1:] + [case["end_ps"] + 1])),
        "strobe outside capture interval",
    )
    return points


def _x_samples(cone, waves, points):
    case = cone.case
    target, enable = case["target"], case["enable"]
    samples, gap, failure, trace = [], None, None, None
    need(len(case["expected"]) == len(points), "expected one compare symbol per active clock edge")
    for (edge, strobe), expected in zip(points, case["expected"]):
        en = value(waves, enable, strobe)
        observed = value(waves, target, strobe)
        row = dict(edge_ps=edge, at_ps=strobe, expected=expected, observed=observed, enable=en)
        samples.append(row)
        if en != ("0" if expected == "-" else "1") or held(waves[enable], strobe)[0] == strobe:
            gap = gap or dict(row, code="COMPARE_ENABLE")
            continue
        if expected == "-":
            continue
        if held(waves[target], strobe)[0] == strobe:
            gap = gap or dict(row, code="STROBE_RACE")
            continue
        if observed != expected and failure is None:
            code = {"x": "COMPARE_X", "z": "COMPARE_Z"}.get(observed, "WRONG_VALUE")
            failure = dict(row, path=target, code=code)
        if observed not in BINARY and trace is None:
            since = held(waves[target], strobe)[0]
            trace = dict(at_ps=strobe, onset_ps=since if since > case["start_ps"] else None)
            try:
                trace.update(explain(cone.graph, waves, target, strobe))
                need(trace["candidates"], "no upstream candidate")
            except Unknown:
                gap = gap or dict(row, code="UNRESOLVED_CONE")
                trace = dict(at_ps=strobe, candidates=[])
    result = dict(
        first_failure=failure,
        first_gap=gap,
        samples=samples,
        first_observed_x_ps=next((t for t, v in waves[target] if v == "x"), None),
    )
    if trace:
        result["trace"] = trace
    return result


def sample(cone, waves):
    points = _points(cone.case, waves)
    analyzer = scan_samples if cone.case["kind"] == "scan" else _x_samples
    result = analyzer(cone, waves, points)
    state = "failed" if result["first_failure"] else "unknown" if result["first_gap"] else "matched"
    return dict(result, state=state, edge_count=len(points))


def _x_scope(cone, bad, before, fixed):
    if bad[cone.case["enable"]] != fixed[cone.case["enable"]]:
        return "COMPARE_ENABLE_CHANGED"
    candidates = {c["path"] for c in before.get("trace", {}).get("candidates", [])}
    for key, gate in cone.graph.items():
        if gate.kind not in ("primary_input", *STOPS):
            continue
        # Only an observed X/Z candidate may become known. Preserve all other
        # inputs, including known portions of that candidate's waveform.
        for t in sorted({t for t, _ in bad[key] + fixed[key]}):
            a, b = value(bad, key, t), value(fixed, key, t)
            if a != b and not (key in candidates and a not in BINARY and b in BINARY):
                return "CONE_STIMULUS_CHANGED"


def compare(cone, bad, before, fixed, after):
    case = cone.case
    if not before["first_failure"]:
        return dict(status="NO_BASELINE")
    if bad[case["clock"]] != fixed[case["clock"]]:
        return dict(status="SCOPE_CHANGED", reason="CLOCK_CHANGED")
    reason = scan_scope(cone, bad, fixed) if case["kind"] == "scan" else _x_scope(cone, bad, before, fixed)
    if reason:
        return dict(status="SCOPE_CHANGED", reason=reason)
    if after["first_failure"]:
        return dict(status="STILL_FAILING")
    if before["first_gap"] and before["first_gap"]["code"] != "AMBIGUOUS_SELECTION":
        return dict(status="INCONCLUSIVE", reason="BASELINE_INCOMPLETE")
    if after["first_gap"]:
        return dict(status="INCONCLUSIVE", reason=after["first_gap"]["code"])
    if case["kind"] == "x":
        if not before.get("trace", {}).get("candidates"):
            return dict(status="INCONCLUSIVE", reason="NO_X_EVIDENCE")
        try:
            for row in after["samples"]:
                if row["enable"] == "1":
                    explain(cone.graph, fixed, case["target"], row["at_ps"])
        except Unknown:
            return dict(status="INCONCLUSIVE", reason="UNRESOLVED_CONE")
    return dict(status="WINDOW_MATCHES")
