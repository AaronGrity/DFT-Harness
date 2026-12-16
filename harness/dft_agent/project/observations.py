"""Compare expanded exports with a reviewed manifest, offline.

The caller supplies reviewed source registrations, never provenance from
CSV cells. ancestors lists all parent IDs from root to immediate parent.
An explicit empty list identifies an original source. Missing means unknown.
"""
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from pathlib import Path

from dft_agent.project.profiles import local

INSTANCE = ("configuration", "path", "definition")
LINK = ("configuration", "from_instance", "from", "to_instance", "to", "direction", "group")
BIT = re.compile(r"[A-Za-z_][A-Za-z_0-9$]*\[(?:0|[1-9][0-9]*)\]")


def _name(value):
    return isinstance(value, str) and bool(value) and not any(c.isspace() for c in value)


def _reviewed(row):
    return (isinstance(row, dict) and type(row.get("schema")) is int
            and row["schema"] == 1 and row.get("reviewed") is True
            and _name(row.get("version")))


def _lineage(row):
    if not _reviewed(row) or not _name(row.get("source")):
        return set()
    parents = row.get("ancestors")
    if not isinstance(parents, list) or not all(map(_name, parents)):
        return set()
    root = parents[0] if parents else row["source"]
    if row.get("root", root) != root:
        return set()
    ids = set(parents) | {row["source"]}
    return ids if len(ids) == len(parents) + 1 else set()


def read_export(path: Path, source: dict) -> list[dict]:
    """Require an approved raw SHA-256 digest and expanded CSV with one exact field set, in any order."""
    if not _reviewed(source) or not _name(source.get("id")):
        raise ValueError("expected a reviewed schema 1 source")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if source.get("sha256") != digest:
        raise ValueError("missing or mismatched registered export digest")
    rows = []
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        fields = next(reader, [])
        if sorted(fields) not in (sorted(INSTANCE), sorted(LINK)):
            return []
        for cells in reader:
            if not cells:
                continue
            if len(cells) != len(fields):
                return []
            row = dict(zip(fields, cells))
            row.update(schema=1, source=source["id"], version=source["version"],
                       reviewed=True, ancestors=source.get("ancestors"),
                       sha256=digest, line=reader.line_num, file=source.get("path", path.name))
            if "root" in source:
                row["root"] = source["root"]
            if _lineage(row):
                row["root"] = (row["ancestors"] or [row["source"]])[0]
            else:
                row["root"] = None
            row["synthetic"] = source.get("synthetic", False)
            rows.append(row)
    except (UnicodeError, csv.Error):
        return []
    return rows


def _valid(row):
    fields = INSTANCE if "path" in row else LINK
    if not all(_name(row.get(k)) for k in fields):
        return False
    paths = ("path",) if fields == INSTANCE else ("from_instance", "to_instance")
    if any(part in ("", ".", "..") for key in paths for part in row[key].split("/")):
        return False
    if fields == INSTANCE:
        return not any(k in row for k in LINK[1:])
    return (row["direction"] in ("forward", "reverse", "bidirectional")
            and all(BIT.fullmatch(row[k]) for k in ("from", "to")))


def _index(rows):
    index = defaultdict(list)
    lineage = set()
    for row in rows:
        ids = _lineage(row)
        if not ids or not _valid(row):
            return {}, set()
        lineage.update(ids)
        if "path" in row:
            key = ("instance", row["configuration"], row["path"])
            value = (row["definition"],)
        else:
            key = ("bit", row["configuration"], row["group"], row["from_instance"], row["from"])
            value = (row["direction"], row["to_instance"], row["to"])
        index[key].append(value)
    return index, lineage


def compare(expected: list[dict], actual: list[dict]) -> dict:
    """A repeated driver within one group is ambiguous even if values agree."""
    if not isinstance(expected, list) or not isinstance(actual, list):
        raise ValueError("expected two arrays of observations")
    want, left = _index(expected)
    got, right = _index(actual)
    result = dict(schema=1, state="NOT_VERIFIED", matched=0, diff=[], missing=[],
                  extra=[], duplicates=[], conflicts=[], blocked=True,
                  missing_keys=[], extra_keys=[], shared_sources=sorted(left & right))
    if expected and all(isinstance(r, dict) and r.get("require_independent") is False
                        for r in expected):
        result["blocked"] = False
    if any(isinstance(row, dict) and row.get("provenance_conflicts") for row in expected):
        result.update(blocked=True, reason="link provenance conflicts with registered source")
        return result
    if not left or (actual and not right) or left & right:
        result["reason"] = "missing, invalid or shared provenance or unsupported data"
        return result
    for side, index in (("expected", want), ("actual", got)):
        for key, values in index.items():
            if len(values) > 1:
                item = dict(side=side, key=list(key), values=[list(v) for v in values])
                result["duplicates"].append(item)
                if len(set(values)) > 1:
                    result["conflicts"].append(item)
    result["missing_keys"] = [list(key) for key in want if key not in got]
    result["extra_keys"] = [list(key) for key in got if key not in want]
    result["missing"] = [key[-1] for key in result["missing_keys"]]
    result["extra"] = [key[-1] for key in result["extra_keys"]]
    for key, values in want.items():
        if len(values) != 1 or len(got.get(key, [])) != 1:
            continue
        before, after = values[0], got[key][0]
        if before == after:
            result["matched"] += 1
        else:
            result["diff"].append({"from": key[-1], "want": before[-1], "got": after[-1],
                                   "key": list(key), "expected": list(before), "actual": list(after)})
    if not actual:
        result["reason"] = "no expanded observations"
    elif any(result[k] for k in ("diff", "duplicates", "missing", "extra")):
        result.update(state="MISMATCH", blocked=True)
    else:
        result.update(state="VERIFIED", blocked=False)
    return result


def registered_link(link, assembly, sources):
    """Keep inline contradictions for diagnosis. Only registered metadata is authoritative."""
    source = link.get("source", assembly.get("source"))
    if not source:
        return link
    registration = sources.get(source, {})
    fields = ("schema", "version", "reviewed", "ancestors", "root", "synthetic", "sha256")
    row = {key: value for key, value in link.items() if key not in fields}
    row.update(source=source, file=registration.get("path"))
    row.update({key: registration[key] for key in fields if key in registration})
    if _lineage(row):
        row["root"] = (row["ancestors"] or [source])[0]
    conflicts = [key for key in fields if key in link and (
        type(link[key]) is not type(row.get(key)) or link[key] != row.get(key))]
    if conflicts:
        row["provenance_conflicts"] = sorted(set(conflicts) | set(row.get("provenance_conflicts", [])))
    return row


def scoped_links(model, target, observations):
    """Compare one selected assembly/group or driver against registered origins."""
    assembly = model.get("assembly") or {}
    sources = {r["id"]: r for r in model["sources"]}
    expected, contradictions = [], []
    for link in assembly.get("links", []):
        if (link.get("configuration") != assembly.get("id")
                or not (target.get("group") or target.get("link"))
                or link.get("group") != target.get("group", link.get("group"))
                or link["id"] != target.get("link", link["id"])):
            continue
        row = registered_link(link, assembly, sources)
        for key in row.get("provenance_conflicts", []):
            contradictions.append(dict(id=link["id"], source=row.get("source"), field=key))
        expected.append(row)
    groups = {row.get("group") for row in expected}
    actual = [row for row in observations.get("links", [])
              if row.get("configuration") == assembly.get("id") and row.get("group") in groups]
    if target.get("link"):
        drivers = {(r["from_instance"], r["from"]) for r in expected}
        actual = [r for r in actual if (r.get("from_instance"), r.get("from")) in drivers]
    result = compare(expected, actual)
    result.update(expected=expected, actual=actual, contradictions=contradictions)

    def origins(rows, field):
        return {sources.get(r.get("source"), {}).get(field) for r in rows} - {None, ""}

    for key in ("sha256", "path"):
        if origins(expected, key) & origins(actual, key):
            result.update(state="NOT_VERIFIED", reason="shared link " + key)
    if not model.get("synthetic") and any(r.get("synthetic", False) is not False for r in expected + actual):
        result.update(state="NOT_VERIFIED", reason="synthetic link provenance")
    if result["state"] == "NOT_VERIFIED":
        result.update(blocked=True, matched=0)
    return result


def _unique(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise ValueError("duplicate observation key: " + key)
        row[key] = value
    return row


def _access_export(base, source, declaration, synthetic):
    left, right = _lineage(declaration), _lineage(source)
    if not left or not right or left & right:
        raise ValueError("missing or shared access provenance")
    path = local(base, source["path"])
    if (source.get("sha256") == declaration.get("sha256")
            or declaration.get("path") and path.samefile(local(base, declaration["path"]))):
        raise ValueError("shared access file")
    raw = path.read_bytes()
    if source.get("sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("missing or mismatched access digest")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if (not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1
            or not isinstance(data.get("paths"), dict) or not isinstance(data.get("ssn_access", {}), dict)
            or not all(isinstance(row, dict) for row in data["paths"].values())):
        raise ValueError("expected access observations schema 1")
    if not synthetic and any(row.get("synthetic", False) is not False
                             for row in (source, declaration, data, *data["paths"].values(),
                                         data.get("ssn_access", {}))):
        raise ValueError("synthetic access observations")
    return data


def load_profile(base: Path, model: dict) -> dict:
    """Profile observations v1: declaration and source name reviewed source IDs.
    The access source pins a JSON {schema:1, paths:{...}, ssn_access:{...}}.
    Optional verify_instances compares project instances against registered
    expanded CSV rows. Configuration defaults to assembly ID or manufacture.
    """
    config = model.get("observations", {})
    if not isinstance(config, dict):
        raise ValueError("expected observations object")
    synthetic = model.get("synthetic") is True
    result = dict(schema=1, paths={}, links=[], errors=[], synthetic=synthetic)
    sources = {s["id"]: dict(s, source=s["id"]) for s in model["sources"]}
    declaration = sources.get(config.get("declaration"), {})
    if config and (type(config.get("schema")) is not int or config["schema"] != 1):
        raise ValueError("expected observations schema 1")
    if "source" in config:
        try:
            if not synthetic and config.get("synthetic", False) is not False:
                raise ValueError("synthetic access registration")
            if any(route.get("source", declaration.get("id")) != declaration.get("id")
                   for route in model["paths"]):
                raise ValueError("conflicting path declaration")
            data = _access_export(base, sources[config["source"]], declaration, synthetic)
            result.update(paths=data["paths"], ssn_access=data.get("ssn_access", {}),
                          access_sha256=sources[config["source"]]["sha256"])
        except (ValueError, OSError, KeyError) as error:
            result["errors"].append("access: " + ("cannot read registered input" if isinstance(error, OSError) else str(error)))
    elif synthetic and config.get("synthetic") is True:
        result.update(paths=config.get("paths", {}), ssn_access=config.get("ssn_access", {}))
    instances = []
    for source in sources.values():
        if (not source.get("path") or not source.get("sha256")
                or Path(source["path"]).suffix.lower() != ".csv"):
            continue
        if not synthetic and source.get("synthetic", False) is not False:
            result["errors"].append("synthetic export: " + source["id"])
            continue
        try:
            rows = read_export(local(base, source["path"]), source)
        except (ValueError, OSError) as error:
            result["errors"].append(source["id"] + ": " + ("cannot read registered input" if isinstance(error, OSError) else str(error)))
            continue
        for row in rows:
            destination = instances if "path" in row else result["links"]
            destination.append(row)
    if type(config.get("verify_instances", False)) is not bool:
        raise ValueError("expected boolean verify_instances")
    if config.get("verify_instances"):
        default = (model["assembly"] or {}).get("id", model["manufacture"])
        expected = [dict(declaration, configuration=config.get("configuration", default),
                         path=row["path"], definition=row.get("definition"))
                    for row in model["instances"]]
        if not synthetic and declaration.get("synthetic", False) is not False:
            result["errors"].append("synthetic declaration")
        result["hierarchy"] = compare(expected, instances)
        if result["hierarchy"]["blocked"]:
            result["errors"].append("hierarchy: " + result["hierarchy"]["state"])
    return result
