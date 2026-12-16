import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.core.resources import digest
from dft_agent.project import stack as dft
from dft_agent.project.topology import inspect_stack

from tests import samples


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / 'run'

    def test_plan(self):
        plan = dft.preflight(samples.design(self, "stack"))
        self.assertEqual(len(plan['stages']), 12)
        self.assertEqual(plan['simulations'], 32)
        self.assertEqual(len(plan['links']), 2)
        self.assertEqual(sum(len(link['nets']) for link in plan['links']), 10)
        self.assertEqual(plan['width_warnings'][0]['net'], 'hop_1_tck')

    def test_bad_tap(self):
        stack = (samples.design(self, "stack")/'design/stack.v').read_text()
        with self.assertRaisesRegex(ValueError, 'broken'):
            inspect_stack(stack.replace('.tdi(hop_0_tdi)', '.tdi()'))

    def test_log_gates(self):
        s = dft.FLOW[0]
        for p in dft.outputs(self.root, s):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('new')
        log = ('//  command: set_current_design hub\n'
               'unscheduled 0 queued 0 running 0 pass 2 fail 0\n//  command: exit\n')
        def status(text=log, code=0, since=0):
            return dft.check(s, text, code, self.root, since)['status']
        self.assertEqual(status(), 'PASS')
        self.assertEqual(status(code=None), 'INCOMPLETE')
        self.assertEqual(status(code=124), 'FAIL')
        self.assertEqual(status(since=10**20), 'FAIL')
        for bad in ('running 1', 'fail 1', 'queued 1', 'unscheduled 1', 'pass 1'):
            self.assertEqual(status(log.replace(bad.split()[0] + (' 2' if bad=='pass 1' else ' 0'),bad)), 'FAIL')
        for text in (log+log, log.replace('hub','leaf'), log.replace('exit',''),
                     '//  Error: license\n'+log):
            self.assertEqual(status(text), 'FAIL')
        next(dft.outputs(self.root,s)).unlink()
        self.assertEqual(status(), 'FAIL')

    def test_missing_retarget_vectors(self):
        path = self.root/'tower_retargeting.testbenches'
        path.mkdir()
        for n in range(3):
            for kind in dft.BENCHES:
                (path/f'{n}_{kind}.v').write_text('module')
        log = '//  command: set_current_design tower\n//  command: exit\n'
        r = dft.check(dft.FLOW[10], log, 0, self.root)
        self.assertEqual(r['status'], 'FAIL')
        self.assertTrue(all('vector' in e for e in r['errors']))

    def record_stages(self, start, end):
        """Create a stack snapshot for the read-only verifier without invoking a shell."""
        case = self.run_dir / "case"
        case.parent.mkdir()
        samples.synthetic(self.root, "stack").rename(case)
        pkg = case / dft.PKG
        flow = dft.stack_flow()
        rows = []
        for stage in flow[start - 1:end]:
            name, sid = stage["design"], stage["id"]
            lines = [f'// command: set_current_design {name}']
            if stage["task"] == "retarget":
                folder = pkg / (name + "_retargeting.testbenches")
                folder.mkdir()
                for n in range(int(flow[int(sid)]["sims"]) // len(dft.BENCHES)):
                    for kind in dft.BENCHES:
                        (folder / f"{n}_{kind}.v").touch()
            artifacts = {}
            for output in dft.outputs(pkg, stage):
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text("data")
                artifacts[str(output.relative_to(pkg))] = digest(output)
                if output.suffix == ".v":
                    vec = output.with_suffix(".v.0.vec")
                    vec.write_text("vector")
                    artifacts[str(vec.relative_to(pkg))] = digest(vec)
            if stage["task"] == "atpg":
                lines += [f'// command: set_current_mode {stage["mode"]}', '  test_coverage 82.5% 87.5%']
            if int(stage["sims"]):
                lines.append(f'unscheduled 0 queued 0 running 0 pass {stage["sims"]} fail 0')
            lines.append("Thank you..." if stage["task"] == "synthesis" else "// command: exit")
            log = self.run_dir / f"stage{sid}.log"
            log.write_text("\n".join(lines) + "\n")
            log.with_suffix(".exit").write_text("0")
            rows.append(dict(id=sid, status="PASS", exit=0, sha256=digest(dft.script(pkg, stage)),
                             log_sha256=digest(log), artifacts=artifacts))
        state = dict(start=start, checkpoint=start > 1, stages=rows, width_warnings=[],
                     profile=digest(dft.FLOW_FILE), inputs=dft.inputs(case))
        (self.run_dir / "state.json").write_text(json.dumps(state))
        return pkg

    def test_full_stack_and_changed_netlist(self):
        pkg = self.record_stages(1, 12)
        result = dft.verify(self.run_dir)
        self.assertTrue(result["complete"], [r for r in result["stages"] if r["errors"]])
        self.assertEqual(result["simulation_passes"], 32)
        self.assertEqual(result["stages"][7]["coverage_pct"]["test_coverage"]["relevant"], 87.5)
        (pkg / "hub.vg").write_text("tampered")
        self.assertFalse(dft.verify(self.run_dir)["complete"])

    def test_checkpoint_and_missing_exit(self):
        self.record_stages(11, 12)
        result = dft.verify(self.run_dir)
        self.assertEqual(result["simulation_passes"], 12)
        self.assertFalse(result["complete"])
        (self.run_dir / "stage12.exit").unlink()
        self.assertEqual(dft.verify(self.run_dir)["stages"][-1]["status"], "INCOMPLETE")

    def test_unrecorded_stage_is_flagged(self):
        self.record_stages(1, 6)
        self.assertFalse(dft.verify(self.run_dir)["unrecorded_log"])
        (self.run_dir / "stage07.log").write_text("// command: exit\n")
        self.assertTrue(dft.verify(self.run_dir)["unrecorded_log"])

    def test_exit_failure_overrides_recorded_success(self):
        self.record_stages(1, 2)
        (self.run_dir / "stage02.exit").write_text("15")
        result = dft.verify(self.run_dir)
        self.assertEqual([row["status"] for row in result["stages"]], ["PASS", "FAIL"])

    def test_changed_runme_is_rejected(self):
        pkg = self.record_stages(1, 1)
        dft.script(pkg, dft.FLOW[0]).write_text("new script")
        with self.assertRaisesRegex(ValueError, "run inputs changed"):
            dft.verify(self.run_dir)


if __name__=='__main__':
    unittest.main()
