"""The runner discloses a bounded sample of observed rule events."""

import json
import unittest

from dft_agent.checks.acceptance import blocking_rules
from dft_agent.cli.flow_runner import _stage
from dft_agent.diagnostics.logs import scan_lines


class RuleSummary(unittest.TestCase):
    def test_summary_is_only_a_window(self):
        for n in (12, 13, 100, 101):
            ids = ["C2"] * (n - 1) + ["C4"]
            lines = ["// Warning: Rule %s violation occurs 1 time\n" % r for r in ids]
            facts = scan_lines(lines, 0, event_stats=True)
            out = _stage(dict(facts, id="rtl.drc"))
            self.assertEqual(facts["warning_rules"]["C4"], 1)
            self.assertEqual(facts["event_stats"], dict(events=n, retained=min(n, 100)))
            self.assertEqual(out["rule_window"]["events"], n)
            self.assertEqual(out["rule_window"]["truncated"], n > 12)
            self.assertEqual(len(out["rules"]), 12)
            self.assertEqual(out["rules"][-1]["rule"], "C4" if n == 12 else "C2")

    def test_full_names_and_no_raw_text(self):
        rows = [dict(rule=k, line=i, occurrences=1)
                for i, k in enumerate(("C1", "DFT_C1", "SECRET/path"), 1)]
        out = _stage(dict(id="rtl.drc", rule_events=rows))
        self.assertEqual([r["rule"] for r in out["rules"]], ["C1", "DFT_C1"])
        self.assertNotIn("SECRET", json.dumps(out))
        self.assertTrue(out["rule_window"]["filtered"])
        self.assertIsNone(out["rule_window"]["events"])
        self.assertIsNone(out["rule_window"]["truncated"])

    def test_unrecognized_message_never_proves_zero(self):
        facts = scan_lines(["// unclassified report entry\n"], 0, event_stats=True)
        self.assertEqual(_stage(dict(facts, id="rtl.drc"))["rule_window"]["coverage"], "observed_only")

    def test_counts_are_opt_in_and_do_not_change_acceptance(self):
        lines = ["// Warning: Rule C2 violation occurs 7 times\n"] * 100 + [
            "// Warning: Rule C4 violation occurs 3 times\n",
            "// There were 2 clock rule C3 violations\n",
            "// command: set_drc_handling C1 ignore\n",
        ]
        facts = scan_lines(lines, 0, event_stats=True)
        self.assertEqual(facts.pop("event_stats"), dict(events=102, retained=100))
        self.assertEqual(facts, scan_lines(lines, 0))
        self.assertEqual(facts["warning_rules"], {"C2": 700, "C4": 3})
        self.assertEqual(facts["other_rule_reports"], {"C3": 2})
        self.assertEqual(blocking_rules(facts, ["C4", "C3", "C1"]), ["C4", "C3", "C1"])

    def test_filter_after_slicing_and_project_only_safe_fields(self):
        row = dict(rule="DFT_C1", line=1, occurrences=0, mode="SECRET", text="SECRET")
        rows = [
            row, None, "SECRET", {}, dict(row, rule=42), dict(row, rule="C1\nSECRET"),
            dict(row, line=True), dict(row, line=0), dict(row, line="SECRET"),
            dict(row, occurrences=False), dict(row, occurrences=-1), dict(row, occurrences="SECRET"),
            dict(row, rule="C4"),
        ]
        out = _stage(dict(id="rtl.drc", rule_events=rows))
        self.assertEqual(out["rules"], [dict(rule="DFT_C1", line=1, occurrences=0)])
        self.assertNotIn("SECRET", json.dumps(out))
        self.assertEqual(out["rule_window"], dict(
            events=None, returned=1, filtered=True, truncated=True,
            coverage="observed_only", next="review_original_check",
        ))

    def test_malformed_stats_do_not_establish_a_total(self):
        rows = [dict(rule="C2", line=1, occurrences=4)]
        for stats in (None, [], "SECRET", {}, dict(events=0, retained=1),
                      dict(events=True, retained=1), dict(events=1, retained=True),
                      dict(events=1, retained=0), dict(events=1, retained=1.0)):
            with self.subTest(stats=stats):
                out = _stage(dict(id="rtl.drc", rule_events=rows, event_stats=stats))
                self.assertEqual(out["rules"], rows)
                self.assertIsNone(out["rule_window"]["events"])
                self.assertIsNone(out["rule_window"]["truncated"])

    def test_no_disclosable_events_array_restricts_counts(self):
        for fields in ({}, dict(rule_events=None), dict(rule_events="SECRET"), dict(rule_events={})):
            with self.subTest(fields=fields):
                out = _stage(dict(fields, id="rtl.drc", event_stats=dict(events=0, retained=0)))
                self.assertEqual(out["rules"], [])
                self.assertEqual(out["rule_window"], dict(coverage="restricted", next="review_original_check"))
