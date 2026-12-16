"""Strict JSON, canonical bytes and field validation for local records."""

import hashlib
import json
import math
import re
from pathlib import Path

from dft_agent.core.errors import require


def unique_pairs(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("duplicate JSON key")
    return result


def same_json(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def compact(data):
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def sha(value):
    return hashlib.sha256(compact(value)).hexdigest()


def valid_sha(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def fields(doc, required, optional=()):
    required = set(required)
    require(
        isinstance(doc, dict) and required <= doc.keys() <= required.union(optional),
        "missing or unknown record fields",
    )


def text(value):
    return (
        isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 and c != "\n" for c in value)
    )


def names(values, *, empty=True):
    return (
        isinstance(values, list)
        and (empty or bool(values))
        and all(text(n) for n in values)
        and len(values) == len(set(values))
    )


def number(value):
    return type(value) in (int, float) and (type(value) is int or math.isfinite(value))


def schema(doc):
    require(
        isinstance(doc, dict) and type(doc.get("schema")) is int and doc["schema"] == 1, "expected schema 1"
    )


def parse(raw):
    doc = json.loads(raw, object_pairs_hook=unique_pairs)
    compact(doc)  # Reject non-finite numbers and unpaired surrogates.
    return doc


def load(path):
    return parse(Path(path).read_bytes().decode("utf-8"))
