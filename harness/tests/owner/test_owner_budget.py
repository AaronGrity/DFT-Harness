"""Engineering units, missing evidence and over-budget candidates."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from dft_agent.core import resources

from tests.owner.test_delivery import cli


class Budget(unittest.TestCase):
    def setUp(self):
        self.example = resources.HOME / "examples/owner/budget.json"

    def test_compare(self):
        result = cli("budget", "--plan", self.example)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        a, b = report["candidates"]
        self.assertEqual((a["time_ns"], b["time_ns"]), (4_200_000, 4_510_000))
        self.assertEqual([a["state"], b["state"]], ["WITHIN_LIMITS", "OVER_LIMIT"])
        self.assertEqual(b["failed"], ["time_ns"])
        self.assertFalse(report["signoff_granted"] or report["execution_authorized"])
        self.assertEqual(report["origin"], "exercise")

    def test_exact_boundary_and_uncertainty(self):
        from dft_agent.owner.budget import estimate

        p = json.loads(self.example.read_bytes())
        a = p["candidates"][0]
        s = a["segments"][0]
        a["segments"] = [s]
        s.update(repeat=1, cycles=1, hz=3, overhead_ns=0)
        p["limits"]["time_ns"] = 333333333
        result = estimate(p)["candidates"][0]
        self.assertEqual(result["time_ns"], 333333334)
        self.assertEqual(result["state"], "OVER_LIMIT")
        p["limits"]["time_ns"] = 333333334
        self.assertEqual(estimate(p)["candidates"][0]["state"], "WITHIN_LIMITS")
        s.update(hz=None)
        p["limits"]["pins"] = None
        a["routing_review"] = None
        x = estimate(p)["candidates"][0]
        self.assertIsNone(x["time_ns"])
        self.assertEqual(x["state"], "NEED_EVIDENCE")
        self.assertGreaterEqual(len(x["missing"]), 3)
        s["peak_mw"] = p["limits"]["peak_mw"] + 1
        x = estimate(p)["candidates"][0]
        self.assertEqual(x["state"], "OVER_LIMIT")
        self.assertIn("peak_mw", x["failed"])
        self.assertGreaterEqual(len(x["missing"]), 3)

    def test_sum_fractional_periods_once_and_bound_aggregate(self):
        from dft_agent.owner.budget import estimate

        p = json.loads(self.example.read_bytes())
        a = p["candidates"][0]
        s = a["segments"][0]
        s.update(repeat=1, cycles=1, hz=3, overhead_ns=0)
        a["segments"] = [dict(s, id=k) for k in "abc"]
        a["coverage_review"] = False
        x = estimate(p)["candidates"][0]
        self.assertEqual(x["time_ns"], 1000000000)
        self.assertIn("coverage_review", x["failed"])
        a["segments"][1]["cycles"] = None
        x = estimate(p)["candidates"][0]
        self.assertIsNone(x["time_ns"])
        self.assertIn("time_ns", x["failed"])
        self.assertGreater(x["known_time_ns"], p["limits"]["time_ns"])
        for bad in (False, 0, 1.5, -1):
            q = deepcopy(p)
            q["candidates"][0]["segments"][0]["hz"] = bad
            with self.assertRaises(ValueError):
                estimate(q)

    def test_incomplete_initial_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "work"
            self.assertEqual(cli("init", "--out", base).returncode, 0)
            p = cli("budget", "--plan", base / "budget.json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual({c["state"] for c in json.loads(p.stdout)["candidates"]}, {"NEED_EVIDENCE"})
