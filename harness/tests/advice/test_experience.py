import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from dft_agent.advice import experience
from dft_agent.advice.experience import draft, publish
from dft_agent.advice.reference import scoped
from dft_agent.cli import main as agent



class Experience(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = self.root / "store"
        self.store.mkdir()
        self.scope = dict(schema=1, project_id="P", object="fir", assembly="none", release="2025.4")
        glitches = [dict(line=line, mode=mode, pin="/reset_mux/Y", port="reset", affected_elements=3)
                    for line, mode in [(4, "filter_internal"), (9, "filter_external")]]
        self.report = dict(
            tessent="2025.4", potential_glitches=glitches, log_status="NO_ERROR_DETECTED",
            rule_events=[dict(rule="C27", mode=g["mode"], line=g["line"]-2) for g in glitches])
        self.assertEqual(glitches, self.report["potential_glitches"])
        self.counts_only = [dict(g, schema=1, rule="C27") for g in glitches]
        loads = ["/masked/u%d" % i for i in range(3)]
        self.reports = [dict(g, driver="/masked/source/Q", loads=list(seq))
                        for g, seq in zip(self.counts_only, (loads, reversed(loads)))]
        self.item = draft(self.reports, self.scope)

    def approve(self, item, kind):
        return dict(schema=1, reviewer="curator", kind=kind, project_id="P",
                    item_sha256=experience.digest(item))

    def lookup(self, project, fixed=False):
        return scoped("C27", dict(self.scope, project_id=project, fixed=fixed), self.store)

    def test_c27_is_not_a_verified_fix(self):
        d = draft(self.reports, self.scope)
        assert (d["pin"], d["unique_loads"], d["fixed"]) == ("/reset_mux/Y", 3, False)
        assert draft(self.counts_only, self.scope)["unique_loads"] is None
        with self.assertRaises(PermissionError):
            publish(d, {}, self.store)
        assert self.lookup("P") == []
        publish(d, self.approve(d, "investigation"), self.store)
        assert len(self.lookup("P")) == 1
        assert self.lookup("Q") == []
        assert self.lookup("P", fixed=True) == []

    def test_identity(self):
        for change in [dict(driver="/other/source/Q"), dict(pin="/other/reset_mux/Y"),
                       dict(loads=["/other/u0"]+self.reports[1]["loads"][1:]),
                       dict(loads=self.reports[0]["loads"][:-1])]:
            self.assertIsNone(draft([self.reports[0], dict(self.reports[1], **change)],
                                    self.scope)["unique_loads"])

    def test_approval_and_integrity(self):
        item = dict(self.item, hypothesis="SECRET", failed_attempts=["SECRET"])
        approval = self.approve(item, "investigation")
        for change in [dict(reviewer=" "), dict(kind="fix"), dict(project_id="Q"),
                       dict(item_sha256="0"*64)]:
            with self.assertRaises(PermissionError):
                publish(item, dict(approval, **change), self.store)
        path = publish(item, approval, self.store)
        self.assertNotIn("SECRET", path.read_text())
        with self.assertRaises(FileExistsError):
            publish(item, approval, self.store)
        path.write_text(path.read_text().replace("curator", "attacker"))
        with self.assertRaises(PermissionError):
            self.lookup("P")

    def test_review_binds_procedure(self):
        changed = dict(self.item, verification="SECRET")
        for item in (changed, dict(self.item, fixed=True), dict(self.item, unique_loads=99)):
            with self.assertRaises(PermissionError):
                publish(item, self.approve(item, "investigation"), self.store)

    def test_reuse(self):
        path = publish(self.item, self.approve(self.item, "investigation"), self.store)
        target = dict(self.scope, project_id="Q")
        approval = dict(schema=1, kind="reuse", reviewer="curator", source=self.scope,
                        target=target, publication_sha256=path.stem)
        with self.assertRaises(PermissionError):
            experience.reuse(path.stem, dict(approval, source=target), self.store)
        experience.reuse(path.stem, approval, self.store)
        self.assertEqual(len(self.lookup("Q")), 1)
        self.assertEqual(scoped("C27", dict(target, release="2026.1"), self.store), [])
        self.assertFalse(self.lookup("R"))

    def test_no_catalog_bypass_or_links(self):
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps(dict(schema=1, entries=[dict(
            self.scope, origin="experience", visibility="project", source="x", reviewed=True, text="C27")])))
        self.assertEqual(scoped("C27", self.scope, catalog), [])
        alias = self.root / "alias"
        alias.symlink_to(self.store)
        with self.assertRaises(OSError):
            publish(self.item, self.approve(self.item, "investigation"), alias)
        (self.store / ("a"*64 + ".json")).symlink_to(catalog)
        with self.assertRaises(OSError):
            self.lookup("P")

    def cli(self, *args):
        return agent.run(agent.parser().parse_args(["experience", *map(str, args)]))

    def test_stage_recheck(self):
        first = dict(id="patterns", status="FAIL", attempt=1, tessent="2025.4", family="ATPG",
                     errors=["SECRET failure"], patch={"data": "SECRET"})
        last = dict(first, status="PASS", attempt=2, errors=[])
        run = dict(profile="P", stages=[last], attempts=[first, dict(first, id="chain"), last])
        scope = self.root / "scope"
        scope.write_text(json.dumps(self.scope))
        with patch("dft_agent.runs.history.read_run", return_value=run):
            item = self.cli("draft", "--scope", scope, "--run-dir", self.root, "--stage", "patterns")["item"]
        self.assertEqual(item["result"], "PASS")
        self.assertEqual([r["attempt"] for r in item["failed_attempts"]], [1])
        self.assertIn("SECRET failure", item["failed_attempts"][0]["errors"])
        self.assertFalse(item["fixed"])
        item["hypothesis"] = "SECRET cause"
        path = publish(item, self.approve(item, "investigation"), self.store)
        self.assertNotIn("SECRET", path.read_text())
        self.assertEqual(len(scoped("ATPG", self.scope, self.store)), 1)
        self.assertEqual(scoped("ATPG", dict(self.scope, fixed=True), self.store), [])
        self.assertFalse(self.lookup("P"))
        target = dict(self.scope, project_id="Q")
        approval = dict(schema=1, kind="reuse", reviewer="curator", source=self.scope,
                        target=target, publication_sha256=path.stem)
        experience.reuse(path.stem, approval, self.store)
        self.assertEqual(len(scoped("ATPG", target, self.store)), 1)
        with self.assertRaises(PermissionError):
            draft([dict(first, schema=1), dict(last, schema=1, id="foreign")], self.scope)

    def test_verified_history(self):
        from tests.runs import test_history
        fixture = test_history.History()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        save = test_history.save

        def project_plan(path, data):
            if path.name == "plan.json":
                data["project_id"] = "P"
            save(path, data)

        with patch("tests.runs.test_history.save", project_plan):
            fixture.publish(exits=(139, 0))
        scope = self.root / "scope"
        args = ("draft", "--scope", scope, "--run-dir", fixture.run_dir, "--stage", "sim")
        scope.write_text(json.dumps(self.scope))
        with self.assertRaises(PermissionError):
            self.cli(*args)
        scope.write_text(json.dumps(dict(self.scope, object="core")))
        item = self.cli(*args)["item"]
        self.assertEqual([row["status"] for row in item["evidence"]], ["FAIL", "PASS"])
        self.assertEqual(item["failed_attempts"][0]["exit"], 139)
        self.assertEqual(item["result"], "PASS")
        self.assertFalse(item["fixed"])

    def test_conflicting_source_or_rule(self):
        scope, report = self.root / "scope", self.root / "report"
        scope.write_text(json.dumps(self.scope))
        event = dict(rule="C3", mode="filter_internal", line=3)
        for changes in [dict(project_id="Q"), dict(design="other"), dict(stage_design="different"),
                        dict(scope=dict(self.scope, assembly="other")),
                        dict(attempt=1, owner=dict(attempt=2)),
                        dict(attempt=1, potential_glitches=[dict(self.counts_only[0], attempt=2)]),
                        dict(rule_events=self.report["rule_events"]+[event]),
                        dict(rule_events=self.report["rule_events"]+[dict(event, line=2)])]:
            report.write_text(json.dumps(dict(self.report, **changes)))
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.cli("draft", "--scope", scope, "--report", report)
        with self.assertRaises(PermissionError):
            draft([dict(self.report["potential_glitches"][0], schema=1)], self.scope)
        with self.assertRaises(PermissionError):
            draft([dict(r, attempt=i) for i, r in enumerate(self.reports, 1)], self.scope)

    def test_cli_and_export(self):
        def save(name, data):
            path = self.root / name
            path.write_text(json.dumps(data))
            return path

        scope = save("scope", self.scope)
        result = self.cli("draft", "--scope", scope, "--report", save("report", self.report))
        item = result["item"]
        self.assertIsNone(item["unique_loads"])
        with patch("dft_agent.runs.history.read_run", return_value=dict(profile="P", stages=[dict(self.report, id="fir")])):
            actual = self.cli("draft", "--scope", scope, "--run-dir", self.root, "--stage", "fir")
            self.assertEqual(actual["item"]["pin"], item["pin"])
        approval = self.approve(item, "investigation")
        self.assertEqual(result["item_sha256"], approval["item_sha256"])
        entry = self.cli("publish", "--store", self.store, "--item", save("item", item),
                         "--approval", save("approval", approval))
        target = self.root / "example.json"
        grant = dict(purpose="export", recipient=str(target), model="", fields=["method", "fixed"])
        config = dict(schema=1, project_id="P", version=1, expires_at=int(time.time())+600,
                      site=dict(experience=grant), project=dict(experience=grant))
        args = ("export", "--store", self.store, "--publication", entry["publication_sha256"],
                "--disclosure", save("rules", config), "--output", target)
        with self.assertRaises(PermissionError):
            self.cli(*args[:-1], self.root / "other.json")
        with self.assertRaises(PermissionError):
            self.cli(*args[:4], "../escape", *args[5:])
        preview = self.cli(*args)
        self.assertFalse(target.exists())
        grant["fields"] = ["method"]
        save("rules", config)
        with self.assertRaises(PermissionError):
            self.cli(*args, "--preview-sha256", preview["preview_sha256"])
        self.assertFalse(target.exists())
        self.cli(*args, "--preview-sha256", self.cli(*args)["preview_sha256"])
        with self.assertRaises(FileExistsError):
            self.cli(*args, "--preview-sha256", self.cli(*args)["preview_sha256"])
        self.assertEqual(set(json.loads(target.read_bytes())), {"method"})
        self.assertNotIn("reset_mux", target.read_text())
