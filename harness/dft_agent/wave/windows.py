"""Local claims about one normalized window. Never certify its origin or completeness."""
from decimal import Decimal

from dft_agent.wave.gates import BINARY, logic


def _check(condition):
    if not condition:
        raise ValueError("无效采样记录，请核对单一窗口、时间单位、有效沿和采样顺序")


def _bit(value):
    return type(value) is int and value in (0, 1)


def _outputs(op, b):
    """Evaluate the same point twice, with the same side inputs."""
    _check(op in ("AND", "OR", "XOR", "MUX"))
    if b in ("?", "X", "Z"):
        return None
    if op == "MUX" and type(b) is str and len(b) == 2 and all(v in BINARY for v in b):
        rest = [b[1], b[0]]  # external order d0,d1, internal mux takes d1 first
    else:
        _check(_bit(b))
        rest = [str(b)] * (2 if op == "MUX" else 1)
    return [logic(op.lower(), [s, *rest]) for s in BINARY]


def _sensitivity(data):
    _check(set(data) == {"kind", "unit", "complete", "rows"} and data["unit"] in ("ns", "ps"))
    factor = 1000 if data["unit"] == "ns" else 1
    previous, enabled = -1, 0
    witness = gap = None
    for row in data["rows"]:
        _check(type(row) is list and len(row) == 4)
        time, gate, branch, compare = row
        _check(type(time) in (int, float, Decimal) and (_bit(compare) or compare == "?"))
        t = Decimal(str(time))
        _check(t.is_finite() and 0 <= t < 2**63 and t.as_tuple().exponent >= -24
               and len(t.as_tuple().digits) <= 24)
        ps = t * factor
        _check(previous < ps < 2**63 and ps == int(ps))
        previous = int(ps)
        values = _outputs(gate, branch)
        if compare == 0:
            continue
        if compare == 1:
            enabled += 1
        if compare == "?" or values is None:
            if gap is None:
                gap = (previous, "sample_enable" if compare == "?" else "sample_branch")
        elif values[0] != values[1] and witness is None:
            witness = (previous, values)
    common = dict(enabled=enabled, first_gap_ps=gap[0] if gap else None)
    if witness is not None:
        return dict(state="supported", at_ps=witness[0], outputs=witness[1], action="trace_witness", **common)
    if gap:
        return dict(state="unknown", at_ps=gap[0], action=gap[1], **common)
    if not enabled or not data["complete"]:
        return dict(state="unknown", at_ps=None, action="extend_window", **common)
    return dict(state="refuted", at_ps=None, action="record_masking", **common)


def _scan(data):
    _check(set(data) == {"kind", "edge", "complete", "rows"} and data["edge"] in ("r", "f"))
    failure = gap = None
    count = 0
    for index, row in enumerate(data["rows"], 1):
        _check(type(row) is str and len(row) == 5 and row[0] in "rf" and not set(row[1:]) - set("01?XZ"))
        edge, se, si, d, q = row
        if edge != data["edge"]:
            continue
        count += 1
        if se not in BINARY or q == "?":
            gap = gap or (index, "sample_edge")
            continue
        source = "SI" if se == "1" else "D"
        expected = si if se == "1" else d
        if expected == "?":
            gap = gap or (index, "sample_edge")
        elif expected not in BINARY or expected != q:
            failure = failure or (index, source, expected, q)
        elif si not in BINARY or d not in BINARY:
            gap = gap or (index, "sample_edge")
        elif si == d:
            gap = gap or (index, "differentiate_inputs")
    common = dict(active_edges=count, first_gap_row=gap[0] if gap else None)
    if failure:
        index, source, expected, q = failure
        return dict(state="refuted", row=index, selected=source, expected=expected, observed=q,
                    action="inspect_scan" if source == "SI" else "inspect_capture", **common)
    if gap:
        return dict(state="unknown", row=gap[0], action=gap[1], **common)
    if not count or not data["complete"]:
        return dict(state="unknown", row=None, action="extend_window", **common)
    return dict(state="supported", row=None, action="retain_window", **common)


def evaluate(data):
    """Existential X sensitivity and universal scan agreement have different precedence."""
    _check(type(data) is dict and type(data.get("complete")) is bool
           and type(data.get("rows")) is list and 0 < len(data["rows"]) <= 65536)
    kind = data.get("kind")
    _check(kind in ("x", "scan"))
    result = _sensitivity(data) if kind == "x" else _scan(data)
    return dict(result, claim="x_sensitivity" if kind == "x" else "scan_edge_agreement",
                evidence="caller_supplied", complete=data["complete"], root_cause_confirmed=False,
                execution_authorized=False, signoff_granted=False)
