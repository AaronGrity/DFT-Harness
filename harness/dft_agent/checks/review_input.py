"""Validate bounded site reviews. The operator supplies the file and pin independently."""

import hashlib
import re
from pathlib import Path

from dft_agent.core.errors import InputError, require
from dft_agent.core.files import read
from dft_agent.core.records import fields, parse, schema, valid_sha

GROUP = ("rule revision role mode domain stage protocol window view source_kind level "
         "review validation action candidates complete applies").split()
SCOPE = "rule role mode domain stage protocol window view source_kind".split()
ROW = "id group candidate field value origin ref".split()
SIGNALS = {
    "SIG-01": {"route", "legal"},
    "SIG-02": {"u", "inv", "low"},
    "SIG-03": {"want", "seen"},
    "SIG-04": {"direct", "want_states", "complete"},
    "SIG-06": {"model", "shift", "follow"},
    "SIG-07": {"paths", "stable", "exhaustive"},
}
DRC = {"DRC-01", "DRC-02", "DRC-09", "DRC-10"}
GUIDES = {"SIG-05", "SIG-08", "SIG-09", "SIG-10",
          "DRC-03", "DRC-04", "DRC-05", "DRC-06", "DRC-07", "DRC-08"}


def load_review(path: Path, pin: str) -> dict:
    """Check the supplied raw byte digest. The site must separately protect operator access."""
    require(valid_sha(pin), "缺少站点确认的规则摘要")
    require(isinstance(path, (str, Path)), "站点审阅路径无效")
    try:
        p = Path(path).absolute()
        raw = read(Path("/"), str(p.relative_to("/")), 2**20)
        require(hashlib.sha256(raw).hexdigest() == pin, "站点审阅材料已变化")
        doc = parse(raw.decode("utf-8"))
    except InputError:
        raise
    except (OSError, ValueError, RecursionError):
        raise InputError("站点审阅材料无法读取或解析") from None
    return validate(doc)


def label(value):
    return (type(value) is str and re.fullmatch(r"[A-Za-z0-9_.\[\],/-]{1,128}", value)
            and all(part not in ("", ".", "..") for part in value.split("/")))


def check_group(g):
    fields(g, GROUP)
    require(type(g["revision"]) is int and g["revision"] == 1, "规则版本未验证")
    require(all(label(g[key]) for key in SCOPE), "无效分组")
    rule, level = g["rule"], g["level"]
    require(rule in SIGNALS.keys() | DRC | GUIDES and valid_sha(g["review"]), "规则未核准")
    require(level in ("reviewed", "verified", "required"), "未知审核状态")
    require(valid_sha(g["validation"]) or (level == "reviewed" and g["validation"] is None), "缺少独立验证")
    require(rule not in GUIDES or level == "reviewed", "调查建议不可升级")
    allowed = ("build", "prepare") if rule in SIGNALS else ("close",)
    require(g["action"] in (allowed if level == "required" else ("advise",)), "动作超出授权")
    require(g["source_kind"] in ("port", "internal", "inserted") and type(g["complete"]) is bool
            and type(g["applies"]) in (bool, type(None)), "规则适用范围无效")

    events = g["window"].split(",")
    require(all(label(event) for event in events) and len(set(events)) == len(events), "事件序列无效")
    if rule == "SIG-03":
        # Each ref must already bind source events, their units and the local time base.
        require(not any(re.fullmatch(r"(?:\d+(?:\.\d+)?)?[munpf]?s", event) for event in events),
                "事件序列不能包含时间单位")
    candidates = g["candidates"]
    require(type(candidates) is list and len(candidates) <= 64 and all(label(c) for c in candidates)
            and len(set(candidates)) == len(candidates) and (candidates or rule not in SIGNALS), "候选无效")


def _bit(value):
    return type(value) is int and value in (0, 1)


def check_observation(row, groups):
    fields(row, ROW)
    index = row["group"]
    require(type(index) is int and 0 <= index < len(groups), "未知组")
    group = groups[index]
    require(label(row["candidate"]) and row["candidate"] in group["candidates"]
            and valid_sha(row["ref"]), "证据范围不符")
    field, value = row["field"], row["value"]
    require(type(field) is str and field in SIGNALS.get(group["rule"], ()), "未登记的观察字段")
    allowed = ("protocol",) if field in ("want", "want_states") else ("logic", "replay")
    require(row["origin"] in allowed, "来源未经独立验证")
    if field in ("u", "inv", "low"):
        ok = _bit(value)
    elif field in ("want", "seen", "shift", "follow"):
        length = len(group["window"].split(",")) if field in ("want", "seen") else 2
        alphabet = "01-" if field == "want" else "01XZ?"
        ok = type(value) is str and len(value) == length and all(bit in alphabet for bit in value)
    elif field == "model":
        ok = value == "or_n"
    elif field == "want_states":
        ok = (type(value) is list and 0 < len(value) <= 4
              and all(state in ("00", "01", "10", "11") for state in value))
    elif field == "paths":
        ok = (type(value) is list and 0 < len(value) <= 256
              and all(type(path) is list and 2 <= len(path) <= 32 and all(_bit(x) for x in path)
                      for path in value)
              and len({len(path) for path in value}) == 1)
    else:
        ok = type(value) is bool and (field != "exhaustive" or not value or row["origin"] == "logic")
    require(ok, "观察值无效")


def validate(doc: dict) -> dict:
    """Validate structure only. Reviewers attest each referenced record and its provenance."""
    schema(doc)
    fields(doc, ("schema", "subject", "groups", "observations"))
    subject, groups, rows = doc["subject"], doc["groups"], doc["observations"]
    fields(subject, ("design", "instance", "version", "topology", "release", "sources"))
    require(valid_sha(subject["sources"]) and all(label(v) for v in subject.values()), "工程身份无效")
    require(type(groups) is list and 0 < len(groups) <= 64
            and type(rows) is list and len(rows) <= 4096, "规模超限")
    unique = set()
    for group in groups:
        check_group(group)
        identity = tuple(group[key] for key in SCOPE)
        require(identity not in unique, "重复分组")
        unique.add(identity)
    ids = set()
    for row in rows:
        check_observation(row, groups)
        require(label(row["id"]) and row["id"] not in ids, "证据编号无效")
        ids.add(row["id"])
    return doc
