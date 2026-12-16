"""Shared scalar connectivity for operator-bound, self-contained HDL snapshots."""
import re
from collections import Counter, defaultdict
from hashlib import sha256

SIMPLE = {"nor", "or", "and", "nand", "xor", "xnor", "not", "buf"}


class Unknown(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Unknown(reason)


def components(path):
    """Keep escaped leaf names intact. Ambiguous separators are unsupported."""
    need(path.startswith("/") and not path.endswith("//"), "invalid hierarchy")
    parts = path.rstrip("/")[1:].split("/")
    need(1 <= len(parts) <= 64 and all(re.fullmatch(r"(?:[\w$]+|\\[^\s/]+\s+)", s)
                                     for s in parts), "unsupported hierarchy")
    return tuple(s.rstrip().removeprefix("\\") for s in parts)


def absolute(parts):
    return "/" + "/".join(parts)


def compile_netlist(args, case):
    import pyslang as p
    opt = p.ast.CompilationOptions()
    opt.topModules = {case["design"]}
    if "timescale" in case:
        opt.defaultTimeScale = p.TimeScale.fromString(case["timescale"])
    comp = p.ast.Compilation(p.Bag([opt]))
    files = [*args.library, args.netlist]
    hashes = [*case["library_sha256"], case["netlist_sha256"]]
    need(len(files) == len(hashes), "library count mismatch")
    for i, (path, expected) in enumerate(zip(files, hashes)):
        raw = path.read_bytes()
        need(sha256(raw).hexdigest() == expected, "HDL digest mismatch")
        text = raw.decode("utf-8")
        need("`include" not in text, "supply self-contained HDL")
        name = "netlist.v" if path == args.netlist else f"library-{i}.v"
        comp.addSyntaxTree(p.syntax.SyntaxTree.fromText(text, name=name))
    roots = comp.getRoot().topInstances
    diags = comp.getAllDiagnostics()
    errors = Counter(str(x.code) for x in diags if x.isError())
    if errors:
        raise Unknown("elaboration errors: " + ", ".join(sorted(errors)[:5]))
    need(len(roots) == 1 and roots[0].name == case["design"], "top mismatch")
    return comp, roots[0], len(diags)


class Connectivity:
    """Index the selected scopes, retaining explicit stops for unsupported drivers."""
    def __init__(self, comp, top, case):
        from pyslang import ast
        self.ast = ast
        self.comp = comp
        self.case = case
        self.scopes = {(): top}
        self.indices = {}

    def instance(self, path):
        if path not in self.scopes:
            member = self.instance(path[:-1]).body.find(path[-1])
            need(isinstance(member, self.ast.InstanceSymbol) and member.name == path[-1],
                 "instance not resolved by full path")
            self.scopes[path] = member
        return self.scopes[path]

    def net(self, expr):
        if isinstance(expr, self.ast.AssignmentExpression):
            expr = expr.left
        if isinstance(expr, self.ast.NamedValueExpression) and expr.type.bitWidth == 1:
            return expr.symbol.name

    def connection(self, path, name, direction):
        for c in self.instance(path).portConnections:
            if c.port.name == name:
                need(c.port.direction == direction, "port direction mismatch")
                need(c.expression is not None and c.port.type.bitWidth == 1, "missing or non-scalar pin")
                return c.expression
        raise Unknown("port missing")

    def pin(self, path, name, direction):
        value = self.net(self.connection(path, name, direction))
        need(value, "unsupported control connection")
        return value

    def index(self, scope):
        if scope in self.indices:
            return self.indices[scope]
        ast = self.ast
        outputs = defaultdict(list)

        def record(expr, member, pin):
            if expr is None:
                return
            name = self.net(expr)
            if name:
                outputs[name].append((member, pin))
            else:
                # Complex lvalues do not become a spurious second scalar path.
                def mark(e):
                    if isinstance(e, ast.NamedValueExpression):
                        outputs[e.symbol.name].append((None, None))
                expr.visit(mark)

        for item in self.instance(scope).body:
            if isinstance(item, ast.InstanceSymbol):
                for c in item.portConnections:
                    if c.port.direction != ast.ArgumentDirection.In:
                        record(c.expression, item if c.port.direction == ast.ArgumentDirection.Out
                               else None, c.port.name)
            elif isinstance(item, ast.PrimitiveInstanceSymbol):
                for expr in item.portConnections:
                    if item.primitiveType.name not in SIMPLE:
                        record(expr, None, None)
                    elif isinstance(expr, ast.AssignmentExpression):
                        record(expr, item, None)
            elif isinstance(item, ast.ContinuousAssignSymbol):
                record(getattr(item.assignment, "left", None), item, None)
            elif isinstance(item, ast.PortSymbol):
                if item.direction != ast.ArgumentDirection.Out and item.internalSymbol is not None:
                    outputs[item.internalSymbol.name].append((item, item.name))
            elif isinstance(item, (ast.NetSymbol, ast.VariableSymbol)):
                if item.initializer is not None:
                    outputs[item.name].append((None, None))
            elif type(item).__name__ not in ("TransparentMemberSymbol", "SpecifyBlockSymbol",
                                              "ParameterSymbol", "TypeAliasType", "GenvarSymbol"):
                raise Unknown("unsupported member in path scope")
        self.indices[scope] = outputs
        return outputs

    def driver(self, scope, net):
        found = self.index(scope).get(net, [])
        need(found, "unresolved driver")
        need(len(found) == 1, "multiple candidate drivers")
        item, pin = found[0]
        need(item is not None, "unsupported driver")
        return item, pin
