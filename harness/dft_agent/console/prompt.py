"""One local question at a time. External tools and model calls are never implicit."""

import re
from collections import Counter
from functools import partial
from pathlib import Path

from dft_agent.console import facts, planning
from dft_agent.console import scope as light_scope
from dft_agent.console.inputs import LABELS, _category, discover, input_stamps
from dft_agent.console.page import Page
from dft_agent.console.page import options as _options
from dft_agent.console.page import page as _page
from dft_agent.console.workspace import Source, Workspace
from dft_agent.core.errors import require
from dft_agent.core.text import clean
from dft_agent.inspection import navigator

HELP = [
    "直接输入规则号、阶段或问题，例如 C4、Transition 覆盖率、为什么失败。",
    "选文件    打开 路径    换日志    刷新    规划 Flow    阶段",
    "看依据    去 Tessent    看波形    返回    完整工作台",
    "关联现场 登记号    准备定位    断开现场    详见 EDA.md",
    "方向键查看本次输入，Esc 返回，Ctrl+C 取消，Ctrl+D 或 /quit 退出。",
    "本地规则匹配。完整对话可通过已配置的 Codex 或 Pi 进行。",
]
BACK = ("返回", "/back", "back")
LOST = "现场关联已失效。请重新登记并关联，或输入“断开现场”返回本地材料。"
WAVE = ("波形", "看波形", "查看波形", "wave", "waveform", "去 questa", "去 verdi")
ACTIONS = {
    "看依据": ("依据", "证据", "查看证据", "为什么", "/evidence"),
    "查看 Tessent 定位信息": ("去 tessent", "定位", "tessent"),
    "看波形": WAVE,
    "生成命令": ("怎么生成", "生成", "命令"),
}


class Conversation:
    """Only the current page owns numeric shortcuts. A new source drops every previous page."""

    def __init__(self, board: Workspace):
        self.board = board
        self.live = None
        self.lost = False
        self.page = Page()
        self.history = []
        self.pending = ""
        self.picker = None
        self.plan = None
        self.help = False
        self.full = False
        self.closed = False
        self.question = board.query
        self._identity = self.board.local.get("identity")
        if self._identity is None:
            self._identity = input_stamps(board.source)

    @property
    def label(self):
        if self.lost:
            return "现场关联已失效"
        if self.live:
            return self.live.data.label + " · 现场登记"
        w = self.board
        if w.is_directory:
            return "当前目录 · 未选材料"
        if w.source.log and w.scene["origin"] == "unbound-log":
            p = w.source.log
            if p.is_relative_to(w.directory):
                p = p.relative_to(w.directory)
            return str(p) + " · 独立日志"
        return w.title + " · " + w.origin + (" · 未签核" if w.source.index else "")

    def _detach(self):
        if self.live:
            self.live.revoke()
            self.live = None
        self.lost = False
        self._reset()

    def _check_live(self):
        require(not self.lost, LOST)
        if self.live:
            try:
                self.live.check()
            except (ValueError, OSError, KeyError, TypeError, OverflowError):
                self._detach()
                self.lost = True
                require(False, LOST)

    def close(self):
        self._detach()
        self.closed = True

    def _reset(self):
        self.help = False
        self.history.clear()
        self.picker = self.plan = None
        self.page = Page()

    def _replace(self, w):
        self._detach()
        self.board = w
        self._identity = w.local["identity"]
        self.question = w.query
        self.pending = ""

    def _show(self, page, *, child=False):
        if child and self.page.lines:
            self.history = (self.history + [self.page])[-8:]
        self.page = page
        return page.render()

    def _check_board(self):
        require(not self.lost, LOST)
        if self.live:
            return
        from dft_agent.core.watch import unchanged

        try:
            present = input_stamps(self.board.source) == self._identity
        except (ValueError, OSError):
            present = False
        if self.board.stale or not present or not unchanged(self.board.local.get("audit_inputs")):
            self._reset()
            self.board.stale = True
            require(False, "材料已变更、过期或不可用。请刷新或换文件。")

    def start(self):
        if self.live:
            self._check_live()
            return self._show(self._live_home())
        self._check_board()
        w = self.board
        if self.question:
            return self.submit(self.question)
        if w.is_directory:
            return self._show(
                _page(
                    ["想查什么？直接输入问题或选一份材料。"],
                    ("选文件", self._files),
                    ("规划 Flow", partial(self._planning, "")),
                )
            )
        return self._show(self._answer(""))

    def _files(self, query="", pattern="", offset=0, logs=False):
        if self.picker is None:
            self._detach()
            self.pending = query
            self.picker = discover(self.board.directory)
        matches = [
            v
            for key, v in self.picker.items.items()
            if pattern.casefold() in key.casefold() and (not logs or v.kind == "log")
        ]
        self._filter = pattern, offset, logs
        lines = ["先选日志，打开后继续查 " + query if query else "选一份本地材料，仅读取所选文件。"]
        for i, item in enumerate(matches[offset : offset + 3], 1):
            lines.append(f"{i}  {item.relative}  ·  {LABELS[item.kind]}")
        if not matches:
            lines.append("未找到匹配文件。请用“打开 路径”指定材料。")
        if matches:
            lines.append(("下一页    " if offset + 3 < len(matches) else "") + "筛选 关键词    打开 路径")
        if self.picker.partial:
            lines.append("目录只列出部分结果。")
        self._matches = matches
        return _page(lines, files=matches[offset : offset + 3])

    def _open(self, name, candidate=None):
        directory = self.board.directory
        selected = candidate or (self.picker and self.picker.items.get(name))
        if selected:
            path = selected.checked(directory)
            kind = selected.kind
        else:
            path = directory / Path(name).expanduser()
            require(path.is_file() and not path.is_symlink(), "请指定可读取的普通文件。")
            kind = _category(path.name)
            require(kind in LABELS, "请指定工程 JSON、日志或 .wave.json 诊断报告。")
        source = {"log": Source(log=path), "project": Source(project=str(path)), "wave": Source(wave=path)}[
            kind
        ]
        w = Workspace(source, self.pending, directory=directory, check_files=True)
        if selected:
            selected.checked(directory)
        self._replace(w)
        lines = [f"已选择 {self.label}", *self.start()]
        return lines

    def _refresh(self):
        old = self.board
        try:
            w = Workspace(old.source, self.question, directory=old.directory, check_files=True)
        except (ValueError, OSError, KeyError, TypeError):
            old.stale = True
            self._reset()
            return ["刷新失败，旧结果已停用。请重新选择文件或刷新。"]
        self._replace(w)
        return self.start()

    def _pick(self, text):
        pattern, offset, logs = self._filter
        if text in ("下一页", "下页", "/next") and offset + 3 < len(self._matches):
            return self._show(self._files(self.pending, pattern, offset + 3, logs))
        if text in BACK and offset:
            return self._show(self._files(self.pending, pattern, offset - 3, logs))
        if text.isdecimal():
            if text not in ("1", "2", "3") or int(text) > len(self.page.files):
                return self._show(self._files(self.pending, pattern, offset, logs))
            item = self.page.files[int(text) - 1]
            return self._open(item.relative, item)
        if text in self.picker.items and self.picker.items[text] in self._matches:
            return self._open(text)
        if text in BACK:
            self.picker = None
            self.pending = ""
            self.question = ""
            return self.start()
        return self._show(self._files(self.pending, text.removeprefix("筛选 ").strip(), 0, logs))

    def _planning(self, brief):
        self._detach()
        self.question = self.pending = ""
        self.plan, page = planning.advance(planning.parse_brief(brief), "")
        return page

    def _stages(self, rows=None, offset=0):
        rows = self.board.scene["stages"] if rows is None else rows
        if not rows:
            return _page(["尚无流程。输入“规划 Flow”或打开工程描述。"])
        lines = [
            r["id"] + "   " + r.get("local_job", {}).get("label", r["state"])
            for r in rows[offset : offset + 7]
        ]
        lines.append("输入完整阶段名查看。")
        more = []
        if offset + 7 < len(rows):
            more = [("下一页", partial(self._stages, rows, offset + 7))]
        return _page(lines, *more)

    def _stage(self, row, scope=None, evidence=False):
        lines, proof = facts.stage_answer(self.board, row, scope)
        if evidence:
            return _page(proof, stage=row, scope=scope)
        return _page(
            lines,
            ("看依据", partial(self._stage, row, scope, True)),
            ("阶段", self._stages),
            stage=row,
            scope=scope,
        )

    def _wave(self):
        w = self.board
        if not w.waves:
            return _page(["没有绑定原始波形。可先查结构，或指定同次仿真的波形。"])
        wave = w.waves.get(w.positions.get("wave")) or next(iter(w.waves.values()))
        origin = "示例" if w.is_example else "独立诊断报告"
        return _page(
            [
                f"{origin}  ·  {wave.summary}",
                *wave.notes[:2],
                "到同次仿真的 Questa 或 Verdi 核对原始信号。",
            ],
            ("看依据", lambda: _page(list(wave.notes) + [f"时间窗 {wave.start}–{wave.end} ps"])),
        )

    def _clock_notes(self, rule, report=None):
        if self.live:
            return []
        log = self._log()
        notes = []
        if log["log_status"] == "FAIL":
            notes.append(facts.failure(log) + "  ·  仅供定位")
        elif log.get("exit") is None:
            notes.append("缺同名退出记录。")
        if rule in log.get("ignored_drc", []):
            notes.append("日志含忽略记录。规则处置仍需复核。")
        if report:
            if report.design or report.mode or report.later_check:
                notes.append(report.label + (" · 后续另有检查" if report.later_check else ""))
            if report.endpoints and report.percent is None:
                notes.append("明细完整性未确认。请核对本轮汇总与源端。")
        return notes

    def _clock_page(self, g, lines, *actions, item=None):
        return _page([*self._clock_notes(g.rule, g), *lines], *actions, clock=g, item=item)

    def _manual(self, g, item):
        r = item.row
        lines = [
            f"{item.name}  ·  源端 L{r['source']['line']}  ·  报错端 L{r['line']}",
            "仅有日志。请在 Tessent 核对同一轮设计、模式及引脚后人工检索。",
        ]
        pins = [
            f"{role}  {p['path']}  ·  输入 {p['input']}"
            for role, p in (("源端", r["source"]), ("报错端", r["endpoint"]))
        ]
        actions = []
        if self.live:
            lines[1] = self.label + "。仅在原会话核对通过后追加显示。"
            pins.extend(self.live.data.evidence)
            actions.append(("准备定位", partial(self._prepare, item.name, r["endpoint"]["input"])))
        paths = [lines[0], *pins, "时钟  " + r["clock"]]
        actions.append(("展开路径", partial(self._clock_page, g, paths, item=item)))
        return self._clock_page(g, lines, *actions, item=item)

    def _occurrence(self, g, key, number):
        rows = [
            r
            for r in self._log()["drc_findings"]
            if r["rule"] == g.rule and r["report_line"] == g.line and r[key] == number
        ]
        if len(rows) != 1 or not rows[0]["source"]:
            return _page(
                [*self._clock_notes(g.rule, g), "未找到唯一且有相邻源端的发生项。请核对本轮报告。"]
            )
        row = rows[0]
        group = next(s for s in g.leaders if facts.pin(s.row["source"]) == facts.pin(row["source"]))
        return self._manual(g, facts.SourceGroup(row, group.count))

    def _locate(self, g, item=None):
        if item:
            return self._manual(g, item)
        top = g.leaders[:2]
        if not top:
            return self._clock_page(g, ["未找到可定位的相邻源端。"])
        if len(top) == 1:
            return self._manual(g, top[0])

        def label(item):
            return f"{item.name} L{item.row['line']}" if top[0].name == top[1].name else item.name

        return self._clock_page(g, ["选择一个代表项。"], *_options(top, label, partial(self._manual, g)))

    def _clock_proof(self, report, item=None):
        origin = "登记报告" if self.live else "日志"
        if item:
            r = item.row
            lines = [
                f"{item.name}  ·  {origin} {r['line']}–{r['source']['line']} 行",
                f"报错端输入 {r['endpoint']['input']}  ·  源端输入 {r['source']['input']}",
            ]
        else:
            lines = facts.clock_evidence(report, origin)
        return self._clock_page(report, lines, item=item)

    def _log(self):
        return self.live.data.log if self.live else self.board.local["log"]

    def _clock(self, g, request=None):
        if request and g.endpoints:
            return self._occurrence(g, *request)
        opts = [("看依据", partial(self._clock_proof, g))]
        if g.leaders:
            opts.append(("查看 Tessent 定位信息", partial(self._locate, g)))
        return self._clock_page(g, facts.clock_answer(g), *opts)

    def _checks(self, groups, offset=0, request=None):
        if len(groups) == 1:
            return self._clock(groups[0], request)
        rule = groups[0].rule
        more = partial(self._checks, groups, offset + 2, request) if offset + 2 < len(groups) else None
        return _page(
            [
                *self._clock_notes(rule),
                f"有 {len(groups)} 份 {rule} 报告。按日志行选择，分别核对。",
                *(["输入“下一页”查看更多报告。"] if more else []),
            ],
            *_options(groups, lambda g: g.label, partial(self._clock, request=request), offset),
            next_reports=more,
        )

    def _answer(self, text, request=None):
        w = self.board
        q = text.casefold()
        if q in WAVE or (not q and w.source.wave):
            return self._wave()
        if q in ("阶段", "查看阶段", "/stages", "阶段列表"):
            return self._stages()
        if w.is_directory:
            return self._files(text, logs=bool(re.search(r"(?i)\b[ac]\d+|日志|drc|覆盖率", q, re.ASCII)))
        log = w.local.get("log")
        query = light_scope.Query.parse(q) if w.scene.get("flow_draft") or log else light_scope.Query(q, {})
        result = navigator.recommend(w.scene, query.route)
        if result["scope_issue"]:
            return _page([result["next_check"]], unresolved=True)
        if log:
            query.check_log(log)
        if w.scene.get("flow_draft"):
            if not q or q in ("状态", "进度", "哪里卡住了", "下一步", "有什么问题", "为什么失败"):
                row = facts.first_stage(w)
                if row:
                    return self._stage(row)
            matches, scope = light_scope.stage_matches(w.scene, query, result)
            if matches:
                return self._stage(matches[0], scope) if len(matches) == 1 else self._stages(matches)
        warnings = [facts.failure(log)] if log and log["log_status"] == "FAIL" else []
        rules = set(re.findall(r"\b(?:C[234]|C27|A6|A14|A16)\b", text.upper(), re.ASCII))
        if log and not (result["instance"] or result["stage"]):
            if len(rules) == 1 and rules.intersection(("C3", "C4")):
                rule = next(iter(rules))
                if log.get("clock_overflow"):
                    return _page([*self._clock_notes(rule), "检查记录超出上限。请提供单轮详细日志。"])
                reports = facts.clock_groups(log, rule)
                if reports:
                    return self._checks(reports, request=request)
                total = log["other_rule_reports"].get(rule) or log["warning_rules"].get(rule)
                count = f"汇总 {total} 项，" if total else ""
                return _page(
                    [*self._clock_notes(rule), f"{rule} {count}未见可用的明细。请补同次详细报告。"]
                )
            if result["primary"] == "coverage" or re.search(
                r"覆盖率|\btc\b|\bfc\b|relevant|^total$", q, re.ASCII
            ):
                fault = light_scope.fault_request(query.text)
                actual = log.get("fault_model")
                if fault and actual != fault:
                    return _page(
                        [f"当前故障模型为 {actual or '未确认'}。请选 {fault} 模型的日志。"], unresolved=True
                    )
                lines, refs, _ = facts.coverage(log, light_scope.coverage_scope(query.text))
                if lines:
                    lines = warnings + lines
                    lines.append(
                        "独立日志  ·  "
                        + (f"故障模型 {actual}" if actual else "故障模型未确认")
                        + "  ·  请核对统计分母。"
                    )
                    ref = "  ·  ".join(["log#" + log["log_sha256"][:16], *refs])
                    identity = [
                        f"{label} {log[key]}"
                        for key, label in (
                            ("design", "设计"),
                            ("atpg_mode", "模式"),
                            ("scan_mode", "扫描模式"),
                        )
                        if log.get(key)
                    ]
                    proof = [*lines, *(["  ·  ".join(identity)] if identity else []), ref]
                    return _page(lines, ("看依据", partial(_page, proof)))
        if result["basis"] == "clarify":
            return _page(["本地规则暂未识别。试试规则号、阶段名或 /help。"])
        if not q and log and log["log_status"] != "FAIL":
            counts = Counter(r["rule"] for r in log.get("drc_findings", [])).most_common()
            if counts:
                options = [(r, partial(self._answer, r)) for r, _ in counts[:2]]
                summary = "、".join(f"{r} {n}" for r, n in counts)
                notes = []
                if log.get("exit") is None:
                    notes.append("缺少同名 .exit。")
                if log.get("drc_truncated"):
                    notes.append("仅解析到部分明细。")
                return _page([*notes, "已见明细  " + summary + "。输入规则号查看。"], *options)
        observations = result["evidence"]
        if rules:
            matches = [
                f
                for f in observations
                if any(
                    re.search(r"\b" + r + r"\b", f["title"] + " " + f["detail"], re.ASCII) for r in rules
                )
            ]
            if matches:
                observations = matches
            else:
                return _page([*warnings, "当前材料没有匹配的规则记录。缺少记录不能证明检查已通过。"])
        lead = observations[0] if observations else None
        if lead:
            lines = [lead["title"] + "  ·  " + lead["detail"]]
        else:
            lines = [result["action"]["name"] + "  ·  尚无对应证据"]
        if w.is_example:
            lines.insert(0, "示例  ·  " + w.title)
        if warnings and lead and lead["routes"][0] == "receipt" and lead.get("hint"):
            lines = [*warnings, lead["hint"], "请核对退出记录与日志是否来自同一次尝试。"]
        else:
            guidance = result["action"]["first"] if result["primary"] == "c27" else result["next_check"]
            lines = [*warnings, *lines, guidance]
        return _page(
            lines,
            ("看依据", lambda: _page(facts.evidence_lines(observations))),
            ("复核方法", lambda: _page([result["action"]["expected"], result["action"]["caution"]])),
        )

    def _follow(self, q):
        if self.page.unresolved and q in ("total", "relevant", "看依据", *ACTIONS["看依据"]):
            return self.page
        if self.page.stage:
            if q in ("total", "relevant"):
                return self._stage(self.page.stage, q)
            if q == "看依据" or q in ACTIONS["看依据"]:
                return self._stage(self.page.stage, self.page.scope, True)
        if self.page.clock:
            g, item = self.page.clock, self.page.item
            if q in ACTIONS["查看 Tessent 定位信息"] or q == "查看 tessent 定位信息":
                return self._locate(g, item)
            if q in ACTIONS["看依据"] or q == "看依据":
                return self._clock_proof(g, item)
            if item and self.live and q in ("准备定位", "/focus"):
                return self._prepare(item.name, item.row["endpoint"]["input"])
        if q == "下一页" and self.page.next_reports:
            return self.page.next_reports()
        for i, (label, action) in enumerate(self.page.actions, 1):
            if q == str(i) or q == label.casefold() or q in ACTIONS.get(label, ()):
                return action()
        if q.isdecimal():
            return _page(["当前没有这个选项。输入要查的问题或返回。"])
        return None

    def _attach(self, ref):
        from dft_agent.eda.session import Binding

        self._detach()
        self.pending = self.question = ""
        self.lost = True
        self.live = Binding(ref)
        self.lost = False
        return ["已关联 " + self.label, *self._show(self._live_home())]

    def _prepare(self, target, endpoint=None):
        require(self.live is not None, "先关联当前 EDA 会话。")
        try:
            token = self.live.prepare(target)
        except (ValueError, OSError, KeyError, TypeError, OverflowError):
            self._detach()
            self.lost = True
            require(False, LOST)
        return _page(
            [
                *([f"{target}  ·  报错端输入 {endpoint}"] if endpoint is not None else []),
                "定位信息已备好。请粘贴到原工具窗口。",
                "dft_focus " + token,
                "一次有效，10 分钟、下一条输入或退出后失效。",
            ]
        )

    def _choose_marker(self):
        choices = self.live.data.choices
        if len(choices) == 1:
            return self._prepare(choices[0][1])
        return _page(
            ["选择要定位的标记。"], *((label, partial(self._prepare, target)) for label, target in choices)
        )

    def _live_home(self):
        data = self.live.data
        if data.log is not None:
            return self._checks(facts.clock_groups(data.log, "C4"))
        return _page(
            data.answer, ("准备定位", self._choose_marker), ("看依据", lambda: _page(data.evidence))
        )

    def _dispatch(self, text, pending):
        q = text.casefold()
        if q in ("/quit", "/exit", "退出"):
            self.close()
            return []
        if q.startswith(("关联现场 ", "/attach ")):
            return self._attach(text.split(" ", 1)[1].strip())
        if q in ("断开现场", "/detach"):
            self._detach()
            self.question = self.pending = ""
            return ["已返回 " + self.label, *self.start()]
        if q in ("选文件", "换日志", "打开", "换文件", "/open"):
            self.picker = None
            return self._show(self._files(self.pending, logs=q == "换日志"))
        if q.startswith(("打开 ", "/open ")):
            return self._open(text.split(" ", 1)[1].strip())
        # Recovery commands above do not reuse the last page or any pending action.
        self._check_live()
        if pending and (q in BACK or q.isdecimal()):
            return self.page.render()
        if q in ("?", "/help", "帮助"):
            self.help = True
            return list(HELP)
        if self.help:
            self.help = False
            if q in BACK or q.isdecimal():
                if not self.picker:
                    self._check_board()
                return self.page.render()
        if q in ("关联现场", "/attach"):
            return self._show(
                _page(["在已打开的 EDA 窗口登记后，输入“关联现场 登记号”。参见 EDA.md。"]), child=True
            )
        if q in ("/refresh", "刷新"):
            if self.live:
                return self._attach(self.live.record.id)
            if self.picker:
                query = self.pending
                self.picker = None
                return self._show(self._files(query))
            return self._refresh()
        if q == "/flow" or re.search(r"(?:搭建?|规划|生成|创建|新建).*(?:flow|流程)", q):
            return self._show(self._planning(text))
        if self.picker:
            return self._pick(text)
        if q in BACK:
            self._check_board()
            self.plan = None
            if self.history:
                self.page = self.history.pop()
                return self.page.render()
            self._reset()
            self.question = ""
            if self.live:
                return self._show(self._live_home())
            return self.start()
        if q in ("完整工作台", "/workbench"):
            self._detach()
            self._check_board()
            self.full = True
            return []
        if self.plan:
            self.plan, page = planning.advance(self.plan, text)
            return self._show(page)
        self._check_board()
        if q in ("去 verdi", "verdi", "fsdb", "去verdi"):
            return self._show(
                _page(
                    [
                        "Verdi 目前支持人工定位。请用同次仿真的 FSDB 核对 DUT、信号位选和时间单位。",
                        "其他波形的时刻不可直接套用。",
                    ]
                ),
                child=True,
            )
        selection = light_scope.selection(q)
        if selection:
            rule, key, number = selection
            require(not self.live or key != "line", "现场登记仅接受当前发生号。日志行号仅限原日志。")
            g = self.page.clock
            if not g and self.live and self.live.data.log and rule == "C4":
                (g,) = facts.clock_groups(self.live.data.log, rule)
            if g and (not rule or g.rule == rule):
                if key == "group":
                    require(number <= min(2, len(g.leaders)), "本轮没有这一组。")
                    return self._show(self._manual(g, g.leaders[number - 1]), child=True)
                return self._show(self._occurrence(g, key, number), child=True)
            require(not self.live and rule and key != "group", "请先核对当前规则并选择报告。")
            self._reset()
            self.question = text
            return self._show(self._answer(text if self.board.is_directory else rule, (key, number)))
        follow = self._follow(q)
        if follow is not None:
            if follow is self.page or (self.live and self.live.token):
                return follow.render()  # Repeating an error or a one-use request must not pollute history.
            return self._show(follow, child=True)
        if q in ("准备定位", "/focus"):
            return self._show(_page(["请先关联现场，并选择一个可定位对象。"]), child=True)
        if q == "生成命令" or q in ACTIONS["生成命令"]:
            return self._show(
                _page(["当前没有可用的预览。请先输入“规划 Flow”并核对顶层名和入口。"]), child=True
            )
        if self.live:
            if self.live.data.log and q in WAVE:
                return self._show(
                    _page(["这份 C4 登记未绑定原始波形。请单独关联同次仿真的波形记录。"]), child=True
                )
            if (self.live.data.log and q == "c4") or (not self.live.data.log and q in WAVE):
                self._reset()
                return self._show(self._live_home())
            return self._show(
                _page(["当前仅查看已登记的材料。输入“返回”查看可选操作，或“断开现场”。"]), child=True
            )
        self._reset()
        self.question = text
        return self._show(self._answer(text))

    def submit(self, text: str) -> list:
        if self.closed:
            return []
        try:
            pending = bool(self.live and self.live.token)
            if pending:
                self.live.revoke()
            if not text.strip():
                return []
            require(len(text) <= 2048 and clean(text) == text, "请只输入一行有效文本。")
            return self._dispatch(text.strip(), pending)
        except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
            from dft_agent.console.messages import problem

            return self._show(_page([clean(problem(exc))], unresolved=True), child=not self.lost)
