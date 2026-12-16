"""Deliberately broken toy packages exercise the checker without importing the product."""

import tempfile
import unittest
from pathlib import Path

from tools.architecture import scan, violations


class DependencyExamples(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name) / "dft_agent"
        self.root.mkdir()
        (self.root / "__init__.py").touch()
        self.allowed = {"core": set(), "flow": {"core"}, "cli": {"flow", "core"}}

    def put(self, name, code):
        package, stem = name.split(".")
        folder = self.root / package
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").touch()
        (folder / (stem + ".py")).write_text(code, encoding="utf-8")

    def check(self, forbidden=None):
        return "\n".join(violations(scan(self.root), self.allowed, forbidden or {}))

    def test_collect_qualified_edges_once_without_executing_code(self):
        self.put("core.file", "raise RuntimeError('never import in the checker')")
        self.put(
            "flow.plan",
            "from dft_agent.core import file as reader\n"
            "def plan():\n    from dft_agent.core.file import read",
        )
        self.put("cli.main", "import dft_agent.flow.plan as plan\nfrom typing import Optional")
        graph = scan(self.root)
        self.assertEqual(
            graph.imports, {"core.file": set(), "flow.plan": {"core.file"}, "cli.main": {"flow.plan"}}
        )
        self.assertEqual(self.check(), "")

    def test_delayed_import_and_alias_cannot_hide_file_cycle(self):
        self.put("core.one", "from dft_agent.core import two as util")
        self.put("core.two", "def later():\n    from dft_agent.core.one import read")
        errors = self.check()
        self.assertIn("module cycle", errors)
        self.assertIn("core.one", errors)
        self.assertIn("core.two", errors)

    def test_separate_files_can_form_a_package_cycle(self):
        self.put("flow.out", "import dft_agent.core.incoming")
        self.put("core.incoming", "")
        self.put("flow.inside", "")
        self.put("core.other", "if False:\n    import dft_agent.flow.inside")
        errors = self.check()
        self.assertIn("package cycle", errors)
        self.assertIn("core.other:2", errors)
        self.assertIn("flow.inside", errors)
        self.assertNotIn("module cycle", errors)

    def test_reject_hidden_or_unresolvable_edges(self):
        for source, why in [
            ("import agent", "undeclared import"),
            ("import tests.test_example", "undeclared import"),
            ("from dft_agent.core import vanished", "unknown module"),
            ("from dft_agent.core.vanished import value", "unknown module"),
            ("from dft_agent import core", "import a module"),
            ("from . import plan", "absolute import"),
            ("from dft_agent.core.file import *", "wildcard"),
            ("import sys\nsys.path.insert(0, '.')", "sys.path"),
            ("import sys as s\ns.modules['x'] = None", "sys.modules"),
            ("from importlib import import_module as load\nload(variable)", "dynamic import"),
            ("import importlib as il\nil.import_module('dft_agent.core.file')", "dynamic import"),
            ("__import__('dft_agent.core.file')", "dynamic import"),
        ]:
            with self.subTest(source=source):
                self.put("core.file", "")
                self.put("flow.plan", source)
                self.assertIn(why, self.check())

    def test_forbid_private_symbols_only_across_packages(self):
        self.put("core.files", "def _secret(): pass")
        self.put("core.local", "from dft_agent.core.files import _secret")
        self.assertEqual(self.check(), "")
        for statement in (
            "from dft_agent.core.files import _secret as read",
            "from dft_agent.core import files as data\ndata._secret()",
            "import dft_agent.core.files as data\nget = data._secret",
        ):
            self.put("flow.plan", statement)
            self.assertIn("private", self.check())

    def test_indirect_access_includes_the_whole_path(self):
        self.put("cli.main", "from dft_agent.flow import plan")
        self.put("flow.plan", "from dft_agent.core.file import read")
        self.put("core.file", "")
        self.assertIn("cli.main -> flow.plan -> core.file", self.check({"cli": {"core.file"}}))

    def test_require_a_named_role_and_inert_packages(self):
        self.put("misc.code", "")
        self.assertIn("unregistered package", self.check())
        self.put("core.__init__", "from dft_agent.cli import main")
        self.assertIn("initializer", self.check())

    def test_package_names_and_aliases_in_distinct_functions(self):
        self.put("core.file", "")
        self.put("flow.bad-name", "")
        self.put(
            "flow.plan",
            "def first():\n    import sys as env\n    return env.path\n"
            "def second():\n    import os as env\n    return env.getcwd()\n",
        )
        errors = self.check()
        self.assertIn("bad-name", errors)
        self.assertIn("sys.path", errors)

    def test_imports_in_alternate_branches_do_not_erase_earlier_bindings(self):
        self.put("core.files", "_secret = 2")
        for source, use, why in [
            ("import importlib as p", "p.import_module('dft_agent.cli.main')", "dynamic import"),
            ("from importlib import import_module as p", "p(target)", "dynamic import"),
            ("import sys as p", "p.path.append('.')", "sys.path"),
            ("import sys as p", "p.modules['x'] = None", "sys.modules"),
            ("from dft_agent.core import files as p", "return p._secret", "private access"),
        ]:
            with self.subTest(use=use):
                self.put(
                    "flow.plan",
                    f"def read():\n    if flag:\n        {source}\n        {use}\n"
                    "    else:\n        import os as p",
                )
                self.assertIn(why, self.check())

    def test_dynamic_loader_as_a_value_cannot_hide_calls(self):
        for code in (
            "import importlib\nload = importlib.import_module\nload('dft_agent.cli.main')",
            "from importlib import import_module as load\nrun(load, target)",
            "def f(loader=__import__): return loader(target)",
            "import importlib as lib\nalias = lib\nalias.import_module(target)",
        ):
            with self.subTest(code=code):
                self.put("core.one", code)
                self.assertIn("dynamic import", self.check())

    def test_module_aliases_across_assignments_preserve_the_source(self):
        self.put("core.files", "_secret = 2")
        for code, why in (
            ("import sys as host\nlocal = host\nlocal.path.append('x')", "sys.path"),
            ("import sys\nfirst = sys\nsecond = first\nsecond.modules.clear()", "sys.modules"),
            ("from dft_agent.core import files\nuse = files\nread = use._secret", "private access"),
        ):
            with self.subTest(code=code):
                self.put("flow.plan", code)
                self.assertIn(why, self.check())

    def test_only_a_direct_wave_reader_call_is_exempt(self):
        self.allowed["wave"] = set()
        header = "from importlib import import_module as probe\n"
        self.put("wave.reader", header + "probe('integrations.wave-mcp.c27')")
        self.put(
            "core.other",
            "import sys as mod\ndef read():\n    import os as mod\n    return mod.path.exists('x')",
        )
        self.assertEqual(self.check(), "")
        for expr in (
            "probe(name)",
            "probe('integrations.wave-mcp.c27', package=other)",
            "load = probe\nload('integrations.wave-mcp.c27')",
        ):
            with self.subTest(expr=expr):
                self.put("wave.reader", header + expr)
                self.assertIn("dynamic import", self.check())

    def test_decorators_defaults_and_method_bodies_use_their_enclosing_names(self):
        for code in (
            "def read(p=mod.path):\n    import os as mod\n    return p",
            "class C:\n    import os as mod\n    def read(self): return mod.path",
            "@register(mod.path)\ndef f():\n    import os as mod",
        ):
            with self.subTest(code=code):
                self.put("core.one", "import sys as mod\n" + code)
                self.assertIn("sys.path", self.check())
