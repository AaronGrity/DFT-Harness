"""Assess occurrence identity and clean checks from scoped original DRC evidence."""

SCOPE = ("inputs", "release", "design", "instance", "view", "stage", "mode",
         "run", "attempt", "round", "rule", "object")


def _positive(value):
    return type(value) is int and value > 0


def _label(value):
    return type(value) is str and value and value == value.strip() and value.isprintable()


def same_occurrence(a: dict, b: dict):
    """Compare native occurrence numbers only within one fully identified check."""
    if type(a) is not dict or type(b) is not dict:
        return None
    missing = False
    for key in SCOPE:
        valid = _positive if key in ("attempt", "round") else _label
        if not valid(a.get(key)) or not valid(b.get(key)):
            missing = True
        elif a[key] != b[key]:
            return False
    if missing:
        return None
    if _positive(a.get("occurrence")) and _positive(b.get("occurrence")):
        return a["occurrence"] == b["occurrence"]
    # Different locations can still be references to a single occurrence.
    if (_label(a.get("log_sha256")) and a["log_sha256"] == b.get("log_sha256")
            and _positive(a.get("line")) and _positive(b.get("line")) and a["line"] == b["line"]):
        return True
    return None


def _event(record):
    """Accept a normalized event identifier or a located original violation."""
    if type(record) is dict:
        return _positive(record.get("line")) or _label(record.get("id")) or _label(record.get("rule"))
    return _label(record)


def clean_check(check: dict):
    """A single scoped violation refutes clean. Support requires full original coverage."""
    if type(check) is not dict or check.get("scope_ok") is not True:
        return None
    events = check.get("events")
    if type(events) is not list:
        return None
    if any(_event(event) for event in events):
        return False
    if "rule_window" in check or check.get("coverage") in ("observed_only", "restricted"):
        return None
    if any(check.get(k) is not True for k in ("enabled", "started", "finished", "complete")):
        return None
    if type(check.get("unparsed")) is not int or check["unparsed"] != 0:
        return None
    if not events and check.get("ignored") == [] and check.get("waived") == []:
        return True
    return None
