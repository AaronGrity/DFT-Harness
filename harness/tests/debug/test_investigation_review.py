"""Review only matching evidence from separately approved local runs."""

import argparse
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from dft_agent.advice.investigation_review import results, review_case, stop
from dft_agent.checks.freeze import encode
from dft_agent.cli import flow
from dft_agent.core.records import compact, load, sha
from dft_agent.core.resources import digest
from dft_agent.diagnostics import debug_case
from dft_agent.runs.history import read_run

from tests.flow.review_samples import review, save


TARGET = "rtl.drc"
CHECK = """// Tessent Shell 2026.1
// command: set_context dft -rtl
// command: set_current_design top
// command: set_current_mode scan
// command: check_design_rules
// There were {} clock rule C4 fails
// command: report_drc_rules C4 -verbose
"""
END = "// command: exit\n"


def event(path, rule="C4"):
    return sha([rule, "top", "scan", "/clk", "/top/source", 1, path, 2])


def original(paths):
    details = "".join(f"// Clock /clk failed rule C4 on input 2 of {path} (1). (C4-{i})\n"
                      "// Source of violation: input 1 of /top/source (2).\n"
                      for i, path in enumerate(paths, 1))
    return CHECK.format(len(paths)) + details + END


def publish(root, run, paths, *, shift=(0,), log=None, blocking=True, change=None, rule="C4", configure=None):
    """Make stopped snapshots. Use actual script, input, log, receipt and manifest bytes."""
    root.mkdir()
    checks = dict(design="top", require_drc=True, tessent="2026.1", fail_on_rules=[rule] if blocking else [])
    context = dict(instance="top", design="top", mode="scan")
    source = root.parent / ("job-" + run)
    source.mkdir()
    (source / "drc.do").write_text(f"check_design_rules\nreport_drc_rules {rule} -verbose\n")
    (source / "shift.do").write_text("shift\n")
    (source / "other.sv").write_text("module other; endmodule\n")
    select = "~enable" if run == "r1" else "enable"
    (source / "top.sv").write_text("module top(input clk, enable, output a); assign a=clk & " + select + "; endmodule\n")
    stages = [
        dict(id=TARGET, task="rtl_drc", tool="dofile", script="drc.do", needs=[], checks=checks, **context),
        dict(id="shift", task="simulation", tool="dofile", script="shift.do", needs=[TARGET],
             checks=dict(design="top", sims=1)),
    ]
    for stage in stages:
        stage.update(reads=["top.sv"], writes=[])
    if configure:
        configure(stages)
    limits = dict(queue_seconds=0, run_seconds=15, total_seconds=30, concurrency=1, max_attempts=2,
                  candidate_retries=0, license_features=["tessent"])
    policy = dict(schema=1, project_id="chip", stages=[s["id"] for s in stages], host="fixture", limits=limits,
                  tools=dict(dofile=dict(path="/offline", sha256="2"*64)), allowed_changes=[])
    base = dict(schema=1, revision=run, root=str(source), checker_sha256="3"*64,
                scripts={s["script"]: digest(source / s["script"]) for s in stages})
    project = dict(schema=1, run_id=run, project="chip", root=str(source), target="shift", stages=stages,
                   requested=["shift"], goals=[], stage_sha256={s["id"]: sha(s) for s in stages},
                   run=policy["stages"], synthetic=False, blockers={}, missing_inputs=[], reuse=[], unverified=[])
    frozen = root / "plan.json"
    frozen.write_bytes(encode(project, base, policy))
    plan = load(frozen)
    if change:
        change(plan)
        plan.update(policy_sha256=sha(plan["policy"]), baseline_sha256=sha(plan["baseline"]))
        frozen.write_bytes(compact(plan) + b"\n")
    pin = digest(frozen)
    records = []
    generated = {}

    def attempt(stage, n, raw, exit_code, status):
        sid = stage["id"]
        folder = root / "attempts" / sid / f"{n}-t"
        case = folder / "case"
        case.mkdir(parents=True)
        inputs = {}
        for name in [*stage["reads"], stage["script"]]:
            (case / name).write_bytes(generated.get(name, source / name).read_bytes())
            inputs[name] = digest(case / name)
        files = {}
        for name in stage["writes"]:
            generated[name] = case / name
            generated[name].write_bytes(compact(inputs))
            files[name] = digest(generated[name])
        logfile = folder / "tool.log"
        logfile.write_text(raw)
        common = dict(schema=1, run_id=run, plan_sha256=pin, stage_id=sid, attempt=n, token="t")
        receipt = dict(common, native_exit=exit_code, signal=None,
                       finished_at=int(logfile.stat().st_mtime)+1, log_sha256=digest(logfile))
        save(folder / "receipt.json", receipt)
        upstream = {r["id"]: r["manifest_sha256"] for r in records if r["id"] in stage["needs"]}
        manifest = dict(common, started_ns=1, files=files, inputs=inputs, upstream=upstream)
        records.append(dict(common, id=sid, job_state="finished", rule_version=1, inputs=inputs,
                            upstream=upstream, receipt=receipt, status=status,
                            manifest_sha256=save(folder / "manifest.json", manifest)))
        return logfile

    target_log = attempt(stages[0], 1, log or original(paths).replace("C4", rule), 0, "FAIL" if paths and blocking else "PASS")
    for stage in stages[1:]:
        for number, code in enumerate(shift, 1):
            attempt(stage, number, "// command: set_current_design top\n"
                    "unscheduled 0 queued 0 running 0 pass 1 fail 0\n" + END, code, "FAIL" if code else "PASS")
    save(root / "published.json",
         dict(schema=1, run_id=run, plan_sha256=pin, job_state="finished", stages=records))
    mark = "// Clock " if paths and paths[0] == "/top/a" else "// command: check_design_rules"
    line = next((n for n, text in enumerate(target_log.read_text().splitlines(), 1) if text.startswith(mark)), 1)
    occurrence = dict(inputs=sha(records[0]["inputs"]), release="2026.1", design="top", instance="top", view="rtl",
                      stage=TARGET, mode="scan", run=run, attempt=1, round=1, rule=rule, object="/top/a",
                      occurrence=1 if paths and paths[0] == "/top/a" else None,
                      line=line, log_sha256=digest(target_log))
    side = dict(run_id=run, plan_sha256=pin, attempt=1, log_sha256=digest(target_log), comparable="map.v1",
                policy="rules.v1", enabled=True, started=True, finished=True, complete=True, scope_ok=True,
                unparsed=0, ignored=[], waived=[], events=[event(path, rule) for path in paths], occurrence=occurrence)
    return target_log, side


class InvestigationReview(unittest.TestCase):
    def test_recheck_cannot_borrow_a_pass(self):
        latest = dict(id="shift", attempt=2, status="FAIL")
        run = dict(stages=[latest], attempts=[dict(latest, attempt=1, status="PASS"), latest],
                   differences=[], job_state="finished", plan_sha256="a"*64, run_id="r2")
        self.assertEqual(results(run, ["shift", "cap"], {"shift": 2}), {"shift": "FAIL"})
        self.assertEqual(results(run, ["shift"], {"shift": 1}), {})
        self.assertFalse(results(dict(run, differences=[{}]), ["shift"], {"shift": 2}))
        self.assertEqual(stop(True, 1, True), "new_evidence_needed")
        self.assertEqual(stop(False, 0, True), "budget")
        self.assertEqual(stop(False, 1, False), "authorization")
        self.assertEqual(stop(False, 1, True), "review_next_check")
        for change in (dict(stages=[latest, latest]), dict(job_state="uncertain"),
                       dict(plan_sha256=None), dict(run_id=" "), dict(stages=[dict(latest, attempt=True)])):
            self.assertFalse(results(dict(run, **change), ["shift"], {"shift": 2}))
        self.assertFalse(results(run, ["shift"], {"shift": 2.0}))

    def fixture(self, before=None, after=None, rule="C4"):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name)
        self.args = argparse.Namespace(before=root/"before", after=root/"after", case=root/"case.json",
                                       comparison=root/"comparison.json", expert_review=root/"review.json")
        old_params = dict(paths=["/top/a", "/top/a", "/top/b"], shift=())
        old_params.update(before or {})
        log, old = publish(self.args.before, "r1", rule=rule, **old_params)
        new_params = dict(paths=[])
        new_params.update(after or {})
        _, new = publish(self.args.after, "r2", rule=rule, **new_params)
        session = dict(schema=1, evidence=dict(log_sha256=digest(log), categories=["DRC", "CLOCK"]),
                       decision="REVIEW")
        case = debug_case.create(session, "chip", log)
        stamp = debug_case.write(case, self.args.case)
        subject = dict(design="top", instance="top", version="r2", topology="flat", release="2026.1",
                       sources=new["occurrence"]["inputs"])
        group = dict(review(subject)["groups"][0], role=rule, candidates=[], source_kind="internal")
        self.expert = dict(schema=1, subject=subject, groups=[dict(group, rule=r) for r in ("DRC-09", "DRC-10")],
                           observations=[])
        sample = dict(endpoint="/top/a", event="L", unit="bit", value=1)
        self.record = dict(schema=1, case_sha256=stamp, stage=TARGET, old=old, new=new, required=["shift"],
                           attempts={TARGET: 1, "shift": len(new_params.get("shift", (0,))) or 1},
                           changes=["top.sv"], prediction=sample, observed=sample.copy(),
                           hypothesis="selector prevents the launch pulse", remaining=1, authorized=True,
                           previous=None)
        self.pin()

    def pin(self):
        self.args.expert_sha256 = self.record["review_sha256"] = save(self.args.expert_review, self.expert)
        self.args.comparison_sha256 = save(self.args.comparison, self.record)

    def run_review(self):
        self.pin()
        response = review_case(self.args)
        self.assertIs(response["execution_authorized"], False)
        self.assertIs(response["signoff_granted"], False)
        return response

    def test_local_cli_reads_matching_publications_without_collection_or_writes(self):
        self.fixture()
        parser = argparse.ArgumentParser()
        flow.register(parser.add_subparsers())
        argv = ["flow", "investigate"]
        for name, value in vars(self.args).items():
            argv += ["--" + name.replace("_", "-"), str(value)]
        args = parser.parse_args(argv)
        self.assertEqual(read_run(args.before)["stages"][0]["status"], "FAIL")

        def tree():
            return {p: digest(p) for p in self.root.rglob("*") if p.is_file()}

        before = tree()
        with patch.object(flow, "collect", side_effect=AssertionError):
            response = flow.command(args)
        self.assertEqual(tree(), before)
        self.assertIs(response["outcome"], True, response)
        self.assertIs(response["execution_authorized"], False)
        self.assertIs(response["signoff_granted"], False)
        self.assertEqual(response["missing"], [])
        self.assertEqual(response["diff"], dict(verdict=True, removed=sorted(self.record["old"]["events"]),
                                               kept=[], added=[]))
        self.assertEqual(response["key"], sha([self.record["hypothesis"], ["top.sv"],
                                               self.record["new"]["log_sha256"]]))
        self.record.update(previous=response["key"], authorized=False)
        self.assertEqual(self.run_review()["action"], "authorization")
        self.record["authorized"] = True
        self.assertEqual(self.run_review()["action"], "new_evidence_needed")

    def test_full_consumed_map_and_separate_script_pin(self):
        self.fixture()
        plan = load(self.args.after / "plan.json")
        self.assertEqual(set(plan["input_manifest"]), {"top.sv"})
        rows = read_run(self.args.after)["stages"]
        for stage, row in zip(plan["stages"], rows):
            self.assertEqual(row["inputs"], {**plan["input_manifest"], stage["script"]: stage["script_sha256"]})
        self.assertEqual(self.expert["subject"]["sources"], sha(rows[0]["inputs"]))
        self.assertIs(self.run_review()["outcome"], True)
        self.expert["subject"]["sources"] = self.record["new"]["occurrence"]["inputs"] = sha(plan["input_manifest"])
        self.assertIsNone(self.run_review()["outcome"])

        for key, index in (("old", 0), ("new", 1)):
            self.fixture()
            root = self.args.before if key == "old" else self.args.after
            stage = plan["stages"][index]
            folder = root / "attempts" / stage["id"] / "1-t"
            pub = load(root / "published.json")
            row = pub["stages"][index]
            row["inputs"].pop(stage["script"])
            manifest = folder / "manifest.json"
            row["manifest_sha256"] = save(manifest, dict(load(manifest), inputs=row["inputs"]))
            save(root / "published.json", pub)
            if key == "old":
                self.record[key]["occurrence"]["inputs"] = sha(row["inputs"])
            self.assertEqual(read_run(root)["differences"], [])
            self.assertIsNone(self.run_review()["outcome"])

    def test_next_check_targets_the_first_unresolved_obligation(self):
        self.fixture(after=dict(shift=(0, 1)))
        a = self.run_review()
        self.assertEqual(a["follow_up"], {"reason": "failed", "stage": "shift"})
        self.assertIn("shift", a["next_check"])
        self.record["attempts"]["shift"] = 1
        self.assertEqual(self.run_review()["follow_up"], {"reason": "missing", "stage": "shift"})
        self.fixture()
        self.assertEqual(self.run_review()["follow_up"]["reason"], "archive")
        self.record["observed"]["value"] = 0
        self.assertEqual(self.run_review()["follow_up"]["reason"], "prediction_mismatch")
        self.record["authorized"] = False
        self.assertEqual(self.run_review()["follow_up"]["reason"], "authorization")
        self.fixture(after=dict(paths=["/top/a", "/top/c"], blocking=False))
        self.assertEqual(self.run_review()["follow_up"]["reason"], "scope")
        self.fixture(before=dict(blocking=False), after=dict(paths=["/top/a","/top/c"], blocking=False))
        self.assertEqual(self.run_review()["follow_up"]["reason"], "violations")

    def test_latest_failure_survives_missing_downstream_evidence(self):
        self.fixture(after=dict(shift=(0, 1)))
        self.record["required"].append("cap")
        result = self.run_review()
        self.assertEqual(result["results"], {"shift": "FAIL"})
        self.assertEqual(result["counterexamples"]["failed_stages"], ["shift"])
        self.assertIs(result["outcome"], False)
        self.assertEqual(result["missing"], ["cap"])
        self.record["attempts"]["shift"] = 1
        self.assertIsNone(self.run_review()["outcome"])
        self.fixture(after=dict(shift=()))
        self.assertEqual(self.run_review()["missing"], ["shift"])
        self.assertIsNone(self.run_review()["outcome"])

    def test_first_downstream_receipt_gap_is_independent_of_diagnostic_priority(self):
        self.fixture()
        self.assertIsNone(self.run_review()["first_stage_without_pass"])
        self.fixture(after=dict(shift=(0, 1)))
        self.record["required"].insert(0, "cap")
        result = self.run_review()
        self.assertEqual(result["first_stage_without_pass"], "cap")
        self.assertEqual(result["decision_fields"]["state"], "refuted")
        self.assertEqual(result["decision_fields"]["first_stage_without_pass"], "cap")
        self.assertEqual(result["decision_fields"]["follow_up"]["stage"], "shift")
        self.assertIn("cap", result["decision_summary"])
        self.assertIn("shift", result["decision_summary"])
        self.assertEqual(result["follow_up"], {"reason": "failed", "stage": "shift"})
        self.assertFalse(result["outcome"])

    def test_scheduling_a_recheck_does_not_prove_consumption(self):
        for reads in ([], ["shift.do"], ["other.sv"]):
            with self.subTest(reads=reads):
                params = dict(configure=lambda stages: stages[1].update(reads=reads))
                self.fixture(before=params, after=params)
                result = self.run_review()
                self.assertEqual(result["results"], {"shift": "PASS"})
                self.assertIsNone(result["outcome"])
                self.assertIn("downstream", result["gaps"])

    def test_each_required_attempt_needs_a_verified_data_path(self):
        def chain(stages):
            target, shift = stages
            target.update(writes=["design.v"])
            stages.insert(1, dict(shift, id="assemble", reads=middle, writes=["image.v"]))
            shift.update(needs=["assemble"], reads=["image.v"])

        for middle in (["design.v"], ["other.sv"]):
            with self.subTest(middle=middle):
                params = dict(configure=chain)
                self.fixture(before=params, after=params)
                self.record["required"].append("assemble")
                self.record["attempts"]["assemble"] = 1
                rows = read_run(self.args.after)["stages"]
                self.assertEqual(rows[2]["inputs"]["image.v"], rows[1]["artifacts"]["image.v"])
                result = self.run_review()
                self.assertEqual(result["results"], {"assemble": "PASS", "shift": "PASS"})
                if middle == ["other.sv"]:
                    self.assertIsNone(result["outcome"])
                    self.assertIn("downstream", result["gaps"])
                    continue
                self.assertIs(result["outcome"], True, result)
                self.assertEqual(rows[1]["inputs"]["design.v"], rows[0]["artifacts"]["design.v"])
                self.replace_shift_input("image.v")
                self.assertEqual(read_run(self.args.after)["stages"][2]["status"], "PASS")
                self.assertIsNone(self.run_review()["outcome"])

    def test_independent_precursor_cannot_substitute_for_design_data(self):
        def configure(stages):
            target, shift = stages
            target.update(writes=["design.v"])
            stages.insert(1, dict(shift, id="library", needs=[], reads=["other.sv"], writes=["lib.v"]))
            shift.update(needs=[TARGET, "library"], reads=reads)

        for reads, expected in ((["lib.v"], None), (["lib.v", "design.v"], True)):
            with self.subTest(reads=reads):
                params = dict(configure=configure)
                self.fixture(before=params, after=params)
                result = self.run_review()
                self.assertEqual(result["results"], {"shift": "PASS"})
                self.assertIs(result["outcome"], expected, result)

    def test_recount_preserves_multiplicity_and_new_objects(self):
        self.fixture(before=dict(blocking=False), after=dict(paths=["/top/a", "/top/c"], blocking=False))
        result = self.run_review()
        self.assertEqual(result["diff"], dict(verdict=False, removed=sorted([event("/top/a"), event("/top/b")]),
                                               kept=[event("/top/a")], added=[event("/top/c")]))
        self.assertIs(result["outcome"], False)
        self.record["old"]["events"].pop(0)
        self.assertIsNone(self.run_review()["diff"]["verdict"])

    def test_cannot_approve_other_scope_or_missing_rules(self):
        self.fixture()
        original_review = deepcopy(self.expert)
        for change in (dict(level="reviewed"), dict(complete=False), dict(applies=None), dict(applies=False),
                       dict(rule="DRC-01"), dict(role="C3"), dict(mode="capture"), dict(domain="other"),
                       dict(stage="rtl.logic"), dict(source_kind="port"), dict(view="gate"),
                       dict(protocol="new"), dict(window="S,C")):
            with self.subTest(change):
                self.expert = deepcopy(original_review)
                self.expert["groups"][1].update(change)
                result = self.run_review()
                self.assertIsNone(result["outcome"])
                self.assertIsNone(result["diff"]["verdict"])
                self.assertTrue(result["gaps"])
        for change in (dict(instance="other"), dict(version="other"), dict(sources="b"*64),
                       dict(design="other"), dict(release="2026.2")):
            with self.subTest(change):
                self.expert = deepcopy(original_review)
                self.expert["subject"].update(change)
                self.assertIsNone(self.run_review()["outcome"])

    def test_whole_native_report_has_to_match_the_approved_clock_and_endpoints(self):
        self.fixture(rule="C3", before=dict(paths=["/top/a"] * 100 + ["/top/b"]))
        result = self.run_review()
        self.assertIs(result["outcome"], True)
        self.assertEqual(len(result["diff"]["removed"]), 101)
        for change in (dict(domain="other"), dict(candidates=["top/a"])):
            self.fixture()
            for group in self.expert["groups"]:
                group.update(change)
            with self.subTest(change):
                self.assertIsNone(self.run_review()["outcome"])

    def test_mismatched_original_record_or_scope_cannot_close(self):
        self.fixture()
        initial = deepcopy(self.record)
        for key, value in dict(instance="other", rule="C3", design="other", inputs="a"*64, release="2025.4",
                               round=2, view="gate", log_sha256="a"*64, mode="shift", run="r3", attempt=2,
                               object="/top/b", stage="other", line=9, occurrence=3).items():
            for side in ("old", "new"):
                with self.subTest(key=key, side=side):
                    self.record = deepcopy(initial)
                    self.record[side]["occurrence"][key] = value
                    self.assertIsNone(self.run_review()["outcome"])

    def test_raw_evidence_caps_pinned_claims(self):
        clean = original([])
        for raw in (clean.replace("check_design_rules", "unrelated"),
                    clean.replace("report_drc_rules C4 -verbose", "unrelated"),
                    clean.replace("0 clock", "1 clock"),
                    clean.replace("scan", "capture"), clean.replace("2026.1", "2026.2"),
                    clean.replace(END, "// Warning: Rule C4 violation occurs 1 time\n" + END),
                    clean.replace(END, "// hidden C4 detail (C4-1)\n" + END),
                    clean.replace(END, "// command: set_drc_handling C4 ignore\n" + END),
                    clean.replace(END, "// command: check_design_rules\n" + END),
                    clean.replace(END, "// command: set_drc_handling C4 warning\n" + END)):
            with self.subTest(raw=raw):
                self.fixture(after=dict(log=raw))
                self.assertIsNone(self.run_review()["outcome"])
        self.fixture(after=dict(paths=["/top/a"]))
        self.record["new"]["events"] = []
        self.assertIsNone(self.run_review()["outcome"])
        self.fixture()
        (self.args.before / "attempts" / TARGET / "1-t" / "case/top.sv").write_text("changed")
        self.assertIsNone(self.run_review()["outcome"])

    def test_complete_native_count_and_no_unaccounted_details(self):
        clean = original([])
        extra = "// Clock /clk failed rule C4 on input 2 of /top/a (1). (C4-1)\n"
        for log in (clean.replace("C4 fails", "C4 fails. There were 1 clock rule C4 fails"),
                    clean.replace("C4 fails", "C4 fails (unexpected suffix)"),
                    clean.replace("There were", "unrecognized: There were"),
                    clean.replace("C4 fails", "C4 fails. (C4-1)"),
                    clean + extra, extra + clean, clean.replace("// command: check_design_rules",
                                                              extra + "// command: check_design_rules")):
            with self.subTest(log=log):
                self.fixture(after=dict(log=log))
                self.assertEqual(read_run(self.args.after)["stages"][0]["status"], "PASS")
                self.assertIsNone(self.run_review()["outcome"])

    def test_require_unambiguous_native_rtl_view_and_release(self):
        old, new = original(["/top/a"]), original([])
        for context in ("", "set_context dft -no_rtl", "set_context dft",
                        "set_context dft -rtl -no_rtl", "set_context patterns -rtl",
                        "set_context dft -no_rtl\n// command: set_context dft -rtl"):
            with self.subTest(context=context):
                def edit(log):
                    return log.replace("set_context dft -rtl", context)
                self.fixture(before=dict(paths=["/top/a"], log=edit(old)), after=dict(log=edit(new)))
                self.assertIsNone(self.run_review()["outcome"])
        for banner in ("// Tessent Shell 2026.1\n// Tessent Shell 2025.4", "// Tessent Shell 2026.1 incompatible",
                       "// Tessent Shell 2026.1 Tessent Shell 2026.2", "prefix // Tessent Shell 2026.1"):
            with self.subTest(banner=banner):
                self.fixture(after=dict(log=new.replace("// Tessent Shell 2026.1", banner)))
                self.assertIsNone(self.run_review()["outcome"])
        self.fixture(before=dict(paths=["/top/a"], log=old.replace("-rtl", "-rtl -design_id rtl1")),
                     after=dict(log=new.replace("-rtl", "-rtl -design_id rtl1")))
        self.assertIs(self.run_review()["outcome"], True)

    def test_matching_extra_loads_cannot_establish_rtl_scope(self):
        for command in ("read_design top -design_id rtl1 -view ijtag_graybox", "read_design top",
                        "set_current_design other", "set_current_mode capture", "source unknown.tcl",
                        "set_current_design top -view other", "set_rule_severity C4 warning"):
            with self.subTest(command=command):
                def edit(paths):
                    return original(paths).replace("set_current_design top",
                                                   command + "\n// command: set_current_design top")
                self.fixture(before=dict(paths=["/top/a"], log=edit(["/top/a"])), after=dict(log=edit([])))
                result = self.run_review()
                self.assertIsNone(result["outcome"])
                self.assertIsNone(result["diff"]["verdict"])

    def test_setup_requires_explicit_design_and_mode_commands(self):
        for old, new in (("command: set_current_mode", "sub-command: set_current_mode"),
                         ("command: set_current_design", "sub-command: set_current_design"),
                         ("set_current_design top", "set_current_design top -view ijtag_graybox"),
                         ("set_current_mode scan", "set_current_mode scan -extra")):
            with self.subTest(new=new):
                paths = ["/top/a"]
                self.fixture(before=dict(paths=paths, log=original(paths).replace(old, new)),
                             after=dict(log=original([]).replace(old, new)))
                self.assertIsNone(self.run_review()["outcome"])

    def test_downstream_goal_must_match_its_own_stage_on_both_sides(self):
        def attach(plan):
            plan["stages"][1].update(configuration="pkg", context=dict(
                instance="child", definition="top", scan_mode="shift", atpg_mode="capture",
                fault_model="stuck", path="tap"))
            plan["goals"] = [dict(id="route", stage="shift", kind="custom", **scope)]

        scope = dict(instance="child", definition="top", scan_mode="shift", atpg_mode="capture",
                     fault_model="stuck", path="tap", configuration="pkg")
        self.fixture(before=dict(change=attach), after=dict(change=attach))
        self.assertIs(self.run_review()["outcome"], True)
        for key in scope:
            with self.subTest(key=key), patch.dict(scope, {key: "other"}):
                self.fixture(before=dict(change=attach), after=dict(change=attach))
                result = self.run_review()
                self.assertIsNone(result["outcome"])
                self.assertIsNone(result["diff"]["verdict"])

    def test_incomplete_or_conflicting_declared_recheck_scope_is_a_gap(self):
        def attach(plan):
            plan["stages"][1].update(context=declared)
            plan["goals"] = [dict(id="route", stage="shift", kind="custom", **goal)]

        for declared, goal in ((dict(mode="capture"), dict(scan_mode="shift")),
                               (dict(instance=""), dict(instance="")),
                               (dict(path=False), dict(path=False)),
                               (dict(instance="child"), dict(definition="other"))):
            with self.subTest(scope=declared, goal=goal):
                self.fixture(before=dict(change=attach), after=dict(change=attach))
                self.assertIsNone(self.run_review()["outcome"])

    def test_goal_scope_and_both_access_directions_are_frozen(self):
        def route(name):
            return {"forward": [name, "top"], "return": ["top", name]}

        def attach(plan, stage, delta):
            access = dict(schema=1, reachable=True, missing=[], visible=["top"], paths=[route("tap_left")])
            goal = dict(id="route", kind="custom", stage=stage, instance="top", scan_mode="scan",
                        configuration="pkg", path="tap_left", access=access)
            goal.update(delta)
            plan["goals"] = [goal]

        for change in (dict(instance="other"), dict(scan_mode="capture"),
                       dict(access=dict(schema=1, reachable=False, missing=["tap"], visible=[], paths=[]))):
            with self.subTest(conflict=change):
                both = dict(change=lambda plan: attach(plan, TARGET, change))
                self.fixture(before=both, after=both)
                self.assertIsNone(self.run_review()["outcome"])

        for stage in (TARGET, "shift"):
            old = dict(change=lambda plan: attach(plan, stage, {}))
            self.fixture(before=old, after=old)
            self.assertIs(self.run_review()["outcome"], True)
            for change in (dict(path="tap_right"), dict(instance="other"), dict(scan_mode="capture"),
                           dict(configuration="board"),
                           dict(access=dict(schema=1, reachable=True, missing=[], visible=["top"],
                                            paths=[dict(route("tap_left"), forward=["tap_right", "top"])])),
                           dict(access=dict(schema=1, reachable=True, missing=[], visible=["top"],
                                            paths=[{**route("tap_left"), "return": ["top", "tap_right"]}]))):
                with self.subTest(stage=stage, change=change):
                    self.fixture(before=old, after=dict(change=lambda plan: attach(plan, stage, change)))
                    self.assertIsNone(self.run_review()["outcome"])

    def test_identical_incomplete_access_records_do_not_establish_coverage(self):
        route = {"forward": ["tap", "top"], "return": ["top", "tap"]}
        access = dict(schema=1, reachable=True, missing=[], visible=["top"], paths=[route])

        def attach(plan):
            plan["goals"] = [dict(id="route", stage="shift", kind="custom", access=record)]

        records = [dict(access, schema=True), dict(access, schema=2), dict(access, reachable=1),
                   dict(access, visible="top"), dict(access, visible=[False]), dict(access, extra=True),
                   {k: v for k, v in access.items() if k != "visible"}]
        for paths in ([], "tap", [None], [{"return": ["top"]}], [{"forward": ["top"]}],
                      [dict(route, forward=[])], [route, {**route, "return": []}],
                      [dict(route, forward="tap")], [dict(route, forward=["tap", 1])],
                      [{**route, "return": [" "]}], [dict(route, extra="other")]):
            records.append(dict(access, paths=paths))
        for record in records:
            with self.subTest(record=record):
                self.fixture(before=dict(change=attach), after=dict(change=attach))
                result = self.run_review()
                self.assertIsNone(result["outcome"])
                self.assertIsNone(result["diff"]["verdict"])
                self.assertTrue(result["gaps"])

    def test_changed_original_commands_or_frozen_downstream_policy_are_not_comparable(self):
        raw = original([]).replace("// command: check_design_rules",
                                   "// command: set_rule_severity C4 warning\n// command: check_design_rules")
        self.fixture(after=dict(log=raw))
        self.assertIsNone(self.run_review()["outcome"])
        self.fixture(before=dict(change=lambda p: p["stages"][1]["checks"].update(fail_on_rules=["C3"])))
        self.assertIsNone(self.run_review()["outcome"])

    def test_coverage_and_waivers_on_either_side(self):
        self.fixture()
        original_record = deepcopy(self.record)
        for change in (dict(enabled=False), dict(started=False), dict(finished=False), dict(scope_ok=False),
                       dict(complete=False), dict(ignored=["C4"]), dict(waived=["C4"]), dict(unparsed=1),
                       dict(policy="weaker"), dict(comparable="other")):
            for side in ("old", "new"):
                with self.subTest(change=change, side=side):
                    self.record = deepcopy(original_record)
                    self.record[side].update(change)
                    self.assertIsNone(self.run_review()["outcome"])

    def test_actual_difference_and_scope_cannot_be_superseded(self):
        for change in (lambda p: p["stages"][0]["checks"].update(fail_on_rules=[]),
                       lambda p: p["stages"][0]["context"].update(instance="other"),
                       lambda p: p["stages"][0].update(task="patterns"),
                       lambda p: p["policy"]["tools"]["dofile"].update(sha256="4"*64),
                       lambda p: p["input_manifest"].update({"top.sv": "4"*64})):
            with self.subTest(change=change):
                self.fixture(after=dict(change=change))
                self.assertIsNone(self.run_review()["outcome"])
        self.fixture()
        for changes in ([], ["other.sv"], ["top.sv", "other.sv"]):
            self.record["changes"] = changes
            self.assertIsNone(self.run_review()["outcome"])
        self.fixture(after=dict(shift=(1,)))
        self.record.update(required=[], attempts={TARGET: 1})
        self.assertIsNot(self.run_review()["outcome"], True)

    def test_prediction_needs_same_observation_scope(self):
        self.fixture()
        sample = self.record["prediction"]
        for unknown in ("?", "X"):
            self.record["prediction"] = self.record["observed"] = dict(sample, value=unknown)
            self.assertIsNone(self.run_review()["outcome"])
        self.record["prediction"] = sample
        for field, value in dict(endpoint="/top/b", event="S", unit="ns").items():
            self.record["observed"] = dict(sample, **{field: value})
            self.assertIsNone(self.run_review()["outcome"])
        self.record["observed"] = dict(sample, value=0)
        refuted = self.run_review()
        self.assertIs(refuted["outcome"], False)
        self.assertEqual(refuted["counterexamples"]["observed"], self.record["observed"])
        self.record["prediction"] = self.record["observed"] = None
        self.assertIsNone(self.run_review()["outcome"])

    def test_original_scope_and_linked_case_cannot_be_substituted(self):
        self.fixture()
        stage = self.args.before / "attempts" / TARGET / "1-t"
        (stage / "manifest.json").unlink()
        result = self.run_review()
        self.assertIsNone(result["outcome"])
        self.assertIn("old.original", result["gaps"])
        self.fixture(after=dict(change=lambda p: p.update(debug_case_sha256="9"*64)))
        self.assertIsNone(self.run_review()["outcome"])
        self.fixture(after=dict(change=lambda p: p.update(project_id="different")))
        with self.assertRaises(ValueError):
            self.run_review()
        self.fixture()
        self.record["case_sha256"] = "1"*64
        with self.assertRaises(ValueError):
            self.run_review()

    def test_incomplete_snapshot_is_only_a_lead(self):
        self.fixture()
        tool = self.args.after / "attempts" / TARGET / "1-t"
        (tool / "receipt.json").unlink()
        result = self.run_review()
        self.assertIsNone(result["outcome"])
        self.assertIsNone(result["diff"]["verdict"])
        self.assertIn("new.original", result["gaps"])
        self.fixture()
        self.args.after = self.args.before
        self.record["new"] = deepcopy(self.record["old"])
        result = self.run_review()
        self.assertIsNone(result["outcome"])
        self.assertIn("independent", result["gaps"])

    def test_verified_downstream_decisions_still_need_the_reviewed_attempts_and_inputs(self):
        self.fixture()
        self.record.update(required=[], attempts={TARGET: 1})
        self.assertIsNone(self.run_review()["outcome"])
        self.fixture()
        self.replace_shift_input("top.sv")
        self.assertEqual(read_run(self.args.after)["stages"][1]["status"], "PASS")
        self.assertIsNone(self.run_review()["outcome"])

    def replace_shift_input(self, name):
        folder = self.args.after / "attempts/shift/1-t"
        manifest, publication = folder / "manifest.json", self.args.after / "published.json"
        (folder / "case" / name).write_text("different design")
        updated = load(manifest)["inputs"]
        updated[name] = digest(folder / "case" / name)
        new_stamp = save(manifest, dict(load(manifest), inputs=updated))
        record = load(publication)
        record["stages"][-1].update(inputs=updated, manifest_sha256=new_stamp)
        save(publication, record)

    def test_check_scope_cannot_hide_unknown_commands_or_other_modes(self):
        for line in ("// command: waive C4", "// command: set_current_mode capture"):
            with self.subTest(line):
                raw = original([]).replace(END, line + "\n// command: set_current_mode scan\n" + END)
                self.fixture(after=dict(log=raw))
                self.assertIsNone(self.run_review()["outcome"])

    def test_bad_pins_links_and_attempts(self):
        self.fixture()
        for name in ("comparison_sha256", "expert_sha256"):
            with self.subTest(name), patch.object(self.args, name, "0"*64), self.assertRaises(ValueError):
                review_case(self.args)
        for key, value in (("run_id", "r3"), ("plan_sha256", "0"*64), ("attempt", 2), ("log_sha256", "0"*64)):
            with self.subTest(key), patch.dict(self.record["new"], {key: value}), self.assertRaises(ValueError):
                self.run_review()
        self.pin()
        self.args.comparison.write_bytes(b" "*(2**20) + compact(self.record))
        self.args.comparison_sha256 = digest(self.args.comparison)
        with self.assertRaises(ValueError):
            review_case(self.args)
        self.pin()
        os.link(self.args.comparison, self.root / "second.json")
        with self.assertRaises(ValueError):
            review_case(self.args)
        (self.root / "second.json").unlink()
        case = load(self.args.case)
        Path(case["source"]["log"]).write_text("changed")
        with self.assertRaises(ValueError):
            review_case(self.args)

    def test_rejects_malformed_control_and_coverage(self):
        self.fixture()
        initial = deepcopy(self.record)
        for change in (dict(remaining=True), dict(remaining=-1), dict(authorized=1), dict(hypothesis=" "),
                       dict(required=[TARGET]), dict(required=["shift", "shift"]), dict(required=[[]]),
                       dict(attempts={"shift": True}), dict(previous=True), dict(changes="input")):
            with self.subTest(change), patch.dict(self.record, change), self.assertRaises(ValueError):
                self.run_review()
        for change in (dict(attempt=True), dict(comparable=" "), dict(enabled=1), dict(complete="true"),
                       dict(unparsed=False), dict(ignored=True), dict(events=[" "]), dict(events=[True]),
                       dict(scope_ok=1), dict(waived={}), dict(rule_window={})):
            with self.subTest(change), self.assertRaises(ValueError):
                self.record = deepcopy(initial)
                self.record["new"].update(change)
                self.run_review()
