"""Conservative Verilog source index. Never run a preprocessor or elaborate a design."""

import re

from dft_agent.core.errors import require
from dft_agent.flow.spec import NAME

_TOKEN = re.compile(
    r'//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*"|'
    r"\x60(?:timescale|default_nettype|resetall)\b[^\n]*|\s+|[a-zA-Z_][a-zA-Z_0-9$]*|[0-9]+|.",
    re.S,
)
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
_DIRECTION = ("input", "output", "inout", "ref")


def _tokens(text):
    line = 1
    for match in _TOKEN.finditer(text):
        token = match[0]
        pos = line
        line += token.count("\n")
        if token.startswith("/*"):
            require(token.endswith("*/"), "RTL 注释未闭合")
        elif token == '"':
            raise ValueError("unclosed string literal")
        elif token[0].isspace() or token.startswith(("//", '"')):
            continue
        elif token[0] == chr(96):
            require(len(token) > 1, "请先用现场流程展开 RTL 宏、条件编译和 include")
        else:
            require(token not in ('"', "\\"), "不支持转义名或未闭合字符串")
            yield token, pos


def _end(tokens, start, opening="(", closing=")"):
    require(start < len(tokens) and tokens[start] == opening, "无法解析 RTL 括号")
    depth = 0
    for index in range(start, len(tokens)):
        if tokens[index] == opening:
            depth += 1
        elif tokens[index] == closing:
            depth -= 1
            if not depth:
                return index + 1
    raise ValueError("unclosed group")


def _directions(tokens):
    # ANSI port declarations and the legacy "input a, b;" form. Skip ranges,
    # type parameters and initializers. Only the last identifier names a port.
    ports = {}
    direction = name = None
    i = 0
    initialized = False
    while i <= len(tokens):
        t = tokens[i] if i < len(tokens) else ","
        if t in _DIRECTION:
            direction, name = t, None
        elif t in (",", ";"):
            if name and direction:
                ports[name] = direction
            name, initialized = None, False
            if t == ";":
                direction = None
        elif t == "=":
            initialized = True
        elif t in ("[", "(", "{"):
            i = _end(tokens, i, t, {"[": "]", "(": ")", "{": "}"}[t])
            continue
        elif not initialized and _WORD.fullmatch(t):
            name = t
        i += 1
    return ports


def _definition(tokens):
    i = 1 if tokens and tokens[0] in ("automatic", "static") else 0
    require(i < len(tokens) and NAME.fullmatch(tokens[i]), "请核对 RTL 模块名称")
    name = tokens[i]
    i += 1
    if tokens[i : i + 1] == ["#"]:
        i = _end(tokens, i + 1)
    ports = {}
    declared = set()
    if tokens[i : i + 1] == ["("]:
        end = _end(tokens, i)
        header = tokens[i + 1 : end - 1]
        ports = _directions(header)
        if not ports:
            declared = {t for t in header if _WORD.fullmatch(t)}
        i = end
    require(tokens[i : i + 1] == [";"], "请核对 RTL 模块头部")
    instances = set()
    i += 1
    while i < len(tokens):
        t = tokens[i]
        if declared and t in _DIRECTION:
            end = tokens.index(";", i)
            ports.update({k: v for k, v in _directions(tokens[i:end]).items() if k in declared})
            i = end + 1
            continue
        if _WORD.fullmatch(t) and i + 2 < len(tokens):
            j = i + 1
            if tokens[j : j + 2] == ["#", "("]:
                j = _end(tokens, j + 1)
            if j < len(tokens) and _WORD.fullmatch(tokens[j]):
                j += 1
                while j < len(tokens) and tokens[j] == "[":
                    j = _end(tokens, j, "[", "]")
                if j < len(tokens) and tokens[j] == "(":
                    instances.add(t)
        i += 1
    require(declared <= ports.keys(), "无法确认非 ANSI 端口的方向")
    return name, ports, instances


def modules(text):
    """Yield simple declarations, their input ports and possible child module types."""
    current = None
    for i, (token, line) in enumerate(_tokens(text)):
        require(i < 1000000, "单份 RTL 超出自动盘点上限")
        if token in ("module", "macromodule"):
            require(current is None, "RTL 模块定义重叠")
            current = []
            edges = {}
            start = line
        elif token == "endmodule":
            require(current is not None, "RTL 模块头缺失")
            name, ports, children = _definition(current)
            yield name, start, ports, children, edges
            current = None
        elif current is not None:
            if (
                current
                and current[-1] in ("posedge", "negedge")
                and NAME.fullmatch(token)
                and len(edges) < 256
            ):
                edges.setdefault((token, current[-1]), line)
            current.append(token)
    require(current is None, "RTL 模块定义未闭合")
