"""Compare raw asynchronous control and Q events over one preselected time window."""
import re
from importlib import import_module

from dft_agent.wave.hdl import Unknown, components, need


def value_at(events, when):
    return next(v for t, v in reversed(events) if t <= when)


def active_pulses(events, active):
    return [(t, stop) for (_, prev), (t, value), (stop, after) in zip(events, events[1:], events[2:])
            if prev == after != active and value == active]


def classify(out, active, delay):
    levels = out["levels_ps"]
    if any(value not in ("0", "1") for rows in levels.values() for _, value in rows):
        raise Unknown("X/Z in observation window")
    for k, polarity in active.items():
        need(levels[k][0][1] != polarity and levels[k][-1][1] != polarity,
             "control or source active at window boundary")
    pulses = {key: active_pulses(levels[key], val) for key, val in active.items()}
    out["pulses_ps"] = pulses
    source, control = pulses["source"], pulses["control"]
    if not source and not control:
        return "NO_ACTIVE_PULSE_IN_WINDOW"
    need(len(source) == 1 and len(control) <= 1, "ambiguous pulse pairing")
    start, end = source[0]
    need(start - delay >= levels["source"][0][0] and end + delay <= out["window_ps"][1],
         "window too short for delay budget")
    if not control:
        return "SOURCE_PULSE_ONLY_IN_WINDOW"
    low, high = control[0]
    need(0 <= low - start <= delay and 0 <= high - end <= delay, "pulse outside delay budget")
    out["observed_delay_ps"] = dict(assertion=low-start, release=high-end)
    need(not any(start <= t <= high for t, _ in levels["clock"][1:]), "clock transition overlaps pulse")
    transitions = [(t, v) for t, v in levels["q"][1:] if start <= t <= high]
    if not transitions:
        return "CONTROL_PULSE_WITHOUT_Q_TRANSITION"
    need(len(transitions) == 1 and low <= transitions[0][0] < high, "ambiguous Q timing")
    need(transitions[0][1] == out["expected_q"], "Q transition contradicts control polarity")
    out["q_transition_ps"], out["q_after"] = transitions[0]
    out["same_tick_as_control"] = transitions[0][0] == low
    return "CONTROL_PULSE_WITH_Q_TRANSITION"


def observe(netlist, traces, window, wave, backend):
    probe = import_module("integrations.wave-mcp.c27")
    begin, end, delay, marker = (window[k] for k in ("start_ps", "end_ps", "max_delay_ps", "marker_ps"))
    need(all(type(x) is int for x in (begin, end, delay, marker))
         and 0 <= begin < end and begin <= marker <= end and 0 <= delay <= end-begin, "invalid window")
    selected = [(trace, path) for trace in traces if trace["id"] == window["id"]
                for path in trace["paths"] if path["path"] == window["load"]]
    need(len(selected) == 1, "wave target not in selected report")
    trace, path = selected[0]
    spec = netlist.case["sequential"][path["cell"]]
    clock = spec["clock"]
    netlist.connection(components(path["path"]), clock, netlist.ast.ArgumentDirection.In)
    dut = window["dut"]
    need(re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*", dut), "invalid simulation scope")

    def signal(pin):
        segments = pin[1:].split("/")
        need(all(re.fullmatch(r"[A-Za-z_$][\w$]*", s) for s in segments), "wave name needs explicit mapping")
        return ".".join([dut, *segments])

    names = dict(source=signal(trace["source"]["pin"]), control=signal(path["control"]),
                 q=signal(path["q"]), clock=signal(path["control"].rsplit("/", 1)[0] + "/" + clock))
    need(len(set(names.values())) == 4, "ambiguous signal mapping")
    try:
        reading, versions, first = probe.capture(
            wave, dict(window, signal=names["source"], clock=names["clock"]), backend,
            (names["control"], names["q"]))
    except Exception as exc:
        raise Unknown(probe.diagnostic(exc)) from None
    source, clk, samples, control, q = reading
    need(samples == probe.sample(source, clk), "clock samples disagree with transitions")
    levels = dict(source=source, clock=clk, control=control, q=q)
    active = dict(source=path["source_active_level"], control=path["active_level"])
    out = dict(id=window["id"], load=window["load"], signals=names, active_levels=active,
               expected_q="0" if spec["kind"] == "reset" else "1",
               window_ps=[begin, end], wave_sha256=window["wave_sha256"], readers=versions,
               readers_agree=True if len(versions) == 2 else None, mcp_first_edge_point_read_ps=first,
               levels_ps=levels, max_delay_ps=delay, observation="INCONCLUSIVE",
               marker=dict(time_ps=marker, **{k: value_at(v, marker) for k, v in levels.items()}),
               rising_samples_ps={k: probe.sample(v, clk) for k, v in levels.items() if k != "clock"})
    try:
        out["observation"] = classify(out, active, delay)
    except Unknown as err:
        out["reason"] = str(err)
    return out
