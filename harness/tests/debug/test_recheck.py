"""Compare scoped DRC evidence and close one independently reviewed investigation."""

import unittest

from dft_agent.checks.recheck import compare, closure


class Recheck(unittest.TestCase):
    def setUp(self):
        self.old = dict(comparable="s", scope_ok=True, complete=True, enabled=True,
                        started=True, finished=True, unparsed=0, ignored=[], waived=[],
                        policy="p", events=["A", "B"])
        self.new = dict(self.old, events=[])
        self.trial = dict(baseline=True, one_change=True, prediction=True, rerun=True,
                          comparable=True, independent=True, required=["shift"], results={"shift": "PASS"})

    def test_delta_and_downstream(self):
        old, trial = self.old, self.trial
        clean = compare(old, dict(old, events=[]))
        self.assertIs(clean["verdict"], True)
        shift = compare(old, dict(old, events=["B", "C"]))
        self.assertEqual((shift["removed"], shift["kept"], shift["added"]), (["A"], ["B"], ["C"]))
        self.assertIs(shift["verdict"], False)
        self.assertIsNone(compare(old, {"total": 0})["verdict"])
        self.assertEqual(compare(dict(old, events=["A", "A"]), dict(old, events=["A"]))["removed"], ["A"])
        self.assertIs(closure(clean, trial), True)
        self.assertIs(closure(clean, dict(trial, results={"shift": "FAIL"})), False)
        self.assertIsNone(closure(clean, dict(trial, results={})))
        self.assertIsNone(closure(clean, dict(trial, independent=False)))

    def test_counts_every_occurrence_of_each_normalized_key(self):
        old = dict(self.old, events=["B", "A", "A", "C1", "B", "A", "A"])
        new = dict(self.new, events=["DFT_C1", "A", "B", "A", "B", "B", "B"])
        diff = compare(old, new)
        self.assertEqual(diff, dict(verdict=False, removed=["A", "A", "C1"], kept=["A", "A", "B", "B"],
                                    added=["B", "B", "DFT_C1"]))
        self.assertIs(closure(diff, self.trial), False)

    def test_comparable_scope_allows_changed_rtl_inputs(self):
        before = dict(self.old, inputs="old")
        after = dict(self.new, inputs="new")
        self.assertEqual(compare(before, after), dict(verdict=True, removed=["A", "B"], kept=[], added=[]))

    def test_scope_and_original_coverage_required_on_both_sides(self):
        gap = dict(verdict=None, removed=[], kept=[], added=[])
        for key in self.old:
            with self.subTest(missing=key):
                old, new = dict(self.old), dict(self.new)
                del old[key], new[key]
                self.assertEqual(compare(old, self.new), gap)
                self.assertEqual(compare(self.old, new), gap)
        for change in (dict(comparable="other"), dict(policy="other"), dict(scope_ok=False),
                       dict(complete=False), dict(enabled=False), dict(started=False), dict(finished=False),
                       dict(ignored=["A"]), dict(waived=["B"]), dict(unparsed=1), dict(coverage="restricted"),
                       dict(rule_window={})):
            with self.subTest(change=change):
                self.assertEqual(compare(dict(self.old, **change), self.new), gap)
                self.assertEqual(compare(self.old, dict(self.new, **change)), gap)

    def test_requires_real_identifiers_and_a_nonempty_baseline(self):
        self.assertIsNone(compare(self.new, self.new)["verdict"])
        self.assertIsNone(compare(None, self.new)["verdict"])
        self.assertIsNone(compare(self.old, [])["verdict"])
        for invalid in ("", " ", "A ", True, [], ["A"], {"rule": "C1"}, None):
            for key in ("comparable", "policy"):
                with self.subTest(key=key, invalid=invalid):
                    change = {key: invalid}
                    self.assertIsNone(compare(dict(self.old, **change), dict(self.new, **change))["verdict"])
            with self.subTest(event=invalid):
                self.assertIsNone(compare(dict(self.old, events=["A", invalid]), self.new)["verdict"])
                self.assertIsNone(compare(self.old, dict(self.new, events=[invalid]))["verdict"])
        for invalid in ("A", ("A",), {}, 1, None):
            self.assertIsNone(compare(dict(self.old, events=invalid), self.new)["verdict"])
            self.assertIsNone(compare(self.old, dict(self.new, events=invalid))["verdict"])

    def test_closure_requires_a_consistent_clean_diff(self):
        clean = compare(self.old, self.new)
        for invalid in (None, {}, {"verdict": True}, dict(clean, verdict=1), dict(clean, removed=[]),
                        dict(clean, removed=[{}]), dict(clean, kept=["A"]), dict(clean, added=["C"])):
            with self.subTest(invalid=invalid):
                self.assertIsNone(closure(invalid, self.trial))

    def test_trial_must_supply_every_field_and_exact_flags(self):
        clean = compare(self.old, self.new)
        self.assertIsNone(closure(clean, None))
        for key in self.trial:
            with self.subTest(key=key):
                trial = dict(self.trial, verified=True)
                del trial[key]
                self.assertIsNone(closure(clean, trial))
                self.assertIsNone(closure(clean, dict(self.trial, **{key: 1})))
        for key in ("independent", "baseline", "one_change", "comparable"):
            self.assertIsNone(closure(clean, dict(self.trial, **{key: False})))
        for key in ("prediction", "rerun"):
            self.assertIs(closure(clean, dict(self.trial, **{key: False})), False)

    def test_reviewed_empty_downstream_requires_explicit_results(self):
        clean = compare(self.old, self.new)
        trial = dict(self.trial, required=[], results={})
        self.assertIs(closure(clean, trial), True)
        del trial["results"]
        self.assertIsNone(closure(clean, trial))

    def test_downstream_requires_exact_coverage(self):
        clean = compare(self.old, self.new)
        trial = dict(self.trial, required=["shift", "capture"])
        self.assertIs(closure(clean, dict(trial, results={"capture": "PASS", "shift": "PASS"})), True)
        self.assertIs(closure(clean, dict(trial, results={"capture": "FAIL"})), False)
        self.assertIsNone(closure(clean, trial))
        for change in (dict(required=["shift", "shift"]), dict(required=[[]]), dict(required="shift"),
                       dict(required=[" "], results={" ": "PASS"}), dict(results=["PASS"]),
                       dict(results={"shift": "PASS", "other": "PASS"}), dict(results={"shift": "SKIPPED"}),
                       dict(results={"shift": {"run": "old", "status": "PASS"}})):
            with self.subTest(change=change):
                self.assertIsNone(closure(clean, dict(self.trial, **change)))
