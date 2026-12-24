"""Inspect DFT imports without loading the application, a model or an EDA tool."""

import argparse
import ast
import json
import keyword
import sys
from collections import ChainMap, deque
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

# An explicit inventory works on Python 3.9, including builds without Tk or curses.
STANDARD = set(
    """
argparse base64 bisect codecs collections contextlib contextvars copy csv ctypes curses
dataclasses decimal errno fcntl fractions functools graphlib gzip hashlib heapq hmac html http
importlib io json locale math os pathlib platform re secrets select shlex shutil signal
ssl stat subprocess sys tempfile termios time tkinter tomllib types typing unicodedata urllib
weakref zipfile zlib
""".split()
)


# Direct dependencies. Register a new package here only with a defined responsibility.
ALLOWED = {
    "core": set(),
    "diagnostics": {"core"},
    "checks": {"core", "diagnostics"},
    "wave": {"diagnostics"},
    "eda": {"core", "diagnostics"},
    "project": {"core", "diagnostics", "checks"},
    "flow": {"core", "checks", "project"},
    "audit": {"core", "checks", "diagnostics", "flow"},
    "runs": {"core", "diagnostics", "checks", "project"},
    "advice": {"core", "diagnostics", "project", "flow", "runs"},
    "owner": {"core", "diagnostics", "checks", "project", "flow", "runs", "advice"},
    "inspection": {"core", "diagnostics", "project", "flow", "audit", "runs", "owner"},
    "mcp": {"core", "diagnostics", "project", "flow", "runs", "wave", "advice", "inspection"},
    "console": {"core", "diagnostics", "project", "flow", "audit", "wave", "eda", "inspection"},
    "cli": {
        "core",
        "diagnostics",
        "checks",
        "wave",
        "eda",
        "project",
        "flow",
        "audit",
        "runs",
        "advice",
        "owner",
        "inspection",
        "mcp",
        "console",
    },
}

# Transitive exclusions also apply through otherwise permitted packages.
NO_AUTHORING = {"flow.binding", "flow.publish", "flow.draft", "flow.staging", "audit.index"}
READ_ONLY = NO_AUTHORING | {"checks.worker", "cli", "owner.decision", "advice.advisor", "eda.bridge"}
FORBIDDEN = {
    "flow.planning": NO_AUTHORING | {"flow.files", "checks.freeze", "checks.worker"},
    "audit.jobs": NO_AUTHORING | {"checks.worker"},
    "checks": {"cli", "owner.decision", "advice.advisor"},
    "owner.delivery": READ_ONLY,
    "inspection": READ_ONLY,
    "console": READ_ONLY,
    "mcp": READ_ONLY | {"console", "eda"},
    "eda": {"cli", "owner.decision", "advice.advisor", "checks.worker"},
}


@dataclass
class Graph:
    imports: dict = field(default_factory=dict)
    lines: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)

    @property
    def packages(self):
        result = {}
        for source, edges in self.imports.items():
            package = source.split(".")[0]
            result.setdefault(package, set()).update(
                name.split(".")[0] for name in edges if name.split(".")[0] != package
            )
        return result

    def path_to(self, source, destinations):
        """Find one shortest import chain, allowing either module or package targets."""
        todo = deque([(source,)])
        seen = {source}
        while todo:
            path = todo.popleft()
            for target in sorted(self.imports[path[-1]] - seen):
                if target in destinations or target.split(".")[0] in destinations:
                    return path + (target,)
                todo.append(path + (target,))
                seen.add(target)


def _scoped_nodes(node, aliases, parent=None, class_outer=None):
    """Collect uses with their lexical namespace, including imports in branches."""
    if isinstance(
        node,
        (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.Attribute, ast.Name),
    ):
        yield node, aliases, parent

    definition = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    if definition:
        # Methods close over the enclosing function or module, not their class.
        outer = aliases if class_outer is None else class_outer
        body = outer.new_child()
    for child in ast.iter_child_nodes(node):
        if definition and isinstance(child, ast.stmt):
            yield from _scoped_nodes(child, body, node, outer if isinstance(node, ast.ClassDef) else None)
        else:
            # Decorators and default arguments run outside the new body.
            yield from _scoped_nodes(child, aliases, node, class_outer)


def _qualified(expr, aliases):
    if isinstance(expr, ast.Name):
        return aliases.get(expr.id, (expr.id,))
    if isinstance(expr, ast.Attribute):
        return {f"{base}.{expr.attr}" for base in _qualified(expr.value, aliases)}
    return ()


def _bind(aliases, key, name):
    # Branches may bind the same name to different modules. Accumulate locally
    # without mutating a set belonging to an enclosing function.
    names = aliases.maps[0].setdefault(key, set())
    if name in names:
        return False
    names.add(name)
    return True


def _module_assignments(nodes, modules):
    """Follow simple module aliases to a fixed point over a finite set of names."""
    assignments = []
    for node, aliases, _ in nodes:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
            targets = [node.target]
        else:
            continue
        if isinstance(node.value, (ast.Name, ast.Attribute)):
            assignments.extend((t.id, node.value, aliases) for t in targets if isinstance(t, ast.Name))

    changed = True
    while changed:
        changed = False
        for key, value, aliases in assignments:
            for name in _qualified(value, aliases):
                if name in modules and _bind(aliases, key, name):
                    changed = True


def _wave_reader(node, parent):
    # The standalone Wave-MCP reader's directory contains a hyphen.
    return (
        isinstance(parent, ast.Call)
        and parent.func is node
        and len(parent.args) == 1
        and not parent.keywords
        and isinstance(parent.args[0], ast.Constant)
        and parent.args[0].value == "integrations.wave-mcp.c27"
    )


def _check_module(graph, source, tree):
    package = source.split(".")[0]
    nodes = list(_scoped_nodes(tree, ChainMap()))

    def problem(node, message):
        graph.problems.append(f"{source}:{node.lineno} {message}")

    def edge(node, name):
        if name not in graph.imports:
            message = "import a module" if "." not in name else "unknown module"
            problem(node, f"{message} {name}")
            return
        graph.imports[source].add(name)
        graph.lines.setdefault((source, name), node.lineno)

    def external(node, name):
        dependency = name.split(".")[0]
        if dependency not in STANDARD and not (dependency == "pyslang" and package == "wave"):
            problem(node, f"undeclared import {name}")

    for node, aliases, _ in nodes:
        if isinstance(node, ast.Import):
            for item in node.names:
                name = item.name
                root = name.split(".")[0]
                _bind(aliases, item.asname or root, name if item.asname else root)
                if root == "dft_agent":
                    edge(node, name.partition(".")[2])
                else:
                    external(node, name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                problem(node, "use an absolute import")
                continue
            origin = node.module
            local = origin.split(".")[0] == "dft_agent"
            if not local:
                external(node, origin)
            for item in node.names:
                full_name = origin + "." + item.name
                _bind(aliases, item.asname or item.name, full_name)
                if item.name == "*":
                    problem(node, "no wildcard imports")
                elif not local:
                    if full_name in {"sys.path", "sys.modules"}:
                        problem(node, f"do not modify {origin}.{item.name}")
                elif origin.count(".") < 2:
                    edge(node, (origin + "." + item.name).partition(".")[2])
                else:
                    name = origin.partition(".")[2]
                    edge(node, name)
                    if name.split(".")[0] != package and item.name.startswith("_"):
                        problem(node, f"private import {name}.{item.name}")

    modules = {"sys", "importlib", "dft_agent"} | {f"dft_agent.{name}" for name in graph.imports}
    _module_assignments(nodes, modules)
    for node, aliases, parent in nodes:
        if not isinstance(node, (ast.Attribute, ast.Name)):
            continue
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            continue
        for name in _qualified(node, aliases):
            if name in {"sys.path", "sys.modules"}:
                problem(node, f"do not modify {name}")
            if name in {"__import__", "importlib.import_module"}:
                # Reject taking the loader as a value, not just calling it here.
                if not (
                    package == "wave" and name == "importlib.import_module" and _wave_reader(node, parent)
                ):
                    problem(node, "dynamic import outside the optional wave reader")
            if (
                isinstance(node, ast.Attribute)
                and name.startswith("dft_agent.")
                and node.attr.startswith("_")
            ):
                owner = name.removeprefix("dft_agent.").rsplit(".", 1)[0]
                if owner in graph.imports and owner.split(".")[0] != package:
                    problem(node, f"private access {owner}.{node.attr}")


def scan(root: Path) -> Graph:
    """A module is always dft_agent.<package>.<name>. Include imports inside functions."""
    graph = Graph()
    trees = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if any(not part.isidentifier() or keyword.iskeyword(part) for part in rel.with_suffix("").parts):
            graph.problems.append(f"{rel} invalid Python module name")
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 9))
        except SyntaxError as exc:
            graph.problems.append(f"{rel}:{exc.lineno} {exc.msg}")
            continue
        if path.name == "__init__.py":
            if tree.body and not (len(tree.body) == 1 and ast.get_docstring(tree) is not None):
                graph.problems.append(f"{rel} package initializer may contain only a docstring")
            continue
        if len(rel.parts) != 2 or not (path.parent / "__init__.py").is_file():
            graph.problems.append(f"{rel} expected a module in a named package")
            continue
        name = ".".join(rel.with_suffix("").parts)
        graph.imports[name] = set()
        trees[name] = tree
    if not trees or not (root / "__init__.py").is_file():
        graph.problems.append("missing or empty dft_agent package")
    for name, tree in trees.items():
        _check_module(graph, name, tree)
    return graph


def violations(graph: Graph, allowed: dict, forbidden: dict) -> list:
    errors = list(graph.problems)
    for source, edges in graph.imports.items():
        package = source.split(".")[0]
        if package not in allowed:
            errors.append(f"{source} unregistered package {package}")
            continue
        for target in sorted(edges):
            other = target.split(".")[0]
            if other != package and other not in allowed[package]:
                errors.append(f"{source}:{graph.lines[source, target]} forbidden dependency on {target}")
        blocked = forbidden.get(package, set()) | forbidden.get(source, set())
        if blocked:
            path = graph.path_to(source, blocked)
            if path:
                errors.append("forbidden path " + " -> ".join(path))
    for kind, edges in (("module", graph.imports), ("package", graph.packages)):
        try:
            TopologicalSorter({k: sorted(v) for k, v in edges.items()}).prepare()
        except CycleError as exc:
            errors.append(kind + " cycle " + " -> ".join(reversed(exc.args[1])))
    return sorted(set(errors))


def check(graph: Graph) -> list:
    return violations(graph, ALLOWED, FORBIDDEN)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--packages", action="store_true", help="list each package and its direct dependencies"
    )
    mode.add_argument(
        "--why",
        metavar=("MODULE", "TARGET"),
        nargs=2,
        help="show a shortest static import path to a module or package",
    )
    mode.add_argument("--json", action="store_true", help="emit direct module and package edges")
    args = parser.parse_args()
    graph = scan(Path(__file__).resolve().parents[1] / "dft_agent")
    errors = check(graph)
    if args.json:
        print(
            json.dumps(
                {"modules": graph.imports, "packages": graph.packages, "errors": errors},
                default=sorted,
                sort_keys=True,
                indent=2,
            )
        )
    elif args.packages:
        for name, direct in sorted(graph.packages.items()):
            print(f"{name:12} -> {' '.join(sorted(direct)) or '-'}")
    elif args.why:
        source, target = args.why
        if source not in graph.imports:
            parser.error(f"unknown source module {source}")
        if target not in graph.imports and target not in graph.packages:
            parser.error(f"unknown target {target}")
        if source == target or source.split(".")[0] == target:
            path = (source,)
        else:
            path = graph.path_to(source, {target})
        print(" -> ".join(path) if path else f"no import path from {source} to {target}")
    elif not errors:
        edges = sum(map(len, graph.imports.values()))
        print(f"OK  {len(graph.packages)} packages, {len(graph.imports)} modules, {edges} direct imports")
    if errors and not args.json:
        print(*errors, sep="\n", file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
