"""Offline C27 evidence probe. No model, EDA execution or DRC disposition changes."""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

LIMIT = 256


class EvidenceError(Exception):
    """A local diagnostic safe to report without exposing arbitrary third-party text."""


def diagnostic(error):
    # The locked 3.10 environment includes the exceptiongroup backport.
    if sys.version_info < (3, 11):
        try:
            from exceptiongroup import BaseExceptionGroup as Group
        except ImportError:
            Group = ()
    else:
        from builtins import BaseExceptionGroup as Group
    if isinstance(error, Group):
        return ", ".join(dict.fromkeys(diagnostic(e) for e in error.exceptions))
    return str(error) if isinstance(error, EvidenceError) else type(error).__name__


def require(condition, reason):
    if not condition:
        raise EvidenceError(reason)


def bind(case, debug_bytes):
    require(case["origin"] in ("synthetic", "simulation"), "origin")
    require(hashlib.sha256(debug_bytes).hexdigest() == case["debug_sha256"], "debug digest")
    facts = json.loads(debug_bytes)
    require(all(isinstance(case[k], str) and case[k].strip() for k in
                ("design", "mode", "pin", "signal", "clock")), "unbound object")
    require(type(case["line"]) is int and case["line"] > 0 and
            case["signal"] != case["clock"], "object or clock")
    require(all(type(case[k]) is int for k in ["start_ps", "end_ps"]) and
            0 <= case["start_ps"] < case["end_ps"], "window")
    require(facts["design"] == case["design"] and facts["checked_drc"] is True, "design")
    risks = [r for r in facts["potential_glitches"]
             if all(r[k] == case[k] for k in ("pin", "line", "mode"))]
    require(len(risks) == 1 and any(r["rule"] == "C27" and r["mode"] == case["mode"]
                                  for r in facts["rule_events"]), "C27 detail")
    return risks[0]


def window(rows, start, end):
    """Seed from the last value at/before start. Never invent a transition there."""
    events = []
    previous = -1
    for time, value in rows:
        if time > end:
            break
        require(time > previous, "unresolved simultaneous events")
        previous = time
        v = str(value).lower()
        require(v in ("0", "1", "x", "z"), "expected scalar values")
        if time <= start:
            events = [(start, v)]
        elif not events or events[-1][1] != v:
            require(time.denominator == 1, "sub-ps event")
            events.append((int(time), v))
        require(len(events) <= LIMIT, "narrow the window")
    require(events and events[0][0] == start, "missing initial value")
    return events


def sample(data, clock):
    pos = 0
    samples = []
    for (_, prev), (t, level) in zip(clock, clock[1:]):
        if (prev, level) == ("0", "1"):
            while pos + 1 < len(data) and data[pos + 1][0] <= t:
                pos += 1
            samples.append((t, data[pos][1]))
    return samples


def summarize(data, clock, samples):
    require(samples == sample(data, clock), "clock samples disagree with transitions")
    if len(data) == 2 or any(v not in ("0", "1") for _, v in data + clock):
        return "INCONCLUSIVE", []
    pulses = [dict(level=v, start=t, end=u, width=u-t)
              for (_, prev), (t, v), (u, nxt) in zip(data, data[1:], data[2:])
              if prev == nxt and prev != v]
    return ("PULSE_CANDIDATE" if pulses else "NO_COMPLETE_PULSE_IN_WINDOW"), pulses


def analyze(args):
    case = json.loads(args.case.read_bytes())
    risk = bind(case, args.debug.read_bytes())
    (data, clk, samples), versions, first_check = capture(args.wave, case, args.backend)
    status, pulses = summarize(data, clk, samples)
    return dict(origin=case["origin"], observation=status, drc_disposition="OPEN",
                rule="C27", risk=risk, mapping="operator_supplied", design=case["design"],
                signal=case["signal"], clock=case["clock"], readers=versions,
                readers_agree=True if len(versions) == 2 else None,
                mcp_first_edge_point_read_ps=first_check,
                window_ps=[case["start_ps"], case["end_ps"]], levels_ps=data,
                rising_samples_ps=samples, pulses_ps=pulses,
                debug_sha256=case["debug_sha256"], wave_sha256=case["wave_sha256"])


def validate_vcd_time(path):
    """Native readers may warn on stdout and silently skip a backwards timestamp."""
    last = -1
    with path.open("rb") as source:
        for raw in source:
            line = raw.lstrip()
            if line.startswith(b"#"):
                stamp = line.split(None, 1)[0][1:]
                require(stamp.isdigit() and len(stamp) <= 20 and last <= int(stamp) < 2**64,
                        "invalid or decreasing VCD time")
                last = int(stamp)


def capture(wave, case, backend, extra=()):
    """All selected channels are read in the same session from a single checked copy."""
    require(wave.suffix in (".vcd", ".fst") and wave.is_file(), "wave type")
    with tempfile.TemporaryDirectory(prefix="wave-case-") as folder:
        path = Path(folder).resolve() / ("capture" + wave.suffix)
        shutil.copyfile(wave, path)
        with path.open("rb") as src:
            digest = hashlib.sha256()
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(chunk)
            require(digest.hexdigest() == case["wave_sha256"], "wave digest")
        if path.suffix == ".vcd":
            validate_vcd_time(path)
        readers, versions, first_check = [], {}, None
        if backend in ("wave-mcp", "both"):
            versions["wave-mcp"] = version("wave-mcp")
            reading, first_check = asyncio.run(read_mcp(path, case, extra))
            readers.append(reading)
        if backend in ("wellen", "both"):
            versions["pywellen"] = version("pywellen")
            readers.append(read_wellen(path, case, extra))
    require(readers[0] == readers[-1], "readers disagree")
    return readers[0], versions, first_check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("case", "debug", "wave"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--backend", choices=("wave-mcp", "wellen", "both"), default="wave-mcp")
    args = parser.parse_args()
    try:
        result = analyze(args)
    except Exception as exc:
        print(json.dumps(dict(observation="INCONCLUSIVE", drc_disposition="OPEN",
                              reason=diagnostic(exc))))
        return 2
    print(json.dumps(result, indent=2))
    return 0


def read_wellen(path, case, extra=()):
    from fractions import Fraction

    import pywellen

    wave = pywellen.Waveform(str(path))
    unit = wave.timescale
    ps = unit.factor * Fraction(10) ** (12 + unit.unit.to_exponent())
    start, end = case["start_ps"], case["end_ps"]
    signals = [wave[key] for key in (case["signal"], case["clock"], *extra)]
    require(all(s.is_1bit for s in signals), "scalar signals only")
    traces = [s.tv for s in signals]
    # A stable tail beyond both selected signals has no end marker in this API.
    require(max(t[len(t)-1][0] * ps for t in traces if len(t)) >= end, "unproven dump tail")
    data, clock, *others = [window(((t * ps, v) for t, v in trace), start, end) for trace in traces]
    return data, clock, sample(data, clock), *others


async def read_mcp(path, case, extra=()):
    return await asyncio.wait_for(_session(path, case, extra), timeout=35)


async def _session(path, case, extra):
    from fractions import Fraction

    from mcp import Client, StdioServerParameters

    work = str(path.parent)
    env = dict(HOME=work, TMPDIR=work, PATH="/usr/bin:/bin")
    if path.suffix == ".vcd":
        converter = os.getenv("VCD2FST_BIN") or shutil.which("vcd2fst")
        require(converter and Path(converter).is_absolute(), "vcd2fst unavailable")
        env["VCD2FST_BIN"] = converter
    server = StdioServerParameters(command=sys.executable, cwd=work, env=env,
                                   args=["-I", "-B", "-m", "wave_mcp.server", "--transport", "stdio"])
    async with Client(server) as client:
        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            obj = result.structured_content
            require(not result.is_error and obj and obj.get("status") != "error", name)
            return obj

        meta = await call("prepare_session", wave_path=str(path), timeout=25)
        require(meta["status"] == "ready", "wave unavailable")
        ps = Fraction(10) ** (12 + meta["timescale_exp"])
        a, b = case["start_ps"], case["end_ps"]
        require(meta["start_time"] * ps <= a < b <= meta["end_time"] * ps and
                a % ps == b % ps == 0, "window outside dump or not aligned to ticks")
        paths = [case["signal"], case["clock"], *extra]
        params = dict(start=f"{a}ps", end=f"{b}ps", limit=LIMIT)
        points = await call("signal_values", paths=paths, time=params["start"])
        changes = await call("signal_values", paths=paths, **params)
        readings = []
        for key, point, trace in zip(paths, points["signals"], changes["signals"], strict=True):
            require(point["path"] == trace["path"] == key and "value" in point and
                    not trace.get("error"), "missing signal")
            require(not trace.get("sampled") and trace["count"] == len(trace["values"]),
                    "downsampled data, narrow window")
            rows = [(row["time_units"] * ps, row["value"]) for row in trace["values"]]
            if rows and rows[0][0] == a:
                require(rows[0][1] == point["value"], "ambiguous initial state")
            else:
                rows.insert(0, (a, point["value"]))
            readings.append(window(rows, a, b))
        table = await call("sample_at_clock", paths=paths[:1], clock=paths[1],
                           edge="rising", **params)
        require(not table.get("sampled") and not table.get("unknown_paths") and
                table["count"] == len(table["cycles"]), "incomplete clock samples")
        # Window start is an initial level, never a proven edge.
        samples = [(int(r["time_units"] * ps), r["values"][paths[0]].lower())
                   for r in table["cycles"] if r["time_units"] * ps > a]
        # In 1.1.1, the table can omit a first rising edge if the preceding
        # low was established before the window. Check it explicitly. Any
        # other disagreement stays unresolved, including a wrong sampled value.
        first_check = None
        data, clock, *others = readings
        expected = sample(data, clock)
        if (expected and clock[0][1] == "0" and clock[1][1] == "1"
                and samples == expected[1:]):
            first_check = expected[0][0]
            point = await call("signal_values", paths=paths[:2], time=f"{first_check}ps")
            value, clk = point["signals"]
            require(value["path"] == paths[0] and clk["path"] == paths[1] and
                    clk["value"] == "1" and value["value"].lower() == expected[0][1],
                    "first edge mismatch")
            samples.insert(0, (first_check, value["value"].lower()))
        return (data, clock, samples, *others), first_check


if __name__ == "__main__":
    sys.exit(main())
