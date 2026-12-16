import unittest

from dft_agent.wave.hdl import Unknown
from dft_agent.wave.scan_sdf import parse

REGS = {"/a": "FF", "/b": "FF"}
MODELS = {"FF": dict(ck="CLK", q="Q", d="D", se="SE", si="SI", reset="R", edge="posedge")}
TEXT = """(DELAYFILE (SDFVERSION "3.0") (DESIGN "chip") (TIMESCALE 1 ns) (DIVIDER .)
 (CELL (CELLTYPE "chip") (INSTANCE)
      (DELAY (ABSOLUTE (INTERCONNECT a.Q b.SI (0.001:0.002:0.003)))))
 (CELL (CELLTYPE "FF") (INSTANCE a)
      (DELAY (ABSOLUTE (COND SE (IOPATH (posedge CLK) Q (0.006) (0.008)))
                       (COND !SE (IOPATH CLK Q (0.012)))
                       (IOPATH R Q (0.009)))))
 (CELL (CELLTYPE "FF") (INSTANCE b)
      (DELAY (ABSOLUTE (IOPATH CLK Q (0.004)) (IOPATH R Q (0.004))))
      (TIMINGCHECK (HOLD SI (posedge CLK) (0.002)) (WIDTH (negedge CLK) (0.030)))))
"""


class SDF(unittest.TestCase):
    def test_interconnect_and_conditions(self):
        sdf = parse(TEXT, "chip", "max", REGS, MODELS)
        self.assertEqual(sdf["wires"]["/b/SI"], ("/a/Q", (3,3)))
        self.assertEqual(sdf["arcs"]["/a"]["CLK"], [(("SE","1"), (6,8)), (("SE","0"), (12,12))])
        self.assertEqual(sdf["checks"]["/b"][0]["limit_ps"], 2)

    def test_unsupported_not_silently_ignored(self):
        for a,b in (("!SE","SE"), ("(0.004)","(-0.004)"), ("CLK Q","Q CLK"),
                    ("INTERCONNECT","PORT"), ("a.Q","a.CLK"), ("b.SI","b.not_a_port"),
                    ("SE (IOPATH","SE && R (IOPATH"), ("FF","FF2"), ("ABSOLUTE","INCREMENT"),
                    ("(posedge CLK)","(negedge CLK)"), ("(0.012)","(0.0001)")):
            with self.subTest(change=b), self.assertRaises(Unknown):
                parse(TEXT.replace(a,b), "chip", "typ", REGS, MODELS)


if __name__ == "__main__":
    unittest.main()
