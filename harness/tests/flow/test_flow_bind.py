"""From a reviewed design draft to a local profile. No executable or license needed."""

import copy
import hashlib
import json
import stat
import tempfile
import unittest
from pathlib import Path

from dft_agent.checks import freeze
from dft_agent.flow.draft import compile_design
from dft_agent.flow.planning import plan_view
from dft_agent.flow.publish import publish
from dft_agent.flow.report import bundle
from dft_agent.flow.spec import FILES

from tests.console.test_console import cli
from tests.flow.test_flow_tcl import FULL


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


class BindFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "flow"
        self.profile = self.root / "job.json"
        self.file = self.root / "bindings.json"
        for k in FILES:
            for f in FULL.get(k, []):
                self.write(f)
        self.doc, spec, scripts = compile_design(self.root, FULL)
        self.pin = publish(self.out, bundle(self.doc, spec, scripts))

    def write(self, name, data=b"local source\n"):
        p = self.root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(data)
        return p

    def form(self):
        return json.loads((self.out / "config/bindings.json").read_text())

    def copy_dofile(self, row):
        src = next(s for s in self.doc["stages"] if s["id"] == row["id"])
        p = self.write(row["script"], (self.out / src["script"]).read_bytes())
        self.assertEqual(digest(p), row["script_sha256"])
        return p

    def call(self, stage="rtl.drc", form=None, ok=True, **kw):
        args = []
        if form is not None:
            self.file.write_text(json.dumps(form))
            args += ["--bindings", self.file]
        if "pin" in kw:
            args += ["--manifest-sha256", kw["pin"]]
        ret = cli(
            "flow",
            "bind",
            self.out,
            "--stage",
            stage,
            "--root",
            self.root,
            "--out",
            self.profile,
            "--format",
            "json",
            *args,
            status=0 if ok else 1,
        )
        self.assertNotIn("Traceback", ret.stderr)
        return json.loads(ret.stdout if ok else ret.stderr)

    def freeze(self, p):
        baseline = dict(
            schema=1,
            root=str(self.root),
            revision="r1",
            checker_sha256="1" * 64,
            scripts={s["script"]: digest(self.root / s["script"]) for s in p["stages"]},
        )
        baseline["tsdb_roots"] = p["flow_binding"]["tsdb_roots"]
        limits = dict(
            queue_seconds=30,
            run_seconds=100,
            total_seconds=1000,
            concurrency=1,
            max_attempts=1,
            candidate_retries=0,
            license_features=["test"],
        )
        exe = Path("/usr/bin/true")
        policy = dict(
            schema=1,
            host="local",
            project_id="chip",
            stages=p["run"],
            limits=limits,
            allowed_changes=[],
            tools={s["tool"]: dict(path=str(exe), sha256=digest(exe)) for s in p["stages"]},
        )
        return json.loads(freeze.encode(dict(p, run_id="unapproved-dry-review"), baseline, policy))

    def test_from_draft_to_bound_drc_no_grant_and_no_mutation(self):
        form = self.form()
        self.assertEqual(form["flow_sha256"], digest(self.out / "flow.json"))
        row = form["stages"][0]
        self.assertEqual(row["id"], "rtl.drc")
        self.assertEqual(row["script"], "rtl.drc.do")
        self.assertEqual(row["reads"], sorted(FULL["rtl"] + FULL["libraries"]))
        self.assertTrue(row["checks"]["require_drc"])
        self.call(ok=False)
        self.copy_dofile(row)
        self.call(pin="0" * 64, ok=False)
        bound = self.call(pin=self.pin)
        self.assertEqual(bound["stages"], ["rtl.drc"])
        self.assertFalse(bound["execution_authorized"])
        self.assertFalse(bound["signoff_granted"])
        self.assertEqual(stat.S_IMODE(self.profile.stat().st_mode), 0o600)
        raw = self.profile.read_bytes()
        self.call(ok=False)
        self.assertEqual(self.profile.read_bytes(), raw)
        p = json.loads(cli("plan", "-p", self.profile, "--stage", "rtl.drc").stdout)
        self.assertEqual(p["run"], ["rtl.drc"])
        self.assertFalse(p["executable"])
        self.assertFalse(p["missing_inputs"])
        frozen = self.freeze(p)
        self.assertEqual(set(frozen["input_manifest"]), set(row["reads"]))
        self.assertEqual(frozen["stages"][0]["tool"], "dofile")
        self.assertTrue(frozen["stages"][0]["checks"]["require_drc"])
        self.assertFalse(json.loads(cli("plan", "-p", self.out / "dft.project.json").stdout)["run"])
        cli("flow", "check", self.out, "--root", self.root)

    def test_drift_before_bind_after_bind_and_at_freeze(self):
        script = self.copy_dofile(self.form()["stages"][0])
        src = self.root / "rtl/stage.v"
        good = src.read_bytes()
        src.write_bytes(b"changed\n")
        self.call(ok=False)
        src.write_bytes(good)
        self.call()
        job = json.loads(self.profile.read_text())
        p = plan_view(self.root, job, stage="rtl.drc")
        for path in [src, script]:
            saved = path.read_bytes()
            path.write_text("drift")
            with self.assertRaises(ValueError):
                plan_view(self.root, job, stage="rtl.drc")
            with self.assertRaises(ValueError):
                self.freeze(p)
            path.write_bytes(saved)
        changed = copy.deepcopy(job)
        changed["flow_binding"]["tsdb_roots"] = ["newroot"]
        with self.assertRaises(ValueError):
            plan_view(self.root, changed, stage="rtl.drc")
        job["stages"][0]["checks"]["require_drc"] = False
        with self.assertRaises(ValueError):
            plan_view(self.root, job, stage="rtl.drc")

    def test_strict_config_and_blocked_or_unrelated_targets(self):
        form = self.form()
        self.copy_dofile(form["stages"][0])
        for target in ("signoff", "atpg.transition", "unknown", "sim.stuck"):
            self.call(target, form, ok=False)
        self.call(form={**form, "flow_sha256": "1" * 64}, ok=False)
        self.call(form={**form, "stages": form["stages"] * 2}, ok=False)
        for change in (
            dict(reads=[]),
            dict(args=["x"]),
            dict(script="../a.do"),
            dict(script_sha256="1" * 64),
            dict(tool="dc"),
            dict(checks={}),
            dict(checks=dict(design="chip", require_drc=1)),
            dict(writes=["rtl/stage.v"]),
            dict(writes=["rtl.drc.do"]),
            dict(writes=["rtl"]),
            dict(checks=dict(design="chip", require_drc=True, unknown=True)),
        ):
            bad = copy.deepcopy(form)
            bad["stages"][0].update(change)
            with self.subTest(change=change):
                self.call(form=bad, ok=False)
                self.assertFalse(self.profile.exists())

    def test_external_reviewed_script_and_input_are_pinned(self):
        form = self.form()
        row = form["stages"][0]
        script = self.write(
            "reviewed.do", b"set_current_design chip\ncheck_design_rules\nexec touch NEVER\nexit\n"
        )
        self.write("constraints/import.tcl")
        row.update(script=script.name, script_sha256=digest(script))
        row["reads"].append("constraints/import.tcl")
        row["checks"]["fail_on_rules"] = ["C27"]
        (self.root / "lib/ss.db").unlink()
        self.call(form=form)
        self.assertFalse((self.root / "NEVER").exists())
        p = json.loads(cli("plan", "-p", self.profile, "--stage", "rtl.drc").stdout)
        self.assertIn("constraints/import.tcl", self.freeze(p)["input_manifest"])
        self.assertEqual(p["stages"][0]["checks"]["fail_on_rules"], ["C27"])
        self.write("constraints/import.tcl", b"new contents")
        cli("plan", "-p", self.profile, status=1)

    def test_multiple_steps_preserve_producers_and_simulation_gate(self):
        form = self.form()
        rows = {r["id"]: r for r in form["stages"]}
        for sid in ("rtl.drc", "rtl.logic", "logic.verify"):
            self.copy_dofile(rows[sid])
        logic, verify = rows["rtl.logic"], rows["logic.verify"]
        self.assertIn("sims", verify["checks"])
        self.assertEqual(verify["checks"]["sims"], "reported")
        self.assertIn("tsdb/chip.rtl1.tsdb", form["tsdb_roots"])
        self.assertIn("results/chip_rtl1_import.tcl", logic["checks"]["outputs"])
        logic["writes"].append("tsdb/chip.rtl1.tsdb/.tsdb_info")
        self.call("logic.verify", form, ok=False)
        verify["reads"].extend(f for f in logic["writes"] if f.startswith("tsdb/"))
        bad = copy.deepcopy(form)
        next(s for s in bad["stages"] if s["id"] == "logic.verify")["checks"]["sims"] = 0
        self.call("logic.verify", bad, ok=False)
        b = self.call("logic.verify", form)
        self.assertEqual(b["stages"], ["rtl.drc", "rtl.logic", "logic.verify"])
        p = json.loads(cli("plan", "-p", self.profile, "--stage", "logic.verify").stdout)
        self.assertEqual(p["needs_approval"], ["rtl.drc", "rtl.logic"])
        self.assertEqual(p["stages"][-1]["task"], "simulation")
        self.assertNotIn("tsdb/chip.rtl1.tsdb/.tsdb_info", self.freeze(p)["input_manifest"])

    def test_profiles_cannot_erase_legacy_or_synthetic_origin(self):
        from dft_agent.flow.draft import import_design

        self.write("input.do", b"set_current_design chip\nexit\n")
        doc, spec, scripts = import_design(
            self.root,
            dict(
                name="chip",
                synthetic=True,
                stages=[dict(id="test", tool="dofile", needs=[], design="chip", script="input.do")],
            ),
        )
        self.out = self.root / "other"
        publish(self.out, bundle(doc, spec, scripts, dict(name="chip")))
        self.assertFalse((self.out / "config/bindings.json").exists())
        self.call("test", ok=False)
        self.assertFalse(self.profile.exists())

    def stuck_form(self):
        form = self.form()
        tasks = {r["id"]: r for r in form["stages"]}
        snapshots = {}
        for s in self.doc["stages"]:
            if s["id"] not in tasks:
                continue
            job = tasks[s["id"]]
            if job["tool"] == "dofile":
                self.copy_dofile(job)
            else:
                self.assertIsNone(job["script_sha256"])
                wrapper = self.write(job["script"], b"exit 1\n")
                job["script_sha256"] = digest(wrapper)
            for db in s["tsdb_reads"]:
                job["reads"] = sorted(set(job["reads"]) | set(snapshots[db]))
            if s["task"] in ("logic", "scan", "patterns"):
                db = s["tsdb_output"]
                job["writes"].append(db + "/.tsdb_info")
                snapshots[db] = [p for p in job["writes"] if p.startswith(db + "/")]
        return form, tasks

    def test_stuck_through_wrappers_to_frozen_dependency_contract(self):
        form, tasks = self.stuck_form()
        self.assertEqual(tasks["atpg.stuck"]["checks"]["fault_model"], "stuck")
        self.assertEqual(tasks["atpg.stuck"]["checks"]["scan_mode"], FULL["scan_mode"])
        self.assertEqual(tasks["atpg.stuck"]["checks"]["atpg_mode"], FULL["modes"]["stuck"])
        self.assertTrue(tasks["atpg.stuck"]["checks"]["coverage"])
        self.assertEqual(tasks["scan.insert"]["checks"]["scan_chains"], {"core_edt": 100})
        self.assertIn("results/chip_rtl1_import.tcl", tasks["synthesis"]["reads"])
        self.assertIn("results/chip_synthesized.vg", tasks["scan.insert"]["reads"])
        self.assertIn("results/chip_stuck_serial.v.0.vec", tasks["sim.stuck"]["reads"])
        for sid, key, file in (
            ("scan.insert", "reads", "results/chip_synthesized.vg"),
            ("sim.stuck", "reads", "results/chip_stuck_parallel.v.0.vec"),
            ("gate.verify", "reads", "tsdb/chip.gate.tsdb/.tsdb_info"),
        ):
            with self.subTest(file=file):
                bad = copy.deepcopy(form)
                next(s for s in bad["stages"] if s["id"] == sid)[key].remove(file)
                self.call("sim.stuck", bad, ok=False)
        self.call("sim.stuck", form)
        plan = json.loads(cli("plan", "-p", self.profile, "--stage", "sim.stuck").stdout)
        self.assertEqual(len(plan["run"]), 8)
        frozen = self.freeze(plan)
        self.assertEqual(frozen["stages"][-1]["tool"], "questa")
        self.assertEqual(frozen["stages"][-1]["checks"]["sims"], 2)
        self.assertEqual(
            set(frozen["baseline"]["tsdb_roots"]),
            {"tsdb/chip.rtl1.tsdb", "tsdb/chip.gate.tsdb", "tsdb/chip.stuck.tsdb"},
        )
        self.assertFalse(set(frozen["input_manifest"]) & set(tasks["scan.insert"]["writes"]))
        self.assertNotIn("atpg.transition", plan["run"])

    def test_imported_database_is_directory_only_until_files_are_bound(self):
        p = self.write("db/original/.tsdb_info")
        self.out = self.root / "scanned"
        self.doc, spec, scripts = compile_design(
            self.root,
            {
                **FULL,
                "input": "scanned",
                "tsdb": "db/original",
                "design_id": "gate",
                "netlist": ["rtl/stage.v"],
            },
            target="gate.verify",
        )
        publish(self.out, bundle(self.doc, spec, scripts))
        form = self.form()
        row = form["stages"][0]
        self.copy_dofile(row)
        self.call("gate.verify", form, ok=False)
        row["reads"].append("db/original/.tsdb_info")
        self.call("gate.verify", form)
        job = json.loads(self.profile.read_text())
        self.assertEqual(job["flow_binding"]["tsdb_roots"], ["db/original"])
        p.write_text("drift\n")
        with self.assertRaises(ValueError):
            plan_view(self.root, job, "gate.verify")
