"""Source and zipapp must expose the same Python package."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[2]
PACKAGE = HARNESS / "dft_agent"
KNOWLEDGE_REFERENCES = [
    "references/index.md", "references/tessent/commands.md", "references/tessent/versions.md",
    "references/tessent/shell-basics.md", "references/tessent/common-errors.md",
    "references/methodology/scan.md", "references/methodology/atpg.md", "references/methodology/occ.md",
    "references/methodology/edt.md", "references/methodology/mbist.md", "references/methodology/ijtag.md",
    "references/methodology/ssn.md", "references/methodology/multi-die.md",
    "references/debug/drc.md", "references/debug/waveform-x.md", "references/debug/first-miscompare.md",
    "references/debug/coverage.md", "references/debug/chain-debug.md", "references/debug/debug-playbooks.md",
    "references/handoff/block-delivery.md", "references/handoff/eco-recheck.md",
    "references/handoff/signoff-checklist.md",
]


class Layout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name) / "外部 project"
        self.cwd.mkdir()
        self.app = self.cwd / "dft.pyz"

    def build(self, root=HARNESS):
        return subprocess.run(
            [sys.executable, "-IB", root / "build.py", "--cli-only", "--out", self.app],
            cwd=self.cwd,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_only_entry_scripts_remain_flat(self):
        self.assertEqual(sorted(p.name for p in HARNESS.glob("*.py")), ["agent.py", "build.py", "dft.py"])
        for script in ("agent.py", "dft.py"):
            self.assertLess(len((HARNESS / script).read_text().splitlines()), 25)

    def test_explicit_package_matches_sources_and_zip(self):
        expected = {p.relative_to(HARNESS).as_posix() for p in PACKAGE.rglob("*.py")}
        self.assertIn("dft_agent/core/resources.py", expected)
        self.assertIn("dft_agent/cli/main.py", expected)
        self.assertIn("dft_agent/checks/worker.py", expected)
        self.assertEqual((HARNESS / "modules.txt").read_text().splitlines(), sorted(expected))
        proc = self.build()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with zipfile.ZipFile(self.app) as app:
            self.assertEqual(app.read("LICENSE"), (HARNESS.parent / "LICENSE").read_bytes())
            members = [s for s in app.namelist() if s.startswith("dft_agent/")]
            self.assertEqual(sorted(members), sorted(expected))
            self.assertFalse(any(s.startswith(("tests/", "tools/")) for s in app.namelist()))
            for name in members:
                self.assertEqual(app.read(name), (HARNESS / name).read_bytes())
        second = self.cwd / "replica"
        self.app.rename(second)
        self.app.with_suffix(".pyz.sha256").unlink()
        self.assertEqual(self.build().returncode, 0)
        self.assertEqual(second.read_bytes(), self.app.read_bytes())

    def test_reject_manifest_drift_before_creating_archive(self):
        root = self.cwd / "copy"
        shutil.copytree(PACKAGE, root / "dft_agent")
        for name in ("build.py", "modules.txt"):
            shutil.copyfile(HARNESS / name, root / name)
        (root / "dft_agent/core/site_input.py").write_text("raise RuntimeError('never load')")
        p = self.build(root)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("site_input.py", p.stderr)
        self.assertFalse(self.app.exists())

    def test_reject_unreviewed_examples_before_creating_archive(self):
        root = self.cwd / "copy"
        for folder in ("dft_agent", "profiles", "examples", "integrations/wave-mcp", "workbench", "skills"):
            shutil.copytree(HARNESS / folder, root / folder)
        for name in ("build.py", "modules.txt", "flow.csv", "examples.sha256"):
            shutil.copyfile(HARNESS / name, root / name)

        def rejected(message):
            result = self.build(root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
            self.assertFalse(self.app.exists())

        views = root / "workbench/projects.json"
        for key in ("archive", "origin", "facts"):
            scenes = json.loads((HARNESS / "workbench/projects.json").read_bytes())
            if key == "facts":
                scenes[0]["facts"][0]["origin"] = "native"
            else:
                scenes[0][key] = {} if key == "archive" else "native"
            views.write_text(json.dumps(scenes))
            rejected("workbench examples must be synthetic")
        shutil.copyfile(HARNESS / "workbench/projects.json", views)
        wave = root / "integrations/wave-mcp/reset/overlap.json"
        original = wave.read_bytes()
        wave.write_text("{}")
        rejected("expected a synthetic waveform")
        wave.write_bytes(original)
        raw = wave.with_suffix(".vcd")
        raw.write_bytes(raw.read_bytes() + b"\\n")
        rejected("examples.sha256")
        shutil.copyfile(HARNESS / raw.relative_to(root), raw)
        (root / "examples/unreviewed.csv").write_text("extra")
        rejected("examples.sha256")

    def test_isolated_launcher_from_foreign_working_directory(self):
        p = self.build()
        self.assertEqual(p.returncode, 0, p.stderr)
        for file in ("agent.py", "dft_agent.py"):
            (self.cwd / file).write_text("raise AssertionError('cwd leaked')")
        for app in ([HARNESS.parent / "dft"], [sys.executable, "-IB", self.app]):
            proc = subprocess.run(
                [*app, "plan", "-p", HARNESS / "examples/flat.json"],
                cwd=self.cwd,
                capture_output=True,
                env={**os.environ, "DFT_PYTHON": sys.executable, "PYTHONPATH": str(self.cwd)},
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["project"], "flat")
        p = subprocess.run(
            [sys.executable, "-IB", self.app, "--worker"],
            input=b"{}",
            cwd=self.cwd,
            capture_output=True,
            timeout=20,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b"invalid worker request", p.stderr)
        self.assertNotIn(b"ImportError", p.stderr)

    def test_reviewed_knowledge_references_are_explicitly_packaged(self):
        proc = self.build()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with zipfile.ZipFile(self.app) as app:
            for relative in KNOWLEDGE_REFERENCES:
                self.assertIn("skills/tessent-dft-assistant/" + relative, app.namelist())

    def test_unlisted_knowledge_reference_is_rejected(self):
        root = self.cwd / "copy"
        shutil.copytree(HARNESS, root)
        shutil.copyfile(HARNESS.parent / "LICENSE", self.cwd / "LICENSE")
        extra = root / "skills/tessent-dft-assistant/references/unlisted.md"
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_text("unlisted", encoding="utf-8")
        proc = self.build(root)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unlisted knowledge reference", proc.stderr)
        self.assertFalse(self.app.exists())
