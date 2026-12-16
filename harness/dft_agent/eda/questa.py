"""Verify an offline Questa WLF and explicit, job-bound simulation markers."""

import hashlib
import io
import json
import os
import re
import stat
from pathlib import Path

from dft_agent.core.errors import InputError, require
from dft_agent.core.records import fields, parse, schema, valid_sha
from dft_agent.eda.context import Context
from dft_agent.eda.store import Reason

UNITS = {"fs": 1, "ps": 10**3, "ns": 10**6, "us": 10**9, "ms": 10**12, "s": 10**15}
NATIVE = ("version", "dataset", "file", "resolution", "begin", "end")
LABELS = {"divergence": "首次分歧", "reported": "首次报告错配"}
LIMIT = 2**63 - 1
NAME = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{0,127}")
SCOPE = re.compile(r"(?:/[A-Za-z_][A-Za-z0-9_]{0,127}){1,64}")
META = Reason("工程、作业、DUT 或信号位选缺失或不符。", "Check job, DUT, signal and explicit bit or scalar.")
DATASET = Reason(
    "仅支持已打开的单个 Questa SIM 2024.2 离线 WLF。", "Expected one offline WLF in Questa SIM 2024.2."
)
MISMATCH = Reason(
    "WLF、记录或证据已变化，请核对同次仿真。", "Dataset, WLF or evidence changed. Register the original run."
)
PROOF = Reason(
    "同次仿真的标记、参考或证据行缺失或冲突。",
    "Missing or conflicting simulation marker, reference or evidence line.",
)
TIME = Reason(
    "时间窗越界或不能精确转换到当前 WLF 分辨率。",
    "Window outside dataset or time cannot be represented exactly.",
)
PATH = Reason(
    "请使用本地普通文件，路径中不得有链接或上级跳转。",
    "Use regular local files with no symlinks or parent traversal.",
)


def _absolute(path):
    require(isinstance(path, str) and 0 < len(path) <= 4096 and all(c.isprintable() for c in path), PATH)
    p = Path(path)
    require(p.is_absolute() and ".." not in p.parts, PATH)
    try:
        require(p.resolve(strict=True) == p, PATH)
    except RuntimeError as exc:  # Path.resolve reports link loops this way before Python 3.13.
        raise InputError(PATH) from exc
    return p


def _stamp(st):
    require(stat.S_ISREG(st.st_mode) and st.st_size > 0, PATH)
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _read(path, *, limit=None, expected=None, digest=True):
    """Hold one regular file, rejecting replacement even if its new bytes match."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        stamp = _stamp(before)
        sha = hashlib.sha256()
        data = None
        if limit:
            require(before.st_size <= limit, PROOF)
            data = stream.read(limit + 1)
            require(len(data) == before.st_size, MISMATCH)
            sha.update(data)
        elif digest:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                sha.update(chunk)
        if expected is not None and digest:
            require(sha.hexdigest() == expected, MISMATCH)
        require(_stamp(os.fstat(fd)) == stamp == _stamp(path.lstat()), MISMATCH)
        return data, stamp, sha.hexdigest() if digest else None


def _relative(base, item, line=False):
    fields(item, ("file", "sha256", "line") if line else ("file", "sha256"))
    name = item["file"]
    require(
        valid_sha(item["sha256"]) and isinstance(name, str) and name and not Path(name).is_absolute(), PATH
    )
    location = _absolute(str(base / name))
    require(base in location.parents, PATH)
    return location


def _claim_key(raw, job, signal, bit):
    """Recognize duplicate claims even if their spacing or bit spelling is noncanonical."""
    line = raw.lstrip().removeprefix(b"#").lstrip()
    if not line.startswith((b"DFT_MARK", b"DFT_REF")):
        return None
    fields_ = line.split(None, 5)
    if len(fields_) < 4 or fields_[1] != job:
        return None
    if fields_[0] == b"DFT_MARK" and len(fields_) >= 5:
        key, name, selected = fields_[2:5]
        if key not in (b"divergence", b"reported"):
            return None
    elif fields_[0] == b"DFT_REF":
        key, name, selected = b"reference", fields_[2], fields_[3]
    else:
        return None
    if selected.isdigit():
        selected = selected.lstrip(b"0") or b"0"
    return key.decode("ascii") if name == signal and selected == bit else None


def _proofs(base, doc, bit, claims):
    """Check all claims as one set, reading every referenced physical file once."""
    stamps, files, expected = {}, {}, {}
    for kind, (item, text) in claims.items():
        path = _relative(base, item, True)
        n = item["line"]
        require(type(n) is int and n > 0, PROOF)
        stamp = _stamp(path.lstat())
        identity = tuple(stamp[:2])
        _, previous, digest = files.setdefault(identity, (path, stamp, item["sha256"]))
        require(previous == stamp and digest == item["sha256"], MISMATCH)
        stamps[str(path)] = stamp
        expected[kind] = (identity, n, text.encode("ascii"))
    if "reference" in expected:
        require(all(expected["reference"][0] != expected[k][0] for k in doc["markers"]), PROOF)

    target = tuple(value.encode("ascii") for value in (doc["job"], doc["signal"], bit))
    seen = set()
    for identity, (path, stamp, digest) in files.items():
        data, now, _ = _read(path, limit=16 * 1024 * 1024, expected=digest)
        require(now == stamp, MISMATCH)
        for n, raw in enumerate(io.BytesIO(data), 1):
            key = _claim_key(raw, *target)
            if key in expected:
                canonical = raw.removeprefix(b"# ").rstrip(b"\r\n")
                require(key not in seen and expected[key] == (identity, n, canonical), PROOF)
                seen.add(key)
    require(seen == expected.keys(), PROOF)
    return stamps


def _ticks(n, unit, step):
    require(type(n) is int and 0 <= n <= LIMIT and isinstance(unit, str) and unit in UNITS, TIME)
    ticks, extra = divmod(n * UNITS[unit], step)
    require(not extra and ticks <= LIMIT, TIME)
    return ticks


def _bound(text, step):
    """Questa DatasetTime can be a raw tick or a physical time like '40000 ps'."""
    if re.fullmatch("[0-9]{1,19}", text):
        return int(text)
    m = re.fullmatch(r"([0-9]{1,19})(?:\.([0-9]{1,15}))?[ ]?(fs|ps|ns|us|ms|s)", text)
    require(m, TIME)
    fraction = m[2] or ""
    ticks, remainder = divmod(int(m[1] + fraction) * UNITS[m[3]], step * 10 ** len(fraction))
    require(remainder == 0, TIME)
    return ticks


def _times(state, window):
    fields(window, ("start", "end", "unit"))
    if state is None:
        # Producer validates ordering in integer femtoseconds. Only the viewer knows the resolution.
        start, end = (_ticks(window[key], window["unit"], 1) for key in ("start", "end"))
        require(start < end, TIME)
        return start, end, 1
    require(
        state["version"] == "2024.2"
        and state["dataset"] != "sim"
        and re.fullmatch("[a-zA-Z_][a-zA-Z0-9_.-]{0,127}", state["dataset"]),
        DATASET,
    )
    match = re.fullmatch(r"([1-9][0-9]{0,5})(fs|ps|ns|us|ms|s)", state["resolution"])
    require(match, TIME)
    step = int(match[1]) * UNITS[match[2]]
    start, end = (_ticks(window[key], window["unit"], step) for key in ("start", "end"))
    require(_bound(state["begin"], step) <= start < end <= _bound(state["end"], step) <= LIMIT, TIME)
    return start, end, step


def _marker(kind, doc, bit, step, claims):
    row = doc["markers"][kind]
    keys = ["time", "unit", "expected", "observed", "proof"]
    if kind == "divergence":
        keys.append("reference")
    fields(row, keys)
    ticks = _ticks(row["time"], row["unit"], step)
    a, b = row["expected"], row["observed"]
    require(a in ("0", "1") and b in ("0", "1", "x", "z") and a != b, PROOF)
    fields_text = f"{doc['signal']} {bit} {row['time']}{row['unit']} {a}"
    job = doc["job"]
    claims[kind] = (row["proof"], f"DFT_MARK {job} {kind} {fields_text} {b}")
    if kind == "divergence":
        claims["reference"] = (row["reference"], f"DFT_REF {job} {fields_text}")
    return ticks


def _event_data(doc, base, state=None):
    fields(
        doc,
        (
            "schema",
            "project",
            "job",
            "revision",
            "design",
            "dut",
            "signal",
            "bit",
            "wave",
            "window",
            "markers",
        ),
    )
    schema(doc)
    require(
        all(
            isinstance(doc[k], str) and re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", doc[k])
            for k in ("project", "job", "revision")
        ),
        META,
    )
    require(
        isinstance(doc["design"], str)
        and NAME.fullmatch(doc["design"])
        and all(isinstance(doc[x], str) and SCOPE.fullmatch(doc[x]) for x in ("dut", "signal"))
        and doc["dut"].split("/")[1] == doc["design"]
        and doc["signal"].startswith(doc["dut"] + "/"),
        META,
    )
    bit = doc["bit"]
    require(bit is None or (type(bit) is int and 0 <= bit < 2**31), META)
    bit = "scalar" if bit is None else str(bit)
    start, end, step = _times(state, doc["window"])
    markers = doc["markers"]
    require(isinstance(markers, dict) and markers and markers.keys() <= LABELS.keys(), PROOF)
    claims = {}
    events = {k: _marker(k, doc, bit, step, claims) for k in markers}
    require(all(start <= t <= end for t in events.values()), TIME)
    if len(events) == 2:
        require(events["divergence"] <= events["reported"], PROOF)
        if events["divergence"] == events["reported"]:
            require(
                all(markers["divergence"][k] == markers["reported"][k] for k in ("observed", "expected")),
                PROOF,
            )
    return bit, start, end, events, _proofs(base, doc, bit, claims)


def _check(path, state, full):
    fields(state, NATIVE)
    require(all(isinstance(v, str) for v in state.values()), DATASET)
    file = _absolute(path)
    raw, stamp, digest = _read(file, limit=65536)
    doc = parse(raw.decode("utf-8"))
    bit, start, end, events, proofs = _event_data(doc, file.parent, state)
    wave = _relative(file.parent, doc["wave"])
    require(wave.suffix.lower() == ".wlf" and wave == _absolute(state["file"]), MISMATCH)
    _, wave_stamp, _ = _read(wave, expected=doc["wave"]["sha256"], digest=full)
    snapshot = dict(path=path, state=state, source=stamp, wave=wave_stamp, digest=digest, proofs=proofs)
    check(snapshot)
    return snapshot, doc, bit, start, end, events


def capture(path, *args):
    require(len(args) == len(NATIVE), DATASET)
    return _check(path, dict(zip(NATIVE, args)), True)[0]


def check(saved):
    """Fast recheck of a validated snapshot, including every alias used in the manifest."""
    fields(saved, ("path", "state", "source", "wave", "digest", "proofs"))
    for name, stamp in (
        (saved["path"], saved["source"]),
        (saved["state"]["file"], saved["wave"]),
        *saved["proofs"].items(),
    ):
        require(_stamp(_absolute(name).lstat()) == stamp, MISMATCH)


def _reload(saved, *, full=False):
    fields(saved, ("path", "state", "source", "wave", "digest", "proofs"))
    fresh, *parsed = _check(saved["path"], saved["state"], full)
    require(fresh == saved, MISMATCH)
    return parsed


def inspect(saved):
    doc, bit, _, _, events = _reload(saved)
    label = f"Questa SIM  ·  {doc['project']}/{doc['job']}  ·  {doc['design']}"
    w = doc["window"]
    select = "" if bit == "scalar" else f"[{bit}]"
    signal = doc["signal"]
    answer = [f"{signal.split('/')[-1]}{select}  ·  WLF  {w['start']}–{w['end']} {w['unit']}"]
    evidence = [
        f"{signal}{select}  ·  {doc['revision']}",
        f"DUT  {doc['dut']}  ·  {saved['state']['resolution']}",
    ]
    choices = []
    for kind, label_text in LABELS.items():
        if kind not in events:
            continue
        row = doc["markers"][kind]
        answer.append(
            f"{label_text}  {row['time']} {row['unit']}  ·  期望 {row['expected']}，实测 {row['observed']}"
        )
        choices.append((label_text, kind))
        for key in ("proof", "reference"):
            if key in row:
                origin = "参考" if key == "reference" else label_text
                evidence.append(f"{origin}  {row[key]['file']}  L{row[key]['line']}")
    return Context(label, answer=tuple(answer), evidence=tuple(evidence), choices=tuple(choices))


def validate(saved, target):
    *_, events = _reload(saved)
    require(target in events, PROOF)


def resolve(saved, target, *current):
    require(tuple(saved["state"][k] for k in NATIVE) == current, MISMATCH)
    doc, bit, start, end, events = _reload(saved, full=True)
    require(target in events, PROOF)
    return (
        doc["signal"],
        bit,
        str(start),
        str(end),
        str(events[target]),
        doc["markers"][target]["observed"],
        target,
    )


def _input(base, name, *, wave=False):
    p = _absolute(str(Path(name).absolute()))
    require(base in p.parents, "登记文件需位于各项材料的共同目录或上级目录。")
    data, _, digest = _read(p, limit=None if wave else 16 * 1024 * 1024)
    if wave:
        require(p.suffix.lower() == ".wlf", DATASET)
    return data, dict(file=str(p.relative_to(base)), sha256=digest)


def _rows(data, job, tag):
    prefix = (tag + " " + job + " ").encode("utf8")
    for i, raw in enumerate(io.BytesIO(data), 1):
        line = raw.removeprefix(b"# ").rstrip(b"\r\n")
        if line.startswith(prefix):
            yield i, line[len(prefix) :].decode("ascii").split(" ")


def publish(args):
    """Optional producer. Do not open a viewer or infer a comparison from WLF data."""
    output = Path(args.out).absolute()
    base = _absolute(str(output.parent))
    require(
        output.suffix.lower() == ".json" and not output.name.endswith(".wave.json"),
        "请使用新的 .json 文件名，.wave.json 专用于波形诊断结果。",
    )
    require(not output.exists(), "目标已存在，请使用新的文件名。")
    require(SCOPE.fullmatch(args.dut), META)
    data, proof = _input(base, args.log)
    found = {}
    signals = set()
    for line, parts in _rows(data, args.job, "DFT_MARK"):
        require(len(parts) == 6, PROOF)
        kind, signal, bit, stamp, expected, observed = parts
        require(kind in LABELS and kind not in found, PROOF)
        if kind == "divergence" and not args.reference:
            continue
        time = re.fullmatch("([0-9]{1,19})(s|ms|us|ns|ps|fs)", stamp)
        require(time and re.fullmatch("scalar|[0-9]{1,10}", bit), PROOF)
        signals.add((signal, bit))
        found[kind] = dict(
            time=int(time[1]),
            unit=time[2],
            expected=expected,
            observed=observed,
            proof=dict(proof, line=line),
        )
    require(len(signals) == 1, "请为指定作业提供单个目标的 DFT_MARK，首次分歧还需 --reference。")
    signal, bit = signals.pop()
    if args.reference:
        ref, identity = _input(base, args.reference)
        matches = [line for line, parts in _rows(ref, args.job, "DFT_REF") if parts[:2] == [signal, bit]]
        require(len(matches) == 1 and "divergence" in found, PROOF)
        found["divergence"]["reference"] = dict(identity, line=matches[0])
    doc = dict(
        schema=1,
        job=args.job,
        revision=args.revision,
        project=args.project,
        design=args.dut.split("/")[1],
        dut=args.dut,
        signal=signal,
        bit=None if bit == "scalar" else int(bit),
        markers=found,
        window=dict(start=args.window[0], end=args.window[1], unit=args.unit),
        wave={},
    )
    _event_data(doc, base)
    _, doc["wave"] = _input(base, args.wave, wave=True)
    raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf8")
    require(len(raw) <= 65536, PROOF)
    fd = os.open(output, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return dict(schema=1, markers=sorted(found), viewer_checked=False)
