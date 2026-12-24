"""Combine scoped observations and judge a single protocol claim."""

import json

from dft_agent.core.errors import InputError, require
from dft_agent.core.records import compact, same_json


def _identity(record):
    """Reject Python values that JSON silently coerces, such as tuples or integer keys."""
    try:
        encoded = compact(record)
        if json.loads(encoded) == record:
            return encoded
    except (TypeError, ValueError, RecursionError):
        pass
    raise InputError("证据记录格式无效")


def _label(value):
    return type(value) is str and value and value == value.strip() and value.isprintable()


def merge_facts(scope: dict, rows: list) -> tuple[dict, dict, list]:
    """Match one exact scope. Callers supply normalized units and separate expected and observed fields."""
    require(type(scope) is dict and scope and type(rows) is list, "证据范围或列表无效")
    _identity(scope)
    groups, known = {}, {}
    for row in rows:
        require(type(row) is dict and {"scope", "id", "field", "value"} <= row.keys(), "证据记录缺少字段")
        require(type(row["scope"]) is dict and row["scope"], "证据范围无效")
        ref, field = row["id"], row["field"]
        require(_label(ref) and _label(field), "证据编号或字段无效")
        identity = _identity(row)
        require(known.setdefault(ref, identity) == identity, "证据编号复用")
        if same_json(row["scope"], scope):
            groups.setdefault(field, {})[ref] = row["value"]

    values, conflicts, refs = {}, {}, []
    for field, sources in groups.items():
        refs.extend(sources)
        if len({compact(value) for value in sources.values()}) == 1:
            values[field] = next(iter(sources.values()))
        else:
            conflicts[field] = sorted(sources)
    return values, conflicts, sorted(refs)


def state(applies, future: bool, conflicts: dict, verdict) -> str:
    """Only missing evidence can defer an applicable, unconflicted claim."""
    require(applies is None or type(applies) is bool, "适用条件无效")
    require(verdict is None or type(verdict) is bool, "判断值无效")
    require(type(future) is bool and type(conflicts) is dict, "证据阶段或冲突记录无效")
    if applies is False:
        return "not_applicable"
    if conflicts:
        return "conflict"
    if applies is None:
        return "unknown"
    if verdict is None:
        return "deferred" if future else "unknown"
    return "supported" if verdict else "refuted"


def compare_bits(want: str, seen: str):
    """Compare aligned events. A forbidden sample refutes the claim even if another is missing."""
    if (type(want) is not str or type(seen) is not str or not want or len(want) != len(seen)
            or set(want) - set("01-") or set(seen) - set("01XZ?")):
        return None
    pairs = [(a, b) for a, b in zip(want, seen) if a != "-"]
    if any(b != "?" and a != b for a, b in pairs):
        return False
    return True if pairs and all(b != "?" for a, b in pairs) else None
