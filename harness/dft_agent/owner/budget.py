"""Compare non-overlapping test intervals in integer SI-derived units.

The caller supplies the effective timeline. Concurrent portions must already
be merged, with power for the whole simultaneous interval.
"""

from fractions import Fraction
from math import ceil

from dft_agent.core.errors import require
from dft_agent.core.records import fields, names, schema, sha, text

LIMITS = ("time_ns", "peak_mw", "pins", "channels", "area_um2")
REVIEWS = ("routing_review", "coverage_review")


def blank(project, snapshot, origin):
    def candidate(key):
        return dict(
            id=key,
            source=None,
            pins=None,
            channels=None,
            area_um2=None,
            routing_review=None,
            coverage_review=None,
            segments=[dict(id="shift", cycles=None, repeat=None, hz=None, overhead_ns=None, peak_mw=None)],
        )

    return dict(
        schema=1,
        origin=origin,
        project_id=project,
        snapshot=snapshot,
        limits=dict.fromkeys(LIMITS),
        candidates=[candidate("A"), candidate("B")],
    )


def _value(n, minimum=0):
    require(n is None or type(n) is int and minimum <= n < 10**18, "expected an integer in the stated units")
    return n


def _compare(c, limits):
    fields(c, ("id", "source", "pins", "channels", "area_um2", "segments", *REVIEWS))
    failed, missing = [], []
    if not text(c["source"]):
        missing.append("source")
    for key in REVIEWS:
        require(c[key] is None or type(c[key]) is bool, "expected a reviewed decision or null")
        if c[key] is not True:
            (missing if c[key] is None else failed).append(key)
    require(
        isinstance(c["segments"], list) and names([r["id"] for r in c["segments"]], empty=False),
        "expected distinct non-overlapping intervals",
    )
    total = Fraction()
    peak = 0
    time_known = power_known = True
    rows = []
    for r in c["segments"]:
        fields(r, ("id", "cycles", "repeat", "hz", "overhead_ns", "peak_mw"))
        for key in ("cycles", "repeat", "hz", "overhead_ns", "peak_mw"):
            if _value(r[key], 1 if key in ("cycles", "repeat", "hz") else 0) is None:
                missing.append(r["id"] + "." + key)
        duration = None
        if None not in (r["cycles"], r["repeat"], r["hz"]):
            duration = Fraction(r["cycles"] * r["repeat"] * 10**9, r["hz"])
            total += duration
        total += r["overhead_ns"] or 0
        known = duration is not None and r["overhead_ns"] is not None
        time_known &= known
        power_known &= r["peak_mw"] is not None
        peak = max(peak, r["peak_mw"] or 0)
        rows.append(dict(id=r["id"], time_ns=ceil(duration + r["overhead_ns"]) if known else None))
    values = dict(
        time_ns=ceil(total) if time_known else None,
        peak_mw=peak if power_known else None,
        **{k: _value(c[k]) for k in ("channels", "pins", "area_um2")},
    )
    lower = dict(time_ns=ceil(total), peak_mw=peak)
    for key in LIMITS:
        if limits[key] is None:
            missing.append("limits." + key)
        if values[key] is None:
            missing.append(key)
        bound = lower.get(key, values[key])
        if bound is not None and limits[key] is not None and bound > limits[key]:
            failed.append(key)
    return dict(
        id=c["id"],
        state="OVER_LIMIT" if failed else "NEED_EVIDENCE" if missing else "WITHIN_LIMITS",
        known_time_ns=ceil(total),
        known_peak_mw=peak,
        **values,
        segments=rows,
        failed=failed,
        missing=missing,
    )


def estimate(plan: dict) -> dict:
    schema(plan)
    fields(plan, ("schema", "project_id", "origin", "snapshot", "limits", "candidates"))
    require(
        plan["origin"] in ("exercise", "field")
        and text(plan["project_id"])
        and text(plan["snapshot"])
        and isinstance(plan["candidates"], list)
        and names([r["id"] for r in plan["candidates"]], empty=False),
        "invalid budget or duplicate candidates",
    )
    fields(plan["limits"], LIMITS)
    for n in plan["limits"].values():
        _value(n)
    return dict(
        schema=1,
        origin=plan["origin"],
        project_id=plan["project_id"],
        snapshot=plan["snapshot"],
        limits=plan["limits"],
        plan_sha256=sha(plan),
        candidates=[_compare(c, plan["limits"]) for c in plan["candidates"]],
        assumption="各段按实际排程串接。重叠段须先合并并给出同时峰值。每段固定开销只加一次。",
        execution_authorized=False,
        signoff_granted=False,
    )
