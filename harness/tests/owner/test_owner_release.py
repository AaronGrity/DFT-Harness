"""Packaged and source workflows share exactly the same decision logic."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from dft_agent.core import resources

from tests import samples
from tests.owner.test_delivery import cli, digest
from tests.release.test_release import ENGINE, package
from tests.runs.test_supervision import BINARY, LocalPilot


def get(*args):
    result = cli(*args)
    if result.returncode:
        raise AssertionError((result.returncode, result.stderr))
    return json.loads(result.stdout)


class OwnerStartup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.work = self.base / "first"

    def test_demos(self):
        report = get("demo")
        self.assertEqual(report["passed"], 11)
        self.assertEqual(len(report["checks"]), 11)
        self.assertTrue(report["complete"])
        self.assertFalse(report["execution_authorized"] or report["signoff_granted"])
        findings = {r["id"]: r["observed"] for r in report["checks"]}
        self.assertEqual(findings["fir-coverage"]["decision"], "UNSPECIFIED")
        self.assertEqual(findings["fir-simulation"]["serial_scan"], 4)
        self.assertEqual(findings["c27"]["shared_load_count"], 3)
        self.assertEqual(findings["step-12"]["state"], "INCOMPLETE")
        self.assertEqual(findings["budget"]["shorter_chains"], "OVER_LIMIT")
        self.assertFalse(findings["partial"]["full_flow"])
        self.assertEqual(findings["two-runs"]["core"], "REVIEW")
        self.assertEqual(findings["retry"]["unresolved"], "HOLD")
        self.assertEqual(findings["waiver"]["expired"], "HOLD")
        self.assertEqual(len(findings["eco"]["recheck"]), 3)
        self.assertFalse(findings["urgent"]["dual_complete"])
        self.assertIn("11/11", cli("demo", "--format", "text").stdout.decode())
        self.assertEqual(get("demo"), report)

    def test_init_never_approves_or_overwrites(self):
        result = get("init", "--out", self.work, "--block", "unitA", "--snapshot", "V1")
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(self.work.stat().st_mode & 0o777, 0o700)
        bundle = self.work / "bundle.json"
        original = bundle.read_bytes()
        obj = json.loads(original)
        self.assertNotIn("confirmation", obj)
        self.assertEqual(obj["baseline"]["block"], "unitA")
        self.assertEqual(obj["baseline"]["snapshot"], "V1")
        self.assertEqual(get("review", "--bundle", bundle)["core"]["state"], "UNCONFIRMED")
        self.assertFalse({"pilot.json", "portfolio.json", "verification.json"} & set(result["files"]))
        self.assertEqual(json.loads((self.work / "disclosure.json").read_bytes())["expires_at"], 0)
        self.assertTrue(
            {"opinion.json", "budget.json", "resolution.json", "checklist.md"} <= set(result["files"])
        )
        self.assertIn("MBIST", (self.work / "checklist.md").read_text())
        self.assertNotEqual(cli("init", "--out", self.work).returncode, 0)
        self.assertEqual(original, bundle.read_bytes())

    def test_assembly_receiver_uses_normalized_configuration(self):
        project = json.loads((resources.HOME / "examples/hybrid.json").read_bytes())
        project["assembly"]["id"] = "pkg-A"
        project["paths"][0]["configuration"] = "pkg-A"
        project["observations"]["paths"]["loop"]["configuration"] = "pkg-A"
        source = self.base / "hybrid.json"
        source.write_text(json.dumps(project))
        get("init", "--project", source, "--out", self.work, "--block", "die")
        baseline = json.loads((self.work / "bundle.json").read_bytes())["baseline"]
        scope = json.loads((self.work / "scope.json").read_bytes())["project_scope"]
        self.assertEqual(scope["goals"][0]["configuration"], "pkg-A")
        self.assertEqual(baseline["targets"][0]["configuration"], "pkg-A")
        self.assertIn("pkg-A", [r["scope"].get("configuration") for r in baseline["requirements"]])

    def test_existing_profiles_do_not_drop_unselected_receivers(self):
        for name in ("tam", "flat", "chiplet", "hybrid"):
            output = self.base / name
            project = resources.HOME / "examples" / (name + ".json")
            result = get("init", "--project", project, "--out", output)
            bundle = json.loads((output / "bundle.json").read_bytes())
            scope = json.loads((output / "scope.json").read_bytes())
            self.assertEqual(bundle["origin"], "exercise")
            self.assertEqual(bundle["baseline"]["project_scope_sha256"], scope["project_scope"]["sha256"])
            self.assertEqual(
                len(scope["project_scope"]["goals"]), len(json.loads(project.read_bytes())["intent"]["goals"])
            )
            self.assertEqual(result["project_id"], name)
            self.assertEqual(
                get("review", "--bundle", output / "bundle.json")["core"]["state"], "UNCONFIRMED"
            )
            if name == "tam":
                self.assertIn("selection", str(scope["blockers"]))
                self.assertEqual(
                    {x["instance"] for x in bundle["baseline"]["targets"]}, {"top/FIR_1", "top/FIR_2"}
                )

    def test_existing_ssn_and_stack_are_usable(self):
        result = get("init", "--project", "ssn", "--root", samples.design(self, "ssn"), "--block", "filter_unit", "--out", self.work)
        self.assertEqual((result["selected_stages"], result["project_stages"]), (7, 15))
        targets = json.loads((self.work / "bundle.json").read_bytes())["baseline"]["targets"]
        self.assertEqual({x["instance"] for x in targets}, {"FIR_1", "FIR_2"})
        stack = get("init", "--project", "stack", "--root", samples.design(self, "stack"), "--out", self.base / "stack")
        self.assertEqual(stack["project_stages"], 12)
        self.assertNotEqual(
            cli(
                "init", "--project", "ssn", "--root", samples.design(self, "ssn"), "--block", "not_a_design", "--out", self.base / "typo"
            ).returncode,
            0,
        )
        self.assertFalse((self.base / "typo").exists())

    def test_error_messages_are_safe_and_actionable(self):
        response = cli("review", "--bundle", self.base / "private-personal-name")
        self.assertNotEqual(response.returncode, 0)
        self.assertNotIn("private-personal-name", response.stderr.decode())
        self.assertIn("file", json.loads(response.stderr)["error"])
        response = cli("init", "--root", self.base, "--out", self.work)
        self.assertIn("root requires", json.loads(response.stderr)["error"])

    def test_no_personnel_entry_points(self):
        help_text = cli("--help").stdout.decode()
        for word in ("coach", "assess", "pilot"):
            self.assertNotIn(word, help_text)
        self.assertNotIn("competency", get("review", "--bundle", resources.HOME / "examples/owner/rehearsal.json"))

    @unittest.skipUnless(ENGINE.exists(), "release engine required")
    def test_offline_manual_links(self):
        package(self.work)
        for manual in self.work.rglob("*.md"):
            for link in re.findall(r"\]\(([^)]+)\)", manual.read_text(encoding="utf-8")):
                if link.startswith(("http:", "https:", "#")):
                    continue
                with self.subTest(manual=manual.name, link=link):
                    target = (manual.parent / link.split("#")[0]).resolve()
                    self.assertIn(self.work.resolve(), target.parents)
                    self.assertTrue(target.exists(), target)

    @unittest.skipUnless(ENGINE.exists(), "release engine required")
    def test_offline_install(self):
        package(self.work)

        def installed(*args):
            p = subprocess.run(
                [sys.executable, "-I", "-B", "dft.pyz", *args],
                cwd=self.work,
                capture_output=True,
                timeout=15,
                env={"PATH": "/usr/bin:/bin"},
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout)

        self.assertEqual(installed("owner", "demo"), get("demo"))
        self.assertIn("candidates", installed("owner", "budget", "--plan", "examples/owner/budget.json"))
        self.assertIn("dft_delivery", (self.work / "skills/tessent-dft-assistant/SKILL.md").read_text())
        self.assertIn("owner init", (self.work / "OWNER.md").read_text())
        self.assertIn("dft_recommend", (self.work / "HOSTS.md").read_text())
        page = self.work / "workbench.html"
        self.assertTrue(page.is_file())
        other = self.base / "regenerated.html"
        generated = installed("workbench", "--out", other)
        self.assertEqual(generated["projects"], 6)
        self.assertEqual(page.read_bytes(), other.read_bytes())
        self.assertEqual(installed("recommend", "TAM", "-p", "examples/tam.json")["primary"], "access")
        connection = self.base / "example-host"
        tools = installed("connect", "--example", "--out", connection)
        self.assertIn("dft_recommend", tools["tools"])
        self.assertTrue((connection / ".codex/config.toml").is_file())
        self.assertTrue((connection / ".pi/mcp.json").is_file())
        self.assertTrue((connection / ".mcp.json").is_file())
        for name in (
            "pattern/clock.json",
            "pattern/good.vcd",
            "reset/synthetic.log",
            "xtrace/single.vcd",
            "requirements.txt",
            "PATTERN.md",
            "XTRACE.md",
            "DEBUG.md",
        ):
            self.assertTrue((self.work / name).is_file(), name)
        installed("owner", "init", "--out", self.base / "a", "--project", "examples/tam.json")
        self.assertTrue((self.base / "a" / "bundle.json").exists())
        with zipfile.ZipFile(self.work / "dft.pyz") as z:
            self.assertFalse(
                any(
                    name.startswith(("owner_cases", "owner_coach", "owner_trial", "owner_portfolio", "test_"))
                    for name in z.namelist()
                )
            )
        self.assertFalse(
            any(
                p.name
                in (
                    "owner-review.json",
                    "site-review.json",
                    "portfolio.json",
                    "mentor.json",
                    "trial-unscored.json",
                )
                for p in self.work.rglob("*")
            )
        )


@unittest.skipUnless(BINARY.exists(), "debug supervisor required")
class NativeImport(LocalPilot):
    def test_import_binds_all_native_attempts(self):
        frozen = self.freeze_plan([("scan", [], ":"), ("sim", ["scan"], ":")])
        self.approve(frozen)
        self.invoke("run", "--plan", frozen)
        work = self.control / "kit"
        init = self.invoke(
            "owner",
            "init",
            "--project",
            self.control / "project",
            "--block",
            "core",
            "--snapshot",
            "one",
            "--out",
            work,
        )
        self.assertEqual(init["selected_stages"], 2)
        obj = json.loads((work / "bundle.json").read_bytes())
        obj["baseline"]["requirements"] = [r for r in obj["baseline"]["requirements"] if r["kind"] == "run"]
        bundle = self.control / "pending.json"
        bundle.write_text(json.dumps(obj))
        out = self.control / "snapshot.json"
        args = ["owner", "collect", "--bundle", bundle, "--run-dir", self.run_dir, "--out", out]
        result = self.invoke(*args)
        self.assertEqual(result["added"], ["scan", "sim"])
        self.assertFalse(result["site_verified"])
        candidate = json.loads(out.read_bytes())
        parent, child = candidate["records"]
        self.assertEqual(child["upstream"], {"scan": digest(parent)})
        self.assertTrue(all(r["source"]["kind"] == "native" for r in candidate["records"]))
        report = self.invoke("owner", "review", "--bundle", out)
        self.assertEqual([i["state"] for i in report["items"]], ["PASS", "PASS"])
        self.assertEqual(report["core"]["state"], "UNCONFIRMED")
        self.invoke(*args, rc=1)
        self.assertEqual(json.loads(bundle.read_bytes()), obj)
        self.invoke(
            "owner",
            "collect",
            "--bundle",
            out,
            "--run-dir",
            self.run_dir,
            "--out",
            self.control / "repeat.json",
            rc=1,
        )
        self.assertFalse((self.control / "repeat.json").exists())
