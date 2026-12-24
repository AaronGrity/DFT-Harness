"""Fixed vectors for local reasoning. They are not project evidence."""
import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.wave.windows import evaluate
from tests.console.test_console import cli


class Windows(unittest.TestCase):
    def x(self, *rows, complete=True, unit="ns"):
        return evaluate(dict(kind="x", unit=unit, complete=complete, rows=list(rows)))

    def test_enabled_gap_is_not_a_witness_and_equal_outputs_cannot_pass(self):
        rows = [[0.212,"AND",0,1], [0.216,"OR","?",1], [0.243,"OR",1,1]]
        result = self.x(*rows)
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["at_ps"], 216)
        self.assertEqual(result["action"], "sample_branch")
        self.assertFalse(result["execution_authorized"] or result["signoff_granted"])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "samples.json"
            p.write_text(json.dumps(dict(kind="x", unit="ns", complete=True, rows=rows)))
            actual = json.loads(cli("flow", "window", "--record", p).stdout)
            self.assertEqual({k:actual[k] for k in result}, result)
            self.assertIn("216 ps", actual["decision_summary"])
            card = cli("flow", "window", "--record", p, "--format", "openui").stdout
            self.assertTrue(card.startswith("root = Card("))
            self.assertIn("216 ps", card)
            self.assertNotIn("243", card)

    def test_masking_is_bounded_to_the_supplied_window(self):
        rows = [[100,"XOR",1,0], [104,"MUX",1,1], [110,"AND",0,1]]
        self.assertEqual(self.x(*rows, unit="ps")["state"], "refuted")
        self.assertEqual(self.x(*rows, complete=False)["state"], "unknown")
        self.assertEqual(self.x(rows[0])["state"], "unknown")
        self.assertEqual(self.x([0,"XOR","X",1])["state"], "unknown")
        self.assertEqual(self.x([0,"XOR",0,"?"])["state"], "unknown")
        hit = self.x([1,"OR","?",1], [1.09,"XOR",1,1], [2,"OR",0,1], complete=False)
        self.assertEqual((hit["state"], hit["at_ps"], hit["outputs"]), ("supported",1090,["1","0"]))
        self.assertEqual(hit["first_gap_ps"], 1000)
        self.assertEqual(self.x([1,"MUX","10",1])["outputs"], ["1","0"])

    def test_reject_unordered_duplicate_or_ambiguous_records(self):
        for rows in ([[0,"UNKNOWN",0,1]], [[0,"OR",0,True]], [[0,"OR",False,1]], [[0.0001,"OR",0,1]],
                     [[0,"AND",0,1],[0,"AND",0,1]], [[2,"OR",1,1],[1,"OR",1,1]], []):
            with self.assertRaises(ValueError):
                self.x(*rows)
        for patch in (dict(unit="s"), dict(state="supported"), dict(complete=1), dict(kind="other")):
            with self.assertRaises(ValueError):
                evaluate({**dict(kind="x", unit="ps", complete=True, rows=[[1,"OR",1,1]]), **patch})

    def test_scan_uses_qualified_edges_and_keeps_physical_indices(self):
        def check(rows, edge="r", complete=True):
            return evaluate(dict(kind="scan", edge=edge, complete=complete, rows=rows))
        bad = check(["f0010","r1010","r0100","r1101","r0010"])
        self.assertEqual((bad["state"],bad["row"],bad["selected"]), ("refuted",5,"D"))
        self.assertEqual(check(["r1101","r010?","f1011","r0011"])["row"],2)
        same = check(["r0100","f1110","r1000","r1010"])
        self.assertEqual((same["state"],same["row"],same["action"]),("unknown",3,"differentiate_inputs"))
        bad = check(["r010?","r1011"])
        self.assertEqual((bad["state"],bad["row"],bad["first_gap_row"]),("refuted",2,1))
        self.assertEqual(check(["f1101"], "f")["state"], "supported")
        for r in [["r1101"],["f110?"],["f?100"]]:
            self.assertEqual(check(r, "f")["state"], "unknown")
        self.assertEqual(check(["r1101"], complete=False)["state"], "unknown")
