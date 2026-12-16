"""Native Tk vector drawings. Every navigation target is tied to a scene ID."""

import math
from collections import defaultdict

from dft_agent.console.text import fit
from dft_agent.console.views import LAYERS
from dft_agent.core.text import clean

INK = "#142f48"
MUTED = "#516a81"
TEAL = "#007e78"
BLUE = "#215fc6"
GOLD = "#b4680b"
RED = "#c34339"
PAPER = "#ffffff"
LIGHT = "#eff5fa"
NAVY = "#10293e"
MONO = "DejaVu Sans Mono"
SANS = "DejaVu Sans"
STATE_COLORS = {
    "PASS": "#0b9a84",
    "FAIL": RED,
    "BLOCKED": RED,
    "INCOMPLETE": "#e49b38",
    "UNVERIFIED": "#b8c9d9",
    "PLANNED": "#dbe5ed",
}


def _connector(c, a, b, **kw):
    c.create_line(*a, *b, arrow="last", arrowshape=(7, 9, 4), width=1.8, **kw)


def _label(c, x, y, text, size=13, fill=MUTED, bold=False, anchor="w", mono=False, **kw):
    c.create_text(
        x,
        y,
        text=clean(text),
        anchor=anchor,
        fill=fill,
        font=(MONO if mono else SANS, -size, "bold" if bold else "normal"),
        **kw,
    )


def _node(c, box, title, desc, enabled, tone=BLUE):
    x, y, w, h = box
    left, top, right, bottom = x - w / 2, y - h / 2, x + w / 2, y + h / 2
    color = tone if enabled else "#bccfdf"
    fills = {BLUE: "#e8f1ff", TEAL: "#d9f5ee", GOLD: "#fff1da"}
    c.create_rectangle(
        left,
        top,
        right,
        bottom,
        fill=fills.get(tone, PAPER) if enabled else PAPER,
        outline=color,
        width=2 if enabled else 1,
        tags="component",
    )
    c.create_rectangle(left, top, left + 3, bottom, outline="", fill=tone)
    count = max(8, int((w - 14) / 7.8))
    both = desc and h >= 37
    _label(c, x, y - (9 if both else 0), fit(clean(title), count), 13, INK, True, "center")
    if both:
        _label(c, x, y + 9, fit(clean(desc), count + 2), 11, MUTED, False, "center")
    return left, top, right, bottom


class Chart:
    def __init__(self, canvas):
        self.canvas = canvas
        self.hits = []
        self.time_range = None

    def draw(self, w):
        self.hits = []
        self.time_range = None
        c = self.canvas
        c.delete("all")
        dark = w.view == "wave" and w.cursor
        c.configure(bg=NAVY if dark else "#f6f9fc")
        width, height = c.winfo_width(), c.winfo_height()
        if width < 250 or height < 40:
            return
        if dark:
            self.traces(w.cursor, width, height)
        elif w.view == "architecture":
            self.architecture(w, width, height)
        elif w.view == "design":
            self.design(w, width, height)
        elif w.view == "stages" and w.scene.get("flow_draft"):
            self.flow(w, width, height)
        elif w.view in ("overview", "stages"):
            self.progress(w, width, height)

    def at(self, x, y):
        for (left, top, right, bottom), view, key in self.hits:
            if left <= x <= right and top <= y <= bottom:
                return view, key
        return None

    def time_at(self, x):
        if self.time_range:
            left, right, lo, hi = self.time_range
            return round(lo + (hi - lo) * max(0, min(right - left, x - left)) / (right - left))
        return None

    def progress(self, w, width, height):
        rows = w.scene["stages"]
        c = self.canvas
        count = w.scene["counts"]
        _label(c, 17, 19, "流程核验", 14, INK, True)
        _label(c, 100, 19, f"{count['passed']} / {count['total']} 通过", 13, TEAL, True)
        tally = defaultdict(int)
        for row in rows:
            tally[row["state"]] += 1
        x = width - 13
        for state, title in (
            ("PLANNED", "计划"),
            ("UNVERIFIED", "未核"),
            ("INCOMPLETE", "未完成"),
            ("BLOCKED", "阻塞"),
            ("FAIL", "失败"),
        ):
            if tally[state] and x > 278:
                label = f"{title} {tally[state]}"
                _label(c, x, 19, label, 12, MUTED, False, "e")
                x -= len(label) * 10 + 12
                c.create_oval(x, 15, x + 8, 23, fill=STATE_COLORS[state], outline="")
                x -= 15
        if not rows:
            return
        start = 0
        # Keep each segment large enough to click even for a very long job list.
        visible = min(len(rows), max(10, (width - 32) // 7))
        focus = w.selected if w.view == "stages" else w.current.get("stage")
        index = next((i for i, r in enumerate(rows) if r["id"] == focus), 0)
        if len(rows) > visible:
            start = max(0, min(len(rows) - visible, index - visible // 2))
        stride = (width - 32) / visible
        for i, row in enumerate(rows[start : start + visible]):
            x = 16 + stride * i
            box = (x, 37, x + stride - 3, 52)
            c.create_rectangle(*box, fill=STATE_COLORS.get(row["state"], MUTED), outline="", tags="stage")
            self.hits.append((box, "stages", row["id"]))
            if row["id"] == focus:
                c.create_rectangle(x - 1, 34, x + stride - 2, 55, outline=BLUE, width=2)
        _label(c, 17, 69, fit(rows[start]["id"], 22), 11, MUTED, False, "w", True)
        if len(rows) > 1:
            _label(c, width - 17, 69, fit(rows[start + visible - 1]["id"], 24), 11, MUTED, False, "e", True)
        caption = "点击色段查看阶段"
        if len(rows) > visible:
            caption = f"显示 {start + 1} – {start + visible} / {len(rows)}"
        _label(c, width / 2, 69, caption, 11, MUTED, False, "center")

    def flow(self, w, width, height):
        """The local dependency neighborhood. Never draw a sequence from list order."""
        c = self.canvas
        rows = {r["id"]: r for r in w.scene["stages"]}
        if w.selected not in rows:
            return
        focus = rows[w.selected]
        before = focus["needs"]
        after = [s for s, r in rows.items() if w.selected in r["needs"]]
        cols = (before, [w.selected], after)
        span = min(212, int((width-84)/3))
        xs = (18+span/2, width/2, width-18-span/2)
        capacity = max(1,min(4,int((height-36)/48)))
        for col,keys in enumerate(cols):
            x = xs[col]
            label = ("前置依赖","当前阶段","直接下游")[col]
            if col != 1:
                label += "  "+str(len(keys))
                if len(keys)>capacity:
                    label += "  ·  部分显示"
            _label(c,x,18,label,12,BLUE if col==1 else MUTED,True,"center")
            if not keys:
                _label(c,x,height/2+14,"流程入口" if not col else "本次终点",13,MUTED,False,"center")
                continue
            stride = (height-36)/min(len(keys),capacity)
            for i,sid in enumerate(keys[:capacity]):
                row = rows[sid]
                y = 32+stride*(i+0.5)
                node_height = min(56,stride-7)
                if col!=1:
                    anchor = (width/2 + (col-1)*span/2, height/2+14)
                    edge = (x - (col-1)*span/2,y)
                    start, end = (edge,anchor) if not col else (anchor,edge)
                    mid = (start[0]+end[0])/2
                    c.create_line(*start,mid,start[1],mid,end[1],*end,width=1.6,arrow="last",
                                  arrowshape=(7,8,3),fill="#6992b2",tags="flow_edge")
                tone = BLUE if col==1 else GOLD if row["state"]=="BLOCKED" else TEAL
                obs = row.get("local_job")
                desc = row["flow"]["title"]
                if obs:
                    desc = obs["caption"]
                    tone = {"danger": RED, "warn": GOLD}.get(obs["tone"], tone)
                box = _node(c,(x,y,span,node_height),sid,desc,col==1,tone)
                self.hits.append((box,"stages",sid))

    def architecture(self, w, width, height):
        c = self.canvas
        cell = (width - 34) / 4
        w_box = cell - 22
        h_box = min(50, (height - 79) / 3)
        row0 = 33 + h_box / 2
        row1 = 44 + 1.5 * h_box
        row2 = height - 10 - h_box / 2
        cols = [17 + (i + 0.5) * cell for i in range(4)]
        boxes = {
            "skill": (cols[0], row0),
            "host": (cols[1], row0),
            "mcp": (cols[2], row0),
            "core": (cols[3], row0),
            "local": (cols[2], row1),
            "wave": (cols[3], row1),
            "gate": (cols[0], row2),
            "rust": (cols[1], row2),
            "tools": (cols[2], row2),
        }
        _label(c, 16, 15, "只读分析   /   可选 Agent 接入", 13, BLUE, True)
        _label(c, 18, row1 - 8, "本地入口与证据读取", 13, TEAL, True)
        _label(c, 18, row1 + 11, "均可直接接入分析核心", 12, MUTED)
        _label(c, 16, row2 - h_box / 2 - 14, "独立作业通道   /   需现场审批", 13, GOLD, True)
        for e in w.links():
            x, y = boxes[e.source]
            tx, ty = boxes[e.target]
            color = GOLD if e.kind == "approval" else TEAL if y == row1 else BLUE
            if y == ty:
                _connector(c, (x + w_box / 2, y), (tx - w_box / 2, ty), fill=color)
            elif x == tx:
                _connector(c, (x, y - h_box / 2), (x, ty + h_box / 2), fill=color)
            else:
                elbow = x + cell * 0.5
                c.create_line(
                    x + w_box / 2,
                    y,
                    elbow,
                    y,
                    elbow,
                    ty + 9,
                    tx - w_box / 2,
                    ty + 9,
                    width=1.6,
                    fill=color,
                    arrow="last",
                    arrowshape=(7, 8, 4),
                )
        for key, (x, y) in boxes.items():
            tone = GOLD if y == row2 else TEAL if y == row1 or key == "core" else BLUE
            box = _node(c, (x, y, w_box, h_box), *LAYERS[key][:2], w.selected == key, tone)
            self.hits.append((box, "architecture", key))

    def design(self, w, width, height):
        c = self.canvas
        nodes = w.scene["nodes"]
        links = w.links()
        _label(c, 15, 18, "设计拓扑", 14, INK, True)
        _label(c, width - 14, 18, "虚线表示静态成员   ·   箭头按工程声明方向", 12, MUTED, False, "e")
        if not nodes:
            return
        desc = {node["id"]: node["definition"] for node in nodes}
        ids = list(desc)
        boxes = {}
        size = min(203, (width - 132) / 3)
        center = height / 2 + 14
        node_h = min(49, (height - 55) / 3)
        left, right = 24 + size / 2, width - 24 - size / 2
        if not links:
            # Explicit control conditions, not inferred connections between instances.
            picked = next(n for n in nodes if n["id"] == w.selected)
            start = ids.index(w.selected)
            top = max(0, min(start - 1, len(nodes) - 3))
            draw = nodes[top : top + 3]
            step = (height - 40) / len(draw)
            for i, node in enumerate(draw):
                y = 40 + step * (i + 0.5)
                boxes[node["id"]] = (width / 2, y)
                if node["controls"]:
                    route = node["controls"][0]
                    for key, x, direction in (("entry", left, 1), ("return", right, -1)):
                        if route.get(key):
                            _node(c, (x, y, size, node_h), str(route[key]), key, False, TEAL)
                            a = (x + direction * size / 2, y)
                            b = (width / 2 - direction * size / 2, y)
                            _connector(c, *((a, b) if direction == 1 else (b, a)), fill=TEAL)
            if len(picked["controls"]) > 1 or len(nodes) > 3:
                _label(c, 16, height - 11, "当前局部视图 · 全部访问条件见详情", 11, MUTED)
        elif (
            len(links) == 4
            and len(ids) == 5
            and all(e.kind == "access" for e in links)
            and w.scene["kind"] == "stack"
        ):
            roots = {e.source for e in links} - {e.target for e in links}
            children = defaultdict(list)
            for e in links:
                children[e.source].append(e.target)
            if len(roots) == 1:
                root = next(iter(roots))
                mids = children[root]
                if len(mids) == 2 and all(len(children[m]) == 1 for m in mids):
                    boxes[root] = (left, center)
                    for i, m in enumerate(mids):
                        y = center + (1 if i else -1) * (height - 40) * 0.24
                        boxes[m] = (width / 2, y)
                        boxes[children[m][0]] = (right, y)
        if links and not boxes:
            keys = list(dict.fromkeys(k for e in links for k in e[:2]))
            keys.extend(k for k in ids if k not in keys)
            if len(keys) > 6:
                neighbors = [e for e in links if w.selected in e[:2]]
                keys = list(dict.fromkeys([w.selected] + [k for e in neighbors for k in e[:2]]))[:6]
                _label(c, width - 12, height - 10, "局部视图 · 详见连接清单", 11, MUTED, False, "e")
            if all(e.kind == "member" for e in links) and len(keys) <= 4:
                boxes[keys[0]] = (left, center)
                for i, key in enumerate(keys[1:]):
                    boxes[key] = (right, 39 + (i + 0.5) * (height - 42) / (len(keys) - 1))
            elif len(keys) <= 3:
                boxes[keys[0]] = (left, center + 24)
                boxes[keys[1]] = (right, center + 24)
                if len(keys) == 3:
                    boxes[keys[2]] = (width / 2, center - 47)
            else:
                top, low = center - (height - 45) * 0.23, center + (height - 45) * 0.23
                points = [
                    (left, top),
                    (width / 2, top),
                    (right, top),
                    (right, low),
                    (width / 2, low),
                    (left, low),
                ]
                boxes = dict(zip(keys, points))
        labels = defaultdict(list)
        for e in links:
            if e.source in boxes and e.target in boxes:
                labels[e.source, e.target, e.kind].append(e.label)
        for (source, target, kind), names in labels.items():
            ax, ay = boxes[source]
            bx, by = boxes[target]
            dx, dy = bx - ax, by - ay
            if not (dx or dy):
                continue
            share = min(size / 2 / abs(dx) if dx else math.inf, node_h / 2 / abs(dy) if dy else math.inf)
            shift = 6 if (target, source, kind) in labels else 0
            sx, sy = (-shift if dy > 0 else shift, 0) if not dx else (0, shift if dx > 0 else -shift)
            x1, y1 = ax + dx * share + sx, ay + dy * share + sy
            x2, y2 = bx - dx * share + sx, by - dy * share + sy
            tone = TEAL if w.selected in (source, target) else "#7a94a9"
            c.create_line(
                x1,
                y1,
                x2,
                y2,
                fill=tone,
                width=1.9,
                arrow="none" if kind == "member" else "last",
                dash=(4, 4) if kind == "member" else (),
                arrowshape=(7, 9, 4),
            )
            if abs(dx) - size > 70 or (not dx and abs(dy) - node_h > 45):
                _label(
                    c,
                    (x1 + x2) / 2 + (28 if not dx else 0),
                    (y1 + y2) / 2 + (-11 if sy >= 0 else 11),
                    fit(" / ".join(names), max(6, int((abs(dx) - size) / 7)) if dx else 8),
                    11,
                    tone,
                    False,
                    "center",
                )
        for key, (x, y) in boxes.items():
            b = _node(
                c,
                (x, y, size, node_h),
                key,
                desc.get(key, "静态选择器"),
                key == w.selected,
                TEAL if key in desc else BLUE,
            )
            if key in desc:
                self.hits.append((b, "design", key))

    def traces(self, cursor, width, height):
        c = self.canvas
        w = cursor.wave
        lo, hi = cursor.window
        left = min(190, max(120, width * 0.21))
        right = width - 23
        top = 49
        step = (height - top - 9) / len(w.rows)
        self.time_range = (left, right, lo, hi)

        def x(t):
            return left + (right - left) * (t - lo) / (hi - lo)

        _label(c, 14, 19, "合成报告" if w.origin == "外部合成报告" else w.origin, 12, "#ffc665", True)
        _label(
            c,
            left - 9,
            19,
            ("实 / 参" if left < 145 else "实测 / 参考") if cursor.reference else "实测",
            11,
            "#a3c2d9",
            False,
            "e",
        )
        pos = x(cursor.time)
        label = f"{cursor.time} ps"
        half = max(33, len(label) * 4 + 5)
        badge = max(left + half, min(right - half, pos))
        ticks = min(hi - lo, 5, max(1, int((right - left) / (len(str(hi)) * 8 + 17))))
        for i in range(ticks + 1):
            t = lo + round((hi - lo) * i / ticks)
            xpos = x(t)
            c.create_line(xpos, 34, xpos, height - 10, fill="#2c455a", dash=(2, 3))
            if abs(badge - xpos) > half + len(str(t)) * 7 + 3:
                _label(
                    c,
                    xpos,
                    19,
                    f"{t}",
                    11,
                    "#a4bed3",
                    False,
                    ("w" if i == 0 else "e" if i == ticks else "center"),
                    True,
                )
        pitch = min(8, step * 0.27)

        def line(pts, mid, reference=False):
            offset = -2 if reference else 0
            y = {"0": mid + pitch + offset, "1": mid - pitch + offset, "X": mid + offset, "Z": mid + offset}
            last = None
            for i, (t, value) in enumerate(pts):
                end = pts[i + 1][0] if i + 1 < len(pts) else hi
                if end < lo or t > hi:
                    continue
                a, b = x(max(t, lo)), x(min(end, hi))
                color = "#9db4ff" if reference else {"X": "#f3be58", "Z": "#f285d1"}.get(value, "#47dbbf")
                style = dict(
                    fill=color,
                    width=1.25 if reference else 1.85,
                    dash=(4, 3) if reference else (),
                    tags="ref" if reference else "observed",
                )
                if last is not None:
                    c.create_line(a, last, a, y[value], **style)
                if value in ("X", "Z") and not reference:
                    c.create_rectangle(
                        a,
                        mid - pitch,
                        b,
                        mid + pitch,
                        fill="#493f35" if value == "X" else "#443549",
                        outline="",
                    )
                    if b - a >= 13:
                        _label(c, (a + b) / 2, mid, value, 11, color, True, "center", True)
                else:
                    c.create_line(a, y[value], b, y[value], **style)
                last = y[value]

        for i, tr in enumerate(w.rows):
            y = top + i * step
            mid = y + step / 2
            c.create_line(10, y, width - 12, y, fill="#263f54")
            observed = tr.at(cursor.time)
            ref = w.at(tr.name, cursor.time, True) if cursor.reference else None
            red = ref and observed != ref
            if red:
                c.create_rectangle(0, y + 1, left - 3, y + step, fill="#593541", outline="")
            _label(c, 14, mid, fit(tr.name, max(5, int((left - 65) / 8))), 12, "#dceaf6", False, "w", True)
            _label(
                c,
                left - 9,
                mid,
                observed + ("/" + ref if ref else ""),
                13,
                "#ffad90" if red else "#70e4ca",
                True,
                "e",
                True,
            )
            line(tr.points, mid)
            if cursor.reference:
                match = next((row for row in w.reference if row.name == tr.name), None)
                if match:
                    line(match.points, mid, True)
        c.create_line(pos, 32, pos, height - 6, fill="#ffbf58", width=1.7, tags="cursor")
        c.create_rectangle(badge - half, 6, badge + half, 29, outline="", fill="#f8bf65")
        _label(c, badge, 18, label, 12, "#12283c", True, "center", True)
        c.create_polygon(pos - 5, 30, pos + 5, 30, pos, 36, fill="#f8bf65")
