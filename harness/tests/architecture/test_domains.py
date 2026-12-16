"""Keep the DFT algorithms independent of delivery, approval and client code."""

import unittest
from graphlib import TopologicalSorter
from pathlib import Path

from tools.architecture import scan


class Domains(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = scan(Path(__file__).resolve().parents[2] / "dft_agent")

    def test_foundations_do_not_read_through_workflows(self):
        self.assertEqual(self.graph.packages["core"], set())
        self.assertLessEqual(self.graph.packages["diagnostics"], {"core"})
        self.assertLessEqual(self.graph.packages["checks"], {"core", "diagnostics"})

    def test_clients_are_not_required_to_plan_or_verify(self):
        for name in ("project", "flow", "audit", "wave", "checks", "runs"):
            with self.subTest(package=name):
                self.assertFalse(self.graph.packages[name] & {"console", "cli", "mcp", "owner", "advice"})
                self.assertFalse([p for p in self.graph.problems if p.startswith(name + ".")], name)
                modules = {m: edges for m, edges in self.graph.imports.items() if m.startswith(name + ".")}
                TopologicalSorter(modules).prepare()

    def test_no_write_or_dispatch_module_in_plan_view(self):
        self.assertIn("flow.planning", self.graph.imports)
        self.assertIsNone(
            self.graph.path_to(
                "flow.planning",
                {
                    "cli",
                    "console",
                    "advice",
                    "flow.binding",
                    "flow.draft",
                    "flow.files",
                    "flow.publish",
                    "checks.freeze",
                    "checks.worker",
                },
            )
        )

    def test_read_only_job_audit_never_requires_index_publication(self):
        self.assertIsNone(self.graph.path_to("audit.jobs", {"audit.index", "flow.binding", "flow.publish"}))

    def test_importing_a_plan_does_not_load_a_client(self):
        import subprocess
        import sys

        p = subprocess.run(
            [
                sys.executable,
                "-EsB",
                "-c",
                """
import sys
from dft_agent.flow.planning import plan_view
from dft_agent.project.profiles import profile
plan = plan_view(*profile("examples/flat.json"))
assert plan["project"] == "flat"
for name in sys.modules:
    assert not name.startswith(("dft_agent.cli.", "dft_agent.console.", "dft_agent.mcp.",
                                "dft_agent.advice.", "tkinter", "curses", "pyslang")), name
""",
            ],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
