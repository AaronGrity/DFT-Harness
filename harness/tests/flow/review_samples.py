"""Synthetic site review records for offline tests only."""

from hashlib import sha256
from pathlib import Path

from dft_agent.core.records import compact


def review(subject: dict, level="verified") -> dict:
    group = dict(
        rule="SIG-03", revision=1, role="scan_en", mode="scan", domain="clk",
        stage="rtl.drc", protocol="synthetic-r1", window="F,S,L,C", view="rtl",
        source_kind="port", level=level, review="1" * 64,
        validation=None if level == "reviewed" else "2" * 64,
        action="prepare" if level == "required" else "advise",
        candidates=["clk", "d"], complete=True, applies=True,
    )
    rows = []
    for candidate, value in (("clk", "0111"), ("d", "0100")):
        for key, val, origin in (("want", "0100", "protocol"), ("seen", value, "replay")):
            rows.append(dict(id="E" + str(len(rows) + 1), group=0, candidate=candidate,
                             field=key, value=val, origin=origin, ref="3" * 64))
    return dict(schema=1, subject=subject, groups=[group], observations=rows)


def save(path: Path, doc: dict) -> str:
    raw = compact(doc)
    path.write_bytes(raw)
    return sha256(raw).hexdigest()
