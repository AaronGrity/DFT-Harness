"""Keyboard-first, local DFT console. No terminal emulation or network services."""

import curses
import locale
import os
import signal
from pathlib import Path

from dft_agent.console.messages import problem
from dft_agent.console.present import diagram_lines, scope
from dft_agent.console.text import cells, fit, pad, width, wrap
from dft_agent.console.views import APP_NAME, EXAMPLES, VIEWS, Line
from dft_agent.core.errors import require
from dft_agent.core.text import clean

PROMPTS = {
    "/": "问题",
    "f": "定位 ID 或名称",
    "o": "工程 JSON 或 ssn / stack",
    "l": "独立日志",
    "w": "诊断 JSON",
    "e": "复核单另存为",
    "g": "时间 ps",
}
HELP = [
    Line("键盘操作  ·  ? 或 Esc 返回", "title"),
    Line("浏览", "head"),
    Line("1–7   诊断、拓扑、阶段、功能、证据、波形、架构"),
    Line("Tab / Shift-Tab   前后切页     ↑ ↓ 或 k j   选择条目"),
    Line("Enter   按当前条目诊断      Esc   返回      z   展开详情"),
    Line("PgUp / PgDn 或 u d   翻页    Home / End   首末条目"),
    Line("m   切换鼠标，可点选页签、列表和波形时刻。默认保留终端选区复制。"),
    Line("定位与复核", "head"),
    Line("/   输入问题，清空后回车恢复推荐     f   按 ID 或名称定位"),
    Line("空格   在功能页固定对照项      e   导出当前检查的复核单"),
    Line("h   返回工作目录，按名称选择输入，Enter 打开。切换时清空原有证据。"),
    Line("o   打开工程描述     l   另开独立日志     p   显式切换到示例"),
    Line("w   加载波形报告     r   重读输入并重新匹配问题"),
    Line("波形", "head"),
    Line("← →   跳事件    [ ]   前后 1 ps    g   跳到指定时间"),
    Line("+ -   缩放    v   参考开关    0   回到重点时刻"),
    Line("只读边界", "head"),
    Line("交互页不调模型、不启动 EDA。只在明确导出时新建复核单。"),
    Line("Ctrl-U   清空输入     Ctrl-C 或 Esc   取消输入     q   退出", "muted"),
]


def _plot(trace, lo, hi, n):
    """Keep a visible marker for transitions narrower than one terminal cell."""
    symbols = {"0": "▁", "1": "▔", "X": "X", "Z": "Z"}
    points = trace.points
    out = []
    j = 1
    while j < len(points) and points[j][0] <= lo:
        j += 1
    for col in range(n):
        t = lo + (hi - lo) * col // (n - 1)
        before = j
        while j < len(points) and points[j][0] <= t:
            j += 1
        v = points[j - 1][1]
        if j - before > 1:
            out.append("◆")
        elif j != before and v in ("0", "1"):
            out.append("╱" if v == "1" else "╲")
        else:
            out.append(symbols[v])
    return "".join(out)


def _wave_lines(c, n):
    wave = c.wave
    lo, hi = c.window
    compare = c.reference
    yield Line(f"{c.time} ps   /   {lo} – {hi} ps   ·   " + ("实测/参考" if compare else "实测"), "title")
    yield Line(wave.origin + " · 不计入工程通过状态", "warn")
    name_size = min(17, max(4, n // 4))
    values = 5 if compare else 3
    space = name_size + values
    count = n - space
    mark = ((c.time - lo) * (count - 1) + (hi - lo) - 1) // (hi - lo)
    yield Line(" " * (space + mark) + "▼", "cursor")
    for tr in wave.rows:
        observed = tr.at(c.time)
        ref = wave.at(tr.name, c.time, True) if compare else None
        reading = f"{observed}/{ref}" if ref else observed
        tone = "warn" if observed in ("X", "Z") else "danger" if ref and observed != ref else "accent"
        yield Line(pad(tr.name, name_size - 1) + " " + pad(reading, values) + _plot(tr, lo, hi, count), tone)
    yield Line(" " * (space + mark) + "▲", "cursor")
    yield Line("▁ 低  ▔ 高  X 未知  Z 高阻  ◆ 同列多次变化", "muted")


def body_lines(w, room):
    rows = []
    if w.view == "wave" and w.cursor:
        rows.extend(_wave_lines(w.cursor, room))
    if w.view == "architecture" or w.view == "design" and w.scene["nodes"]:
        rows.extend(diagram_lines(w))
    extra = w.detail()
    if w.view == "wave" and w.cursor:
        del extra[1]
    rows.extend(extra)
    lines = []
    for item in rows:
        text = clean(item.text)
        if width(text) <= room:
            lines.append(Line(text, item.tone))
        else:
            lines.extend(Line(part, item.tone) for part in wrap(text, room))
    return lines


# foreground, background, bold. Fall back to 8 colors or monochrome attributes.
PALETTE = {
    "body": (252, 234, False),
    "muted": (246, 234, False),
    "title": (231, 234, True),
    "accent": (80, 234, False),
    "head": (81, 234, True),
    "ok": (114, 234, False),
    "warn": (222, 234, False),
    "danger": (210, 234, True),
    "code": (153, 234, False),
    "cursor": (220, 234, True),
    "line": (239, 234, False),
    "brand": (233, 80, True),
    "header": (231, 236, True),
    "link": (153, 236, False),
    "tab": (250, 236, False),
    "active": (233, 81, True),
    "selected": (231, 24, True),
    "footer": (253, 236, False),
    "prompt": (233, 222, True),
    "hint": (80, 236, True),
}
LOW = {
    "head": 6,
    "accent": 6,
    "code": 6,
    "muted": 7,
    "danger": 1,
    "warn": 3,
    "cursor": 3,
    "ok": 2,
    "line": 4,
    "link": 6,
}


def palette():
    colorful = curses.has_colors() and "NO_COLOR" not in os.environ and not os.environ.get("DFT_MONO")
    if colorful:
        curses.start_color()
    result = {}
    for idx, (name, (foreground, background, bold)) in enumerate(PALETTE.items(), 1):
        fg, bg = foreground, background
        attr = curses.A_BOLD if bold else 0
        reverse = name in ("brand", "selected", "active", "prompt")
        if colorful and idx < curses.COLOR_PAIRS:
            if curses.COLORS < 256:
                fg, bg = (0, 6) if reverse else (LOW.get(name, 7), 0)
            try:
                curses.init_pair(idx, fg, bg)
                attr |= curses.color_pair(idx)
            except curses.error:
                if reverse:
                    attr |= curses.A_REVERSE
        elif reverse:
            attr |= curses.A_REVERSE
        elif name in ("head", "hint"):
            attr |= curses.A_UNDERLINE
        result[name] = attr
    return result


class Terminal:
    def __init__(self, board, mouse=False):
        self.board = board
        self.running = True
        self.want_mouse = mouse
        self.mouse = False
        self.hits = []
        self.time_hit = None
        self.help = False
        self.picking = None
        self.full = False
        self.offset = 0
        self.page = 12
        self.prompt = None
        self.buffer = ""
        self.index = 0
        self.message = ""
        self.error = False

    def notify(self, msg, error=False):
        self.message = clean(msg)
        self.error = error

    def _change(self, new):
        self.board = new
        self.offset = 0
        self.full = False
        self.picking = None
        self.notify(f"已打开  {new.title}   ·   {new.origin}")

    def _apply(self, kind, text):
        w = self.board
        if kind == "/":
            w.search(text)
        elif kind == "f":
            rows = w.choices()
            term = text.casefold()
            matches = (
                [x for x in rows if x.key == text]
                or [x for x in rows if x.key.casefold() == term]
                or [x for x in rows if term in " ".join(x[:3]).casefold()]
            )
            require(matches, "本页没有匹配条目")
            require(not w.browsing or len(matches) == 1, "匹配到多个文件，请输入相对路径或用方向键选择。")
            w.select(matches[0].key)
        elif kind in ("o", "l", "w"):
            self._change(w.open_input({"o": "project", "l": "log", "w": "wave"}[kind], text))
        elif kind == "e":
            w.export(Path(text))
            self.notify("复核单已新建。请按工程要求保管。")
        elif kind == "g" and w.cursor:
            require(
                text.isascii()
                and text.isdecimal()
                and len(text) <= 15
                and w.cursor.wave.start <= int(text) <= w.cursor.wave.end,
                "时间必须在波形窗口内",
            )
            w.cursor.jump(int(text))
        self.offset = 0

    def activate(self):
        new = self.board.activate()
        if new is not None:
            self._change(new)

    def edit(self, key):
        if key in ("\x1b", "\x03"):
            self.prompt = None
            return
        if key in ("\n", "\r", curses.KEY_ENTER):
            kind, text = self.prompt, self.buffer.strip()
            self.prompt = None
            if kind == "/" or text:
                self._apply(kind, text)
            return
        if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            if self.index > 0:
                self.index -= 1
                self.buffer = self.buffer[: self.index] + self.buffer[self.index + 1 :]
        elif key in (curses.KEY_LEFT, "\x02"):
            self.index = max(0, self.index - 1)
        elif key in (curses.KEY_RIGHT, "\x06"):
            self.index = min(len(self.buffer), self.index + 1)
        elif key in (curses.KEY_HOME, "\x01"):
            self.index = 0
        elif key in (curses.KEY_END, "\x05"):
            self.index = len(self.buffer)
        elif key == curses.KEY_DC:
            self.buffer = self.buffer[: self.index] + self.buffer[self.index + 1 :]
        elif key == "\x15":
            self.index = 0
            self.buffer = ""
        elif (
            isinstance(key, str)
            and key.isprintable()
            and len(self.buffer) < (600 if self.prompt == "/" else 4096)
        ):
            self.buffer = self.buffer[: self.index] + key + self.buffer[self.index :]
            self.index += 1

    def key(self, key):
        if key == curses.KEY_RESIZE:
            return
        self.message = ""
        try:
            self._key(key)
        except Exception as exc:
            self.notify(problem(exc), True)

    def configure_mouse(self, enable):
        self.mouse = False
        try:
            mask = (
                curses.BUTTON1_CLICKED
                | curses.BUTTON1_DOUBLE_CLICKED
                | curses.BUTTON1_PRESSED
                | curses.BUTTON4_PRESSED
                | getattr(curses, "BUTTON5_PRESSED", 0)
            )
            available, _ = curses.mousemask(mask if enable else 0)
            self.mouse = bool(available) and enable
            if self.mouse:
                curses.mouseinterval(100)
        except curses.error:
            pass
        if enable and not self.mouse:
            self.notify("当前终端未提供鼠标事件，可继续用键盘操作。", True)
        else:
            self.notify(
                "鼠标已开启 · 点选页签、列表和波形，按 m 关闭"
                if self.mouse
                else "鼠标已关闭 · 可用终端选择文本"
            )

    def click(self, x, y, state):
        if self.prompt or self.help or self.picking is not None:
            return
        if state & (curses.BUTTON4_PRESSED | getattr(curses, "BUTTON5_PRESSED", 0)):
            self.offset = max(0, self.offset + (-3 if state & curses.BUTTON4_PRESSED else 3))
            return
        if not state & (curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED | curses.BUTTON1_PRESSED):
            return
        for row, left, right, kind, key in self.hits:
            if row == y and left <= x < right:
                if kind == "view":
                    self.board.go(key)
                elif kind == "stage":
                    self.board.go("stages", key)
                elif kind == "choice":
                    self.board.select(key)
                    if state & curses.BUTTON1_DOUBLE_CLICKED:
                        self.activate()
                self.offset = 0
                return
        if self.time_hit and self.board.view == "wave" and self.board.cursor:
            left, right, top, bottom = self.time_hit
            if top <= y < bottom and left <= x <= right:
                c = self.board.cursor
                lo, hi = c.window
                c.jump(lo + round((hi - lo) * (x - left) / (right - left)))

    def _key(self, key):
        w = self.board
        if key == curses.KEY_MOUSE:
            if self.mouse:
                try:
                    _, x, y, _, state = curses.getmouse()
                    self.click(x, y, state)
                except curses.error:
                    pass
            return
        if self.prompt:
            self.edit(key)
            return
        if key in ("q", "\x03"):
            self.running = False
            return
        if self.picking is not None:
            if key in ("\x1b", "p"):
                self.picking = None
                self.offset = 0
                return
            if key in (curses.KEY_DOWN, "j", curses.KEY_UP, "k"):
                self.picking = (self.picking + (1 if key in (curses.KEY_DOWN, "j") else -1)) % len(EXAMPLES)
                return
            if key in list("123456"):
                self.picking = int(key) - 1
            elif key not in ("\n", "\r", curses.KEY_ENTER):
                return
            self._change(w.example(list(EXAMPLES)[self.picking]))
            return
        if key == "?" or (key == "\x1b" and self.help):
            self.help = not self.help
            self.offset = 0
        elif key in (curses.KEY_NPAGE, "d") or self.help and key in (curses.KEY_DOWN, "j"):
            self.offset += max(1, self.page - 2)
        elif key in (curses.KEY_PPAGE, "u") or self.help and key in (curses.KEY_UP, "k"):
            self.offset = max(0, self.offset - max(1, self.page - 2))
        elif self.help:
            return
        elif key == "h":
            self._change(w.home())
        elif key == "m":
            self.configure_mouse(not self.mouse)
        elif key in PROMPTS:
            if key == "g" and not (w.view == "wave" and w.cursor):
                return
            self.prompt = key
            self.buffer = w.query if key == "/" else ""
            self.index = len(self.buffer)
        elif key == "p":
            self.picking = list(EXAMPLES).index(w.scene["kind"]) if w.is_example else 0
            self.offset = 0
        else:
            self.offset = 0
            if key in list("1234567"):
                w.go(list(VIEWS)[int(key) - 1])
            elif key in ("j", curses.KEY_DOWN, "k", curses.KEY_UP, curses.KEY_HOME, curses.KEY_END):
                w.move(
                    {curses.KEY_HOME: -(10**7), curses.KEY_END: 10**7, "j": 1, curses.KEY_DOWN: 1}.get(
                        key, -1
                    )
                )
            elif key in ("\n", "\r", curses.KEY_ENTER):
                self.activate()
            elif key == " ":
                w.pin()
            elif key == "\x1b":
                w.back()
            elif key in ("\t", curses.KEY_BTAB):
                w.tab(1 if key == "\t" else -1)
            elif key == "z":
                self.full = not self.full
            elif key == "r":
                self._change(w.refresh())
            elif w.view == "wave" and w.cursor:
                c = w.cursor
                if key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                    c.event(1 if key == curses.KEY_RIGHT else -1)
                elif key in ("[", "]"):
                    c.jump(c.time + (1 if key == "]" else -1))
                elif key in ("+", "=", "-"):
                    c.zoom(-1 if key == "-" else 1)
                elif key == "0":
                    c.reset()
                elif key == "v":
                    c.toggle()
            elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                w.tab(1 if key == curses.KEY_RIGHT else -1)

    def draw(self, screen, styles):
        self.hits = []
        self.time_hit = None
        h, n = screen.getmaxyx()
        screen.bkgd(" ", styles["body"])
        screen.erase()

        def put(y, x, txt, tone="body", size=None):
            if 0 <= y < h and 0 <= x < n:
                limit = n - x - int(y == h - 1)
                if size is not None:
                    limit = min(limit, size)
                out = fit(clean(txt), limit)
                if out:
                    try:
                        screen.addstr(y, x, out, styles[tone])
                    except curses.error:
                        # The terminal may resize between getmaxyx() and addstr().
                        pass

        def band(y, tone):
            put(y, 0, " " * (n - 1 if y == h - 1 else n), tone)

        def cursor(show):
            try:
                curses.curs_set(int(show))
            except curses.error:
                pass

        cursor(False)
        if h < 10 or n < 38:
            put(0, 0, "DFT · 最小 38 × 10", "title")
            put(1, 0, "请放大窗口，按 q 退出", "warn")
            screen.refresh()
            return
        w = self.board
        compact = h < 18 or n < 70
        rows = w.choices()
        selected = next((i for i, item in enumerate(rows) if item.key == w.selected), 0)
        band(0, "header")
        brand = " DFT " if n < 80 else f" {APP_NAME} "
        put(0, 0, brand, "brand")
        status = " 只读 " if compact else (" " + w.origin + "   ·  只读 ")
        put(0, len(brand), "  " + w.title, "header", n - len(brand) - width(status))
        put(0, n - width(status), status, "link")
        y = 1
        if not compact:
            put(y, 2, w.stats, "body", n - 25)
            put(y, n - 23, " / 提问    m 鼠标" + ("开" if self.mouse else "关"), "accent")
            y += 1
        else:
            put(y, 1, w.origin + "  " + w.stats, "muted")
            y += 1
        band(y, "tab")
        wide = n >= 70
        x = 1
        for i, (v, title) in enumerate(VIEWS.items(), 1):
            label = f" {i} {title} " if wide else f"{i}{title}"
            if i > 1 and not wide:
                x += 1
            self.hits.append((y, x, x + width(label), "view", v))
            put(y, x, label, "active" if w.view == v else "tab")
            x += width(label) + (1 if n >= 85 else 0)
        y += 1
        if not compact:
            stages = w.scene["stages"]
            if not self.help and self.picking is None and w.view in ("overview", "stages") and stages:
                put(y, 2, "阶段", "muted")
                capacity = min(len(stages), n - 12)
                focus = w.selected if w.view == "stages" else w.current.get("stage")
                index = next((i for i, r in enumerate(stages) if r["id"] == focus), 0)
                start = max(0, min(index - capacity // 2, len(stages) - capacity))
                box = min(3, (n - 12) // capacity)
                symbols = {
                    "PASS": ("■", "ok"),
                    "BLOCKED": ("×", "danger"),
                    "FAIL": ("×", "danger"),
                    "INCOMPLETE": ("!", "warn"),
                    "UNVERIFIED": ("□", "muted"),
                    "PLANNED": ("·", "muted"),
                }
                for i, row in enumerate(stages[start : start + capacity]):
                    sym, tone = symbols.get(row["state"], ("?", "warn"))
                    x = 8 + box * i
                    self.hits.append((y, x, x + box, "stage", row["id"]))
                    put(y, x, sym.center(box), "selected" if row["id"] == focus else tone)
                if len(stages) > capacity:
                    put(y, n - 3, "…", "muted")
            y += 1
        left = (
            0
            if self.full or self.help or self.picking is not None or compact
            else min(40, max(22, n * 28 // 100))
        )
        if left and w.view in ("stages", "design", "tools"):
            left = min(46, max(left, n * 33 // 100))
        head = y
        y += 1
        last = h - 3
        available = last - y + 1
        self.page = available
        if left:
            put(head, 2, f"{w.list_title}  {selected + 1 if rows else 0}/{len(rows)}", "head", left - 2)
            for i in range(head, last + 1):
                put(i, left, "│", "line")
            start = max(0, min(selected - available // 2, len(rows) - available))
            for i, item in enumerate(rows[start : start + available], start):
                line_y = y + i - start
                self.hits.append((line_y, 1, left, "choice", item.key))
                tag = item.tag if width(item.tag) <= left // 2 - 1 else ""
                if item.key == w.selected:
                    put(
                        line_y,
                        1,
                        pad("› " + fit(item.label, left - 5 - width(tag)), left - 4 - width(tag))
                        + " "
                        + tag
                        + " ",
                        "selected",
                        left - 1,
                    )
                else:
                    put(line_y, 3, item.label, "body", left - 5 - width(tag))
                    put(line_y, left - 2 - width(tag), tag, item.tone)
            if w.browsing and len(rows) + 6 <= available:
                yy = y + len(rows) + 2
                put(yy, 2, "打开本地材料", "head")
                put(yy + 1, 2, "o  工程描述", "body")
                put(yy + 2, 2, "l  独立日志", "body")
                put(yy + 3, 2, "w  波形报告", "body")
            elif w.view == "overview" and not w.is_directory and len(rows) + 7 <= available:
                yy = y + len(rows) + 2
                if w.scene["origin"] in ("unbound-log", "unbound-wave"):
                    put(yy, 2, "输入来源", "head")
                    put(yy + 1, 2, w.title, "body", left - 3)
                    put(yy + 2, 2, "尚未关联工程阶段", "muted", left - 3)
                else:
                    put(yy, 2, "工程范围", "head")
                    put(yy + 1, 2, w.scene["project_id"], "body", left - 3)
                    put(
                        yy + 2,
                        2,
                        f"{len(w.scene['nodes'])} 个实例 · {len(w.scene['stages'])} 个阶段",
                        "muted",
                        left - 3,
                    )
                    put(yy + 3, 2, "选中  " + scope(w.current), "muted", left - 3)
                if yy + 8 <= last:
                    put(yy + 5, 2, "常用操作", "head")
                    put(yy + 6, 2, "h  工作目录", "body")
                    put(yy + 7, 2, "o  打开工程", "body")
                    if w.exportable:
                        put(yy + 8, 2, "e  导出复核单", "body")
        x = left + 2 if left else 1
        space = n - x - 1
        if self.picking is not None:
            heading = "示例工程   ·   切换后清空当前工程视图"
            rows_to_show = [
                Line(f" {i + 1}   {title}   ", "selected" if i == self.picking else "body")
                for i, title in enumerate(EXAMPLES.values())
            ]
            self.offset = max(0, self.picking - available + 1)
        elif self.help:
            heading = f"{APP_NAME}  /  使用帮助"
            rows_to_show = [Line(chunk, ln.tone) for ln in HELP for chunk in wrap(ln.text, space)]
        else:
            heading = (
                "工作目录   /   选择输入"
                if w.browsing
                else VIEWS[w.view] + "   /   " + (w.selected or "暂无条目")
            )
            rows_to_show = body_lines(w, space)
        total = len(rows_to_show)
        self.offset = min(self.offset, max(0, total - available))
        meter = (
            f"{self.offset + 1}–{min(total, self.offset + available)} / {total}" if total > available else ""
        )
        put(head, x, heading, "muted", space - width(meter) - 1)
        put(head, n - width(meter) - 2, meter, "muted")
        for k, ln in enumerate(rows_to_show[self.offset : self.offset + available]):
            yy = y + k
            put(yy, x, ln.text, ln.tone, space)
            if ln.tone == "head" and width(ln.text) + 5 < space:
                offset = width(ln.text) + 2
                put(yy, x + offset, "─" * (space - offset - 1), "line")
        if not self.help and self.picking is None and w.view == "wave" and w.cursor:
            marker = next(
                (line.text.index("▼") for line in rows_to_show if line.tone == "cursor" and "▼" in line.text),
                None,
            )
            if marker is not None:
                first = next(i for i, line in enumerate(rows_to_show) if line.tone == "cursor")
                first_x = x + min(17, max(4, space // 4)) + (5 if w.cursor.reference else 3)
                self.time_hit = (
                    first_x,
                    x + space - 1,
                    max(y, y + first + 1 - self.offset),
                    min(last + 1, y + first + 1 + len(w.cursor.wave.rows) - self.offset),
                )
                for row in range(first + 1, first + 1 + len(w.cursor.wave.rows)):
                    pos = row - self.offset
                    if 0 <= pos < available:
                        screen.chgat(y + pos, x + marker, 1, styles["prompt"])
        if total > available:
            thumb = max(1, available * available // total)
            start = (available - thumb) * self.offset // (total - available)
            for k in range(available):
                put(
                    y + k,
                    n - 1,
                    "▐" if start <= k < start + thumb else "│",
                    "accent" if start <= k < start + thumb else "line",
                )
        if self.help:
            desc = "  PgUp/PgDn 翻页    ? 或 Esc 返回"
        elif self.picking is not None:
            desc = "  1–6 选择示例    Esc 取消    合成记录不能用于项目签核"
        elif w.view == "wave" and w.cursor:
            desc = "  ← → 跳事件  [ ] 1ps  +/- 缩放  g 时间  v 参考  0 复位  w 导入"
        elif w.browsing:
            desc = "  ↑↓ 选择   Enter 打开   f 查找文件   / 提问   r 刷新"
        elif w.view == "tools":
            desc = "  空格 固定对照    Enter 检查当前功能    f 定位    Esc 返回"
        else:
            desc = "  ↑↓ 选择   Enter 诊断   Tab 切页   f 定位   z 展开   Esc 返回"
        put(
            h - 2,
            0,
            "  " + self.message if self.message else desc,
            ("warn" if self.error else "ok") if self.message else "muted",
        )
        band(h - 1, "footer")
        if self.prompt:
            prefix = " " + PROMPTS[self.prompt] + "  "
            put(h - 1, 0, prefix, "prompt")
            room = n - width(prefix) - 3
            value = self.buffer[: self.index]
            used = width(value)
            cut = 0
            while used > room:
                used -= cells(value[cut])
                cut += 1
            put(h - 1, width(prefix), self.buffer[cut:], "footer")
            cursor(True)
            screen.move(h - 1, min(n - 2, width(prefix) + used))
        else:
            summary = (
                " / 提问   h 目录   o 工程   l 日志   w 波形   e 导出   r 刷新"
                if n >= 84
                else " / 提问  h 目录  o 工程  l 日志  u/d 翻页"
            )
            put(h - 1, 0, summary, "footer", n - 17)
            put(h - 1, n - 16, " ? 帮助  q 退出", "hint")
        screen.refresh()

    def loop(self, screen):
        styles = palette()
        screen.keypad(True)
        if self.want_mouse:
            self.configure_mouse(True)
        while self.running:
            self.draw(screen, styles)
            try:
                key = screen.get_wch()
            except KeyboardInterrupt:
                if self.prompt:
                    key = "\x03"
                else:
                    return
            except curses.error:
                return
            self.key(key)


def terminal(board, mouse=False):
    # Many batch and SSH login environments set LC_ALL=C. Change only this
    # process's character classification so ncurses measures Chinese cells.
    for choice in ("", "C.UTF-8", "C.utf8", "en_US.UTF-8"):
        try:
            locale.setlocale(locale.LC_CTYPE, choice)
        except locale.Error:
            continue
        if "utf" in locale.nl_langinfo(locale.CODESET).lower():
            break
    else:
        require(False, "请使用 UTF-8 终端，例如 LANG=C.UTF-8 ./dft")
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(100)

    def finish(signum, frame):
        raise SystemExit(128 + signum)

    previous = {sig: signal.signal(sig, finish) for sig in (signal.SIGHUP, signal.SIGTERM)}
    try:
        curses.wrapper(Terminal(board, mouse).loop)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
