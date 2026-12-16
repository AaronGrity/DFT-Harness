"""Exercise the two real readers and the DFT Harness debug output for a synthetic log."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "example"
C = json.loads((DATA / "case.json").read_text())


class WaveBridge(unittest.TestCase):
    def run_case(self, backend="both", wave=None, ok=True, suffix=".vcd", **mapping):
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            f = base / ("input" + suffix)
            f.write_bytes(wave if wave is not None else (DATA / "edges.vcd").read_bytes())
            case = base / "case.json"
            case.write_text(json.dumps({**C, **mapping}))
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(ROOT / "c27.py"), "--case", str(case),
                 "--debug", str(DATA / "debug.json"), "--wave", str(f), "--backend", backend],
                capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0 if ok else 2, result.stderr + result.stdout)
            self.assertEqual(sorted(p.name for p in base.iterdir()), ["case.json", f.name])
            self.assertEqual(f.read_bytes(), wave if wave is not None else (DATA / "edges.vcd").read_bytes())
            return json.loads(result.stdout)

    def test_edge_samples_alone_miss_the_pulse(self):
        out = self.run_case()
        self.assertEqual(out["origin"], "synthetic")
        self.assertEqual(out["readers_agree"], True)
        self.assertEqual(out["rising_samples_ps"], [[500, "1"], [1500, "1"]])
        self.assertIsNone(out["mcp_first_edge_point_read_ps"])
        self.assertEqual(out["pulses_ps"], [{"level": "0", "start": 1030, "end": 1150, "width": 120}])
        self.assertEqual(out["drc_disposition"], "OPEN")

    def test_stable_trace_does_not_close_drc(self):
        result = self.run_case(signal="tb.stable")
        self.assertEqual(result["pulses_ps"], [])
        self.assertEqual(result["observation"], "NO_COMPLETE_PULSE_IN_WINDOW")
        self.assertEqual(result["drc_disposition"], "OPEN")

    def test_x_is_not_a_low_pulse(self):
        out = self.run_case(signal="tb.uncertain")
        self.assertEqual(out["observation"], "INCONCLUSIVE")
        self.assertEqual(out["pulses_ps"], [])

    def test_partial_window_cannot_be_used_as_negative_evidence(self):
        out = self.run_case(start_ps=1100)
        self.assertEqual(out["observation"], "INCONCLUSIVE")
        self.assertEqual(out["rising_samples_ps"], [[1500, "1"]])
        self.assertEqual(out["mcp_first_edge_point_read_ps"], 1500)
        self.assertFalse(out["pulses_ps"])

    def test_decimated_timeline_is_not_an_observation(self):
        dense = "".join(f"#{i}\n{i%2}\"\n" for i in range(2, 310))
        wave = (DATA / "edges.vcd").read_bytes().replace(b"#500", dense.encode() + b"#500")
        out = self.run_case(wave=wave, backend="wave-mcp", ok=False,
                            wave_sha256=hashlib.sha256(wave).hexdigest())
        self.assertEqual(out["observation"], "INCONCLUSIVE")
        self.assertEqual(out["drc_disposition"], "OPEN")
        self.assertIn("downsampled", out["reason"])
        self.assertNotIn("pulses_ps", out)

    def test_single_file_fst_is_accepted(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            fst = Path(tmp) / "native.fst"
            subprocess.run([os.environ.get("VCD2FST_BIN", "vcd2fst"),
                            str(DATA / "edges.vcd"), str(fst)], check=True)
            wave = fst.read_bytes()
        out = self.run_case(suffix=".fst", wave=wave, wave_sha256=hashlib.sha256(wave).hexdigest())
        self.assertTrue(out["readers_agree"])
        self.assertEqual(out["pulses_ps"][0]["width"], 120)

    def test_a_short_window_still_needs_the_value_at_its_start(self):
        out = self.run_case(start_ps=1010, end_ps=1190)
        self.assertEqual(out["levels_ps"], [[1010, "1"], [1030, "0"], [1150, "1"]])
        self.assertEqual(out["rising_samples_ps"], [])
        self.assertEqual(out["pulses_ps"][0]["width"], 120)

    def test_reject_mismatched_evidence(self):
        for update in [dict(mode="other"), dict(line=6), dict(design="other"), dict(pin="/another/Y"),
                       dict(debug_sha256="0"*64), dict(wave_sha256="0"*64), dict(end_ps=0)]:
            with self.subTest(update=update):
                self.assertEqual(self.run_case(ok=False, **update)["observation"], "INCONCLUSIVE")

    def test_missing_signal_is_not_a_stable_trace(self):
        out = self.run_case(signal="tb.missing", backend="wave-mcp", ok=False)
        self.assertEqual(out["observation"], "INCONCLUSIVE")
        self.assertEqual(out["reason"], "missing signal")

    def test_different_timescale_preserves_physical_units(self):
        wave = (DATA / "edges.vcd").read_bytes().replace(b" 1ps ", b" 10ps ")
        out = self.run_case(wave=wave, wave_sha256=hashlib.sha256(wave).hexdigest(), end_ps=20000)
        self.assertEqual(out["pulses_ps"][0]["width"], 1200)

    def test_single_reader_has_no_claim_of_corroboration(self):
        for reader in ("wave-mcp", "wellen"):
            with self.subTest(reader=reader):
                out = self.run_case(backend=reader)
                self.assertIsNone(out["readers_agree"])
                self.assertEqual(out["pulses_ps"][0]["width"], 120)


if __name__ == "__main__":
    unittest.main()
