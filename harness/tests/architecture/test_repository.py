"""Architectural rules exercised against the entire shipping Python package."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import architecture

HERE = Path(__file__).resolve().parents[2]


class Repository(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = architecture.scan(HERE / "dft_agent")

    def test_named_roles_and_acyclic_dependencies(self):
        self.assertEqual(architecture.check(self.graph), [])
        self.assertEqual(set(architecture.ALLOWED), set(self.graph.packages))

    def test_read_only_clients_do_not_reach_executors(self):
        for name in self.graph.imports:
            if name.split(".")[0] in {"mcp", "console", "inspection", "eda", "checks"}:
                with self.subTest(module=name):
                    self.assertIsNone(self.graph.path_to(name, {"cli", "advice.advisor", "owner.decision"}))
                    if not name.startswith("checks."):
                        self.assertIsNone(self.graph.path_to(name, {"checks.worker"}))
                    if name.startswith("mcp."):
                        self.assertIsNone(
                            self.graph.path_to(name, {"console", "eda", "flow.publish", "flow.binding"})
                        )

    def test_guard_runs_standalone_from_outside_the_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            p = subprocess.run(
                [sys.executable, "-IB", HERE / "tools/architecture.py", "--json"],
                cwd=temp,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("flow.planning", json.loads(p.stdout)["modules"])
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_read_only_cli_and_mcp_leave_optional_dependencies_unloaded(self):
        for command in (["doctor"], ["--plain"], ["review", "-p", "examples/flat.json"], ["mcp-example"]):
            with self.subTest(command=command):
                p = subprocess.run(
                    [
                        sys.executable,
                        "-EsB",
                        "-c",
                        """
from dft_agent.cli.main import main
import sys
assert main() == 0
if sys.argv[1] != "mcp-example":
    assert "dft_agent.mcp.tools" not in sys.modules
if sys.argv[1] != "--plain":
    assert "dft_agent.console.workspace" not in sys.modules
for module in sys.modules:
    assert not module.startswith(("tkinter", "pyslang", "pywellen", "curses", "http.client",
                                  "dft_agent.advice.advisor", "dft_agent.cli.supervise", "dft_agent.checks.worker")), module
""",
                        *command,
                    ],
                    cwd=HERE,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=20,
                )
                self.assertEqual(p.returncode, 0, p.stderr)

    def test_preview_does_not_pull_in_draft_publication_or_binding(self):
        blocked = {"flow.binding", "flow.publish", "flow.draft", "flow.staging", "audit.index"}
        for source in self.graph.imports:
            if source.split(".")[0] in {"mcp", "inspection", "console"} or source in {
                "flow.planning",
                "audit.jobs",
            }:
                with self.subTest(module=source):
                    self.assertIsNone(self.graph.path_to(source, blocked))

    def test_repository_rules_prevent_indirect_shortcuts(self):
        for origin, relay, dest in (
            ("mcp.tools", "advice.disclosure", "advice.advisor"),
            ("flow.planning", "flow.contracts", "flow.binding"),
            ("audit.jobs", "audit.metrics", "audit.index"),
            ("console.prompt", "console.facts", "flow.draft"),
        ):
            with self.subTest(origin=origin):
                graph = architecture.Graph(
                    imports={origin: {relay}, relay: {dest}, dest: set()},
                    lines={(origin, relay): 12, (relay, dest): 5},
                )
                self.assertIn(f"forbidden path {origin} -> {relay} -> {dest}", architecture.check(graph))

    def test_explain_an_import_path_and_distinguish_typos_from_isolation(self):
        def query(*argv):
            return subprocess.run(
                [sys.executable, "-IB", HERE / "tools/architecture.py", *argv],
                capture_output=True,
                text=True,
                timeout=20,
            )

        listing = query("--packages")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertEqual(len(listing.stdout.splitlines()), len(architecture.ALLOWED))
        path = query("--why", "mcp.stdio", "flow.planning")
        self.assertEqual(path.returncode, 0, path.stderr)
        self.assertRegex(path.stdout, r"mcp.stdio -> .+ -> flow.planning")
        blocked = query("--why", "mcp.stdio", "cli")
        self.assertEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("no import path", blocked.stdout)
        typo = query("--why", "mcp.stdio", "cli.missing")
        self.assertEqual(typo.returncode, 2)
        self.assertIn("unknown", typo.stderr)
