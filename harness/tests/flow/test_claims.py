"""Synthetic protocol observations and decisions in one exact scope."""

import unittest

from dft_agent.checks.claims import merge_facts, state, compare_bits
from dft_agent.core.errors import InputError


class Claims(unittest.TestCase):
    def test_duplicates_are_not_votes(self):
        s = dict(instance="a", mode="capture")
        rows = [dict(scope=s, id="e1", field="se", value="0"),
                dict(scope=s, id="e2", field="se", value="0"),
                dict(scope=dict(s, instance="b"), id="e3", field="se", value="1")]
        self.assertEqual(merge_facts(s, rows), ({"se": "0"}, {}, ["e1", "e2"]))
        rows.append(dict(scope=s, id="e4", field="se", value="1"))
        values, conflicts, refs = merge_facts(s, rows)
        self.assertNotIn("se", values)
        self.assertEqual(conflicts, {"se": ["e1", "e2", "e4"]})
        self.assertEqual(refs, ["e1", "e2", "e4"])
        self.assertEqual(state(True, False, conflicts, True), "conflict")
        self.assertEqual(merge_facts(s, [*reversed(rows), rows[0]]), (values, conflicts, refs))

    def test_expected_and_observed_need_the_same_event_scope(self):
        s = dict(instance="a", path="left", mode="capture", events=[1, 2], unit="ps")
        expected = dict(scope=s, id="p", field="expected", value="10")
        observed = dict(scope=s, id="o", field="observed", value="11")
        for change in (dict(path="right"), dict(mode="shift"), dict(unit="ns"), dict(events=[True, 2]),
                       dict(events=[1.0, 2]), dict(events=[1, 3]), dict(events=[1]), dict(domain="b")):
            with self.subTest(change=change):
                self.assertEqual(merge_facts(s, [expected, dict(observed, scope=dict(s, **change))]),
                                 ({"expected": "10"}, {}, ["p"]))
        values, conflicts, refs = merge_facts(s, [expected, observed])
        self.assertEqual((conflicts, refs), ({}, ["o", "p"]))
        self.assertIs(compare_bits(values["expected"], values["observed"]), False)

    def test_canonical_values_keep_types_and_independent_fields(self):
        s = dict(instance="a")
        row = dict(scope=s, id="z", field="sample", value={"en": True, "x": [0]})
        rows = [row, dict(row, value={"x": [0], "en": True}), dict(row, id="a", value={"en": 1, "x": [0]}),
                dict(row, id="b", field="reset", value=False)]
        self.assertEqual(merge_facts(s, rows), ({"reset": False}, {"sample": ["a", "z"]}, ["a", "b", "z"]))

    def test_reused_id_requires_the_same_record_even_before_scope_filtering(self):
        s = dict(instance="a")
        row = dict(scope=s, id="e", field="se", value="1", line=4)
        for change in (dict(scope=dict(instance="b")), dict(field="reset"), dict(value="0"), dict(line=5)):
            with self.subTest(change=change), self.assertRaisesRegex(InputError, "证据编号复用"):
                merge_facts(s, [row, dict(row, **change)])

    def test_malformed_observations_are_rejected(self):
        s = dict(instance="a")
        row = dict(scope=s, id="e", field="se", value="1")
        for invalid in ("", " ", " e", "e\n1", True, 1, [], None):
            for key in ("id", "field"):
                with self.subTest(key=key, invalid=invalid), self.assertRaises(InputError):
                    merge_facts(s, [dict(row, **{key: invalid})])
        for invalid in (None, [], {}, {1: "a"}):
            with self.assertRaises(InputError):
                merge_facts(invalid, [])
            with self.assertRaises(InputError):
                merge_facts(s, [dict(row, scope=invalid)])
        for invalid in (None, row, [None], [{"id": "e", "field": "se", "scope": s}]):
            with self.assertRaises(InputError):
                merge_facts(s, invalid)
        for invalid in (float("nan"), b"0", ("0",), {1: "1"}):
            with self.assertRaises(InputError):
                merge_facts(s, [dict(row, value=invalid)])

    def test_conditions_and_unknowns(self):
        for applies, future, verdict, expected in [
            (False, False, None, "not_applicable"), (None, False, True, "unknown"),
            (True, True, None, "deferred"), (True, False, None, "unknown"),
            (True, False, True, "supported"), (True, False, False, "refuted"),
            (None, True, None, "unknown"), (True, True, False, "refuted"), (True, True, True, "supported"),
        ]:
            self.assertEqual(state(applies, future, {}, verdict), expected)
        self.assertIsNone(compare_bits("100", "1?0"))
        self.assertIs(compare_bits("100", "1X0"), False)
        self.assertIs(compare_bits("100", "0?0"), False)

    def test_known_inapplicability_precedes_conflict(self):
        conflict = {"se": ["e1", "e2"]}
        self.assertEqual(state(False, True, conflict, True), "not_applicable")
        self.assertEqual(state(None, False, conflict, None), "conflict")
        self.assertEqual(state(True, True, conflict, None), "conflict")

    def test_no_truthiness_coercions(self):
        for invalid in (0, 1, 0.0, "false", [], {}):
            with self.assertRaises(InputError):
                state(invalid, False, {}, True)
            with self.assertRaises(InputError):
                state(False, False, {}, invalid)
            with self.assertRaises(InputError):
                state(True, invalid, {}, None)
        with self.assertRaises(InputError):
            state(True, None, {}, None)
        with self.assertRaises(InputError):
            state(True, False, [], True)

    def test_bits_require_aligned_valid_samples_and_a_cared_bit(self):
        self.assertIs(compare_bits("100", "100"), True)
        self.assertIs(compare_bits("1---0", "1XZ?0"), True)
        self.assertIs(compare_bits("100", "1?Z"), False)
        for want, seen in [("", ""), ("0", ""), ("--", "01"), ("10", "1"), ("0", "00"), ("X", "X"),
                           ("?", "0"), ("0", "-"), ("1-", "1x"), (["1"], "1"), ("1", ["1"]), (1, 1)]:
            with self.subTest(want=want, seen=seen):
                self.assertIsNone(compare_bits(want, seen))
