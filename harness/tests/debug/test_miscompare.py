"""Serial scan report tests through the public debug entry point."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP = (Path(__file__).resolve().parents[2] / "agent.py")
HEADER = """# 450ps: Simulated response 0xx pattern  7 cycle 41
# 450ps: Expected  response 111 pattern  7 cycle 41
"""
PIN = "# 450ps: Mismatch at pin  0 name   so[0], Simulated X, Expected 1\n"
CHAIN = "# 450ps: Mismatch on chain: chain_a at shift cycle:  2\n"


class Miscompare(unittest.TestCase):
    def inspect(self, lines, rc=1):
        with tempfile.TemporaryDirectory() as work:
            log = Path(work, "trial.log")
            log.write_text(lines)
            log.with_suffix(".exit").write_text("0\n")
            p = subprocess.run([sys.executable, "-B", APP, "debug", log], text=True, capture_output=True)
            self.assertEqual(p.returncode, rc, p.stderr)
            return json.loads(p.stdout)["pattern_debug"]

    def test_first_reported_pin_uses_enabled_comparisons_only_and_separate_chain_index(self):
        data = self.inspect(HEADER + PIN + CHAIN + PIN.replace("so[0]", "so[1]").replace("pin  0", "pin  1")
                            + "# Number of miscompares = 2\n")
        self.assertEqual(data["reported"], 2)
        first, second = data["events"]
        self.assertEqual([first[k] for k in ("pattern", "cycle", "pin", "point", "expected", "actual",
                                              "time_ps", "chain", "shift_cycle", "line", "chain_line")],
                         [7, 41, 0, "so[0]", "1", "x", 450, "chain_a", 2, 3, 4])
        self.assertIsNone(second["chain"])
        self.assertEqual(first, data["first"])
        self.assertTrue(data["first_bound"])

    def test_pin_detail_alone_blocks_success_and_stale_context(self):
        data = self.inspect(HEADER + "reset simulator\n" + PIN + CHAIN.replace("450", "449"))
        self.assertIsNone(data["first"]["pattern"])
        self.assertIsNone(data["first"]["chain"])
        self.assertFalse(data["first_bound"])

    def test_vectors_and_summary_only_do_not_invent_a_pin_or_a_pass(self):
        self.assertIsNone(self.inspect(HEADER)["first"])
        self.assertIsNone(self.inspect("# Number of miscompares = 1\n")["first"])
        self.assertFalse(self.inspect("Number of miscompares = 1\n" + HEADER+PIN)["first_bound"])
        self.assertEqual(self.inspect("Number of miscompares = 0\n", 0)["reported"], 0)

    def test_fail_cycle_table_carries_the_raw_unitless_time(self):
        out = self.inspect("format cycle\n failures_begin\n//column header\n"
                           "41  so[0]  H Z  // Pattern 7 chain: abc  cell: 2, simulation_time=450\n"
                           "42  out  L H // Pattern 7 , simulation_time=460\n failures_end\n")
        self.assertTrue(out["first_bound"])
        self.assertEqual(out["events"][1]["actual"], "1")
        self.assertEqual([out["first"][k] for k in ("expected", "actual", "shift_cycle", "simulation_time",
                                                   "time_ps", "point")], ["1", "z", 2, 450, None, "so[0]"])

    def test_inconsistent_or_truncated_records_and_fractional_time_are_not_bound(self):
        for text in (HEADER.replace("0xx", "011")+PIN, HEADER.replace("450","450.5")+PIN.replace("450","450.5"),
                     "format cycle\nfailures_begin\n41 so H X // Pattern 7 , simulation_time=450\n",
                     HEADER+PIN+CHAIN+CHAIN, HEADER+PIN+"Number of miscompares = 0\n"):
            self.assertFalse(self.inspect(text)["first_bound"], text)

    def test_bounded_detail_retains_first_and_count(self):
        out = self.inspect(HEADER + PIN * 75)
        self.assertEqual((out["reported"], out["first"]["line"], len(out["events"])), (75, 3, 64))
        self.assertTrue(out["truncated"])


if __name__ == "__main__":
    unittest.main()
