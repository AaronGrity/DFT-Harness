"""Integration tests against independently simulated VCDs, delay annotation and logs."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
DATA = HERE / "pattern"
HARNESS = HERE.parents[1]


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


class Pattern(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.app = cls.root / "dft.pyz"
        subprocess.run([sys.executable, "-IB", HARNESS/"build.py", "--out", cls.app], check=True)

    def invoke(self, name="unknown", backend="wellen", rc=0, compare=None, sdf=None, log=None, wave=None,
               reference=True, rerun=None, action="diagnose-pattern", text="", extra=(), **edits):
        case = json.loads((DATA / (name+".json")).read_text())
        config = self.root / "case.json"
        if compare:
            case["compare"].update(compare)
        paths = dict(log=DATA/(name+".log"), wave=DATA/(name+".vcd"), sdf=DATA/"scan.sdf")
        for key, value in dict(log=log, sdf=sdf, wave=wave).items():
            if value is not None:
                paths[key] = self.root / ("trial"+paths[key].suffix)
                paths[key].write_text(value)
                case[key+"_sha256"] = digest(paths[key])
        command = [sys.executable, "-IB", self.app, action]
        if action == "diagnose-pattern":
            command.extend([paths["log"], "--case", config])
        else:
            command.extend(["--log", paths["log"], "--pattern-case", config])
        command.extend(["--netlist", DATA/"chip.sv", "--wave", paths["wave"], "--backend", backend,
                        "--sdf", paths["sdf"]])
        if reference:
            command.extend(["--reference", DATA/"good.vcd"])
        else:
            case.pop("reference_sha256")
        if rerun:
            for key, ext in (("recheck", ".vcd"), ("recheck_log", ".log")):
                file = DATA / (rerun+ext)
                command.extend(["--"+key.replace("_","-"), file])
                case[key+"_sha256"] = digest(file)
        config.write_text(json.dumps(dict(case, **edits)))
        p = subprocess.run([*command, *extra], text=True, input=text, capture_output=True, timeout=120)
        self.assertEqual(p.returncode, rc, p.stderr[-650:]+p.stdout[-450:])
        if action != "diagnose-pattern" and rc:
            return
        if action == "mcp":
            return [json.loads(m) for m in p.stdout.splitlines()]
        return json.loads(p.stdout)

    def test_crosses_two_shifts_and_functional_capture_with_sdf(self):
        r = self.invoke(backend="both")
        self.assertEqual((r["observation"], r["disposition"]), ("CANDIDATES", "OPEN"))
        self.assertTrue(r["readers_agree"])
        self.assertEqual(r["scan_cell"], "/ff0")
        self.assertEqual(r["first"]["time_ps"], 340)
        self.assertEqual(r["first_divergence_ps"], 309)
        self.assertEqual([(h["cell"], h["edge_ps"], h["q_ps"], h["selected"]) for h in r["captures"]],
                         [("/ff2",300,305,"SI"), ("/ff1",200,205,"SI"), ("/ff0",100,105,"D")])
        self.assertEqual([(h["kind"], h["path"], h["onset_ps"]) for h in r["hypotheses"]],
                         [("UNKNOWN_DATA", "/data", 70)])
        self.assertIn("/noise", [s["input"] for s in r["masked"]])
        self.assertIn("falsify", r["hypotheses"][0])
        self.assertEqual(r["timing"]["violations"], [])
        self.assertEqual(r["recheck"]["status"], "NOT_RUN")

    def test_distinguishes_control_and_known_data_faults(self):
        for case, kind, key in (("wrong", "WRONG_DATA", "/data"), ("clock","CLOCK_EDGE","/ff1/CK"),
                                ("reset", "ASYNC_RESET", "/ff0/R"), ("enable","SCAN_ENABLE","/ff0/SE")):
            with self.subTest(case=case):
                r = self.invoke(case)
                self.assertEqual([(a["kind"],a["path"]) for a in r["hypotheses"]], [(kind,key)])
        self.assertEqual(self.invoke("wrong", reference=False, rc=2)["observation"], "INCONCLUSIVE")

    def test_equal_x_is_still_a_source_if_only_failure_opens_the_path(self):
        out = self.invoke("multi")
        self.assertEqual({h["path"] for h in out["hypotheses"]}, {"/data","/noise"})
        self.assertEqual([h["kind"] for h in out["hypotheses"]], ["UNKNOWN_DATA"]*2)
        gate, = out["opened_by"]
        self.assertEqual((gate["path"],gate["at_ps"],gate["reference"],gate["actual"]),
                         ("/unmask",70,"0","1"))

    def test_multi_source_and_without_reference(self):
        out = self.invoke("multi", reference=False)
        self.assertEqual({h["path"] for h in out["hypotheses"]}, {"/data","/noise"})
        self.assertIsNone(out["first_divergence_ps"])

    def test_setup_violation_is_a_separate_hypothesis(self):
        r = self.invoke("timing")
        self.assertIn("TIMING", [x["kind"] for x in r["hypotheses"]])
        row, = r["timing"]["violations"]
        self.assertEqual([row[k] for k in ("check","required_ps","observed_ps","edge_ps")], ["SETUP",6,3,100])

    def test_inadequate_evidence_never_gives_a_candidate(self):
        for edits in (dict(corner="max"), dict(start_ps=110), dict(log_sha256="0"*64),
                      dict(reference_sha256="0"*64), dict(wave_sha256="0"*64), dict(sdf_sha256="0"*64),
                      dict(compare={"enabled":False}), dict(compare={"pattern":3}), dict(compare={"point":"out"}),
                      dict(compare={"unload_cells":["/ff2","/ff0","/ff1"]}), dict(compare={"time_ps":320}),
                      dict(log=(DATA/"unknown.log").read_text().replace("Simulated x,", "Simulated 0,")),
                      dict(wave=(DATA/"unknown.vcd").read_text().replace("#105", "#109"))):
            with self.subTest(fields=list(edits)):
                out = self.invoke(rc=2, **edits)
                self.assertEqual(out["observation"], "INCONCLUSIVE")
                self.assertNotIn("hypotheses", out)

    def test_cycle_fail_file_needs_explicit_time_unit(self):
        table = ("format cycle\n failures_begin\n"
                 "41 so H X // Pattern 7 chain: serial0 cell: 2, simulation_time=340\n failures_end\n")
        self.invoke(log=table, rc=2)
        self.assertEqual(self.invoke(log=table, fail_time_unit_ps=1)["scan_cell"], "/ff0")

    def test_unsupported_or_ambiguous_annotation_is_blocking(self):
        src = (DATA/"scan.sdf").read_text()
        for a,b in (("ABSOLUTE","INCREMENT"), ("1ps","1fs"), ("ff0","ff1"), ("IOPATH CK","IOPATH BAD"),
                    ("(3:5:7)", "(3::7)"), ("scan_ff","other_ff"), ("(DESIGN \"chip\")",""),
                    ("WIDTH","NOT_A_CHECK")):
            with self.subTest(change=b):
                self.invoke(sdf=src.replace(a,b),rc=2)
        r = self.invoke(sdf=src.replace("CK Q", "(posedge CK) Q"))
        self.assertEqual(r["timing"]["corner"], "typ")

    def test_replay_checks_the_frozen_point_and_summary(self):
        self.assertEqual(self.invoke(rerun="wrong")["recheck"]["status"], "STILL_FAILING")
        self.assertEqual(self.invoke(rerun="replay")["recheck"]["status"], "POINT_MATCHES")


    def test_prebound_mcp_releases_no_paths_or_names_and_disallows_overrides(self):
        tool = "dft_diagnose_mismatch"
        fields = [tool+"."+s for s in ("observation", "hypotheses.id", "hypotheses.kind", "hypotheses.path",
                                        "target", "first.point", "hypotheses.evidence", "first.cycle")]
        grant = dict(recipient="stdio",purpose="query",model="",fields=fields)
        auth = dict(schema=1, version=1, project_id="flat", expires_at=int(time.time())+120,
                    site=dict(mcp=dict(grant, fields=fields+[tool+".first.pattern"])), project=dict(mcp=grant))
        rules = self.root/"policy.json"
        rules.write_text(json.dumps(auth))
        opts = ["-p", HARNESS/"examples/flat.json", "--disclosure", rules]
        def request(i, method, **params):
            return dict(id=i,jsonrpc="2.0",method=method,params=params)
        calls = [request(1,"initialize"),dict(jsonrpc="2.0",method="notifications/initialized"),
                 request(2,"tools/list"),request(3,"tools/call",name=tool,arguments={}),
                 request(4,"tools/call",name=tool,arguments={"wave":"other.vcd"})]
        response = self.invoke(action="mcp", extra=opts, text="".join(json.dumps(c)+"\n" for c in calls))
        self.assertIn(tool,[row["name"] for row in response[1]["result"]["tools"]])
        out = self.invoke(action="query", extra=opts+[tool])
        self.assertEqual(out, json.loads(response[2]["result"]["content"][0]["text"]))
        self.assertEqual(out, dict(observation="CANDIDATES", first=dict(cycle=41),
                                    hypotheses=[dict(id="H1",kind="UNKNOWN_DATA",evidence="G9")]))
        self.assertEqual(response[3]["error"]["code"],-32602)
        for bad in (dict(project_id="other"),dict(wave_sha256="0"*64)):
            self.invoke(action="query",extra=opts+[tool],rc=1,**bad)
        rules.write_text(json.dumps(dict(auth, expires_at=0)))
        self.invoke(action="query",extra=opts+[tool],rc=1)


    def test_cross_capture_without_failure_log(self):
        case = json.loads((DATA/"unknown.json").read_text())
        for field in ("compare","log_sha256","reference_sha256"):
            del case[field]
        case["target"] = "/so"
        config = self.root / "cross-x.json"
        config.write_text(json.dumps(case))
        p = subprocess.run([sys.executable, "-IB", self.app,"trace-x","--case",config,
                            "--sdf",DATA/"scan.sdf","--wave",DATA/"unknown.vcd","--netlist",DATA/"chip.sv",
                            "--backend","wellen"],text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["x_onset_ps"],309)
        self.assertEqual(r["candidates"][0]["path"],"/data")
        self.assertEqual([c["edge_ps"] for c in r["captures"]],[300,200,100])

    def test_main_clock_and_unknown_scan_select(self):
        for name,kind in (("mainclock","CLOCK_EDGE"),("se_x","SCAN_ENABLE")):
            with self.subTest(name=name):
                r = self.invoke(name)
                self.assertEqual([h["kind"] for h in r["hypotheses"]], [kind])
                self.assertEqual(r["hypotheses"][0]["actual"], "0" if name=="mainclock" else "x")

    def test_matched_min_and_max_corner_waves(self):
        for corner, time in (("min",307),("max",311)):
            wave = (DATA/(corner+".vcd")).read_text()
            r = self.invoke(corner=corner, wave=wave, reference=False)
            self.assertEqual(r["target_levels_ps"][1][0], time)
            self.assertEqual(r["captures"][-1]["q_ps"],time-204)

    def test_no_fabricated_cell_for_compressed_output(self):
        r = self.invoke(compare={"unload_cells":None})
        self.assertIsNone(r["scan_cell"])
        self.assertEqual(r["hypotheses"][0]["path"],"/data")

    def test_replay_cannot_relabel_a_golden_wave(self):
        self.assertEqual(self.invoke(rerun="good")["recheck"]["status"],"REFERENCE_ONLY")


    def test_controller_delays_and_interconnect_are_verified_against_the_trace(self):
        sdf = (DATA/"scan.sdf").read_text().replace(
            "(IOPATH CK Q (3:5:7) (3:5:7))",
            "(COND SE (IOPATH CK Q (5))) (COND !SE (IOPATH CK Q (5)))")
        self.assertEqual(self.invoke(sdf=sdf)["observation"],"CANDIDATES")
        path = "(CELL (CELLTYPE \"chip\") (INSTANCE) (DELAY (ABSOLUTE (INTERCONNECT ff0/Q ff1/SI (2)))))"
        sdf = sdf.replace("(TIMESCALE 1ps)","(TIMESCALE 1ps)\n"+path)
        self.invoke(sdf=sdf,rc=2)
        self.invoke(sdf=sdf.replace("ff0/Q ff1/SI","ff2/Q ff1/SI"),rc=2)
        # Synthetic variant with a separately recorded two-ps SI interconnect.
        wave = (DATA/"unknown.vcd").read_text().replace("$var wire 1 . SI", "$var wire 1 2 SI")
        wave = wave.replace("x.\n","x.\nx2\n",1).replace("#12\n","#10\n02\n#12\n")
        wave = wave.replace("#130\n","#107\nx2\n#130\n").replace("#230\n","#207\n02\n#230\n")
        r = self.invoke(sdf=sdf,wave=wave,reference=False)
        si, = [s for s in r["steps"] if s["output"]=="/ff1/SI"]
        self.assertEqual((si["at_ps"],si["input_ps"]),(199,197))

    def test_backwards_time_is_inconclusive_without_polluting_the_protocol(self):
        wave = (DATA/"unknown.vcd").read_text().replace("#30\n","#10\n#30\n")
        self.assertIn("time",self.invoke(wave=wave,rc=2)["reason"])

    def test_unrelated_clock_slip_is_not_silently_aligned(self):
        wave = (DATA/"unknown.vcd").read_text().replace("#330\n","#331\n")
        self.assertIn("clock", self.invoke(wave=wave,rc=2)["reason"])

    def test_reference_condition_cannot_be_treated_as_a_measured_cause(self):
        sdf = (DATA/"scan.sdf").read_text().replace("(SETUP SI (posedge CK) (5))",
            "(HOLD SI (posedge CK) (6))", 1)
        r = self.invoke(sdf=sdf)
        row, = r["timing"]["violations"]
        self.assertEqual(row["observed_ps"],5)
        self.assertTrue(row["also_in_reference"])
        self.assertEqual([h["kind"] for h in r["hypotheses"]], ["UNKNOWN_DATA"])


if __name__ == "__main__":
    unittest.main()
