"""Prepare only reviewed, pinned Tessent jobs, isolated from their design tree."""

import hashlib
import json
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dft_agent.checks.mapping import project_review
from dft_agent.core.errors import InputError
from dft_agent.core.records import sha
from dft_agent.flow.binding import bind, preparation_gaps, prepare, review_scope
from dft_agent.flow.files import verify
from dft_agent.flow.planning import plan_view
from dft_agent.flow.publish import manifest
from dft_agent.flow.staging import materialize
from tests.console.test_console import cli
from tests.flow.review_samples import review, save


def design(root):
    root.mkdir()
    (root / "chip.sv").write_text(
        "module chip(input clk, d, output reg q); always @(posedge clk) q<=d; endmodule\n"
    )
    (root / "sites.tcelllib").write_text("// fixture only\n")
    (root / "sdc.sdc").write_text("set_units -time ns\ncreate_clock -period 10 [get_ports clk]\n")
    (root / "selected.f").write_text("chip.sv\n")
    (root / "unrelated.sv").write_text("module unrelated; endmodule\n")
    return [
        "--discover",
        "--root",
        root,
        "--version",
        "rev3",
        "--level",
        "chip",
        "--release",
        "2026.1",
        "--manufacture",
        "wafer",
        "--topology",
        "flat",
        "--features",
        "scan",
        "--stage",
        "rtl.drc",
    ]


class Prepare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "source"
        self.review = self.base / "review"
        self.job = self.base / "job"
        self.options = design(self.root)
        self.doc = json.loads(cli("flow", "build", *self.options, "--out", self.review, "--format", "json").stdout)

    def prepare(self, status=0, pin=None, out=None, bindings=None):
        opts = ["--bindings", bindings] if bindings else []
        p = cli(
            "flow",
            "prepare",
            self.review,
            "--root",
            self.root,
            "--stage",
            "rtl.drc",
            "--manifest-sha256",
            pin or self.doc["manifest_sha256"],
            "--out",
            out or self.job,
            "--format",
            "json",
            *opts,
            status=status,
        )
        return json.loads(p.stderr if status else p.stdout)

    def test_copy_only_selected_inputs_then_reuse_normal_binding_contract(self):
        before = set(self.root.iterdir())
        job = self.prepare()
        self.assertFalse(job["execution_authorized"])
        self.assertFalse(job["signoff_granted"])
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(
            {p.name for p in self.job.iterdir()}, {"chip.sv", "sites.tcelllib", "job.dft.json", "rtl.drc.do"}
        )
        self.assertEqual(stat.S_IMODE(self.job.stat().st_mode), 0o700)
        for p in self.job.iterdir():
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            self.assertEqual(p.stat().st_nlink, 1)
        script = self.review / self.doc["stages"][0]["script"]
        self.assertEqual((self.job / "rtl.drc.do").read_bytes(), script.read_bytes())
        profile = self.job / "job.dft.json"
        self.assertEqual(str(profile), job["profile"])
        self.assertEqual(job["profile_sha256"], hashlib.sha256(profile.read_bytes()).hexdigest())
        plan = json.loads(cli("plan", "-p", profile, "--stage", "rtl.drc").stdout)
        self.assertEqual(plan["root"], str(self.job))
        self.assertEqual(plan["run"], ["rtl.drc"])
        self.assertEqual(plan["stages"][0]["tool"], "dofile")
        self.assertTrue(plan["stages"][0]["checks"]["require_drc"])
        (self.root / "chip.sv").write_text("replaced")
        self.assertNotEqual((self.job / "chip.sv").read_text(), "replaced")
        self.prepare(status=1)
        self.assertEqual(job["profile_sha256"], hashlib.sha256(profile.read_bytes()).hexdigest())

    def audit_job(self, rc=0):
        log = self.job / "native.log"
        log.write_text(
            "//  Tessent Shell  2026.1\n//  command: set_current_design chip\n"
            "//  command: check_design_rules\n//  command: exit\n"
        )
        log.with_suffix(".exit").write_text("0\n")
        return cli("flow", "audit", self.review, "--stage", "rtl.drc", "--job-root", self.job,
                   "--log", log, "--manifest-sha256", self.doc["manifest_sha256"], "--format", "json", status=rc)

    def test_audit_prepared_script_even_if_a_draft_copy_is_present(self):
        self.prepare()
        report = json.loads(self.audit_job().stdout)
        self.assertEqual(report["status"], "REVIEW")
        self.assertFalse(report["signoff_granted"])
        self.assertIn("rtl.drc.do", [f["path"] for f in report["files"]])
        draft = self.doc["stages"][0]["script"]
        (self.job / draft).parent.mkdir(parents=True)
        shutil.copyfile(self.review / draft, self.job / draft)
        (self.job / "rtl.drc.do").write_text("exit\n")
        self.assertIn("changed script rtl.drc.do", json.loads(self.audit_job(1).stdout)["failed"])

    def test_audit_needs_the_binding_for_a_relocated_script(self):
        self.prepare()
        profile = self.job / "job.dft.json"
        data = json.loads(profile.read_text())
        profile.unlink()
        self.assertEqual(json.loads(self.audit_job(2).stdout)["status"], "INCOMPLETE")
        info = data["flow_binding"]
        info["manifest_sha256"] = "0" * 64
        info.pop("profile_sha256")
        info["profile_sha256"] = sha(data)
        profile.write_text(json.dumps(data))
        self.assertIn("manifest", self.audit_job(1).stderr)

    def test_flat_2025_4_drc_prepares_with_the_real_release_pinned(self):
        review_dir = self.base / "review-legacy"
        options = ["2025.4" if x == "2026.1" else x for x in self.options]
        built = json.loads(cli("flow", "build", *options, "--out", review_dir, "--format", "json").stdout)
        self.assertFalse(built["blockers"])
        self.review = review_dir
        prepared = self.prepare(pin=built["manifest_sha256"])
        plan = json.loads(cli("plan", "-p", prepared["profile"], "--stage", "rtl.drc").stdout)
        self.assertEqual(plan["run"], ["rtl.drc"])
        self.assertEqual(plan["stages"][0]["checks"]["tessent"], "2025.4")
        self.assertTrue(plan["stages"][0]["checks"]["require_drc"])

    def test_reject_stale_pin_metadata_and_review_tree_outputs(self):
        self.prepare(status=1, pin="0" * 64)
        self.prepare(status=1, out=self.review / "nested")
        self.assertFalse((self.review / "nested").exists())
        for file in ("selected.f", "sdc.sdc", "chip.sv", "sites.tcelllib"):
            with self.subTest(file=file):
                p = self.root / file
                original = p.read_bytes()
                p.write_bytes(original + b" \n")
                self.prepare(status=1)
                p.write_bytes(original)
                self.assertFalse(self.job.exists())

    def test_never_copy_arbitrary_files_or_renamed_scripts_from_bindings(self):
        path = self.base / "form.json"
        for key, value in (
            ("script", "unreviewed.do"),
            ("reads", ["chip.sv", "sites.tcelllib", "unrelated.sv"]),
        ):
            data = json.loads((self.review / "config/bindings.json").read_text())
            data["stages"][0][key] = value
            path.write_text(json.dumps(data))
            self.prepare(status=1, bindings=path)
            self.assertFalse(self.job.exists())

    def expert(self, **group):
        subject = dict(design="chip", instance="chip", version="rev3", release="2026.1", topology="flat",
                       sources=sha(self.doc["discovery"]["sources"]))
        record = review(subject, "required")
        record["groups"][0].update(group)
        return record

    def authorize(self, record):
        path = self.base / "scope.json"
        return ["--expert-review", path, "--expert-sha256", save(path, record)]

    def expert_build(self, candidate, auth):
        folder = self.base / "review2"
        opts = [*self.options, "--format", "json", "--signal", "scan_en=" + candidate, *auth]
        plan = json.loads(cli("flow", "plan", *opts).stdout)
        result = json.loads(cli("flow", "build", *opts, "--out", folder,
                                "--proposal-sha256", plan["proposal_sha256"]).stdout)
        self.assertEqual(result["expert"], plan["expert"])
        script = plan["stages"][0]["script"]
        self.assertEqual((folder / script).read_bytes(), (self.review / script).read_bytes())
        # Make bind independently viable so a failure cannot be due to a missing copy.
        shutil.copyfile(folder / script, self.root / "rtl.drc.do")
        return folder, result

    def handoff(self, op, folder, pin, flags, status=1):
        args = ["--manifest-sha256", pin] if pin else []
        result = cli("flow", op, folder, "--root", self.root, "--stage", "rtl.drc",
                     "--out", self.job, "--format", "json", *args, *flags, status=status)
        if status:
            self.assertFalse(self.job.exists())
        return json.loads(result.stderr if status else result.stdout)

    def test_expert_prepare_is_enforced_without_mcp(self):
        auth = self.authorize(self.expert())
        folder, plan = self.expert_build("clk", auth)
        self.assertEqual(plan["expert"]["holds"]["prepare"], ["SIG-03"])
        self.assertEqual(plan["guidance"]["cards"], [])
        self.assertIn("expert.prepare.SIG-03", preparation_gaps(plan))
        for op in ("bind", "prepare"):
            for flags in ([], auth):
                self.handoff(op, folder, plan["manifest_sha256"], flags)
        for report in ("architecture.md", "flow.txt"):
            text = (folder / "reports" / report).read_text()
            for expected in ("SIG-03", "synthetic-r1", "rtl.drc", "反例", "L,C", "下一步", "prepare"):
                self.assertIn(expected, text)

    def test_expert_requires_current_review_and_manifest_even_on_successful_mapping(self):
        record = self.expert()
        auth = self.authorize(record)
        folder, result = self.expert_build("d", auth)
        pin = result["manifest_sha256"]
        self.assertEqual(result["expert"]["choices"], {"scan_en": "d"})
        self.assertEqual(preparation_gaps(result), [])
        self.handoff("bind", folder, None, auth)
        for op in ("bind", "prepare"):
            for flags in ([], auth[:2], auth[2:]):
                self.handoff(op, folder, pin, flags)
            self.handoff(op, self.review, self.doc["manifest_sha256"], auth)

        record["observations"][1]["ref"] = "a" * 64
        changed = self.authorize(record)
        for op in ("bind", "prepare"):
            self.handoff(op, folder, pin, auth)
            self.handoff(op, folder, pin, changed)
        auth[1].unlink()
        self.handoff("prepare", folder, pin, auth)
        self.authorize(self.expert())
        for op in ("bind", "prepare"):
            result = self.handoff(op, folder, pin, auth, status=0)
            self.assertEqual(result["stages"], ["rtl.drc"])
            self.assertFalse(result["execution_authorized"] or result["signoff_granted"])
            if op == "bind":
                self.job.unlink()
        profile = json.loads((self.job / "job.dft.json").read_text())
        checks = profile["stages"][0]["checks"]
        self.assertTrue(checks["require_drc"])
        self.assertEqual(checks["tessent"], "2026.1")

    def test_future_requirements_do_not_block_rtl_drc(self):
        auth = self.authorize(self.expert(stage="scan.insert", source_kind="inserted"))
        folder, result = self.expert_build("clk", auth)
        self.assertEqual(result["expert"]["findings"][0]["state"], "deferred")
        self.assertEqual(preparation_gaps(result), [])
        self.handoff("prepare", folder, result["manifest_sha256"], auth, status=0)

    def test_internal_source_cannot_be_satisfied_with_a_port(self):
        auth = self.authorize(self.expert(source_kind="internal"))
        folder, result = self.expert_build("d", auth)
        self.assertEqual(result["expert"]["choices"], {})
        self.assertIn("expert.prepare.SIG-03", preparation_gaps(result))
        self.handoff("prepare", folder, result["manifest_sha256"], auth)

    def test_expert_target_cannot_be_switched_to_a_prerequisite(self):
        self.options[-1] = "synthesis"
        auth = self.authorize(self.expert())
        folder, result = self.expert_build("d", auth)
        for op in ("bind", "prepare"):
            self.handoff(op, folder, result["manifest_sha256"], auth)

    def test_review_changed_during_copy_never_publishes_a_job(self):
        auth = self.authorize(self.expert())
        folder, result = self.expert_build("d", auth)
        request = SimpleNamespace(directory=folder, root=self.root, stage="rtl.drc", bindings=None,
                                  manifest_sha256=result["manifest_sha256"], out=self.job,
                                  expert_review=auth[1], expert_sha256=auth[3])

        def replace(*args):
            materialize(*args)
            # A same-content replacement still invalidates the observed site directory.
            replacement = self.base / "replacement.json"
            replacement.write_bytes(auth[1].read_bytes())
            replacement.replace(auth[1])

        with patch("dft_agent.flow.staging.materialize", side_effect=replace) as copy:
            with self.assertRaises(InputError):
                prepare(request)
            copy.assert_called_once()
        self.assertFalse(self.job.exists())

    def rehash(self, folder, data, *, update_proposal=False):
        if update_proposal:
            plan = data.copy()
            plan.pop("proposal_sha256")
            spec = json.loads((folder / "config/design.json").read_text())
            scripts = {s["script"]: hashlib.sha256((folder / s["script"]).read_bytes()).hexdigest()
                       for s in plan["stages"] if s.get("script")}
            data["proposal_sha256"] = sha(dict(plan=plan, spec=spec, scripts=scripts))
        flow_pin = save(folder / "flow.json", data)
        form = folder / "config/bindings.json"
        save(form, dict(json.loads(form.read_text()), flow_sha256=flow_pin))
        files = {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*")
                 if p.is_file() and p.name != "SHA256SUMS"}
        checksums = manifest(files)
        (folder / "SHA256SUMS").write_bytes(checksums)
        pin = hashlib.sha256(checksums).hexdigest()
        cli("flow", "check", folder, "--manifest-sha256", pin)
        return pin

    def test_even_a_rehashed_flow_cannot_clear_computed_holds(self):
        auth = self.authorize(self.expert())
        folder, _ = self.expert_build("clk", auth)
        data = json.loads((folder / "flow.json").read_text())
        data["expert"]["holds"]["prepare"] = []
        pin = self.rehash(folder, data, update_proposal=True)
        for op in ("bind", "prepare"):
            self.handoff(op, folder, pin, auth)

    def test_legacy_discovery_without_expert_fields_still_prepares(self):
        data = json.loads((self.review / "flow.json").read_text())
        data.pop("review_mode", None)
        for key in ("signal_scope", "required_signals", "input_ports_returned", "input_ports_truncated"):
            del data["discovery"][key]
        pin = self.rehash(self.review, data)
        self.assertEqual(self.prepare(pin=pin)["stages"], ["rtl.drc"])

    def test_rehashed_review_cannot_drop_expert_or_review_mode(self):
        auth = self.authorize(self.expert())
        folder, _ = self.expert_build("clk", auth)
        data = json.loads((folder / "flow.json").read_text())
        data.pop("expert")
        for mode in ("expert", "unbound", None):
            with self.subTest(mode=mode):
                if mode is None:
                    data.pop("review_mode", None)
                else:
                    data["review_mode"] = mode
                pin = self.rehash(folder, data, update_proposal=mode == "expert")
                for op in ("bind", "prepare"):
                    self.job = self.base / f"job-{mode}-{op}"
                    self.handoff(op, folder, pin, [])

    def test_new_mapping_with_unchanged_verdict_requires_a_new_proposal(self):
        record = self.expert()
        record["observations"][1]["value"] = "0100"
        auth = self.authorize(record)
        folder, _ = self.expert_build("clk", auth)
        data = json.loads((folder / "flow.json").read_text())
        path = folder / "config/design.json"
        design = json.loads(path.read_text())
        design["signals"]["scan_en"] = "d"
        save(path, design)
        data["discovery"]["selection"]["signals"]["scan_en"] = "d"
        # Both ports satisfy the same predicate and the same RTL DRC script is generated.
        self.assertEqual(project_review(data, review_scope(data, design, "chip"), record, auth[3]),
                         data["expert"])
        pin = self.rehash(folder, data)
        for op in ("bind", "prepare"):
            self.handoff(op, folder, pin, auth)

    def test_unbound_handoff_watches_initial_manifest_and_inputs_until_publication(self):
        shutil.copyfile(self.review / self.doc["stages"][0]["script"], self.root / "rtl.drc.do")
        request = SimpleNamespace(directory=self.review, root=self.root, stage="rtl.drc", bindings=None,
                                  manifest_sha256=self.doc["manifest_sha256"], out=self.job)

        def replace(file):
            replacement = self.base / "replacement"
            replacement.write_bytes(file.read_bytes())
            replacement.replace(file)

        def changed_after_verify(*args, **kwargs):
            result = verify(*args, **kwargs)
            replace(self.review / "flow.json")
            return result

        def changed_after_plan(*args, **kwargs):
            result = plan_view(*args, **kwargs)
            replace(self.root / "selected.f")
            return result

        for op in (bind, prepare):
            for name, action in (("verify", changed_after_verify), ("plan_view", changed_after_plan)):
                with self.subTest(operation=op.__name__, after=name):
                    request.out = self.base / f"job-{op.__name__}-{name}"
                    with patch("dft_agent.flow.binding." + name, side_effect=action) as changed:
                        with self.assertRaises(InputError):
                            op(request)
                        changed.assert_called()
                    self.assertFalse(request.out.exists())

    def test_replay_ports_from_the_selected_rtl_before_trusting_a_rehashed_flow(self):
        record = self.expert(candidates=["clk", "q"])
        for row in record["observations"][2:]:
            row["candidate"] = "q"
        auth = self.authorize(record)
        folder, _ = self.expert_build("q", auth)
        data = json.loads((folder / "flow.json").read_text())
        self.assertEqual(data["expert"]["holds"]["prepare"], ["SIG-03"])
        # Claim that output q is also a receivable input, then recompute the decision.
        data["discovery"].update(input_port_count=3, input_ports=["clk", "d", "q"])
        spec = json.loads((folder / "config/design.json").read_text())
        data["expert"] = project_review(data, review_scope(data, spec, "chip"), record, auth[3])
        self.assertFalse(data["expert"]["holds"]["prepare"])
        pin = self.rehash(folder, data, update_proposal=True)
        for op in ("bind", "prepare"):
            self.handoff(op, folder, pin, auth)
