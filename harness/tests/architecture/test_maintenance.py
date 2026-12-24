"""Verify the entry points a new maintainer sees in a clean checkout."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.architecture import ALLOWED

ROOT = Path(__file__).resolve().parents[3]
HARNESS = ROOT / "harness"


class Maintenance(unittest.TestCase):
    def test_public_knowledge_workflow_is_documented(self):
        for name in ("README.md", "README.zh-CN.md", "CONTRIBUTING.md", "harness/HOSTS.md", "harness/QUICKSTART.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(name=name):
                self.assertIn("knowledge", text.lower())
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("dft knowledge check", readme)
        self.assertIn("dft_lookup", readme)
        self.assertIn("knowledge_gap", readme)
        self.assertIn("docs/designs/2026-12-19-offline-dft-knowledge-pack-design.md", readme)
        self.assertIn("docs/plans/2026-12-19-offline-dft-knowledge-pack.md", readme)

    def test_mcp_first_workflow_is_documented(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        chinese = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
        for name, text in (("README.md", readme), ("README.zh-CN.md", chinese)):
            with self.subTest(document=name):
                self.assertIn("dft connect --example", text)
                self.assertIn(".mcp.json", text)
                self.assertIn("claude", text.lower())
                self.assertIn("codex", text.lower())
                self.assertIn("pi", text.lower())
        self.assertIn("MCP-first integration", readme)
        self.assertIn("首选 MCP 接入", chinese)

    def test_design_directory_workflow_precedes_the_optional_example(self):
        for name in ("README.md", "README.zh-CN.md", "harness/HOSTS.md"):
            with self.subTest(name=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertLess(text.index("dft setup codex --global"), text.index("connect --example"))
                for item in ("dft setup codex --project", "dft_project", "dft_lookup", "--remove",
                             "/mcp", "$tessent-dft-assistant"):
                    self.assertIn(item, text)

    def test_navigation_links_and_roles(self):
        docs = [*ROOT.glob("*.md"), *HARNESS.glob("*.md"), *(ROOT / "docs").rglob("*.md")]
        for doc in docs:
            text = doc.read_text(encoding="utf-8")
            for link, anchor in re.findall(r"\]\(([^)#]+)(?:#([^)]*))?\)", text):
                if link.startswith("https://"):
                    continue
                with self.subTest(doc=doc.name, link=link, anchor=anchor):
                    target = (doc.parent / link).resolve()
                    self.assertIn(ROOT, target.parents)
                    self.assertTrue(target.exists(), target)
                    lines = re.fullmatch(r"L(\d+)(?:-L(\d+))?", anchor)
                    if lines:
                        start, end = map(int, (lines[1], lines[2] or lines[1]))
                        self.assertTrue(1 <= start <= end <= len(target.read_bytes().splitlines()))
        overview = (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"\]\(harness/dft_agent/([a-z]+)/\)", overview)), set(ALLOWED))

    def test_docs_are_reachable_from_public_entry_points(self):
        """Keep unpublished notes and unused assets out of the documentation tree."""
        docs = ROOT / "docs"
        pending = list(ROOT.glob("*.md"))
        seen = set()
        while pending:
            page = pending.pop()
            if page in seen:
                continue
            seen.add(page)
            if page.suffix == ".md":
                for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
                    target = (page.parent / link).resolve()
                    if docs in target.parents:
                        pending.append(target)
        self.assertEqual({p for p in docs.rglob("*") if p.is_file()} - seen, set())

    def test_expert_coverage_is_reachable(self):
        src = (ROOT / "Makefile").read_text()
        self.assertIn("\ntest-expert:", src)
        self.assertIn("tests.advice.test_rule_evaluation", src)
        for rel in ("harness/FLOW.md", "harness/HOSTS.md"):
            self.assertIn("--expert-review", (ROOT / rel).read_text())

    def test_developer_targets(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertIn("tests.advice.test_knowledge_server", makefile.split("test-smoke:", 1)[1].split("\n\n")[0])
        for target in ("check", "test-architecture", "test-smoke", "test-codex", "test", "test-site",
                       "build-cli", "build-console"):
            self.assertIn("\n" + target + ":", makefile)
        if shutil.which("make"):
            proc = subprocess.run(
                [
                    "make",
                    "-n",
                    "check",
                    "test-architecture",
                    "test-smoke",
                    "test-codex",
                    "test",
                    "build-cli",
                    "build-console",
                    "test-site",
                    "OUT=/tmp/example.pyz",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for item in ("tools/architecture.py", "tests/architecture", "tests.architecture.codex_client",
                         "discover", "--cli-only"):
                self.assertIn(item, proc.stdout)

    @unittest.skipUnless(shutil.which("make"), "GNU make required")
    def test_site_replay_is_explicit_and_requires_an_absolute_directory(self):
        for value in ("", ".", "relative/path"):
            with self.subTest(value=value):
                proc = subprocess.run(
                    ["make", "test-site", "DFT_TEST_SITE=" + value],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("DFT_TEST_SITE", proc.stderr)
                self.assertNotIn("unittest discover", proc.stdout)

    @unittest.skipUnless(shutil.which("make"), "GNU make required")
    def test_site_plan_is_read_only_and_has_no_bundled_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            command = ["make", "test-site", "DFT_TEST_SITE=" + d, "PYTHON=" + sys.executable]
            missing = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=15)
            self.assertNotEqual(missing.returncode, 0)
            path = root / "dft.project.json"
            shutil.copyfile(HARNESS / "examples/tam.json", path)
            before = path.read_bytes()
            subprocess.run(command, cwd=ROOT, check=True, capture_output=True, timeout=15)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(root.iterdir()), [path])

    def test_three_help_entry_points_agree_outside_the_repository(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "dft.pyz"
            subprocess.run(
                [sys.executable, "-IB", HARNESS / "build.py", "--cli-only", "--out", app],
                check=True,
                cwd=d,
                capture_output=True,
                timeout=20,
            )
            outputs = []
            for cmd in (
                [ROOT / "dft"],
                [sys.executable, "-EsB", HARNESS / "agent.py"],
                [sys.executable, "-IB", app],
            ):
                p = subprocess.run(
                    [*cmd, "--help"],
                    env={**os.environ, "DFT_PYTHON": sys.executable},
                    cwd=d,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(p.stderr, b"")
                for command in (b"workbench", b"gui", b"flow", b"architect", b"mcp", b"doctor", b"connect"):
                    self.assertIn(command, p.stdout)
                outputs.append(p.stdout)
            self.assertEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0], outputs[2])
