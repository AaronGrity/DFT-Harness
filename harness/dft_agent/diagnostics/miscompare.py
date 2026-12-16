"""Streaming evidence from generated serial benches and their format-cycle fail files."""
import re

TIME = r"^\s*#?\s*(\d{1,18}(?:\.\d{1,15})?)\s*ps:\s*"
VECTOR = re.compile(TIME + r"(Simulated|Expected)\s+response\s+([01zx]+)\s+pattern\s+(-?\d{1,12})\s+cycle\s+(\d{1,12})\s*$", re.I)
PIN = re.compile(TIME + r"Mismatch at pin\s+(\d{1,12})\s+name\s+(.{1,512}?),\s*Simulated\s+([01xz]),\s*Expected\s+([01xz])\s*$", re.I)
CHAIN = re.compile(TIME + r"Mismatch on chain:\s*(\S{1,512})\s+at shift cycle:\s*(\d{1,12})\s*$", re.I)
ROW = re.compile(r"(\d{1,12})\s+(\S{1,512})\s+([HLZ])\s+([HLZX])\s+//\s*Pattern\s+(-?\d{1,12})\s*"
                 r"(?:chain:\s*(\S{1,512})\s+cell:\s*(\d{1,12}))?\s*,\s*simulation_time=(\d{1,18})")
VALUES = {"H": "1", "L": "0", "X": "x", "Z": "z"}


def ps(value):
    whole, _, fraction = value.partition(".")
    return None if fraction.strip("0") else int(whole)


class Mismatches:
    """Keep the first reported failure. A later complete row cannot repair an earlier gap."""
    def __init__(self):
        self.events = []
        self.count = 0
        self.context = self.previous_pin = None
        self.table = self.format_cycle = False
        self.gap = False
        self.pending = False
        self.section_count = 0

    def add(self, number, pattern, cycle, point, actual, expected, **extra):
        row = dict(line=number, pattern=pattern, cycle=cycle, point=point, actual=actual, expected=expected,
                   chain=None, shift_cycle=None, time_ps=None, pin=None)
        row.update(extra)
        self.count += 1
        self.section_count += 1
        if self.count <= 64:
            self.events.append(row)
        self.gap |= expected == actual or pattern is None or pattern < 0
        return row

    def consume(self, line, n, summary):
        """Return True for a failure detail even if the simulation died before its footer."""
        prev, self.previous_pin = self.previous_pin, None
        if summary and "scan cell" not in line.lower():
            self.gap |= (summary[0] > 0 and not self.count) or (self.section_count > summary[0])
            self.section_count = 0
        if self.table:
            s = line.strip()
            if not s or s.startswith("//"):
                return False
            if s == "failures_end":
                self.table = self.format_cycle = False
                return False
            m = ROW.fullmatch(s)
            if m:
                self.add(n, int(m[5]), int(m[1]), m[2], VALUES[m[4]], VALUES[m[3]],
                         chain=m[6], shift_cycle=int(m[7]) if m[7] else None, simulation_time=int(m[8]))
            else:
                self.gap = True
            return True
        if "format cycle" in line and line.strip() == "format cycle":
            self.format_cycle = True
        if self.format_cycle and line.strip() == "failures_begin":
            self.table = True
            return False
        if "ps:" not in line:
            self.context = None
            return False
        m = VECTOR.match(line)
        if m:
            key = (m[1], int(m[4]), int(m[5]))
            if m[2].lower() == "simulated":
                self.gap |= self.pending
                self.context = (key, m[3].lower(), None, n)
                self.pending = True
            elif (self.context and self.context[0] == key and self.context[2] is None
                  and len(m[3]) == len(self.context[1])):
                self.context = (key, self.context[1], m[3].lower(), self.context[3])
            else:
                self.gap = True
            return True
        m = PIN.match(line)
        if m:
            pattern = cycle = header = None
            i, actual, expected = int(m[2]), m[4].lower(), m[5].lower()
            if self.context:
                (stamp, p, c), sim, exp, start = self.context
                if (stamp == m[1] and exp and i < len(sim) and sim[-i-1] == actual and exp[-i-1] == expected):
                    pattern, cycle, header = p, c, start
            self.pending = False
            self.gap |= ps(m[1]) is None
            self.previous_pin = self.add(n, pattern, cycle, m[3].strip(), actual, expected,
                                         pin=i, time_ps=ps(m[1]), response_line=header)
            return True
        m = CHAIN.match(line)
        if m and prev and prev["time_ps"] == ps(m[1]):
            prev.update(chain=m[2], shift_cycle=int(m[3]), chain_line=n)
            return False
        self.context = None
        if m or re.match(r"^\s*#?\s*[\d.]+\s*ps:\s*Mismatch\b", line, re.I):
            self.gap = True
            return True
        return False

    def report(self):
        return dict(first=self.events[0] if self.events else None,
                    first_bound=bool(self.events) and not (self.gap or self.pending or self.table),
                    reported=self.count, truncated=self.count > len(self.events), events=self.events)
