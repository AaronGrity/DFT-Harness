"""Short answers must not manufacture a root cause or merge distinct DRC runs."""

import tempfile
import unittest
from pathlib import Path

from dft_agent.console.facts import clock_answer, clock_evidence, clock_groups
from dft_agent.diagnostics.logs import read_log


def report(entries, rule="C4", expected=None, check=True):
    lines = ["// command: check_design_rules"] if check else []
    if expected is not None and check:
        lines.append(f"// There were {expected} clock rule {rule} fails (test).")
    lines.append(f"// command: report_drc_rules {rule} -verbose")
    for number, source, target in entries:
        lines.append(f"// Clock /clk failed rule {rule} on input {target} of /top/reg (9). ({rule}-{number})")
        if source is not None:
            lines.append(f"// Source of violation: input {source} of /top/gate (5).")
    return "\n".join(lines) + "\n"


def inspect(text):
    with tempfile.TemporaryDirectory() as td:
        log = Path(td, "a.log")
        log.write_text(text)
        return read_log(log, True, native_ids=True)


class ClockGroups(unittest.TestCase):
    def test_report_header_is_a_boundary_even_if_it_has_no_rows(self):
        full = report([(1, 5, 1)], expected=1)
        groups = clock_groups(inspect(full + report([], check=False)), "C4")
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0].percent, "100.0%")
        self.assertEqual(groups[1].endpoints, 0)
        self.assertIsNone(groups[1].percent)
        self.assertFalse(groups[1].leaders)

    def test_disjoint_and_overlap(self):
        entries = [(1, 5, 2), (2, 5, 3), (3, 4, 1), (4, 4, 3), (5, 1, 0)]
        (g,) = clock_groups(inspect(report(entries, expected=5)), "C4")
        self.assertEqual((len(g.leaders), g.endpoints, g.union, g.percent), (3, 4, 3, "75.0%"))
        self.assertEqual([a.count for a in g.leaders], [2, 2, 1])
        self.assertEqual([a.row["occurrence"] for a in g.leaders], [1, 3, 5])
        evidence = "\n".join(clock_evidence(g))
        self.assertIn("C4-3", evidence)
        self.assertIn("8–9", evidence)
        self.assertNotIn("/top", evidence)
        self.assertIn("75.0%", clock_answer(g)[0])
        self.assertIn("去重", clock_answer(g)[0])

    def test_repeat_and_truncated(self):
        complete = report([(1, 1, 1), (2, 2, 2)], expected=2)
        other = report([(1, 9, 8)], expected=1)
        groups = clock_groups(inspect(complete + other), "C4")
        self.assertEqual([(g.endpoints, g.leaders[0].row["line"]) for g in groups], [(2, 4), (1, 11)])
        for text in (
            report([(1, None, 2)], expected=1),
            report([(1, 2, 3)], expected=2),
            report([(1, 1, 1), (1, 2, 2)], expected=2),
            report([(2, 1, 3)], expected=1),
            report([(1, 2, 3)], check=False),
            report([(n, 3, n) for n in range(1, 514)], expected=513),
        ):
            (g,) = clock_groups(inspect(text), "C4")
            self.assertIsNone(g.percent)
            self.assertNotIn("%", " ".join(clock_answer(g)))
        a, b = clock_groups(inspect(complete + report([(1, 1, 1)], check=False)), "C4")
        self.assertEqual((a.endpoints, b.endpoints), (2, 1))
        self.assertIsNone(b.percent)

    def test_pilot_shape_and_identifiers(self):
        src = [10, 11] + [3] * 123 + [4] * 123 + list(range(12, 21))
        r = report([(n, s, n) for n, s in enumerate(src, 1)], expected=257)
        (g,) = clock_groups(inspect(r), "C4")
        self.assertEqual((g.union, g.endpoints, g.percent), (246, 257, "95.7%"))
        self.assertEqual([x.row["occurrence"] for x in g.leaders[:2]], [3, 126])
        self.assertIn("246 / 257", clock_answer(g)[0])
        self.assertIn("C4-126", clock_answer(g)[1])
        self.assertNotIn("/top", str(clock_answer(g)))
        self.assertIn("11", clock_evidence(g)[-1])

    def test_legacy_json_keeps_original_shape(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td, "sample.log")
            p.write_text(report([(9, 1, 4)], rule="C3", expected=1))
            self.assertNotIn("occurrence", read_log(p, True)["drc_findings"][0])
            full = read_log(p, True, native_ids=True)
            self.assertEqual(clock_groups(full, "C3")[0].leaders[0].row["occurrence"], 9)
            self.assertFalse(clock_groups(full, "C4"))
