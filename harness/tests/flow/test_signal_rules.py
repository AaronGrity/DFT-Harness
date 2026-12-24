"""Synthetic protocol witnesses, counterexamples and insufficient observations."""

import itertools
import unittest

from dft_agent.checks.signals import signal


class SignalRules(unittest.TestCase):
    def test_signal_witnesses(self):
        cases = {
            "SIG-01": [dict(route=True, legal=True), dict(route=False), {}],
            "SIG-02": [dict(u=0, inv=1, low=0), dict(u=0, inv=1, low=1), dict(u=0, inv=1)],
            "SIG-03": [dict(want="100", seen="100"), dict(want="110", seen="100"),
                       dict(want="100", seen="1?0")],
            "SIG-04": [dict(want_states=["00", "11"], direct=True, complete=True),
                       dict(want_states=["10"], direct=True), dict(direct=True)],
            "SIG-06": [dict(model="or_n", shift="11", follow="01"),
                       dict(model="or_n", shift="11", follow="11"), dict(model="or_n")],
            "SIG-07": [dict(paths=[[1, 1]], stable=True),
                       dict(paths=[[1, 0], [0, 1]], stable=True, exhaustive=True),
                       dict(paths=[[1, 1]])],
        }
        for rule, variants in cases.items():
            for facts, expected in zip(variants, (True, False, None)):
                with self.subTest(rule=rule, facts=facts):
                    self.assertIs(signal(rule, facts), expected)
        self.assertIs(signal("SIG-03", dict(want="0100", seen="0111")), False)
        self.assertIsNone(signal("SIG-07", dict(stable=True, paths=[[1, 0]])))

    def test_route_and_driver_legality_are_both_required(self):
        self.assertIs(signal("SIG-01", dict(legal=False)), False)
        self.assertIsNone(signal("SIG-01", dict(route=True)))
        self.assertIsNone(signal("SIG-01", dict(route=1, legal=True)))
        self.assertIsNone(signal("SIG-01", dict(route=True, legal=0)))

    def test_polarity_parity(self):
        for u, inv, low in itertools.product((0, 1), repeat=3):
            facts = dict(u=u, inv=inv, low=low)
            with self.subTest(facts=facts):
                self.assertIs(signal("SIG-02", facts), (u + inv + low) % 2 == 1)
        for field in ("u", "inv", "low"):
            for invalid in (False, True, 0.0, -1, 2, "1", None):
                facts = dict(u=0, inv=1, low=0)
                facts[field] = invalid
                with self.subTest(facts=facts):
                    self.assertIsNone(signal("SIG-02", facts))

    def test_launch_event_and_forbidden_sample(self):
        self.assertIs(signal("SIG-03", dict(want="0100", seen="0100")), True)
        self.assertIs(signal("SIG-03", dict(want="0110", seen="0100")), False)
        self.assertIs(signal("SIG-03", dict(want="100", seen="1X0")), False)
        self.assertIsNone(signal("SIG-03", dict(want="100", seen="10")))

    def test_direct_mapping_requires_complete_binary_states_for_support(self):
        self.assertIs(signal("SIG-04", dict(direct=True, want_states=["11", "01"])), False)
        self.assertIsNone(signal("SIG-04", dict(direct=False, want_states=["10"])))
        self.assertIsNone(signal("SIG-04", dict(direct=1, want_states=["10"])))
        self.assertIsNone(signal("SIG-04", dict(direct=True, want_states=["00"], complete=1)))
        for states in (None, [], "11", ["1"], ["00", "1?"], [[]], [1], ["00"] * 5):
            with self.subTest(states=states):
                self.assertIsNone(signal("SIG-04", dict(direct=True, complete=True, want_states=states)))

    def test_reset_refutation_in_either_window_is_sufficient(self):
        self.assertIs(signal("SIG-06", dict(model="or_n", shift="01")), False)
        self.assertIs(signal("SIG-06", dict(model="or_n", shift="1?", follow="11")), False)
        self.assertIsNone(signal("SIG-06", dict(model="or_n", shift="11")))
        self.assertIsNone(signal("SIG-06", dict(model="or_n", shift="11", follow="1")))
        self.assertIsNone(signal("SIG-06", dict(model="other", shift="11", follow="01")))

    def test_clock_requires_one_stable_state_with_all_gates_open(self):
        paths = [[1, 0, 1], [1, 1, 0]]
        self.assertIsNone(signal("SIG-07", dict(stable=True, paths=paths, exhaustive=1)))
        self.assertIs(signal("SIG-07", dict(stable=True, paths=paths, exhaustive=True)), False)
        paths.append([1, 1, 1])
        self.assertIsNone(signal("SIG-07", dict(stable=1, paths=paths)))
        self.assertIs(signal("SIG-07", dict(stable=True, paths=paths)), True)
        self.assertIs(signal("SIG-07", dict(stable=True, paths=[[1] * 32] * 256)), True)

    def test_malformed_clock_rows_never_establish_reachability_or_exclusion(self):
        for paths in (None, [], [1, 1], [[]], [[1]], [[0]], ["11"], [[1, 1], []], [[0, 1], [0]],
                      [[1, 0, 0], [1, 1]], [[1] * 33], [[0, 1]] * 257):
            with self.subTest(paths=paths):
                self.assertIsNone(signal("SIG-07", dict(stable=True, exhaustive=True, paths=paths)))
        for invalid in (True, False, 1.0, 0.0, None, "0", 2, []):
            for bit in (0, 1):
                paths = [[bit, invalid]]
                with self.subTest(paths=paths):
                    self.assertIsNone(signal("SIG-07", dict(stable=True, exhaustive=True, paths=paths)))

    def test_unsupported_rule_or_invalid_facts(self):
        self.assertIsNone(signal("SIG-05", dict(route=True, legal=True)))
        self.assertIsNone(signal("SIG-01", None))
