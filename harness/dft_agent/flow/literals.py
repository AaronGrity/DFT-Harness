"""Read a small literal subset of SDC and Tessent setup. No Tcl evaluation or sourcing."""

import re
from decimal import Decimal

from dft_agent.flow.spec import NAME, relative

_PORT = r"[A-Za-z_][A-Za-z0-9_]{0,127}"
_PERIOD = r"[0-9]{1,12}(?:\.[0-9]{1,9})?"
_TIME = re.compile(r"set_units\s+-time\s+(?:1)?(ps|ns)")
_GET_PORT = re.compile(r"create_clock\s+(.+?)\s+\[\s*get_ports\s+(\{?" + _PORT + r"\}?)\s*\]")
_CLOCK = re.compile(r"add_clocks\s+(\{?" + _PORT + r"\}?)\s+-period\s+(" + _PERIOD + r")(ps|ns)")
_READ = re.compile(r"(read_verilog|read_cell_library)\s+(\{[^{}]+\}|\S+)(?:\s+-format\s+(sv2012))?")
_CONTEXT = re.compile(r"set_context\s+dft\s+-rtl(?:\s+-design_id\s+(\w+))?")


def _lines(text):
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            yield n, line


def _literal(word):
    if word.startswith("{") and word.endswith("}"):
        return word[1:-1]
    if "{" in word or "}" in word:
        raise ValueError("invalid word")
    return word


def _period(raw, unit):
    value = Decimal(raw) / (1000 if unit == "ps" else 1)
    if not 0 < value <= 10**9 or value != value.quantize(Decimal("0.000001")):
        raise ValueError("invalid period")
    return int(value) if value == int(value) else float(value)


def _create_clock(line):
    match = _GET_PORT.fullmatch(line)
    if match:
        words = match[1].split()
        if len(words) in (2, 4):
            options = dict(zip(words[::2], words[1::2]))
            if (
                len(options) * 2 == len(words)
                and set(options) <= {"-period", "-name"}
                and re.fullmatch(_PERIOD, options.get("-period", ""))
                and NAME.fullmatch(_literal(options.get("-name", "clock")))
            ):
                return _literal(match[2]), options["-period"]
    raise ValueError("unsupported clock")


def sdc(text, unit, clock, issue):
    """A unit may come from the operator or an earlier set_units in this file only."""
    used = False
    for n, line in _lines(text):
        match = _TIME.fullmatch(line)
        if match:
            if (unit and match[1] != unit) or used:
                issue("clock.unit_conflict", n)
            unit = match[1]
        elif line.startswith("create_clock"):
            used = True
            try:
                pin, raw = _create_clock(line)
                if not unit:
                    issue("clock.unit", n)
                else:
                    clock(pin, _period(raw, unit), n)
            except ValueError:
                issue("clock.syntax", n)
        elif line.split()[0] not in (
            "set_input_delay",
            "set_output_delay",
            "set_clock_uncertainty",
            "set_clock_latency",
            "set_false_path",
            "set_multicycle_path",
        ) or re.search(r"[;\\]|create_clock|create_generated_clock|set_units", line):
            issue("clock.syntax", n)


def recipe(text, fact, clock, issue):
    """Only mine complete, supported load scripts. No text is copied into generated Tcl."""
    for n, line in _lines(text):
        try:
            words = line.split()
            load = _READ.fullmatch(line)
            period = _CLOCK.fullmatch(line)
            context = _CONTEXT.fullmatch(line)
            if context:
                if context[1] not in (None, "rtl1"):
                    issue("recipe.design_id", n)
                fact("input", "rtl", n)
            elif load:
                path = relative(_literal(load[2]))
                if (
                    load[1] == "read_verilog"
                    and path.lower().endswith((".v", ".sv"))
                    and (not load[3] or path.lower().endswith(".sv"))
                ):
                    fact("rtl", path, n)
                elif load[1] == "read_cell_library" and not load[3] and path.lower().endswith(".tcelllib"):
                    fact("libraries", path, n)
                else:
                    issue("recipe.syntax", n)
            elif period:
                clock(_literal(period[1]), _period(period[2], period[3]), n)
            elif len(words) == 2 and words[0] == "set_current_design" and NAME.fullmatch(_literal(words[1])):
                fact("top", _literal(words[1]), n)
            elif (
                len(words) == 2 and words[0] == "set_design_level" and words[1] in ("chip", "physical_block")
            ):
                fact("level", words[1], n)
            elif line not in ("check_design_rules", "report_clocks", "exit"):
                issue("recipe.syntax", n)
        except ValueError:
            issue("recipe.syntax", n)
