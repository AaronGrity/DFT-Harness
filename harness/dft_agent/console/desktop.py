"""Native, local Tk workbench. The widgets dispatch only read-only workspace actions."""

import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from dft_agent.console.canvas import (
    BLUE,
    INK,
    LIGHT,
    MONO,
    MUTED,
    NAVY,
    PAPER,
    RED,
    SANS,
    TEAL,
    Chart,
)
from dft_agent.console.messages import problem
from dft_agent.console.text import fit
from dft_agent.console.views import APP_NAME, EXAMPLES, VIEWS
from dft_agent.core.errors import require
from dft_agent.core.resources import HOME
from dft_agent.core.text import clean

BG = "#eaf0f6"
LINE = "#dce6ee"
ACTIVE = "#e3f1ff"
SELECT = "#dcedff"
SOFT = "#f3f7fb"
STATIC = {
    "body": INK,
    "title": INK,
    "head": BLUE,
    "muted": MUTED,
    "ok": TEAL,
    "accent": TEAL,
    "warn": "#a35c09",
    "danger": RED,
    "code": "#255384",
}


def new_root():
    # Fallback font is private to this process. Do not touch the user's font settings.
    config = (HOME if HOME.is_dir() else HOME.parent) / "fonts" / "console-fonts.conf"
    if config.is_file():
        os.environ.setdefault("FONTCONFIG_FILE", str(config))
    root = tk.Tk(className="DftWorkbench")
    root.title(f"{APP_NAME}  ·  Tessent")
    root.configure(bg=BG)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    width, height = min(1360, sw - 42), min(900, sh - 76)
    root.geometry(f"{width}x{height}+{max(0, (sw - width) // 2)}+{max(0, (sh - height) // 2 - 14)}")
    root.minsize(min(880, sw - 16), min(600, sh - 46))
    return root


def font(n=14, bold=False, mono=False):
    return (MONO if mono else SANS, -n, "bold" if bold else "normal")


def label(parent, text="", fg=INK, bg=PAPER, size=14, bold=False, **kw):
    return tk.Label(parent, text=text, fg=fg, bg=bg, font=font(size, bold), bd=0, padx=0, pady=0, **kw)


def button(parent, text, command, theme="light", **kw):
    colors = {
        "light": (LIGHT, INK, "#dceaf7"),
        "dark": ("#24455f", "#e7f5ff", "#2f5876"),
        "primary": (BLUE, PAPER, "#154ea8"),
        "teal": ("#0d817b", PAPER, "#05695f"),
    }
    bg, fg, hover = colors[theme]
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        relief="flat",
        bd=0,
        highlightthickness=0,
        cursor="hand2",
        padx=11,
        pady=7,
        font=font(13, True),
        **kw,
    )


def entry(parent, var, **kw):
    return tk.Entry(
        parent,
        textvariable=var,
        font=font(14),
        bg=SOFT,
        fg=INK,
        insertbackground=INK,
        highlightthickness=1,
        highlightbackground=LINE,
        highlightcolor=BLUE,
        relief="flat",
        bd=4,
        selectbackground=BLUE,
        selectforeground=PAPER,
        **kw,
    )


class Desktop:
    def __init__(self, root, board):
        self.root = root
        self.board = board
        self.query = tk.StringVar(root)
        self.jump = tk.StringVar(root)
        self.find = tk.StringVar(root)
        self.status = tk.StringVar(root)
        self.mapping = {}
        self._height = 0
        self._draw_pending = None
        self._style()
        self._header()
        self._navigation()
        self._footer()
        self._panels()
        self.load(board)
        self.root.bind("<KeyPress>", self.key, add="+")
        self.root.bind("<Configure>", self._resize, add="+")
        self.root.protocol("WM_DELETE_WINDOW", root.destroy)
        self.tree.focus_set()

    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(
            "Dft.Treeview",
            font=font(13),
            background=PAPER,
            fieldbackground=PAPER,
            foreground=INK,
            borderwidth=0,
            rowheight=34,
            relief="flat",
        )
        s.layout("Dft.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        s.map("Dft.Treeview", background=[("selected", SELECT)], foreground=[("selected", "#114f9b")])
        s.configure(
            "Dft.TCombobox",
            arrowsize=14,
            arrowcolor=MUTED,
            padding=5,
            borderwidth=1,
            fieldbackground=SOFT,
            foreground=INK,
            bordercolor=LINE,
            background=SOFT,
        )
        s.map(
            "Dft.TCombobox",
            fieldbackground=[("readonly", SOFT)],
            selectbackground=[("readonly", SOFT)],
            selectforeground=[("readonly", INK)],
        )
        s.configure(
            "Vertical.TScrollbar",
            arrowsize=10,
            width=10,
            borderwidth=0,
            background="#bbcddd",
            troughcolor=SOFT,
            arrowcolor=MUTED,
            lightcolor=SOFT,
            darkcolor=SOFT,
        )
        self.root.option_add("*TCombobox*Listbox.font", font(14))

    def _header(self):
        top = tk.Frame(self.root, bg=NAVY, height=62)
        top.pack(fill="x")
        top.pack_propagate(False)
        mark = tk.Canvas(top, bg=NAVY, height=38, width=38, highlightthickness=0)
        mark.pack(side="left", padx=(20, 9))
        for y in (24, 17, 10):
            mark.create_polygon(
                2,
                y,
                18,
                y - 7,
                34,
                y,
                18,
                y + 7,
                outline=NAVY,
                fill={24: "#248d91", 17: "#40b4b0", 10: "#70dfc8"}[y],
            )
        label(top, APP_NAME, PAPER, NAVY, 19, True).pack(side="left")
        label(top, "TESSENT", "#82acc9", NAVY, 12, True).pack(side="left", padx=(12, 16))
        self.export_btn = button(top, "导出复核单", self.save, "teal", disabledforeground="#95c4c4")
        self.export_btn.pack(side="right", padx=(6, 18))
        for title, fn in [
            ("刷新", self.refresh),
            ("波形报告", lambda: self.open_file("wave")),
            ("独立日志", lambda: self.open_file("log")),
            ("打开工程", lambda: self.open_file("project")),
        ]:
            button(top, title, fn, "dark").pack(side="right", padx=4)
        self.home_btn = button(top, "工作目录", self.home, "dark")
        self.home_btn.pack(side="right", padx=4)
        self.badge = label(top, "只读", "#80e1c6", NAVY, 13, True)
        self.badge.pack(side="left", padx=(8, 4))

        bar = tk.Frame(self.root, bg=PAPER, height=59)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        label(bar, "工程", MUTED, PAPER, 13, True).pack(side="left", padx=(21, 10))
        self.project = ttk.Combobox(bar, state="readonly", style="Dft.TCombobox", width=22, font=font(14))
        self.project.pack(side="left")
        self.project.bind("<<ComboboxSelected>>", self.choose_example)
        self.origin = label(bar, "", TEAL, PAPER, 13, True)
        self.origin.pack(side="left", padx=(15, 12))
        button(bar, "诊断", self.search, "primary").pack(side="right", padx=(7, 18))
        self.searchbox = entry(bar, self.query)
        self.searchbox.pack(side="right", fill="x", expand=True, ipady=2)
        self.searchbox.bind("<Return>", lambda e: self.search())
        label(bar, "问题 / 实例 / 阶段", MUTED, PAPER, 12).pack(side="right", padx=(10, 9))

    def _navigation(self):
        nav = tk.Frame(self.root, bg=PAPER)
        nav.pack(fill="x")
        self.tabs = {}
        for i, (key, title) in enumerate(VIEWS.items(), 1):
            parent = tk.Frame(nav, bg=PAPER)
            parent.pack(side="left", padx=(15 if i == 1 else 2, 2))
            tab = tk.Button(
                parent,
                text=f"{i}   {title}",
                font=font(14, True),
                fg=MUTED,
                bg=PAPER,
                bd=0,
                highlightthickness=0,
                relief="flat",
                activebackground=SOFT,
                cursor="hand2",
                padx=14,
                pady=10,
                command=lambda key=key: self.go(key),
            )
            tab.pack()
            line = tk.Frame(parent, height=3, bg=PAPER)
            line.pack(fill="x")
            self.tabs[key] = (tab, line)
        self.stats = label(nav, "", MUTED, PAPER, 12)
        self.stats.pack(side="right", padx=(7, 20))
        tk.Frame(self.root, bg=LINE, height=1).pack(fill="x")

    def _footer(self):
        bar = tk.Frame(self.root, bg=NAVY, height=32)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        label(bar, "本地只读   /   未授权执行或签核", "#99dacc", NAVY, 12, True).pack(side="right", padx=19)
        self.feedback = label(bar, fg="#d5e7f7", bg=NAVY, size=12, textvariable=self.status)
        self.feedback.pack(side="left", padx=(17, 8))

    def _panels(self):
        inner = tk.Frame(self.root, bg=BG)
        inner.pack(fill="both", expand=True, padx=14, pady=13)
        self.side = tk.Frame(inner, bg=PAPER, width=278)
        self.side.pack(side="left", fill="y", padx=(0, 11))
        self.side.pack_propagate(False)
        head = tk.Frame(self.side, bg=PAPER)
        head.pack(fill="x", padx=15, pady=(16, 10))
        self.list_title = label(head, size=15, bold=True)
        self.list_title.pack(side="left")
        self.count = label(head, fg=MUTED, size=13)
        self.count.pack(side="right")
        row = tk.Frame(self.side, bg=PAPER)
        row.pack(fill="x", padx=13, pady=(0, 9))
        label(row, "筛选", MUTED, PAPER, 12).pack(side="left", padx=(0, 7))
        self.filterbox = entry(row, self.find, width=8)
        self.filterbox.pack(side="left", fill="x", expand=True)
        self.find.trace_add("write", lambda *_: self.populate())
        self.filterbox.bind("<Return>", self.first_match)
        area = tk.Frame(self.side, bg=PAPER)
        area.pack(fill="both", expand=True, padx=(3, 0), pady=(0, 5))
        self.tree = ttk.Treeview(
            area, show="tree", columns=("tag",), style="Dft.Treeview", selectmode="browse"
        )
        self.tree.column("#0", width=140, minwidth=90, anchor="w", stretch=True)
        self.tree.bind("<Configure>", self._size_columns)
        self.tree.column("tag", width=82, minwidth=45, anchor="e", stretch=False)
        for tone, fg in STATIC.items():
            self.tree.tag_configure(tone, foreground=fg)
        scroll = ttk.Scrollbar(area, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.chosen)
        self.tree.bind("<Double-Button-1>", lambda e: self.activate())
        self.tree.bind("<Return>", lambda e: self.activate())
        self.tree.bind("<space>", self.pin)

        self.main = tk.Frame(inner, bg=PAPER)
        self.main.pack(side="left", fill="both", expand=True)
        toolbar = tk.Frame(self.main, bg=PAPER, height=54)
        toolbar.pack(fill="x", padx=17)
        toolbar.pack_propagate(False)
        self.context = label(toolbar, "", MUTED, PAPER, 13, True)
        self.context.pack(side="left")
        self.back_btn = button(toolbar, "返回", self.back)
        self.back_btn.pack(side="right", padx=(7, 0))
        self.inspect_btn = button(toolbar, "按此项诊断", self.activate, "primary")
        self.pin_btn = button(toolbar, "固定对照", self.pin)
        self.controls = tk.Frame(toolbar, bg=PAPER)
        self.ref_btn = None
        self.wave_buttons = {}
        for key, text in [
            ("<", "前一事件"),
            (">", "后一事件"),
            ("+", " + "),
            ("-", " − "),
            ("0", "复位"),
            ("v", "参考"),
        ]:
            b = button(self.controls, text, lambda k=key: self.wave_action(k))
            b.pack(side="left", padx=2)
            self.wave_buttons[key] = b
            if key == "v":
                self.ref_btn = b
        self.timebox = entry(self.controls, self.jump, width=6)
        self.timebox.pack(side="left", padx=(6, 3))
        self.timebox.bind("<Return>", lambda e: self.seek())
        label(self.controls, "ps", MUTED, PAPER, 12).pack(side="left")
        self.chart = tk.Canvas(self.main, bg=SOFT, highlightthickness=0, bd=0, height=85, width=1)
        self.plot = Chart(self.chart)
        self.chart.bind("<Configure>", lambda e: self.queue_plot())
        self.chart.bind("<Button-1>", self.chart_click)
        self.chart.bind("<B1-Motion>", self.chart_drag)
        self.chart.bind("<Motion>", self.chart_hover)
        self.chart.bind("<Leave>", lambda e: self.hint())
        self.chart.bind("<Button-4>", lambda e: self.wave_action("+"))
        self.chart.bind("<Button-5>", lambda e: self.wave_action("-"))

        self.reading = tk.Frame(self.main, bg=PAPER)
        self.reading.pack(fill="both", expand=True, padx=(18, 5), pady=(6, 10))
        self.notes = tk.Text(
            self.reading,
            wrap="char",
            bg=PAPER,
            fg=INK,
            insertwidth=0,
            padx=2,
            pady=2,
            height=2,
            width=4,
            highlightthickness=0,
            bd=0,
            relief="flat",
            cursor="xterm",
            selectbackground=SELECT,
            selectforeground=INK,
            font=font(15),
        )
        scroll = ttk.Scrollbar(self.reading, command=self.notes.yview)
        scroll.pack(side="right", fill="y")
        self.notes.configure(yscrollcommand=scroll.set)
        self.notes.pack(side="left", fill="both", expand=True)
        for tone, fg in STATIC.items():
            big = tone in ("title", "head")
            size = {"title": 20, "head": 15, "muted": 13, "code": 13}.get(tone, 15)
            self.notes.tag_configure(
                tone,
                foreground=fg,
                font=font(size, big, tone == "code"),
                spacing1=10 if big else 3,
                spacing2=4,
                spacing3=6 if big else 4,
            )

    def load(self, board):
        self.board = board
        self.query.set(board.query)
        labels = ["示例 · " + name for name in EXAMPLES.values()]
        if board.is_example:
            self.project.configure(values=labels)
            self.project.current(list(EXAMPLES).index(board.scene["kind"]))
        else:
            self.project.configure(values=[board.title] + labels)
            self.project.current(0)
        self.origin.configure(text=board.origin)
        self.stats.configure(text=board.stats)
        self.redraw()

    def choose_example(self, event):
        index = self.project.current() - int(not self.board.is_example)
        if 0 <= index < len(EXAMPLES):
            self.load(self.board.example(list(EXAMPLES)[index]))
            self.tree.focus_set()

    def message(self, text, error=False):
        self.feedback.configure(fg="#ffca86" if error else "#d5e7f7")
        self.status.set(clean(text))

    def hint(self):
        if self.board.browsing:
            self.message("↑ ↓ 选择文件    Enter 打开    / 提问    F 筛选    Q 退出")
        elif self.board.view == "wave" and self.board.cursor:
            self.message("点击或拖动游标   ·   ← → 跳事件   ·   滚轮缩放   ·   输入时间后回车")
        elif self.board.view == "tools":
            self.message("空格固定一项后点选另一项对比   ·   回车查看诊断依据")
        else:
            self.message("1–7 切页    / 输入问题    F 筛选    Enter 进入诊断    Esc 返回    Q 退出")

    def open_file(self, kind):
        title = {"project": "打开工程描述", "log": "查看独立日志", "wave": "打开诊断结果"}[kind]
        kinds = (
            [("JSON", "*.json"), ("所有文件", "*")]
            if kind != "log"
            else [("日志", "*.log"), ("所有文件", "*")]
        )
        path = filedialog.askopenfilename(parent=self.root, title=title, filetypes=kinds)
        if path:
            self.open_path(kind, path)

    def open_path(self, kind, path):
        try:
            new = self.board.open_input(kind, path)
            self.load(new)
            self.message("已打开  " + new.title + "   ·   " + new.origin)
        except Exception as e:
            self.message(problem(e), True)

    def home(self):
        try:
            self.load(self.board.home())
            self.tree.focus_set()
        except Exception as e:
            self.message(problem(e), True)

    def refresh(self):
        try:
            self.load(self.board.refresh())
            self.message("已重新读取输入，并按问题重新匹配。")
        except Exception as e:
            self.origin.configure(text=self.board.origin)
            self.export_btn.configure(state="disabled")
            self.message("刷新失败，仍为原视图。" + problem(e), True)

    def save(self):
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出复核单到新文件",
            initialfile="dft-review.json",
            defaultextension=".json",
            confirmoverwrite=False,
        )
        if path:
            self.save_path(Path(path))

    def save_path(self, path):
        try:
            self.board.export(path)
            self.message(
                "复核单已新建   ·   " + self.board.current["action"]["name"] + "   ·   请按工程要求保管"
            )
        except Exception as e:
            self.message(problem(e), True)

    def search(self):
        try:
            self.board.search(self.query.get().strip())
            self.redraw()
            self.tree.focus_set()
        except Exception as e:
            self.message(problem(e), True)

    def go(self, view, key=None):
        self.board.go(view, key)
        self.redraw()
        self.tree.focus_set()

    def activate(self):
        try:
            if self.board.browsing:
                require(self.board.selected in self.mapping.values(), "请先选择列表中可见的文件。")
            new = self.board.activate()
            if new is not None:
                self.load(new)
            else:
                self.redraw()
        except Exception as e:
            self.message(problem(e), True)

    def back(self):
        self.board.back()
        self.redraw()

    def pin(self, event=None):
        self.board.pin()
        self.redraw()
        return "break"

    def seek(self):
        if not self.board.cursor:
            return
        cursor = self.board.cursor
        txt = self.jump.get().strip()
        try:
            require(
                txt.isascii()
                and txt.isdecimal()
                and len(txt) <= 15
                and cursor.wave.start <= int(txt) <= cursor.wave.end,
                "请输入当前波形窗口内的整数时间",
            )
            cursor.jump(int(txt))
            self.sync_wave()
            self.tree.focus_set()
            self.hint()
        except ValueError as e:
            self.message(problem(e), True)

    def wave_action(self, key):
        c = self.board.cursor
        if not c or self.board.view != "wave":
            return
        if key in ("<", ">"):
            c.event(1 if key == ">" else -1)
        elif key in ("[", "]"):
            c.jump(c.time + (1 if key == "]" else -1))
        elif key in ("+", "-"):
            c.zoom(1 if key == "+" else -1)
        elif key == "v":
            c.toggle()
        elif key == "0":
            c.reset()
        self.sync_wave()

    def sync_wave(self):
        c = self.board.cursor
        self.jump.set(str(c.time))
        self.ref_btn.configure(
            text="参考 ✓" if c.reference else "参考", state="normal" if c.wave.reference else "disabled"
        )
        self.queue_plot()

    def chart_click(self, e):
        hit = self.plot.at(e.x, e.y)
        if hit:
            self.go(*hit)
        else:
            self.chart_drag(e)

    def chart_drag(self, e):
        if self.board.view == "wave" and self.board.cursor:
            t = self.plot.time_at(e.x)
            if t is not None:
                self.board.cursor.jump(t)
                self.sync_wave()

    def chart_hover(self, e):
        item = self.plot.at(e.x, e.y)
        if item:
            self.message(VIEWS[item[0]] + "   /   " + item[1] + "    ·    点击查看")
        self.chart.configure(
            cursor="hand2" if item else "crosshair" if self.board.view == "wave" else "arrow"
        )

    def key(self, e):
        if e.keysym == "Escape":
            if isinstance(e.widget, tk.Entry):
                self.tree.focus_set()
            else:
                self.back()
            return "break"
        if isinstance(e.widget, (tk.Entry, ttk.Combobox)) or e.state & 0xC:
            return
        ch = e.char
        if ch in list("1234567"):
            self.go(list(VIEWS)[int(ch) - 1])
        elif ch in ("/", "f", "F"):
            box = self.searchbox if ch == "/" else self.filterbox
            box.focus_set()
            box.select_range(0, "end")
        elif ch == "q":
            self.root.destroy()
        elif ch == "r":
            self.refresh()
        elif ch == "h":
            self.home()
        elif self.board.view == "wave" and self.board.cursor:
            self.wave_action({"Left": "<", "Right": ">"}.get(e.keysym, ch))

    def populate(self):
        self.mapping.clear()
        self.tree.delete(*self.tree.get_children())
        selected = None
        needle = self.find.get().strip().casefold()
        for i, item in enumerate(self.board.choices()):
            if needle and needle not in " ".join(item[:3]).casefold():
                continue
            iid = str(i)
            self.mapping[iid] = item.key
            tag = item.tag if len(item.tag) < 14 else ""
            if self.board.view in ("architecture", "design"):
                tag = ""
            tone = item.tone if item.tone in ("ok", "warn", "danger") else "body"
            self.tree.insert("", "end", iid=iid, text=item.label, values=(tag + "  ",), tags=(tone,))
            if self.board.selected == item.key:
                selected = iid
        self.count.configure(text=str(len(self.mapping)) + " 项")
        if self.board.browsing:
            if not selected and len(self.mapping) == 1:
                selected = next(iter(self.mapping))
                self.board.select(self.mapping[selected])
            if needle:
                self.detail()
                if not selected:
                    self.message("请从匹配结果中选择文件，或清空筛选。", True)
            else:
                self.inspect_btn.configure(state="normal" if selected else "disabled")
        if selected:
            self.tree.selection_set(selected)
            self.tree.focus(selected)
            self.tree.see(selected)

    def first_match(self, event):
        if self.mapping:
            first = next(iter(self.mapping))
            self.tree.selection_set(first)
            self.tree.focus(first)
            self.tree.focus_set()
            self.chosen(None)
        else:
            self.message("没有匹配的条目。清空筛选可查看全部。", True)

    def chosen(self, event):
        chosen = self.tree.selection()
        if chosen and chosen[0] in self.mapping:
            key = self.mapping[chosen[0]]
            if key != self.board.selected:
                self.board.select(key)
                self.detail()

    def redraw(self):
        for key, (tab, bar) in self.tabs.items():
            current = self.board.view == key
            tab.configure(fg=BLUE if current else MUTED, bg="#f1f7ff" if current else PAPER)
            bar.configure(bg=BLUE if current else PAPER)
        self.list_title.configure(text=self.board.list_title)
        if self.find.get():
            self.find.set("")
        else:
            self.populate()
        self.detail()

    def detail(self):
        w = self.board
        self.context_label(self.root.winfo_width())
        self.export_btn.configure(state="normal" if w.exportable else "disabled")
        self.inspect_btn.pack_forget()
        self.inspect_btn.configure(
            text="打开所选文件" if w.browsing else "按此项诊断",
            state="normal" if not w.browsing or w.selected in self.mapping.values() else "disabled",
        )
        self.pin_btn.pack_forget()
        self.controls.pack_forget()
        if w.view == "wave" and w.cursor:
            self.controls.pack(side="right")
            self.sync_wave()
        elif (w.browsing or w.view in ("tools", "evidence", "stages", "design")) and w.selected:
            self.inspect_btn.pack(side="right")
            if w.view == "tools":
                self.pin_btn.configure(text="取消对照" if w.pinned == w.selected else "固定对照")
                self.pin_btn.pack(side="right", padx=7)
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        for item in w.detail():
            self.notes.insert("end", item.text + "\n", item.tone)
        self.notes.configure(state="disabled")
        self.notes.yview_moveto(0)
        self.adjust_chart()
        self.hint()

    def adjust_chart(self):
        w = self.board
        h = max(600, self.root.winfo_height())
        if w.view == "stages" and w.scene.get("flow_draft"):
            height = min(254, max(160, int((h-245)*0.42)))
        elif w.view in ("overview", "stages") and w.scene["stages"]:
            height = 85
        elif w.view in ("architecture", "design") and (w.view == "architecture" or w.scene["nodes"]):
            height = min(305, max(207, int((h - 260) * 0.55)))
        elif w.view == "wave" and w.cursor:
            height = min(52 + len(w.cursor.wave.rows) * 36, max(211, int((h - 244) * 0.65)))
            height = max(141, height)
        else:
            height = 0
        if height:
            self.chart.configure(height=height)
            self.chart.pack(before=self.reading, fill="x", padx=17, pady=(0, 3))
        else:
            self.chart.pack_forget()
            self.chart.delete("all")
        self.queue_plot()

    def context_label(self, width):
        w = self.board
        limit = (11 if width < 1110 else 22) if w.view == "wave" else 31
        if w.browsing:
            self.context.configure(text="工作目录   /   选择输入")
        else:
            self.context.configure(
                text=VIEWS[w.view] + "   /   " + fit(clean(w.selected or "暂无条目"), limit)
            )

    def _size_columns(self, e):
        tag_width = 67 if e.width < 250 else 86
        self.tree.column("tag", width=tag_width)
        self.tree.column("#0", width=max(90, e.width - tag_width))

    def _resize(self, e):
        if e.widget == self.root:
            self.side.configure(width=235 if e.width < 1080 else 286)
            small = e.width < 1110
            self.context_label(e.width)
            for k, b in self.wave_buttons.items():
                b.configure(padx=6 if small else 11)
                if k == "<":
                    b.configure(text="前一" if small else "前一事件")
                if k == ">":
                    b.configure(text="后一" if small else "后一事件")
            self.stats.configure(text=self.board.stats if e.width >= 1020 else "")
            if e.height != self._height:
                self._height = e.height
                self.adjust_chart()

    def queue_plot(self):
        if self._draw_pending is None:
            self._draw_pending = self.root.after_idle(self.plot_now)

    def plot_now(self):
        self._draw_pending = None
        if self.chart.winfo_manager():
            self.plot.draw(self.board)


def desktop(board):
    root = new_root()
    Desktop(root, board)
    try:
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
