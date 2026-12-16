"""Wave browsing and import must preserve observation boundaries."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.core import resources


class WaveView(unittest.TestCase):
    def setUp(self):
        from dft_agent.console.wave import load_waves

        self.data = json.loads((resources.HOME / "workbench/waves.json").read_text())
        self.waves = load_waves(None)

    def test_synthetic_catalog_and_cross_probes(self):
        self.assertEqual(len(self.waves), 20)
        clock = self.waves["clock"]
        self.assertEqual(clock.focus, 200)
        self.assertEqual(clock.at("mid_clk", 200), "0")
        self.assertEqual(clock.at("mid_clk", 200, True), "1")
        self.assertEqual(clock.at("so", 309, True), "1")
        self.assertIsNone(self.waves["max"].at("so", 310, True))
        self.assertEqual(self.waves["drc-overlap"].at("q", 1053), "0")
        self.assertEqual(self.waves["x-single"].at("scan_out", 515), "X")
        self.assertIn("POINT_MATCHES", " ".join(self.waves["recheck"].notes))
        for key, wave in self.waves.items():
            self.assertLessEqual(wave.start, wave.focus)
            self.assertGreaterEqual(wave.end, wave.focus)
            for trace in wave.rows:
                for t, v in trace.points:
                    self.assertEqual(wave.at(trace.name, t), v, key)

    def test_event_navigation_and_zoom(self):
        from dft_agent.console.wave import Cursor

        c = Cursor(self.waves["drc-overlap"])
        self.assertEqual(c.time, 1045)
        c.event(-1)
        self.assertEqual(c.time, 1030)
        c.event(1)
        c.event(1)
        self.assertEqual(c.time, 1053)
        for _ in range(9):
            c.zoom(1)
        left, right = c.window
        self.assertLessEqual(right - left, 16)
        self.assertLessEqual(left, c.time)
        self.assertLessEqual(c.time, right)
        c.jump(0)
        self.assertEqual(c.window[0], 250)
        c.jump(100000)
        self.assertEqual(c.window[1], 2000)
        c.reset()
        self.assertEqual(c.window, (250, 2000))
        self.assertEqual(c.time, 1045)

    def test_external_input_only_displays_supplied_traces(self):
        from dft_agent.console.workspace import Source, Workspace

        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "local.json"
            for key in ["drc-overlap", "drc-control", "x-highz", "x-masked", "x-single"]:
                group = "drc" if key.startswith("drc") else "xtrace"
                p.write_text(json.dumps(self.data[group][key]["raw"]))
                w = Workspace(Source(wave=p))
                self.assertFalse(w.is_example)
                self.assertEqual(len(w.waves), 1)
                self.assertTrue(w.cursor.wave.external)
                self.assertIn("合成", w.cursor.wave.origin)
                self.assertEqual(w.view, "wave")
                self.assertEqual(len(w.cursor.wave.rows), 4 if group == "drc" else 1)
                self.assertFalse(w.scene["facts"])
                self.assertFalse(w.review()["evidence"])

    def test_mismatch_consistency_validation(self):
        from dft_agent.console.wave import decode

        clock = self.data["cases"]["clock"]
        raw = dict(
            clock,
            observation="CANDIDATES",
            target="/so",
            window_ps=[15, 350],
            target_levels_ps=clock["rows"][-1][-1],
            reference_levels_ps=self.data["good"][-1][-1],
        )
        w = decode(dict(raw, readers_agree=True, wave_sha256="a" * 64))
        self.assertIn("两种读法一致", " ".join(w.notes))
        self.assertIn("aaaaaaaaaaaa", " ".join(w.notes))
        self.assertEqual(len(w.rows), 1)
        self.assertEqual(w.at("/so", 340), "0")
        self.assertEqual(w.at("/so", 340, True), "1")
        for key, value in [
            ("target", "\x1b[2J"),
            ("first_divergence_ps", 308),
            ("target_levels_ps", [[15, "1"]]),
            ("target_levels_ps", [[15, "0"], [15, "1"]]),
            ("window_ps", [True, 350]),
            ("first", dict(clock["first"], actual="1")),
            ("reference_levels_ps", None),
            ("reference_levels_ps", [[15, "0"], [309, "9"]]),
        ]:
            with self.assertRaises(ValueError, msg=key):
                decode(dict(raw, **{key: value}))

    def test_reject_inconsistent_control_and_x_reports(self):
        from dft_agent.console.wave import decode

        for change in (
            {"q_transition_ps": 1052},
            {"observation": "NO_ACTIVE_PULSE_IN_WINDOW"},
            {"pulses_ps": {"source": [], "control": []}},
        ):
            doc = copy.deepcopy(self.data["drc"]["drc-overlap"]["raw"])
            doc["investigation"]["window"].update(change)
            with self.assertRaises(ValueError):
                decode(doc)
        for change in (
            {"x_onset_ps": 510},
            {"candidates": []},
            {"observation": "SINGLE_CANDIDATE"},
            {"x_end_ps": 900},
            {"window_ps": [50, 514]},
        ):
            with self.assertRaises(ValueError):
                decode(dict(self.data["xtrace"]["x-multi"]["raw"], **change))

    def test_reject_unsupported_and_oversize_files(self):
        from dft_agent.console.wave import load_waves

        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "local.json"
            for value in (b"{}", b"{bad json", b"[]", b"null", b"X" * (4194304 + 1)):
                p.write_bytes(value)
                with self.assertRaises(ValueError):
                    load_waves(p)
