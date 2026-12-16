"""Check the self-contained page, imported project isolation and source/package agreement."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from dft_agent.core import resources
from dft_agent.inspection.navigator import catalog, recommend

from tests import samples
from tests.console.test_navigator import EXAMPLES, run_cli


def data(page):
    matched = re.search(r'<script id="dataset" type="application/json">(.*?)</script>', page, re.DOTALL)
    return json.loads(matched.group(1))


class Workbench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.page = self.base / "board.html"

    def test_default_is_self_contained_and_does_not_overwrite(self):
        r = json.loads(run_cli("workbench", "--out", self.page).stdout)
        self.assertEqual(r["projects"], 6)
        self.assertFalse(r["execution_authorized"])
        html = self.page.read_text()
        payload = data(html)
        self.assertEqual(len(payload["catalog"]), len(catalog()))
        self.assertEqual(
            [s["kind"] for s in payload["projects"]], ["ssn", "flat", "tam", "chiplet", "stack", "hybrid"]
        )
        self.assertEqual(payload["primary"], [recommend(s, "")["primary"] for s in payload["projects"]])
        self.assertIn("Content-Security-Policy", html)
        self.assertIn((resources.HOME.parent / "LICENSE").read_text(encoding="utf-8"), html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("<script src", html)
        self.assertNotIn(str(resources.HOME.resolve()), html)
        self.assertNotIn(str(self.base.resolve()), html)
        self.assertNotIn("DFT_API_KEY", html)
        self.assertNotIn("L0–L4", html)
        run_cli("workbench", "--out", self.page, rc=1)
        self.assertEqual(html, self.page.read_text())

    def test_standalone_user_profile_never_inherits_measurements(self):
        p = EXAMPLES / "tam.json"
        for fmt in ("html", "json"):
            path = self.base / f"live.{fmt}"
            run_cli("workbench", "-p", p, "--out", path, "--format", fmt)
            raw = path.read_text()
            result = data(raw) if fmt == "html" else json.loads(raw)
            self.assertEqual(len(result["projects"]), 1)
            self.assertEqual(result["projects"][0]["kind"], "tam")
            self.assertEqual(result["source"], "project")
            self.assertIn("selection", raw)
            for needle in ("91.25", "filter_unit", "relay", "test-private-path"):
                self.assertNotIn(needle, raw)
            self.assertNotIn("cases", result.get("waves") or {})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        run_cli("workbench", "--run-dir", self.base, "--out", self.page, rc=1)
        self.assertFalse(self.page.exists())

    def test_escape_html_and_disallow_executable_interpolation(self):
        from dft_agent.cli.export import render

        doc = json.loads((resources.HOME / "workbench/projects.json").read_bytes())[1]
        payload = "</script><script>window.pwned=true</script><img src=x onerror=bad()>"
        doc["title"] = payload
        html = render([doc], False)
        self.assertNotIn(payload, html)
        self.assertEqual(data(html)["projects"][0]["title"], payload)
        for term in ("eval(", "new Function(", "document.write(", "localStorage", "fetch("):
            self.assertNotIn(term, html)
        self.assertNotIn(payload, data(html)["commands"]["debug"])

    def test_waveform_data_points_match_actual_failure_and_reference(self):
        waves = json.loads((resources.HOME / "workbench/waves.json").read_bytes())
        self.assertEqual(len(waves["cases"]), 12)
        clock = waves["cases"]["clock"]
        bad = next(x[2] for x in clock["rows"] if x[1] == "mid_clk")
        good = next(x[2] for x in waves["good"] if x[1] == "mid_clk")
        self.assertIn([200, "1"], good)
        self.assertNotIn([200, "1"], bad)
        self.assertEqual(clock["first"]["time_ps"], 340)
        self.assertEqual(clock["first"]["expected"], "1")
        self.assertEqual(clock["first"]["actual"], "0")
        self.assertIsNone(waves["cases"]["min"]["first_divergence_ps"])

    def test_control_and_x_signals_stay_separate_from_comparison_cases(self):
        waves = json.loads((resources.HOME / "workbench/waves.json").read_bytes())
        self.assertEqual(len(waves["drc"]), 2)
        self.assertEqual(len(waves["xtrace"]), 6)
        overlap = waves["drc"]["drc-overlap"]["raw"]["investigation"]["window"]
        self.assertEqual(overlap["pulses_ps"]["control"], [[1045, 1165]])
        self.assertEqual(overlap["q_transition_ps"], 1053)
        for scene in waves["xtrace"].values():
            self.assertEqual(scene["rows"][-1][-1], scene["raw"]["target_levels_ps"])
        self.assertEqual(waves["xtrace"]["x-masked"]["raw"]["observation"], "NO_X_IN_WINDOW")
        self.assertEqual(waves["xtrace"]["x-single"]["raw"]["x_onset_ps"], 515)

    def test_installed_workbench(self):
        app = self.base / "dft.pyz"
        subprocess.run(
            [sys.executable, "-B", resources.HOME / "build.py", "--out", app], check=True, capture_output=True
        )
        run_cli("workbench", "--out", self.page)
        installed = self.base / "app.html"
        subprocess.run(
            [sys.executable, "-I", "-B", app, "workbench", "--out", installed],
            cwd=self.base,
            check=True,
            capture_output=True,
        )
        self.assertEqual(
            hashlib.sha256(self.page.read_bytes()).digest(), hashlib.sha256(installed.read_bytes()).digest()
        )

    def test_builtin_examples_are_reproducible_without_site_data(self):
        from tools.workbench_examples import examples

        from unittest.mock import patch
        with patch.dict(os.environ, DFT_TEST_SITE="/unavailable"):
            actual = examples()
        for p in actual:
            ids = [f["id"] for f in p["facts"]]
            self.assertEqual(len(ids), len(set(ids)), p["project_id"])
        self.assertEqual(actual, json.loads((resources.HOME / "workbench/projects.json").read_bytes()))
