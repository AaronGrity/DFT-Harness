"""Verify native stage evidence and lineage using temporary records, with no tool launch."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from dft_agent.checks.evidence import COMMON
from dft_agent.checks.freeze import encode
from dft_agent.core.records import compact, load, sha
from dft_agent.core.resources import digest
from dft_agent.flow.planner import plan
from dft_agent.owner.collect import collect
from dft_agent.owner.delivery import evaluate
from dft_agent.runs.history import read_run


def save(path, value):
    path.write_bytes(compact(value))
    return digest(path)


def requirement(name, parents=(), inputs=()):
    return {
        "id": name,
        "stage": name,
        "kind": "run",
        "domain": "atpg",
        "owner": "DFT",
        "inputs": list(inputs),
        "depends": list(parents),
        "scope": {"object": "core"},
        "criteria": {},
    }


def draft(*requirements):
    baseline = {
        "project_id": "demo",
        "block": "core",
        "revision": "B1",
        "snapshot": "V1",
        "inputs": {},
        "requirements": list(requirements),
        "approvers": ["lead"],
        "targets": [],
    }
    return {"schema": 1, "origin": "field", "baseline": baseline, "records": []}


def append_record(bundle, name, source, parents=None):
    baseline = bundle["baseline"]
    req = next(r for r in baseline["requirements"] if r["id"] == name)
    rec = {
        "id": name + "-" + source["run_id"],
        "requirement": name,
        "scope": req["scope"],
        "baseline_sha256": sha(baseline),
        "upstream": parents or {},
        "source": source,
    }
    bundle["records"].append(rec)
    return sha(rec)


def frozen(root, run_id, *, split=False, trial=False, simulation=False, producer=False):
    """Encode an offline plan. The dummy tool declaration has no executable."""
    script = root / "run.do"
    script.write_text("set_current_design core\n", encoding="utf-8")
    config = {
        "schema": 1,
        "target": "core",
        "input_path": "old.dat",
        "mode_mapping": "old",
        "chain_count": 50,
    }
    save(root / "trial.json", config)
    a = {
        "id": "A",
        "needs": [],
        "tool": "tessent",
        "script": "run.do",
        "design": "core",
        "outputs": ["A.v"],
        "reads": [] if split else ["trial.json"],
    }
    if simulation:
        # Generated simulations can inherit modes without an explicit log gate.
        a.update(
            task="simulation",
            sims=1,
            fault_model="stuck_at",
            atpg_mode="int_stuck",
            scan_mode="internal",
            inherited_modes=["fault_model", "atpg_mode", "scan_mode"],
        )
    stages = [a]
    if split:
        stages.append(
            dict(a, id="B", needs=["A"], outputs=["B.v"], reads=["A.v" if producer else "trial.json"])
        )
    target = stages[-1]["id"]
    description = plan({"name": "demo", "stages": stages, "target": target}, {}, [])
    description.update(project="demo", root=str(root), target=target, run_id=run_id)
    basis = {
        "schema": 1,
        "root": str(root),
        "revision": "V1",
        "checker_sha256": sha("offline"),
        "scripts": {script.name: digest(script)},
    }
    if trial:
        basis["trial"] = {
            "template": "fix",
            "stage": "A",
            "file": "trial.json",
            "original": config,
            "chain_range": [40, 60],
        }
    declaration = {
        "schema": 1,
        "project_id": "demo",
        "host": "none",
        "stages": [s["id"] for s in stages],
        "tools": {"tessent": {}},
        "limits": {},
    }
    return json.loads(encode(description, basis, declaration))


def publish(
    root,
    name,
    *,
    split=False,
    trial=False,
    simulation=False,
    failed=False,
    producer=False,
    measured="transition",
    atpg="int_stuck",
    scan="internal",
):
    """Write minimal plan, publication, logs, manifests and attempt receipts."""
    directory = root / "runs" / name
    directory.mkdir(parents=True)
    obj = frozen(root, name, split=split, trial=trial, simulation=simulation, producer=producer)
    stamp = save(directory / "plan.json", obj)
    rows = []
    for stage in obj["stages"]:
        sid = stage["id"]
        if failed and sid == "B":
            # The supervisor never launches a dependent of a failed stage.
            rows.append(
                {
                    "id": sid,
                    "job_state": "blocked",
                    "status": "BLOCKED",
                    "reasons": ["cancelled, recovering or prerequisite not passed"],
                }
            )
            continue
        for number in [1, 2] if trial else [1]:
            error = failed or (trial and number == 1)
            common = {
                "schema": 1,
                "run_id": name,
                "plan_sha256": stamp,
                "stage_id": sid,
                "attempt": number,
                "token": "t",
            }
            attempt = directory / "attempts" / sid / f"{number}-t"
            case = attempt / "case"
            case.mkdir(parents=True)
            (case / "run.do").write_bytes((root / "run.do").read_bytes())
            inputs = {"run.do": digest(case / "run.do")}
            if "A.v" in stage["reads"]:
                (case / "A.v").write_bytes((directory / "attempts/A/1-t/case/A.v").read_bytes())
                inputs["A.v"] = digest(case / "A.v")
            if "trial.json" in stage["reads"]:
                before = load(root / "trial.json")
                after = dict(before, chain_count=60) if number == 2 else before
                inputs["trial.json"] = save(case / "trial.json", after)
            lines = ["// command: set_current_design core"]
            if error:
                lines.append("// Error: DFT_TEMPLATE chain_count")
            if simulation:
                lines.extend(
                    [
                        f"// command: set_current_mode {atpg}",
                        f"// command: import_scan_mode {scan}",
                        *([f"// command: set_fault_type {measured}"] if measured else []),
                        "FU (full) 100 100",
                        "test_coverage 98.00% 99.00%",
                        "unscheduled 0 queued 0 running 0 pass 1 fail 0",
                    ]
                )
            lines.append("// command: exit")
            log = attempt / "tool.log"
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            output = case / (sid + ".v")
            output.write_text("module core; endmodule\n", encoding="utf-8")
            receipt = dict(
                common,
                native_exit=0,
                signal=None,
                log_sha256=digest(log),
                finished_at=int(output.stat().st_mtime) + 1,
            )
            save(attempt / "receipt.json", receipt)
            upstream = {"A": rows[-1]["manifest_sha256"]} if sid == "B" else {}
            manifest = dict(
                common,
                started_ns=1,
                inputs=inputs,
                upstream=upstream,
                files={output.name: digest(output)},
            )
            manifest_hash = save(attempt / "manifest.json", manifest)
            row = dict(
                common,
                id=sid,
                job_state="finished",
                rule_version=1,
                receipt=receipt,
                inputs=inputs,
                upstream=upstream,
                manifest_sha256=manifest_hash,
                status="FAIL" if error else "PASS",
            )
            if number == 2:
                candidate = {
                    "template": "fix",
                    "stage_id": sid,
                    "run_id": name,
                    "field": "chain_count",
                    "value": 60,
                }
                row["patch"] = {
                    "parent": {k: rows[0][k] for k in COMMON},
                    "file": "trial.json",
                    "candidate": candidate,
                    "before": before,
                    "after": after,
                    "patch_sha256": sha(after),
                }
            rows.append(row)
    publication = {
        "schema": 1,
        "run_id": name,
        "plan_sha256": stamp,
        "job_state": "finished",
        "stages": rows,
    }
    source = {
        "kind": "native",
        "run_id": name,
        "plan_sha256": stamp,
        "published_sha256": save(directory / "published.json", publication),
    }
    bundle = draft(*(requirement(s["id"], s["needs"], s["reads"]) for s in obj["stages"]))
    base = bundle["baseline"]
    base.update(project_scope_sha256=obj["project_scope"]["sha256"], inputs=obj["input_manifest"])
    for req, s in zip(base["requirements"], obj["stages"]):
        req["stage_sha256"] = s["stage_sha256"]
    return directory, bundle, source


def close(bundle, item, downstream):
    old, new = item["attempts"]
    bundle.setdefault("closures", []).append(
        {
            "by": "DFT",
            "requirement": item["id"],
            "baseline_sha256": sha(bundle["baseline"]),
            "prior": old["attempt_sha256"],
            "replacement": new["attempt_sha256"],
            "cause": "old attempt failed or did not start",
            "action": "repeat and recheck",
            "downstream": downstream,
        }
    )


class NativeAttempts(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def items(self, bundle):
        report = evaluate(bundle, 100, base=self.root)
        self.assertEqual(report["core"]["state"], "UNCONFIRMED")
        return report["items"]

    def test_impact_requires_intact_native_evidence_on_both_sides(self):
        from tests.owner.test_owner_release import get

        directory, bundle, source = publish(self.root, "same-run")
        append_record(bundle, "A", source)
        path = self.root / "bundle.json"
        save(path, bundle)
        same = get("impact", "--before", path, "--after", path)
        self.assertEqual(same["recheck"], [])
        self.assertFalse(same["renew_receipts"])
        (directory / "attempts/A/1-t/tool.log").unlink()
        self.assertNotEqual(self.items(bundle)[0]["state"], "PASS")
        lost = get("impact", "--before", path, "--after", path)
        self.assertEqual(lost["unverified"], ["A"])
        self.assertTrue(lost["renew_receipts"])
        self.assertEqual(lost["review_reuse"], [])

    def test_another_stage_input_cannot_prove_this_stage_read_it(self):
        directory, bundle, source = publish(self.root, "separate", split=True)
        a, b = read_run(directory)["stages"]
        self.assertFalse(any(i.startswith("trial.json#") for i in a["evidence_ids"]))
        self.assertTrue(any(i.startswith("trial.json#") for i in b["evidence_ids"]))
        bundle["baseline"]["requirements"][0]["inputs"] = ["trial.json"]
        append_record(bundle, "A", source)
        self.assertNotEqual(
            self.items(bundle)[0]["state"],
            "PASS",
            "Only B read trial.json, but A passed this input requirement",
        )

    def test_trial_consuming_changed_input_cannot_prove_old_digest(self):
        directory, bundle, source = publish(self.root, "trial", trial=True)
        old, new = read_run(directory)["attempts"]
        self.assertEqual([old["status"], new["status"]], ["FAIL", "PASS"])
        expected = bundle["baseline"]["inputs"]["trial.json"]
        self.assertEqual(old["inputs"]["trial.json"], expected)
        self.assertNotEqual(new["inputs"]["trial.json"], expected)
        append_record(bundle, "A", source)
        first = self.items(bundle)[0]
        if len(first["attempts"]) == 2:
            close(bundle, first, [])
        self.assertNotEqual(
            self.items(bundle)[0]["state"], "PASS", "The retry consumed a different trial.json digest"
        )

    def test_inherited_fault_model_must_match_measured_coverage(self):
        directory, bundle, source = publish(self.root, "model", simulation=True)
        actual = read_run(directory)["stages"][0]
        self.assertEqual(actual["fault_model"], "transition")
        self.assertEqual(actual["coverage_pct"]["test_coverage"]["total"], 98)
        req = bundle["baseline"]["requirements"][0]
        req["scope"]["fault_model"] = "stuck_at"
        req["criteria"] = {"coverage": {"test_coverage.total": 90}, "simulations": 1}
        append_record(bundle, "A", source)
        self.assertNotEqual(
            self.items(bundle)[0]["state"],
            "PASS",
            "Transition coverage satisfied a stuck-at requirement",
        )

    def test_inherited_modes_cannot_contradict_measured_scope(self):
        for key, changed in [("scan_mode", {"scan": "external"}), ("atpg_mode", {"atpg": "ext_stuck"})]:
            with self.subTest(key=key):
                directory, bundle, source = publish(
                    self.root, key, simulation=True, measured="stuck_at", **changed
                )
                req = bundle["baseline"]["requirements"][0]
                req["scope"].update(atpg_mode="int_stuck", scan_mode="internal", fault_model="stuck_at")
                append_record(bundle, "A", source)
                self.assertEqual(read_run(directory)["stages"][0]["status"], "PASS")
                item = self.items(bundle)[0]
                self.assertEqual(item["state"], "FAIL")
                self.assertIn("scope." + key, item["attempts"][0]["failed"])

    def test_coverage_needs_matching_measured_model(self):
        for model, expected in [("stuck_at", "PASS"), (None, "INCOMPLETE")]:
            with self.subTest(model=model):
                _, bundle, source = publish(self.root, model or "absent", simulation=True, measured=model)
                req = bundle["baseline"]["requirements"][0]
                req["scope"]["fault_model"] = "stuck_at"
                req["criteria"] = dict(coverage={"test_coverage.total": 90}, simulations=1)
                append_record(bundle, "A", source)
                assessed = self.items(bundle)[0]
                self.assertEqual(assessed["state"], expected)
                self.assertEqual(assessed["attempts"][0]["raw_status"], "PASS")

    def test_correct_inputs_and_unmodified_parent(self):
        directory, bundle, source = publish(self.root, "matched", split=True)
        a = append_record(bundle, "A", source)
        append_record(bundle, "B", source, {"A": a})
        self.assertEqual([r["state"] for r in self.items(bundle)], ["PASS", "PASS"])
        b = read_run(directory)["stages"][1]
        self.assertEqual(b.get("inputs", {}).get("trial.json"), digest(self.root / "trial.json"))

    def test_input_pinned_to_generated_artifact(self):
        directory, bundle, source = publish(self.root, "produced", split=True, producer=True)
        a, b = read_run(directory)["stages"]
        self.assertEqual(b["status"], "PASS")
        bundle["baseline"]["inputs"]["A.v"] = a["artifacts"]["A.v"]
        ref = append_record(bundle, "A", source)
        append_record(bundle, "B", source, {"A": ref})
        self.assertEqual(self.items(bundle)[1]["state"], "PASS")

    def test_started_attempt_still_needs_the_consumed_parent(self):
        directory, bundle, source = publish(self.root, "started", split=True)
        pub = load(directory / "published.json")
        pub["stages"][1]["upstream"] = {}
        source["published_sha256"] = save(directory / "published.json", pub)
        ref = append_record(bundle, "A", source)
        append_record(bundle, "B", source, {"A": ref})
        child = self.items(bundle)[1]
        self.assertNotEqual(child["state"], "PASS")
        self.assertIn("different native upstream manifest", [r["reason"] for r in child["issues"]])

    def test_never_launched_blocker_can_close_after_verified_retry(self):
        first, bundle, _ = publish(self.root, "first", split=True, failed=True)
        second, _, _ = publish(self.root, "second", split=True)
        initial = self.root / "initial.json"
        save(initial, bundle)
        for directory in (first, second):
            output = self.root / (directory.name + ".json")
            collect(SimpleNamespace(bundle=initial, run_dir=directory, out=output))
            initial = output
        bundle = load(initial)
        a, b = self.items(bundle)
        self.assertEqual([r["raw_status"] for r in a["attempts"]], ["FAIL", "PASS"])
        self.assertEqual([r["raw_status"] for r in b["attempts"]], ["BLOCKED", "PASS"])
        self.assertNotEqual(b["state"], "PASS")
        self.assertNotIn("different native upstream manifest", [r["reason"] for r in b["issues"]])
        close(bundle, a, ["B"])
        close(bundle, b, [])
        a, b = self.items(bundle)
        self.assertTrue(a["attempts"][0]["closed"] and b["attempts"][0]["closed"])
        self.assertEqual([a["state"], b["state"]], ["PASS", "PASS"], b["issues"])
