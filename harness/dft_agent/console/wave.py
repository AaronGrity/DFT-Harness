"""Local inspection of scalar transitions already recorded by the diagnostic tools."""

import os
import stat
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import NamedTuple

from dft_agent.core.errors import InputError, require
from dft_agent.core.records import parse, valid_sha
from dft_agent.core.resources import ASSETS
from dft_agent.core.text import clean
from dft_agent.wave.control_window import active_pulses, classify
from dft_agent.wave.hdl import Unknown

LIMIT = 4 * 1024 * 1024
BAD = "波形记录不完整或自相矛盾。请提供本地诊断命令生成的 JSON"


def check(ok):
    require(ok, BAD)


def label(text, size=512):
    check(isinstance(text, str) and text.strip() and len(text) <= size and clean(text) == text)
    return text


def time_ps(t, lo=0, hi=10**15 - 1):
    check(type(t) is int and lo <= t <= hi)
    return t


def bit(x):
    check(isinstance(x, str) and x.upper() in ("0", "1", "X", "Z"))
    return x.upper()


def series(data, lo, hi):
    check(isinstance(data, list) and 0 < len(data) <= 4096)
    points = []
    for pair in data:
        check(isinstance(pair, list) and len(pair) == 2)
        t, v = time_ps(pair[0], lo, hi), bit(pair[1])
        check((not points and t == lo) or (points and t > points[-1][0] and v != points[-1][1]))
        points.append((t, v))
    return tuple(points)


class Trace(NamedTuple):
    label: str
    name: str
    points: tuple

    def at(self, t):
        i = bisect_right(self.points, (t, "~")) - 1
        return self.points[i][1] if i >= 0 else None


@dataclass(frozen=True)
class Wave:
    title: str
    category: str
    summary: str
    rows: tuple
    start: int
    end: int
    focus: int
    notes: tuple
    reference: tuple = ()
    markers: tuple = ()
    external: bool = True
    origin: str = "外部报告"

    def at(self, name, t, reference=False):
        rows = self.reference if reference else self.rows
        return (
            next((row.at(t) for row in rows if row.name == name), None)
            if self.start <= t <= self.end
            else None
        )


class Cursor:
    def __init__(self, wave):
        self.wave = wave
        self.events = sorted(
            {
                wave.start,
                wave.end,
                wave.focus,
                *wave.markers,
                *(t for row in wave.rows + wave.reference for t, v in row.points),
            }
        )
        self.reference = bool(wave.reference)
        self.reset()

    @property
    def window(self):
        w = self.wave
        lo = max(w.start, min(self.time - self.span // 2, w.end - self.span))
        return lo, lo + self.span

    def jump(self, t):
        self.time = min(self.wave.end, max(self.wave.start, t))

    def event(self, direction):
        if direction > 0:
            self.jump(self.events[min(len(self.events) - 1, bisect_right(self.events, self.time))])
        else:
            self.jump(self.events[max(0, bisect_left(self.events, self.time) - 1)])

    def zoom(self, direction):
        self.span = min(
            self.wave.end - self.wave.start, max(2, self.span // 2 if direction > 0 else self.span * 2)
        )

    def reset(self):
        self.time = self.wave.focus
        self.span = self.wave.end - self.wave.start

    def toggle(self):
        if self.wave.reference:
            self.reference = not self.reference


def _pattern(d, lo, hi):
    name = label(d["target"])
    row = Trace("目标", name, series(d["target_levels_ps"], lo, hi))
    f = d["first"]
    label(f["point"])
    t = time_ps(f["time_ps"], lo, hi)
    observed, expected = bit(f["actual"]), bit(f["expected"])
    check(row.at(t) == observed and observed != expected)
    notes = [
        f"图样 {time_ps(f['pattern'])} · 周期 {time_ps(f['cycle'])} · 首错 {t} ps · 期望 {expected} / 实测 {observed}"
    ]
    ref = ()
    markers = [t]
    diff = d.get("first_divergence_ps")
    if d.get("reference_levels_ps") is not None:
        reference = Trace("参考", name, series(d["reference_levels_ps"], lo, hi))
        check(reference.at(t) == expected)
        times = sorted({x for x, _ in row.points + reference.points})
        divergence = next(x for x in times if row.at(x) != reference.at(x))
        if diff is not None:
            check(time_ps(diff, lo, hi) == divergence)
        markers.append(divergence)
        notes.append(f"目标信号与参考首次分歧 {divergence} ps")
        ref = (reference,)
    else:
        check(diff is None)
        notes.append("报告未提供参考轨迹。")
    hypotheses = d["hypotheses"]
    check(isinstance(hypotheses, list) and len(hypotheses) <= 128)
    for h in hypotheses:
        at = time_ps(h["at_ps"], lo, hi)
        markers.append(at)
        notes.append(f"{label(h['id'], 48)} · {label(h['kind'], 96)} · {label(h['path'])} @ {at} ps")
        for key, tag in (("check", "核对"), ("falsify", "反证")):
            if key in h:
                notes.append(f"{tag}  {label(h[key])}")
    for event in (d.get("captures") or [])[:64]:
        if event.get("edge_ps") is not None:
            at = time_ps(event["edge_ps"], lo, hi)
            markers.append(at)
            notes.append(
                f"捕获  {label(event['cell'])} @ {at} ps · {label(event['selected'])} = {bit(event['level'])}"
            )
    if d.get("timing") and d["timing"].get("corner"):
        timing = d["timing"]
        notes.append(
            f"SDF  {label(timing['corner'], 32)} · 窗口内违例 {len(timing.get('violations', []))} 项"
        )
    if d.get("recheck") and d["recheck"].get("status") != "NOT_RUN":
        notes.append(f"对照复验  {label(d['recheck']['status'], 96)} · 结果限于复验点")
    focus = hypotheses[0]["at_ps"] if hypotheses else t
    return Wave(
        name,
        "图样",
        "外部图样分析。只绘制记录中提供的目标和参考轨迹。",
        (row,),
        lo,
        hi,
        focus,
        tuple(notes),
        ref,
        tuple(markers),
    )


def _control(d, lo, hi):
    keys = {"source": "源端", "control": "控制脚", "q": "寄存器 Q", "clock": "时钟"}
    rows = tuple(Trace(lbl, n, series(d["levels_ps"][n], lo, hi)) for n, lbl in keys.items())
    levels = {r.name: r.points for r in rows}
    polarity = {k: d["active_levels"][k] for k in ("source", "control")}
    check(all(v in ("0", "1") for v in polarity.values()))
    status = label(d["observation"], 64)
    marker = d.get("marker", {}).get("time_ps", lo)
    focus = time_ps(marker, lo, hi)
    notes = [status]
    if status != "INCONCLUSIVE":
        pulses = {k: active_pulses(levels[k], v) for k, v in polarity.items()}
        for k, events in pulses.items():
            check([list(pair) for pair in events] == d["pulses_ps"][k])
            if events:
                start, end = events[0]
                focus = start
                notes.append(
                    f"{keys[k]}  {start} → {end} ps · 宽度 {end - start} ps · 有效电平 {polarity[k]}"
                )
        q = d.get("q_transition_ps")
        if q is not None:
            time_ps(q, lo, hi)
            notes.append(f"Q 跳变  {q} ps")
        # The compact demos omit the stimulus delay budget and expected polarity.
        # Recheck their event ordering only. Full reader results carry both values.
        delay = 0
        if pulses["control"] and pulses["source"]:
            delay = max(0, *(b - a for a, b in zip(pulses["source"][0], pulses["control"][0])))
        observed = next((v for t, v in levels["q"] if t == q), None)
        checked = dict(levels_ps=levels, window_ps=(lo, hi), expected_q=d.get("expected_q", observed))
        check(classify(checked, polarity, time_ps(d.get("max_delay_ps", delay), 0, hi - lo)) == status)
        check(checked.get("q_transition_ps") == q)
    return Wave(
        label(d["id"]), "DRC", "独立控制窗口。核对极性、窗口和延迟模型。", rows, lo, hi, focus, tuple(notes)
    )


def _xtrace(d, lo, hi):
    target = label(d["target"])
    row = Trace("目标", target, series(d["target_levels_ps"], lo, hi))
    i = next((i for i, (_, v) in enumerate(row.points) if v == "X"), -1)
    first = None if i < 0 else row.points[i][0]
    end = row.points[i + 1][0] if i >= 0 and i + 1 < len(row.points) else None
    for k, v in (("first_observed_x_ps", first), ("x_onset_ps", first if i > 0 else None), ("x_end_ps", end)):
        check(d[k] is None or type(d[k]) is int)
        check(d[k] == v)
    status = d["observation"]
    candidates = d["candidates"]
    check(isinstance(candidates, list) and len(candidates) <= 512)
    if i < 0:
        check(
            not candidates
            and status == ("Z_AT_TARGET" if any(v == "Z" for _, v in row.points) else "NO_X_IN_WINDOW")
        )
    elif len(candidates) > 1:
        check(status == "MULTIPLE_CANDIDATES")
    else:
        check(
            len(candidates) == 1
            and status
            in ("SINGLE_CANDIDATE", "BOUNDARY_CANDIDATE", "HIGH_IMPEDANCE_CANDIDATE", "LITERAL_X_CANDIDATE")
        )
    notes = [status]
    if first is not None:
        notes.append(f"首次观察到 X  {first} ps · " + ("窗口开始时已为 X" if i == 0 else "已观察到起点"))
    markers = []
    for item in candidates:
        onset = item["onset_ps"]
        at = "起点未知"
        if onset is not None:
            markers.append(time_ps(onset, lo, hi))
            at = f"{onset} ps"
        notes.append(
            f"{label(item['evidence_id'], 48)} · {label(item['path'])} · {label(item['kind'], 96)} · {at}"
        )
    check(isinstance(d["opened_by"], list) and len(d["opened_by"]) <= 512)
    check(isinstance(d["masked"], list) and len(d["masked"]) <= 4096)
    for at in sorted({time_ps(x["at_ps"], lo, hi) for x in d["opened_by"]}):
        notes.append(f"路径放行  {at} ps")
        markers.append(at)
    notes.append(f"报告中的屏蔽记录  {len(d['masked'])} 项")
    return Wave(
        target,
        "追 X",
        "报告只记录目标轨迹。上游候选需在原始波形中复核。",
        (row,),
        lo,
        hi,
        first if first is not None else lo,
        tuple(notes),
        markers=tuple(markers),
    )


def decode(doc):
    """Only display a recognized result, never raw VCD text or a browser snapshot."""
    try:
        ctrl = doc.get("investigation", {}).get("window")
        d = doc if ctrl is None else ctrl
        lo, hi = d["window_ps"]
        time_ps(lo)
        time_ps(hi, lo + 1)
        if ctrl is not None:
            wave = _control(ctrl, lo, hi)
            origin = doc["investigation"].get("origin", doc.get("origin"))
        else:
            wave = _pattern(d, lo, hi) if d["observation"] == "CANDIDATES" else _xtrace(d, lo, hi)
            origin = d.get("origin")
        notes = list(wave.notes)
        # Render only bounded provenance. The result is a report, not a new check of source bytes.
        if "readers_agree" in d:
            agreed = d["readers_agree"]
            check(agreed is None or isinstance(agreed, bool))
            text = {True: "两种读法一致", False: "读法有分歧，需核实", None: "未交叉核对"}[agreed]
            notes.append("报告记录  ·  " + text)
        if valid_sha(d.get("wave_sha256")):
            notes.append("报告中的波形 SHA-256 前缀  " + d["wave_sha256"][:16])
        return replace(
            wave, notes=tuple(notes), origin="外部合成报告" if origin == "synthetic" else wave.origin
        )
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, Unknown, StopIteration):
        raise InputError(BAD) from None


def _traces(rows, lo, hi):
    return tuple(Trace(title, name, series(pts, lo, hi)) for title, name, pts in rows)


@lru_cache(maxsize=1)
def _examples():
    data = parse((ASSETS / "workbench" / "waves.json").read_text(encoding="utf-8"))
    waves = {}
    for key, d in data["cases"].items():
        rows = _traces(d["rows"], 15, 350)
        ref = _traces(data["good"], 15, 350) if d["ref"] else ()
        report = dict(
            d,
            observation="CANDIDATES",
            target=rows[-1].name,
            window_ps=[15, 350],
            target_levels_ps=d["rows"][-1][2],
            reference_levels_ps=data["good"][-1][2] if ref else None,
        )
        wave = decode(report)
        waves[key] = replace(
            wave,
            title=d["title"],
            summary=d["summary"],
            external=False,
            origin="合成演示",
            rows=rows,
            reference=ref,
        )
    for group in ("drc", "xtrace"):
        for key, d in data[group].items():
            wave = decode(d["raw"])
            rows = _traces(d["rows"], wave.start, wave.end) if "rows" in d else wave.rows
            check(rows == wave.rows or rows[-1].points == wave.rows[-1].points)
            waves[key] = replace(
                wave, title=d["title"], summary=d["summary"], external=False, origin="合成演示", rows=rows
            )
    return waves


def load_waves(path):
    if path is None:
        return _examples()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as fp:
        info = os.fstat(fp.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_size <= LIMIT, "请选择不超过 4 MiB 的波形分析 JSON")
        content = fp.read(LIMIT + 1)
    check(len(content) <= LIMIT)
    try:
        doc = parse(content.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise InputError(BAD) from None
    return {"report": decode(doc)}
