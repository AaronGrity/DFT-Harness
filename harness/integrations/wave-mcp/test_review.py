"""Packaged CLI + real Icarus simulation + project-scoped MCP. No user project."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parents[1]
sys.path.insert(0, str(HERE))
from simulate_review import digest, generate  # noqa: E402 - isolated script loads only this sibling


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "runs"
        generate(cls.root)
        app = Path(tmp.name) / "dft.pyz"
        subprocess.run(
            [sys.executable, "-IB", HARNESS / "build.py", "--cli-only", "--out", app],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        cls.cmd = [sys.executable, "-IB", app]

    def invoke(self, *args, rc=0, stdin=None):
        p = subprocess.run(
            [*self.cmd, *args], cwd=self.root, input=stdin, capture_output=True, text=True, timeout=100
        )
        self.assertEqual(p.returncode, rc, p.stderr[-1200:] + p.stdout[-900:])
        return p.stdout

    def review(self, kind, fixed="fixed", *, backend="wellen", rc=0, suffix="vcd", **extra):
        case = json.loads((self.root / (kind + ".json")).read_text())
        wave = "fail." + suffix
        case["wave_sha256"] = digest(self.root / wave)
        args = [
            "flow",
            "wave",
            "--case",
            "check.json",
            "--netlist",
            "chip.sv",
            "--wave",
            wave,
            "--backend",
            backend,
        ]
        if fixed:
            filename = fixed + "." + suffix
            case["recheck_sha256"] = digest(self.root / filename)
            args.extend(["--recheck", filename])
        else:
            del case["recheck_sha256"]
        (self.root / "check.json").write_text(json.dumps(dict(case, **extra)))
        out = json.loads(self.invoke(*args, rc=rc))
        self.assertEqual(out["disposition"], "OPEN")
        for key in ("root_cause_confirmed", "execution_authorized", "signoff_granted"):
            self.assertIs(out[key], False)
        return out

    def test_two_readers_and_both_experiments(self):
        for kind in ("x", "scan"):
            result = self.review(kind, backend="both")
            self.assertTrue(result["readers_agree"])
            self.assertEqual(result["after"]["state"], "matched")
            self.assertEqual(result["recheck"]["status"], "WINDOW_MATCHES")
            before = result["before"]
            self.assertEqual(before["edge_count"], 2)
            if kind == "x":
                self.assertEqual(before["first_observed_x_ps"], 7)
                self.assertEqual(before["first_failure"]["at_ps"], 14)
                self.assertEqual(before["trace"]["candidates"][0]["path"], "/data")
            else:
                self.assertEqual(before["chain"], ["/a", "/b"])
                failure = before["first_failure"]
                self.assertEqual((failure["edge_ps"], failure["at_ps"], failure["strobe_ps"]), (10, 9, 14))
                self.assertEqual((failure["source"], failure["path"]), ("/a/Q", "/b/SI"))
                self.assertEqual(failure["code"], "LINK_MISMATCH")

    def test_single_file_fst_uses_same_review(self):
        for name in ("fail", "fixed"):
            subprocess.run(
                [os.getenv("VCD2FST_BIN") or "vcd2fst", name + ".vcd", name + ".fst"],
                cwd=self.root,
                check=True,
                timeout=20,
            )
        self.assertEqual(
            self.review("scan", backend="both", suffix="fst")["recheck"]["status"], "WINDOW_MATCHES"
        )

    def test_changed_conditions_and_plausible_wrong_fixes_are_rejected(self):
        for kind, fixed, status, rc in (
            ("scan", None, "NOT_RUN", 1),
            ("x", None, "NOT_RUN", 1),
            ("scan", "fail", "STILL_FAILING", 1),
            ("x", "wrong", "STILL_FAILING", 1),
            ("x", "late", "SCOPE_CHANGED", 2),
            ("x", "disable", "SCOPE_CHANGED", 2),
        ):
            with self.subTest(kind=kind, fixed=fixed):
                result = self.review(kind, fixed, rc=rc)
                self.assertEqual(result["recheck"]["status"], status)

    def test_invalid_or_unbound_inputs(self):
        for changes in (
            dict(wave_sha256="0" * 64),
            dict(netlist_sha256="a" * 64),
            dict(start_ps=True),
            dict(expected="--"),
            dict(expected="0"),
            dict(strobe_ps=20),
            dict(edge="both"),
            dict(enable="/y"),
            dict(target="/unused"),
            dict(dut="tb.other"),
            dict(unknown="x"),
        ):
            with self.subTest(fields=list(changes)):
                result = self.review("x", rc=2, **changes)
                self.assertIn("error", result)
                self.assertNotIn("before", result)
        result = self.review("x", rc=2, recheck_sha256="0" * 64)
        self.assertEqual(result["recheck"]["status"], "INCONCLUSIVE")
        self.assertEqual(result["before"]["first_failure"]["at_ps"], 14)
        self.assertNotIn("after", result)
        self.review("scan", rc=2, registers={"/b": "sdff"})
        src = (self.root / "x.json").read_text()
        (self.root / "repeat.json").write_text(src.replace('"kind":', '"kind":"scan","kind":'))
        result = json.loads(
            self.invoke(
                "flow",
                "wave",
                "--case",
                "repeat.json",
                "--netlist",
                "chip.sv",
                "--wave",
                "fail.vcd",
                "--recheck",
                "fixed.vcd",
                rc=2,
            )
        )
        self.assertIn("duplicate", result["error"])

    def test_card_and_public_fields_never_include_paths(self):
        flags = [
            "--netlist",
            "chip.sv",
            "--wave",
            "fail.vcd",
            "--recheck",
            "fixed.vcd",
            "--backend",
            "wellen",
        ]
        card = self.invoke("flow", "wave", "--case", "scan.json", "--format", "openui", *flags)
        self.assertTrue(card.startswith("root = Card("))
        self.assertIn("9 ps", card)
        self.assertNotIn("/a/Q", card)
        allowed = [
            "dft_wave_review." + k for k in ("finding", "at_ps", "recheck_status", "path", "samples")
        ]
        grant = dict(recipient="stdio", purpose="query", model="", fields=allowed)
        policy = dict(
            schema=1,
            version=1,
            project_id="flat",
            expires_at=int(time.time()) + 180,
            site=dict(mcp=dict(grant, fields=allowed + ["dft_wave_review.repair_hint"])),
            project=dict(mcp=grant),
        )
        (self.root / "policy.json").write_text(json.dumps(policy))
        bound = [
            "-p",
            HARNESS / "examples/flat.json",
            "--disclosure",
            "policy.json",
            "--wave-case",
            "scan.json",
            *flags,
        ]

        def request(i, method, **params):
            return dict(id=i, jsonrpc="2.0", method=method, params=params)

        calls = [
            request(1, "initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            request(2, "tools/list"),
            request(3, "tools/call", name="dft_wave_review", arguments={}),
            request(4, "tools/call", name="dft_wave_review", arguments={"path": "other.vcd"}),
        ]
        raw = self.invoke("mcp", *bound, stdin="".join(json.dumps(x) + "\n" for x in calls))
        replies = [json.loads(line) for line in raw.splitlines()]
        specs = [s for s in replies[1]["result"]["tools"] if s["name"] == "dft_wave_review"]
        self.assertEqual(len(specs), 1)
        self.assertFalse(specs[0]["inputSchema"]["additionalProperties"])
        data = json.loads(replies[2]["result"]["content"][0]["text"])
        self.assertEqual(data, dict(finding="LINK_MISMATCH", at_ps=9, recheck_status="WINDOW_MATCHES"))
        self.assertEqual(replies[3]["error"]["code"], -32602)
        self.assertNotIn("/b/SI", raw)
        self.invoke("query", "dft_wave_review", *bound, "--x-case", "x.json", rc=1)
        self.invoke("connect", *bound, "--out", "host")
        policy["project"]["mcp"]["fields"] = ["dft_trace_x.observation"]
        (self.root / "policy.json").write_text(json.dumps(policy))
        self.invoke("query", "dft_wave_review", *bound, rc=1)


if __name__ == "__main__":
    unittest.main()
