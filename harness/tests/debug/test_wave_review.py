"""No HDL parser or EDA tool needed for the sampling and replay contracts."""

import unittest
from types import SimpleNamespace

from dft_agent.wave.gates import Driver
from dft_agent.wave.hdl import Unknown
from dft_agent.wave.review import compare, sample
from dft_agent.wave.scan_window import scan_chain


def gate(kind, *inputs):
    return Driver(kind, inputs, 0, "unit.sv", 1)


def x_case():
    case = dict(
        kind="x",
        target="/out",
        clock="/ck",
        edge="posedge",
        start_ps=0,
        end_ps=40,
        strobe_ps=2,
        enable="/en",
        expected="01",
    )
    graph = {
        "/out": gate("and", "/data", "/side"),
        "/data": gate("primary_input"),
        "/side": gate("primary_input"),
    }
    cone = SimpleNamespace(case=case, graph=graph)
    waves = {
        "/ck": [(0, "0"), (10, "1"), (20, "0"), (30, "1"), (40, "0")],
        "/en": [(0, "1")],
        "/data": [(0, "0"), (7, "x"), (21, "1")],
        "/side": [(0, "1")],
    }
    waves["/out"] = waves["/data"]
    return cone, waves


def scan_case():
    cone, w = x_case()
    cone.case.update(kind="scan", scan_in="/in", target="/so", strobe_ps=4)
    cone.models = {
        k: dict(q="Q", d="D", si="SI", ck="CK", se="SE", se_active="1", cq_ps=2, edge="posedge")
        for k in ("/a", "/b")
    }
    cone.outputs = {c + "/Q": c for c in cone.models}
    cone.graph = {"/so": gate("port", "/b/Q"), "/in": gate("primary_input")}
    w["/in"] = [(0, "1"), (21, "0")]
    w["/a/Q"] = [(0, "0"), (12, "1"), (32, "0")]
    w["/b/Q"] = w["/so"] = [(0, "0"), (32, "1")]
    for cell, driver in (("/a", "/in"), ("/b", "/a/Q")):
        cone.graph[cell + "/SI"] = gate("port", driver)
        cone.graph[cell + "/Q"] = gate("register")
        w[cell + "/CK"], w[cell + "/SE"] = w["/ck"], [(0, "1")]
        w[cell + "/SI"] = w[driver]
        w[cell + "/D"] = [(0, "0" if cell == "/a" else "1"), (21, "1" if cell == "/a" else "0")]
    cone.links = scan_chain(cone)
    return cone, w


def check(cone, bad, fixed):
    return compare(cone, bad, sample(cone, bad), fixed, sample(cone, fixed))["status"]


class WaveReview(unittest.TestCase):
    def test_x_traces_actual_enabled_sample_and_rechecks_all_points(self):
        cone, bad = x_case()
        before = sample(cone, bad)
        self.assertEqual(before["first_failure"]["at_ps"], 12)
        self.assertEqual(before["trace"]["candidates"][0]["path"], "/data")
        self.assertEqual(before["first_observed_x_ps"], 7)
        good = [(0, "0"), (21, "1")]
        self.assertEqual(check(cone, bad, dict(bad, **{"/data": good, "/out": good})), "WINDOW_MATCHES")
        self.assertEqual(check(cone, bad, bad), "STILL_FAILING")
        skew = dict(bad, **{"/ck": [(0, "0"), (11, "1"), (20, "0"), (30, "1"), (40, "0")]})
        self.assertEqual(check(cone, bad, skew), "SCOPE_CHANGED")

    def test_masked_or_missing_enable_never_clears_x(self):
        cone, bad = x_case()
        for changes in ([(0, "0")], [(0, "x")], [(0, "1"), (11, "0"), (14, "1")]):
            self.assertEqual(check(cone, bad, dict(bad, **{"/en": changes})), "SCOPE_CHANGED")
        cone.case.update(expected="-1")
        bad["/en"] = [(0, "0"), (20, "1")]
        result = sample(cone, bad)
        self.assertIsNone(result["first_failure"])
        self.assertNotIn("trace", result)
        self.assertEqual(check(cone, bad, bad), "NO_BASELINE")

    def test_known_wrong_value_and_later_regression_do_not_clear_x(self):
        cone, bad = x_case()
        for wrong in ([(0, "0"), (7, "1")], [(0, "0"), (21, "x")], [(0, "0")]):
            fixed = dict(bad, **{"/out": wrong, "/data": wrong})
            self.assertNotEqual(check(cone, bad, fixed), "WINDOW_MATCHES")
        masked = dict(bad, **{"/side": [(0, "0"), (21, "1")], "/out": [(0, "0"), (21, "1")]})
        self.assertEqual(check(cone, bad, masked), "SCOPE_CHANGED")

    def test_shift_link_is_checked_independently_of_local_mux(self):
        cone, good = scan_case()
        broken = [(0, "1")]
        bad = dict(good, **{"/b/SI": broken, "/b/Q": [(0, "0"), (12, "1")], "/so": [(0, "0"), (12, "1")]})
        result = sample(cone, bad)
        self.assertEqual(result["first_failure"]["code"], "LINK_MISMATCH")
        self.assertEqual(result["first_failure"]["path"], "/b/SI")
        self.assertEqual(result["first_failure"]["source"], "/a/Q")
        self.assertEqual(result["first_failure"]["edge_ps"], 10)
        self.assertEqual(result["first_failure"]["at_ps"], 9)
        self.assertEqual(check(cone, bad, good), "WINDOW_MATCHES")
        self.assertEqual(check(cone, bad, bad), "STILL_FAILING")

    def test_local_q_and_tail_mismatch_are_distinct(self):
        cone, good = scan_case()
        self.assertEqual(sample(cone, good)["state"], "matched")
        for path, cause in (("/a/Q", "CAPTURE_MISMATCH"), ("/so", "OUTPUT_MISMATCH")):
            failed = sample(cone, dict(good, **{path: [(0, "0")]}))
            self.assertEqual(failed["first_failure"]["code"], cause)

    def test_hidden_q_pulse_and_same_tick_strobe_are_not_clean_samples(self):
        cone, good = scan_case()
        bad = dict(good, **{"/so": [(0, "0")]})
        glitch = dict(good, **{"/b/Q": [(0, "0"), (16, "1"), (18, "0"), (32, "1")]})
        self.assertEqual(check(cone, bad, glitch), "INCONCLUSIVE")
        self.assertEqual(sample(cone, glitch)["first_gap"]["code"], "Q_TIMING")
        cone, wave = x_case()
        wave["/out"] = [(0, "0"), (12, "x"), (21, "1")]
        result = sample(cone, wave)
        self.assertEqual(result["first_gap"]["code"], "STROBE_RACE")
        self.assertEqual(result["state"], "unknown")

    def test_earlier_gaps_do_not_erase_a_failure_or_imply_its_priority(self):
        cone, good = scan_case()
        bad = dict(good, **{"/a/D": [(0, "1")], "/so": [(0, "0")]})
        before = sample(cone, bad)
        self.assertEqual(before["first_gap"]["edge_ps"], 10)
        self.assertEqual(before["first_failure"]["edge_ps"], 30)
        self.assertEqual(before["state"], "failed")
        self.assertNotEqual(check(cone, bad, good), "WINDOW_MATCHES")

    def test_stimulus_selection_clock_and_initial_state_drift_are_blocking(self):
        cone, good = scan_case()
        bad = dict(good, **{"/so": [(0, "0")]})
        for path, events in (
            ("/in", [(0, "1")]),
            ("/a/SE", [(0, "0")]),
            ("/b/D", [(0, "0")]),
            ("/a/CK", [(0, "0")]),
            ("/b/Q", [(0, "1")]),
        ):
            self.assertEqual(check(cone, bad, dict(good, **{path: events})), "SCOPE_CHANGED", path)

    def test_unsupported_links_and_missing_history_do_not_imply_a_pass(self):
        cone, wave = scan_case()
        cone.graph["/b/SI"] = gate("not", "/a/Q")
        with self.assertRaises(Unknown):
            scan_chain(cone)
        for key in ("/b/SI", "/b/SE", "/b/D"):
            state = sample(cone, dict(wave, **{key: [(0, "1"), (10, "0")]}))
            self.assertNotEqual(state["state"], "matched")
        wave["/ck"] = [(0, "x"), (10, "1")]
        with self.assertRaises(Unknown):
            sample(cone, wave)
