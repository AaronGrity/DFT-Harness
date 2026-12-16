"""Read bounded Tessent class counts without retaining tied cells or design paths."""

import re

COVERAGE_LABELS = (("test_coverage", "TC"), ("fault_coverage", "FC"))
INVALID_COVERAGE = "有百分比超出 0–100% 范围，已略去，请核对原报告"


def coverage_cells(log, metrics, scope=None):
    """Select comparable cells, evidence keys and warnings without changing the raw audit."""
    cells, evidence, warnings = {}, set(), []
    columns = (scope,) if scope else ("total", "relevant")
    # Some reports omit FU. Only an explicit zero makes that column unusable.
    empty = [col for col in columns if log.get("faults", {}).get(col) == 0]
    if empty:
        evidence.add("faults")
        warnings.extend(f"{col} 故障数为 0，覆盖率不可比较" for col in empty)
    for metric in metrics:
        reported = log.get("coverage_pct", {}).get(metric, {})
        for column in columns:
            if column not in reported:
                continue
            evidence.add(metric)
            value = reported[column]
            if type(value) not in (int, float) or not 0 <= value <= 100:
                if INVALID_COVERAGE not in warnings:
                    warnings.append(INVALID_COVERAGE)
            elif column not in empty:
                cells.setdefault(metric, {})[column] = value
    return cells, evidence, warnings


# Match numeric report rows only. A missing or deleted column is never an observed zero.
_ROW = re.compile(
    r"^\s*([A-Z]{2,8}|Unclassified)(?:\s+\([a-z_]+\))?\s+"
    r"(\d{1,18})\s+\(\s*[0-9.]+%\)"
    r"(?:\s+(?:(same|\d{1,18})\s+\(\s*[0-9.]+%\)|deleted))?\s*$"
)
FAULT_CLASSES = frozenset("UC UO DS DI PU PT UU TI BL RE AU".split())
FAULT_SUBCLASSES = {
    "AU": frozenset("TC PC SEQ EDT OCC IJTAG Unclassified".split()),
    "UC+UO": frozenset(("AAB", "EAB")),
}


class FaultTable:
    """Retain only the last report scope. Child rows never contribute to the parent totals."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.classes = {}
        self.subclasses = {}
        self.lines = {}
        self.columns = ()
        self.section = None

    def start(self, columns):
        self.reset()
        self.columns = columns
        self.section = "classes"

    def consume(self, line, number):
        if not self.section:
            return
        text = line.strip()
        if text.startswith(("Coverage", "//", "#")):
            self.section = None
            return
        if text.startswith("Fault Sub-classes"):
            self.section = "children"
            return
        if self.section != "classes":
            if text == "UC+UO":
                self.section = text
                return
            parent = re.fullmatch(r"([A-Z]{2})\s+\([a-z_]+\)", text)
            if parent:
                self.section = parent[1]
                return
        match = _ROW.fullmatch(line)
        if not match:
            return
        name, first, second = match.groups()
        cells = [int(first)]
        if second:
            cells.append(int(first if second == "same" else second))
        counts = dict(zip(self.columns, cells))
        if self.section == "classes" and name in FAULT_CLASSES:
            self.classes[name] = counts
            self.lines["fault_classes." + name] = number
        elif name in FAULT_SUBCLASSES.get(self.section, ()):
            self.subclasses.setdefault(self.section, {})[name] = counts
            self.lines[f"fault_subclasses.{self.section}.{name}"] = number


class FaultSamples:
    """Report individual analyze_fault trials separately from the production pattern statistics."""

    def __init__(self):
        self.reset()

    def reset(self, context="unknown"):
        self.context = context
        self.current = None
        self.samples = []
        self.counts = {}
        self.summary = False

    def _finish(self):
        if self.current:
            result = self.current["result"]
            self.counts[result] = self.counts.get(result, 0) + 1
            if len(self.samples) < 64:
                self.samples.append(self.current)
        self.current = None
        self.summary = False

    def command(self, command, number):
        self._finish()
        if not command:
            return
        op = command[0]
        if op in ("create_patterns", "read_faults"):
            self.reset(op)
        elif op in (
            "set_context",
            "set_current_design",
            "set_current_mode",
            "import_scan_mode",
            "set_fault_type",
        ):
            self.reset()
        elif op == "analyze_fault":
            edge = command[-1][1:] if command[-1] in ("-rise", "-fall") else None
            self.current = dict(
                line=number, edge=edge, launch_confirmed=False, stuck_propagated=False, result="unresolved"
            )

    def consume(self, line, number):
        row = self.current
        if not row or not line.startswith("//"):
            return
        s = line[2:].strip()
        if self.summary:
            self.summary = False
            if s == "The fault site cannot propagate to any observation point.":
                row["result"] = "not_propagated"
            elif re.fullmatch(r"The fault is detected successfully \(data in parallel_pattern [0-9]+\)\.", s):
                row["result"] = "detected"
            else:
                return
            row["summary_line"] = number
            self._finish()
            return
        if s == "Analysis summary:":
            self.summary = True
        m = re.fullmatch(r"Current fault classification = ([A-Z]{2})(?:\.([A-Z]{2,8}))?(?: \([a-z_]+\))?", s)
        if m and m[1] in FAULT_CLASSES:
            sub = m[2] if m[2] in FAULT_SUBCLASSES.get("UC+UO" if m[1] in ("UC", "UO") else m[1], ()) else None
            row["class"] = m[1] + ("." + sub if sub else "")
        if s.startswith("Launch transition at the fault site was successful (data in parallel_pattern "):
            row["launch_confirmed"] = True
        if (
            s.startswith(
                (
                    "The corresponding stuck-at-0 fault was propagated to ",
                    "The corresponding stuck-at-1 fault was propagated to ",
                )
            )
            and " successfully from fanin gate " in s
        ):
            row["stuck_propagated"] = True
        m = re.fullmatch(r"(\d{1,12}) potential observation points? (?:was|were) identified:", s)
        if m:
            row["candidates"] = int(m[1])

    def report(self):
        self._finish()
        if not self.counts:
            return {}
        return dict(
            context=self.context,
            counts=self.counts,
            samples=self.samples,
            omitted=sum(self.counts.values()) - len(self.samples),
        )
