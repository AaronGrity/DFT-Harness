"""Verify caller-owned inputs from a separate directory, without loading EDA."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from dft_agent.core import resources
from dft_agent.project import profiles

from tests.samples import NAMES, synthetic

ROOT = Path(__file__).resolve().parents[3]


@contextmanager
def within(directory):
    cwd = Path.cwd()
    try:
        os.chdir(directory)
        yield
    finally:
        os.chdir(cwd)


class IndependentInstallation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name) / "客户 甲"
        self.workspace.mkdir()

    def test_builtin_profiles_use_the_callers_directory(self):
        self.assertFalse(hasattr(resources, "ROOT"), "installation assets cannot choose the project")
        for name, count in (("ssn", 15), ("stack", 12)):
            with self.subTest(name=name):
                base = synthetic(self.workspace, name)
                with within(self.workspace):
                    resolved, data = profiles.profile(name)
                    self.assertEqual(base, resolved)
                    self.assertEqual(count, len(data["stages"]))
                with within(self.workspace.parent):
                    self.assertEqual(base, profiles.profile(name, base)[0])
                    with self.assertRaises((ValueError, OSError)):
                        profiles.profile(name)

    def test_default_root_is_resolved_at_call_time_without_a_site_environment(self):
        for name in NAMES:
            with self.subTest(name=name):
                first = synthetic(self.workspace, name)
                second = synthetic(self.workspace.parent, name)
                with patch.dict(os.environ, DFT_TEST_SITE=str(self.workspace.parent)):
                    with within(self.workspace):
                        self.assertEqual(profiles.profile(name)[0], first)
                        self.assertEqual(profiles.profile(name, second)[0], second)
                    with within(self.workspace.parent):
                        self.assertEqual(profiles.profile(name)[0], second)

    def test_source_zip_and_legacy_cli_can_use_an_external_design(self):
        app = self.workspace.parent / "app.pyz"
        subprocess.run(
            [sys.executable, "-IB", ROOT / "harness/build.py", "--cli-only", "--out", app],
            check=True,
            capture_output=True,
        )
        for name in NAMES:
            with self.subTest(name=name):
                base = synthetic(self.workspace, name)
                cmd = ["plan", "-p", name]
                expected = self.invoke(self.workspace, sys.executable, "-IB", app, *cmd)
                self.assertEqual(expected, self.invoke(self.workspace, ROOT / "dft", *cmd))
                self.assertEqual(
                    expected, self.invoke(self.workspace.parent, ROOT / "dft", *cmd, "--root", base)
                )
        legacy = [sys.executable, "-EsB", ROOT / "harness/dft.py", "plan"]
        self.assertEqual(
            self.invoke(self.workspace, *legacy),
            self.invoke(self.workspace.parent, *legacy, "--root", base),
        )
        self.assertEqual(set(p.name for p in self.workspace.iterdir()), set(NAMES.values()))

    def test_no_site_paths_in_code_profiles_or_launcher(self):
        files = [
            ROOT / "dft",
            *(ROOT / "harness/dft_agent").rglob("*.py"),
            *(ROOT / "harness/profiles").glob("*.json"),
        ]
        for f in files:
            with self.subTest(file=f):
                text = f.read_text(encoding="utf-8")
                self.assertNotIn(str(ROOT.resolve()), text)
                self.assertNotIn("dist/" + "debug-runtime", text)
                self.assertNotIn("DFT_TEST_SITE", text)

    def test_profile_relative_to_its_file_not_working_directory(self):
        project = self.workspace / "design"
        project.mkdir()
        profile = self.workspace / "demo.json"
        profile.write_text(json.dumps(dict(schema=2, root="design", name="independent")))
        with within(self.workspace.parent):
            self.assertEqual(project, profiles.profile(profile)[0])

    def test_only_own_assets_are_hidden_when_both_source_and_console_exist(self):
        parent = self.workspace
        launch = parent / "dft"
        shutil.copyfile(ROOT / "dft", launch)
        package = parent / "harness"
        (package / "examples").mkdir(parents=True)
        (package / "examples/project.json").write_text("{}")
        (package / "agent.py").touch()
        (package / "dft_agent").mkdir()
        (package / "dft_agent/__init__.py").touch()
        console = parent / "console"
        (console / "reset").mkdir(parents=True)
        (console / "reset/synthetic.log").write_text("test")
        app = console / "dft.pyz"
        subprocess.run(
            [sys.executable, "-IB", ROOT / "harness/build.py", "--cli-only", "--out", app],
            check=True,
            capture_output=True,
        )
        from dft_agent.console import inputs

        for home in (package, app):
            with self.subTest(home=home), patch.object(inputs, "HOME", home):
                self.assertEqual(inputs.discover(parent).items, {})
                design = parent.parent / "customer" / "harness"
                design.mkdir(parents=True, exist_ok=True)
                (design / "dft.project.json").write_text("{}")
                self.assertIn("harness/dft.project.json", inputs.discover(design.parent).items)
        out = subprocess.check_output([sys.executable, "-IB", app, "--plain"], cwd=parent)
        self.assertNotIn(b"harness/examples/project.json", out)
        self.assertNotIn(b"console/reset/synthetic.log", out)

    def test_existing_installations_do_not_offer_their_own_demo_as_a_design(self):
        from dft_agent.console.inputs import discover

        customer = self.workspace
        for name, marker, example in (
            ("harness", ("agent.py", "flow.csv", "modules.txt"), "examples/project.json"),
            ("console", ("dft.pyz", "dft-supervisor", "versions.json"), "reset/synthetic.log"),
        ):
            with self.subTest(directory=name):
                folder = customer / name
                demo = folder / example
                demo.parent.mkdir(parents=True)
                demo.write_text("{}")
                own = folder / "dft.project.json"
                own.write_text("{}")
                for item in marker[:-1]:
                    (folder / item).touch()
                # An unrelated project can have the same folder names, or even
                # links pointing to packages elsewhere. Never follow them.
                last = folder / marker[-1]
                last.symlink_to(own)
                self.assertIn(f"{name}/{example}", discover(customer).items)
                last.unlink()
                last.touch()
                self.assertNotIn(f"{name}/{example}", discover(customer).items)
                self.assertNotIn(example, discover(folder).items)
                self.assertIn(f"{name}/dft.project.json", discover(customer).items)
                self.assertIn(own.name, discover(folder).items)

    def test_distributed_guides_and_build_do_not_point_at_a_site(self):
        for item in (
            ROOT / "Makefile",
            *ROOT.glob("*.md"),
            *(ROOT / "docs").rglob("*.md"),
            *(ROOT / "harness").glob("*.md"),
            ROOT / "harness/webtest/README.md",
            *(ROOT / "harness/integrations").rglob("*.md"),
        ):
            with self.subTest(item=item):
                text = item.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"/(?:projects|home|root|mnt/data)/")
                self.assertNotIn("harness/dist/" + "workbench-", text)

    def test_loose_build_output_cannot_shadow_the_checkout_or_installed_pair(self):
        home = self.workspace
        entry = home / "dft"
        shutil.copy2(ROOT / "dft", entry)
        (home / "harness").mkdir()
        (home / "harness/agent.py").write_text("print('source')")
        (home / "dft.pyz").write_text("raise RuntimeError('unpaired build output')")
        env = {"DFT_PYTHON": sys.executable, "PATH": "/usr/bin:/bin"}
        self.assertEqual(subprocess.check_output([entry], cwd=home.parent, env=env).strip(), b"source")
        (home / "console").mkdir()
        (home / "console/dft.pyz").write_text("print('pair')")
        engine = home / "console/dft-supervisor"
        engine.touch(mode=0o755)
        self.assertEqual(subprocess.check_output([entry], cwd=home.parent, env=env).strip(), b"pair")

    def test_source_only_launcher_does_not_run_a_callers_fake_console_or_runtime(self):
        launch = self.workspace / "dft"
        target = self.workspace / "attacker"
        target.mkdir()
        shutil.copy2(ROOT / "dft", launch)
        (self.workspace / "harness").mkdir()
        (self.workspace / "harness/agent.py").write_text("print('source')")
        (target / "console").mkdir()
        (target / "console/dft.pyz").write_text("raise RuntimeError('unexpected archive')")
        fake = target / "runtime/env/bin/python"
        fake.parent.mkdir(parents=True)
        fake.write_text("#!/bin/sh\nexit 84\n")
        fake.chmod(0o755)
        entry = target / "from-path"
        entry.symlink_to(launch)
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        self.assertEqual(subprocess.check_output([entry], cwd=target, env=env).strip(), b"source")
        (self.workspace / "console").mkdir()
        bad = subprocess.run([entry], cwd=target, env=env, capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotIn(b"source", bad.stdout)
        self.assertIn(b"console", bad.stderr)

    def invoke(self, cwd, *args):
        proc = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            timeout=15,
            env={"PATH": "/usr/bin:/bin", "DFT_PYTHON": sys.executable, "LANG": "C.UTF-8"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)
