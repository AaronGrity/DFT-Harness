"""Check simple non-inverting shift segments independently of register selection."""

from dft_agent.wave.gates import BINARY, held
from dft_agent.wave.hdl import need
from dft_agent.wave.scan_history import value
from dft_agent.wave.windows import evaluate


def scan_chain(cone):
    """Walk backward from SO. Reject skipped, repeated or ambiguous links."""
    case, graph = cone.case, cone.graph
    seen, reverse = set(), []

    def upstream(key):
        while key not in cone.outputs and key != case["scan_in"]:
            need(key not in seen, "cyclic scan path")
            seen.add(key)
            gate = graph[key]
            need(
                gate.kind in ("assign", "port", "buf") and gate.delay == 0 and len(gate.inputs) == 1,
                "scan segment requires direct zero-delay non-inverting links",
            )
            key = gate.inputs[0]
        return key

    key = upstream(case["target"])
    while key in cone.outputs:
        cell = cone.outputs[key]
        need(cell not in seen, "repeated scan cell")
        seen.add(cell)
        model = cone.models[cell]
        need(
            "si" in model and model["edge"] == case["edge"] and 0 <= model["cq_ps"] < case["strobe_ps"],
            "incompatible scan cell model",
        )
        key = upstream(cell + "/" + model["si"])
        reverse.append((cell, key))
    need(
        key == case["scan_in"]
        and graph[key].kind == "primary_input"
        and 0 < len(reverse) == len(cone.models),
        "scan segment not fully connected",
    )
    return list(reversed(reverse))


def _cell(cone, waves, previous, edge, strobe, cell, source):
    model = cone.models[cell]
    pins = {r: cell + "/" + model[r] for r in ("si", "d", "q", "ck", "se", "reset") if r in model}
    before = edge - 1
    si, d, se = (value(waves, pins[k], before) for k in ("si", "d", "se"))
    driver = value(waves, source, before)
    q = value(waves, pins["q"], strobe)
    selected = str(int(se == model["se_active"])) if se in BINARY else "?"
    row = dict(
        cell=cell,
        source=source,
        driver=driver,
        si=si,
        d=d,
        q=q,
        se=se,
        edge_ps=edge,
        sample_ps=before,
        at_ps=strobe,
        q_due_ps=edge + model["cq_ps"],
    )
    clk = waves[cone.case["clock"]]
    if [p for p in waves[pins["ck"]] if previous <= p[0] <= strobe] != [
        p for p in clk if previous <= p[0] <= strobe
    ]:
        return dict(row, gap="LOCAL_CLOCK")
    if "reset" in pins:
        resets = waves[pins["reset"]]
        if (
            held(resets, previous)[1] != str(1 - int(model["reset_active"]))
            or held(resets, strobe)[0] > previous
        ):
            return dict(row, gap="RESET_ACTIVE")
    if (
        any(held(waves[k], edge)[0] == edge for k in (pins["si"], pins["se"], pins["d"], source))
        or selected == "?"
    ):
        return dict(row, gap="UNSTABLE_INPUT")
    if selected == "0":
        return dict(row, failure="NOT_SHIFTING", path=pins["se"], expected=model["se_active"], observed=se)
    # A link can be broken even if the register correctly captured its own SI.
    if driver not in BINARY:
        return dict(row, gap="UNKNOWN_DRIVER")
    if si != driver:
        return dict(row, failure="LINK_MISMATCH", path=pins["si"], expected=driver, observed=si)
    if q != si:
        return dict(row, failure="CAPTURE_MISMATCH", path=pins["q"], expected=si, observed=q)
    # A Q that toggles between strobes and returns before the next capture
    # can fool two correct samples. Check the entire interval since the last one.
    prior = value(waves, pins["q"], previous)
    changes = [(t, level) for t, level in waves[pins["q"]] if previous < t <= strobe]
    if changes != ([(row["q_due_ps"], si)] if prior != si else []):
        return dict(row, gap="Q_TIMING")
    return row


def scan_samples(cone, waves, points):
    case = cone.case
    rows, local = [], {cell: [] for cell, _ in cone.links}
    failures, gaps = [], []
    polarity = "r" if case["edge"] == "posedge" else "f"
    previous = case["start_ps"]
    for edge, strobe in points:
        for cell, source in cone.links:
            row = _cell(cone, waves, previous, edge, strobe, cell, source)
            rows.append(row)
            if "failure" in row:
                event = dict(row, code=row["failure"], strobe_ps=strobe)
                if event["code"] in ("NOT_SHIFTING", "LINK_MISMATCH"):
                    event["at_ps"] = row["sample_ps"]
                failures.append(event)
            if "gap" in row:
                gaps.append(dict(row, code=row["gap"]))
            # Exclude ambiguous samples from register-selection claims.
            valid = "gap" not in row and row.get("failure") != "NOT_SHIFTING"
            bits = polarity + ("1" + row["si"] + row["d"] + row["q"]).upper()
            local[cell].append(bits if valid else polarity + "????")
        observed = value(waves, case["target"], strobe)
        if observed != row["q"] and "gap" not in row:
            failures.append(
                dict(
                    code="OUTPUT_MISMATCH",
                    path=case["target"],
                    cell=cell,
                    edge_ps=edge,
                    at_ps=strobe,
                    expected=row["q"],
                    observed=observed,
                )
            )
        previous = strobe
    checks = {}
    for cell, bits in local.items():
        result = evaluate(dict(kind="scan", edge=polarity, complete=True, rows=bits))
        checks[cell] = dict(state=result["state"], action=result["action"], rows=bits)
        i = result["first_gap_row"]
        if i and bits[i - 1][1] != "?":
            gaps.append(
                dict(
                    code="AMBIGUOUS_SELECTION", cell=cell, edge_ps=points[i - 1][0], at_ps=points[i - 1][1]
                )
            )
    failure = min(failures, key=lambda event: event["at_ps"], default=None)
    gap = min(gaps, key=lambda event: event["at_ps"], default=None)
    return dict(
        first_failure=failure,
        first_gap=gap,
        samples=rows,
        local_checks=checks,
        chain=[cell for cell, _ in cone.links],
    )


def scan_scope(cone, bad, fixed):
    """Pin external excitation, the local controls and the starting shift contents."""
    fields = {cone.case["scan_in"]}
    for cell, _ in cone.links:
        model = cone.models[cell]
        q = cell + "/" + model["q"]
        if bad[q][0] != fixed[q][0]:
            return "INITIAL_STATE_CHANGED"
        fields.update(cell + "/" + model[r] for r in ("d", "ck", "se", "reset") if r in model)
    if any(bad[path] != fixed[path] for path in fields):
        return "SHIFT_STIMULUS_CHANGED"
