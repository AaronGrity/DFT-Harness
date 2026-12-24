"""Evaluate one signal claim using facts already matched to a single scope."""

from dft_agent.checks.claims import compare_bits


def _bit(value):
    return type(value) is int and value in (0, 1)


def signal(rule: str, f: dict):
    """Return True for support, False for a counterexample, or None for insufficient facts."""
    if type(rule) is not str or type(f) is not dict:
        return None
    if rule == "SIG-01":
        # Legality covers driver ownership and the inout enable in this window.
        pair = (f.get("route"), f.get("legal"))
        if any(value is False for value in pair):
            return False
        return True if all(value is True for value in pair) else None
    if rule == "SIG-02":
        u, inv, low = f.get("u"), f.get("inv"), f.get("low")
        return bool(u ^ inv ^ low) if all(_bit(x) for x in (u, inv, low)) else None
    if rule == "SIG-03":
        # Callers align events and mark inconclusive indirect samples (D == SI) with '?'.
        return compare_bits(f.get("want"), f.get("seen"))
    if rule == "SIG-04" and f.get("direct") is True:
        states = f.get("want_states")
        if type(states) is not list or not 1 <= len(states) <= 4:
            return None
        if any(type(s) is not str or s not in ("00", "01", "10", "11") for s in states):
            return None
        if any(s in ("01", "10") for s in states):
            return False
        return True if f.get("complete") is True else None
    return controls(rule, f)


def reset_windows(f):
    """The local low-active reset must be masked in shift and follow afterwards."""
    return {window: compare_bits(want, f.get(window)) if f.get("model") == "or_n" else None
            for window, want in (("shift", "11"), ("follow", "01"))}


def controls(rule, f):
    if rule == "SIG-06" and f.get("model") == "or_n":
        # Both windows list local_n for source_n = 0, then source_n = 1.
        pair = reset_windows(f).values()
        if False in pair:
            return False
        return True if all(pair) else None
    if rule == "SIG-07" and f.get("stable") is True:
        paths = f.get("paths")
        if type(paths) is not list or not 1 <= len(paths) <= 256:
            return None
        # Each reachable state must cover the same source selection and every gate.
        for row in paths:
            if type(row) is not list or not 2 <= len(row) <= 32 or len(row) != len(paths[0]):
                return None
            if not all(_bit(value) for value in row):
                return None
        if any(all(row) for row in paths):
            return True
        return False if f.get("exhaustive") is True else None
    return None


def positions(finding: dict) -> dict:
    """One-based ordinals within a reviewed group. Never return names or raw bits."""
    state = finding["state"]
    if state not in ("unknown", "supported", "refuted"):
        return {}
    rule = finding["rule"]
    seen = finding["observed"]
    if rule == "SIG-02":
        return dict(condition="polarity")
    if rule == "SIG-06":
        # Only fixed protocol labels and verdicts leave the local review.
        values = reset_windows(seen)
        labels = {True: "supported", False: "refuted", None: "unknown"}
        result = dict(windows={k: labels[v] for k, v in values.items()})
        for key, value in (("violation_window", False), ("missing_window", None)):
            for window, measured in values.items():
                if measured is value:
                    result[key] = window
                    break
        return result
    if rule == "SIG-07" and state == "supported":
        return {"witness_at": next(i for i, row in enumerate(seen["paths"], 1) if all(row))}
    want = finding["expected"]
    if rule != "SIG-03" or not want or not seen:
        return {}
    found = {}
    for i, (expected, actual) in enumerate(zip(want, seen), 1):
        if expected == "-":
            continue
        if actual == "?":
            found.setdefault("missing_at", i)
        elif state == "refuted" and compare_bits(expected, actual) is False:
            found.setdefault("violation_at", i)
    return found
