"""Bounded, streaming detail for a single log. Summary counts remain independent."""
import re
from collections import Counter, defaultdict

NEXT = {
    "C2": "核对该阶段是否已插链及预期时钟负载，沿时钟源、门控使能和测试选择追到第一个不可达端。",
    "C3": "核对源端和报错端的输入编号、重定时单元和有效沿，再对齐同一 shift 或 capture 周期。",
    "C4": "检查时钟回授源端、门控和模式选择。用同一捕获沿的时钟输入、使能和输出波形判断是否存在反馈。",
    "A6": "按报告的测试过程和时间追踪 RAM 的读写、片选与时钟，检查移位期是否意外激活。",
    "A14": "核对当前模式的 RAM 读出、掩码和可观察路径。另查独立的 MBIST 结果。",
    "A16": "检查写使能、有效极性和静态控制约束，确认当前模式是否要求写入。保留原约束复核依据。",
    "C27": "逐个核对报告中的置复位负载、路径极性和控制条件，同窗检查告警点、寄存器控制端、Q 和时钟。",
}

COMMAND = re.compile(r"^//\s+(?:sub-)?command:\s*(.*)")
C2 = re.compile(r"^//\s+(?:Warning:\s*)?Clock (/.+?) cannot reach the clock port of any memory element\.\s+\(C2-\d+\)\s*$")
CLOCK = re.compile(r"^//\s+Clock (/.+?) failed rule (C[34]) on input (\d+) of (/.+?)\s+\(\d+\)\.\s+\(\2-(\d{1,18})\)\s*$")
RAM = {
    "A6": re.compile(r"^//\s+Warning:\s+read line of RAM (/.+?) \(\d+\) not off during time ([\d.]+) of (\w+) procedure\. \(A6-\d+\)\s*$"),
    "A14": re.compile(r"^//\s+Warning:\s+RAM '(/.+?)' \(\d+\) is unobservable\. \(A14-\d+\)\s*$"),
    "A16": re.compile(r"^//\s+Warning:\s+RAM '(/.+?)' \(\d+\) cannot write because its write control ports are constrained off\. \(A16-\d+\)\s*$"),
}
SOURCE = re.compile(r"^//\s+Source of violation: input (\d+) of (/.+?)\s+\(\d+\)\.\s*$")
GLITCH = re.compile(r"Internal pin '([^']+)' .*?may generate a glitch that propagates to "
                    r"(reset|set) ports of (\d+) sequential elements")
DRIVERS = re.compile(r"^//\s+The glitch point is drivens? by (\d+) gates?:\s*$")
MEMBER = re.compile(r"^//\s+'(/[^']+)' \(\d+\)(?:\s+\(C27-(\d+)\))?\s*$")


class Details:
    def __init__(self, *, native_ids=False):
        self.native_ids = native_ids
        self.rows = []
        self.check = self.report = None
        self.truncated = False
        self.current = None
        self.remaining = 4096
        self.design_epoch = 0
        self.counts = Counter()
        self.report_line = None
        self.clock_events = []
        self.clock_overflow = False
        self.last_check = None
        self.budget = 4*2**20

    def clock_event(self, rule, number, design, mode, count=None, active_mode=None):
        """Keep report boundaries even when there is no parsable detail after them."""
        if not self.native_ids or rule not in ("C3", "C4"):
            return
        if len(self.clock_events) >= 1024 or any(len(v) > 1024 for v in (design, mode, active_mode) if v):
            self.clock_overflow = True
            return
        self.clock_events.append(dict(rule=rule, line=number, check=self.check,
                                      design=design, mode=mode, active_mode=active_mode, count=count))

    def compare(self):
        """Only compare the listed objects in one design epoch across distinct modes."""
        rows = [r for r in self.rows if r["rule"] == "C27"]
        if len(rows) < 2:
            return None
        result = dict(findings=[r["id"] for r in rows], shared_load_count=None)
        if (self.truncated or not all(r["complete"] and r["mode"] for r in rows)
                or len({r["mode"] for r in rows}) != len(rows)
                or len({(r["design_epoch"], r["design"], r["pin"], r["port"]) for r in rows}) != 1):
            return result
        for key in ("loads", "reported_drivers"):
            sets = [{item["path"] for item in r[key]} for r in rows]
            result["same_" + key] = all(s == sets[0] for s in sets)
        if result["same_loads"] and result["same_reported_drivers"]:
            result["shared_load_count"] = len(rows[0]["loads"])
        return result

    def add(self, rule, line, design, mode, **values):
        if self.counts[rule] >= (512 if rule in ("C3","C4","A6","A14","A16") else 100):
            self.truncated = True
            return
        self.counts[rule] += 1
        self.rows.append(dict(id=f"{rule}@{line}", rule=rule, line=line, design=design, mode=mode,
                              check_line=self.check, disposition="OPEN", next_check=NEXT[rule], **values))
        return self.rows[-1]

    def glitch(self, line, number, design, mode):
        hit = GLITCH.search(line) if "Warning:" in line else None
        if hit:
            self.current = self.add("C27", number, design, mode, pin=hit[1], port=hit[2],
                                    design_epoch=self.design_epoch,
                                    affected_elements=int(hit[3]), loads=[], reported_drivers=[],
                                    driver_count=None, complete=False)
            return
        row = self.current
        if not row:
            return
        header = DRIVERS.match(line)
        if header and row["driver_count"] is None:
            row["driver_count"] = int(header[1])
            return
        member = MEMBER.match(line)
        if not member or not self.remaining:
            self.truncated |= self.remaining == 0
            self.current = None
            return
        self.remaining -= 1
        group = "loads" if row["driver_count"] is None else "reported_drivers"
        row[group].append(dict(path=member[1], line=number))
        if member[2]:
            self.current = None
            row["complete"] = bool(self.check and design and row["driver_count"] and
                                   all(len({m["path"] for m in rows}) == len(rows) == count > 0
                                       for rows, count in [(row["loads"], row["affected_elements"]),
                                                           (row["reported_drivers"], row["driver_count"])]))

    def consume(self, line, number, design, mode, active_mode=None):
        command = COMMAND.match(line)
        if command:
            self.current = None
            args = command[1].split()
            if args and args[0] in ("set_context", "set_current_design", "read_design"):
                self.design_epoch += 1
            if args[:1] == ["check_design_rules"]:
                self.last_check = self.check = number
            if args and args[0] in ("set_context", "set_current_design", "set_current_mode",
                                   "import_scan_mode", "set_system_mode", "read_design", "exit"):
                self.check = None
            self.report = args[1] if len(args) > 1 and args[0] == "report_drc_rules" else None
            self.report_line = number if self.report else None
            self.clock_event(self.report, number, design, mode, active_mode=active_mode)
            return
        if self.report in NEXT and line.startswith("//"):
            self.budget -= len(line)
            if self.budget < 0 or len(line)>32768:
                self.truncated = True
                return
        if self.report == "C27":
            self.glitch(line, number, design, mode)
        elif self.report == "C2":
            hit = C2.match(line)
            if hit:
                self.add("C2", number, design, mode, clock=hit[1])
        elif self.report in RAM:
            hit = RAM[self.report].match(line)
            if hit:
                extra = dict(procedure=hit[3],procedure_time=hit[2]) if self.report=="A6" else {}
                self.add(self.report,number,design,mode,memory=hit[1].rstrip("/"),
                         report_line=self.report_line,**extra)
        elif self.report in ("C3", "C4"):
            hit = CLOCK.match(line)
            if hit and hit[2]==self.report:
                row = self.add(self.report, number, design, mode, clock=hit[1], source=None,
                         report_line=self.report_line,
                         endpoint=dict(input=int(hit[3]), path=hit[4], line=number))
                if row and self.native_ids:
                    row["occurrence"] = int(hit[5])
            elif self.rows and self.rows[-1]["rule"] == self.report and self.rows[-1]["line"] == number-1:
                source = SOURCE.match(line)
                if source:
                    self.rows[-1]["source"] = dict(input=int(source[1]), path=source[2], line=number)

    def groups(self):
        """Count distinct local objects without disclosing a path or mixing separate DRC checks."""
        scopes = defaultdict(list)
        for row in self.rows:
            rule = row["rule"]
            if rule in ("C3", "C4") or rule in RAM:
                scope = row["check_line"] or row["report_line"]
                label = "RAM" if rule in RAM else rule
                scopes[(scope,label)].append(row)
        summary = []
        for (_,label),rows in scopes.items():
            item = dict(rule=label, first_line=rows[0]["line"], check_line=rows[0]["check_line"],
                        retained=len(rows))
            if label=="RAM":
                sets = {r:{x["memory"] for x in rows if x["rule"]==r} for r in RAM}
                item.update(distinct_memories=len(set.union(*sets.values())),
                            common_a6_a14_a16=len(set.intersection(*sets.values())),
                            by_rule={k:len(v) for k,v in sets.items()})
            else:
                def pin(p):
                    return p["path"], p["input"]
                by_source = defaultdict(set)
                for x in rows:
                    if x["source"]:
                        by_source[pin(x["source"])].add(pin(x["endpoint"]))
                item.update(sources=len(by_source), endpoints=len({pin(x["endpoint"]) for x in rows}),
                            clocks=len({x["clock"] for x in rows}),
                            source_missing=sum(x["source"] is None for x in rows),
                            max_endpoints_per_source=max(map(len,by_source.values()),default=0))
            summary.append(item)
        return summary


def answer(name, finding_id, log, case):
    """Only bounded, local observations. No HDL paths, commands or client-chosen windows."""
    row, = [x for x in log["drc_findings"] if x["id"] == finding_id]
    common = dict(finding_id=row["id"], rule=row["rule"], line=row["line"], disposition="OPEN",
                  log_status=log["log_status"], release=log["tessent"])
    if name == "dft_explain_rule":
        return dict(common, next_check=row["next_check"], check_line=row["check_line"],
                    detail_complete=(row["source"] is not None if row["rule"] in ("C3","C4")
                                     else row.get("complete", True)))
    if not case:
        raise ValueError("no bound case")
    common.update(origin=case["origin"], status=case["status"])
    trace, = [x for x in case["traces"] if x["id"] == finding_id]
    if name == "dft_trace_path":
        return dict(common, scope=case["scope"], matched_loads=trace["matched_loads"],
                    reported_loads=trace["reported_loads"], unresolved_loads=len(trace["unresolved"]),
                    primitive_kinds=[x["kind"] for x in trace["source"]["primitives"]],
                    inversions=sorted({x["inversions"] for x in trace["paths"]}))
    window = case["window"]
    if window["id"] != finding_id:
        raise ValueError("no bound window")
    allowed = ("observation", "readers_agree", "window_ps", "pulses_ps", "observed_delay_ps",
               "q_transition_ps", "same_tick_as_control", "marker", "active_levels")
    return dict(common, **{key: window[key] for key in allowed if key in window})
