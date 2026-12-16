"""Strict SDF slice for explicitly mapped scan cells. No evaluation or default corner."""
import re
from fractions import Fraction

from dft_agent.wave.hdl import need

TOKEN = re.compile(r'\s+|//[^\n]*|/\*.*?\*/|[()]|"[^"\\]*"|[^\s()"]+', re.S)
CORNERS = ("min", "typ", "max")
UNITS = {"fs": Fraction(1, 1000), "ps": 1, "ns": 1000, "us": 1000000}
META = {"SDFVERSION", "DESIGN", "DATE", "VENDOR", "PROGRAM", "VERSION", "DIVIDER",
        "VOLTAGE", "PROCESS", "TEMPERATURE", "TIMESCALE"}


def tree(text):
    need(len(text) <= 8_000_000, "supply a smaller SDF slice")
    frames, offset = [[]], 0
    for i, m in enumerate(TOKEN.finditer(text)):
        need(i < 500_000 and offset == m.start(), "invalid or excessive SDF tokens")
        token, offset = m[0], m.end()
        if token.isspace() or token.startswith(("//", "/*")):
            continue
        if token == "(":
            need(len(frames) < 32, "SDF nesting")
            frames.append([])
        elif token == ")":
            need(len(frames) > 1, "unbalanced SDF")
            item = frames.pop()
            frames[-1].append(item)
        else:
            frames[-1].append(token.strip('"'))
    need(offset == len(text) and len(frames) == len(frames[0]) == 1 and
         frames[0][0][:1] == ["DELAYFILE"], "invalid DELAYFILE")
    return frames[0][0][1:]


def port(item):
    if isinstance(item, str):
        return None, item
    need(len(item) == 2 and item[0] in ("posedge", "negedge") and isinstance(item[1], str),
         "unsupported SDF edge or condition")
    return tuple(item)


def inputs(model):
    return {model[k] for k in ("ck", "d", "se", "si", "reset") if k in model}


def timing_check(model, item, number):
    kind = item[0]
    if kind == "WIDTH":
        need(len(item) == 3, "unsupported WIDTH")
        edge, pin = port(item[1])
        need(pin in (model["ck"], model.get("reset")) and edge, "unsupported WIDTH pin")
        return [dict(check=kind, pin=pin, transition=edge, limit_ps=number(item[2]))]
    split = {"SETUPHOLD": ("SETUP","HOLD"), "RECREM": ("RECOVERY","REMOVAL")}
    kinds = split.get(kind, (kind,))
    need(kind in (*split, "SETUP", "HOLD", "RECOVERY", "REMOVAL") and len(item) == 3+len(kinds),
         "unsupported SDF timing check")
    transition, pin = port(item[1])
    need(port(item[2]) == (model["edge"], model["ck"]), "SDF check clock mismatch")
    if kinds[0] in ("RECOVERY", "REMOVAL"):
        need(pin == model.get("reset"), "SDF reset mismatch")
    else:
        need(pin in inputs(model) - {model["ck"], model.get("reset")}, "SDF check input mismatch")
    return [dict(check=k, pin=pin, transition=transition, limit_ps=number(n))
            for k,n in zip(kinds, item[3:])]


def parse(text, design, corner, registers, models):
    need(corner in CORNERS, "select an explicit SDF corner")
    meta, cells = {}, []
    for row in tree(text):
        need(isinstance(row, list) and len(row) >= 2, "invalid SDF header")
        if row[0] == "CELL":
            cells.append(row[1:])
        else:
            need(row[0] in META and row[0] not in meta and all(isinstance(v, str) for v in row),
                 "unsupported or duplicate SDF header")
            meta[row[0]] = "".join(row[1:])
    divider = meta.get("DIVIDER", ".")
    unit = re.fullmatch(r"(1|10|100)(fs|ps|ns|us)", meta.get("TIMESCALE", ""))
    need(meta.get("DESIGN") == design and divider in ("/", ".") and unit, "SDF design, divider or time unit")
    scale = int(unit[1])*UNITS[unit[2]]

    def number(value):
        need(isinstance(value, list) and len(value) == 1 and isinstance(value[0], str), "SDF value format")
        parts = value[0].split(":")
        need(len(parts) in (1, 3) and all(re.fullmatch(r"\d{1,15}(?:\.\d{1,15})?", s)
                                         for s in parts), "missing or unsupported SDF value")
        v = Fraction(parts[0 if len(parts) == 1 else CORNERS.index(corner)])*scale
        need(v.denominator == 1, "sub-ps SDF value")
        return int(v)

    def pair(row):
        need(len(row) in (4,5), "unsupported SDF transition list")
        return number(row[3]), number(row[-1])

    def endpoint(value, output):
        instance, sep, name = value.rpartition(divider)
        path = "/"+instance.replace(divider, "/")
        need(sep and path in registers, "unmapped INTERCONNECT")
        model = models[registers[path]]
        need(name == model["q"] if output else name in {model["d"],model.get("si")},
             "unsupported INTERCONNECT endpoint")
        return path+"/"+name

    arcs, wires, checks = {}, {}, {}
    for cell in cells:
        need(len(cell) >= 3 and len(cell[0]) == 2 and cell[0][0] == "CELLTYPE"
             and cell[1][:1] == ["INSTANCE"] and len(cell[1]) <= 2, "SDF cell header")
        path = "/"+cell[1][1].replace(divider,"/") if len(cell[1]) == 2 else ""
        if path:
            need(path not in arcs and registers.get(path) == cell[0][1], "SDF instance/type mismatch")
            model = models[cell[0][1]]
            arcs[path], checks[path] = {}, []
        else:
            need(cell[0][1] == design, "SDF interconnect scope")
        for section in cell[2:]:
            if path and section[0] == "TIMINGCHECK":
                for check in section[1:]:
                    checks[path].extend(timing_check(model, check, number))
                continue
            need(len(section) == 2 and section[0] == "DELAY" and section[1][:1] == ["ABSOLUTE"],
                 "only SDF ABSOLUTE paths and supported checks are accepted")
            for row in section[1][1:]:
                if not path:
                    need(row[0] == "INTERCONNECT", "unsupported top SDF path")
                    dst = endpoint(row[2], False)
                    need(dst not in wires, "duplicate SDF interconnect")
                    wires[dst] = endpoint(row[1], True), pair(row)
                    continue
                when = None
                if row[0] == "COND":
                    need(len(row) == 3 and isinstance(row[1], str), "unsupported SDF condition")
                    pin = row[1].lstrip("!~")
                    need(pin in (model.get("se"), model.get("reset")) and len(row[1])-len(pin) <= 1,
                         "unsupported SDF condition pin")
                    when = (pin, "1" if pin == row[1] else "0")
                    row = row[2]
                need(row[0] == "IOPATH" and row[2] == model["q"], "SDF output mismatch")
                edge, src = port(row[1])
                need(src in (model["ck"], model.get("reset")), "SDF source mismatch")
                if edge:
                    expected = model["edge"] if src == model["ck"] else (
                        "posedge" if model["reset_active"] == "1" else "negedge")
                    need(edge == expected, "SDF edge mismatch")
                paths = arcs[path].setdefault(src, [])
                need(not paths or (len(paths) == 1 and when and paths[0][0]
                     and paths[0][0][0] == when[0] and paths[0][0] != when), "ambiguous SDF path")
                paths.append((when, pair(row)))
    need(set(arcs) == set(registers), "incomplete SDF slice")
    for k, paths in arcs.items():
        model = models[registers[k]]
        need(model["ck"] in paths and ("reset" not in model or model["reset"] in paths),
             "missing clock or reset SDF arc")
    return dict(corner=corner, arcs=arcs, wires=wires, checks=checks)
