"""Occurrence identity and evidence for a check with no reported violations."""

import unittest

from dft_agent.checks.drc_review import clean_check, same_occurrence


class DrcReview(unittest.TestCase):
    def setUp(self):
        self.event = {k: "a" for k in ("inputs", "release", "design", "instance", "view", "stage", "mode",
                                       "run", "attempt", "round", "rule", "object", "log_sha256")}
        self.event.update(rule="DFT_C1", attempt=1, round=2, occurrence=1, line=55)
        self.check = dict(enabled=True, started=True, finished=True, complete=True,
                          unparsed=0, ignored=[], waived=[], events=[], scope_ok=True)

    def test_identity(self):
        a = self.event
        self.assertIs(same_occurrence(a, dict(a)), True)
        self.assertIs(same_occurrence(a, dict(a, mode="b")), False)
        self.assertIsNone(same_occurrence(a, {"line": 55}))
        self.assertIs(same_occurrence(a, dict(a, rule="C1")), False)

    def test_shared_scope_and_reliable_occurrence(self):
        a = self.event
        for key in ("inputs", "release", "design", "instance", "view", "stage", "mode",
                    "run", "attempt", "round", "rule", "object"):
            with self.subTest(key=key):
                b = dict(a)
                del b[key]
                self.assertIsNone(same_occurrence(a, b))
                b[key] = 3 if key in ("attempt", "round") else "b"
                self.assertIs(same_occurrence(a, b), False)
        self.assertIs(same_occurrence(a, dict(a, occurrence=2)), False)
        self.assertIs(same_occurrence(a, dict(a, log_sha256="b", line=23)), True)
        self.assertIs(same_occurrence(a, {"mode": "b"}), False)

    def test_malformed_scope_cannot_identify_an_occurrence(self):
        a = self.event
        self.assertIsNone(same_occurrence(None, a))
        for invalid in (dict(attempt=True), dict(round=2.0), dict(round=0), dict(attempt=-1),
                        dict(rule=[]), dict(instance=" "), dict(object=None), dict(run=False)):
            with self.subTest(invalid=invalid):
                b = dict(a, **invalid)
                self.assertIsNone(same_occurrence(a, b))
                self.assertIsNone(same_occurrence(b, b))

    def test_fallback_requires_the_same_original_location(self):
        a = self.event
        b = dict(a)
        del b["occurrence"]
        self.assertIs(same_occurrence(a, b), True)
        self.assertIsNone(same_occurrence(a, dict(b, line=56)))
        self.assertIsNone(same_occurrence(a, dict(b, log_sha256="b")))
        self.assertIsNone(same_occurrence(a, dict(b, log_sha256=None)))
        for invalid in (True, 1.0, "1", 0, -1):
            with self.subTest(invalid=invalid):
                self.assertIsNone(same_occurrence(a, dict(a, occurrence=invalid, line=56)))
                self.assertIsNone(same_occurrence(dict(b, line=1), dict(b, line=invalid)))
                self.assertIsNone(same_occurrence(dict(b, line=invalid), dict(b, line=1)))

    def test_clean_requires_positive_coverage(self):
        c = self.check
        self.assertIs(clean_check(c), True)
        self.assertIs(clean_check(dict(c, events=[{"line": 13}])), False)
        self.assertIsNone(clean_check({"rules": [], "checked_drc": True}))
        self.assertIsNone(clean_check(dict(c, unparsed=1)))
        self.assertIsNone(clean_check(dict(c, ignored=["C4"])))

    def test_one_in_scope_violation_is_enough(self):
        for events in (["A"], [{"line": 101}], [{"id": "C4@13"}], [{"rule": "C4"}], [None, "DFT_C1"]):
            with self.subTest(events=events):
                self.assertIs(clean_check(dict(scope_ok=True, events=events, complete=False)), False)
                self.assertIsNone(clean_check(dict(self.check, scope_ok=False, events=events)))

    def test_missing_or_malformed_coverage_is_unknown(self):
        self.assertIsNone(clean_check(None))
        for key in self.check:
            with self.subTest(missing=key):
                c = dict(self.check, checked_drc=True, exit_code=0)
                del c[key]
                self.assertIsNone(clean_check(c))
        for key in ("enabled", "started", "finished", "complete", "scope_ok"):
            for value in (False, 1):
                self.assertIsNone(clean_check(dict(self.check, **{key: value})))
        for invalid in (dict(unparsed=False), dict(unparsed=0.0), dict(waived=["C4"]), dict(ignored=None),
                        dict(events=1), dict(events="C1"), dict(events=()), dict(events=[None, "", {}, True]),
                        dict(events=[{"line": False}, {"rule": []}, {"id": " "}])):
            with self.subTest(invalid=invalid):
                self.assertIsNone(clean_check(dict(self.check, **invalid)))

    def test_runner_window_cannot_establish_original_coverage(self):
        for coverage in ("observed_only", "restricted"):
            window = dict(coverage=coverage, events=0, truncated=False)
            self.assertIsNone(clean_check(window))
            self.assertIsNone(clean_check(dict(self.check, rule_window=window)))
            self.assertIsNone(clean_check(dict(self.check, coverage=coverage)))

    def test_runner_window_cannot_hide_or_supply_original_violations(self):
        check = dict(scope_ok=True, complete=False, events=[{"line": 13}])
        window = dict(coverage="observed_only", events=0, truncated=False)
        self.assertIs(clean_check(dict(check, rule_window=window)), False)
        self.assertIsNone(clean_check(dict(self.check, rule_window=dict(window, events=1))))
