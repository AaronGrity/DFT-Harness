"""Engineering copy and reading order shared across text, curses and Tk renderers."""

from dft_agent.console.text import pad
from dft_agent.console.views import APP_NAME, LAYERS, ORIGINS, STATES, VIEWS, Line, group
from dft_agent.core.text import clean
from dft_agent.inspection.navigator import action

VIEW_LABELS = dict(
    overview="检查方向",
    design="设计实例",
    stages="流程阶段",
    tools="检查功能",
    evidence="工程记录",
    wave="诊断波形",
    architecture="系统组件",
)
BASIS = dict(
    evidence="证据推荐",
    query="按问题匹配",
    scope="按工程范围",
    clarify="待确认范围",
    unresolved="对象未解析",
    stage="按阶段选择",
    instance="按实例选择",
    manual="手动选择",
    stages="按阶段选择",
    design="按实例选择",
)
EMPTY = "当前输入未提供此项。可使用 dft -p PROFILE.json 载入工程。"


def template(step):
    # Only a static command from navigator.COMMANDS. User inputs are never substituted.
    return "dft " + step["command"].split("dft.pyz ", 1)[-1]


def facts(rows, title, refs=False):
    yield Line(f"{title}  ·  {len(rows)} 条", "head")
    if not rows:
        yield Line("当前范围没有可引用的记录。", "muted")
    for f in rows:
        origin = ORIGINS.get(f["origin"], f["origin"])
        yield Line(f"{f['id']}  {f['title']}  ·  {origin}", group(f)[1])
        yield Line(f["detail"])
        if refs:
            yield Line(f"来源  {f['ref']}", "muted")


def scope(r):
    if r["scope_issue"]:
        return "范围待确认"
    label = {"unbound-log": "独立日志", "guidance": "未载入工程", "unbound-wave": "独立波形"}
    return r.get("stage") or r.get("instance") or label.get(r["origin"], "工程范围")


def guidance(r):
    step = r["action"]
    yield Line(f"{step['name']}  ·  {step['support']}", "title")
    yield Line(f"{BASIS.get(r['basis'], '手动选择')}   /   {scope(r)}   /   {r['primary']}", "muted")
    if r["scope_issue"]:
        yield Line(r["next_check"], "danger")
        yield Line("请在拓扑或阶段页选定对象，回车后重新检查。", "warn")
    else:
        yield Line("先做这一步", "head")
        yield Line(r["next_check"])
    yield Line("判断边界", "head")
    yield Line(step["caution"], "warn")
    if r["attention"]:
        yield from facts(r["attention"], "全工程阻塞 · 与当前范围分列")
    if r["evidence"]:
        yield from facts(r["evidence"], "相关证据", True)
    if r["missing"] and not r["scope_issue"]:
        yield Line("还需补齐", "head")
        for item in r["missing"]:
            yield Line("· " + item)
    yield Line("如何复核", "head")
    yield Line(step["expected"], "ok")
    yield Line(step["otherwise"])
    yield Line("命令模板  ·  仅预览", "head")
    yield Line(template(step), "code")


def tool(step, compare=False):
    yield Line(("对照  ·  " if compare else "") + step["name"], "title")
    yield Line(step["support"] + "  /  " + step["target"], "muted")
    yield Line("所需输入", "head")
    yield Line("  /  ".join(step["inputs"]))
    yield Line("第一步", "head")
    yield Line(step["first"])
    yield Line("如何验证", "head")
    yield Line(step["expected"], "ok")
    yield Line(step["otherwise"])
    yield Line(step["caution"], "warn")
    yield Line(template(step), "code")


def _connection_tree(edges, selected):
    # Only render a tree for an actual forest. A duplicate destination (lanes
    # or feedback) or an isolated loop must retain every directed edge.
    targets = {e.target for e in edges}
    if len(targets) != len(edges):
        return []
    children = {}
    for e in edges:
        children.setdefault(e.source, []).append(e)
    roots = [key for key in children if key not in targets]
    pending = [(root, "", "", None) for root in reversed(roots)]
    drawn = []
    while pending:
        key, indent, prefix, edge = pending.pop()
        if len(indent) > 30:
            return []
        text = indent + prefix + key
        if edge:
            text += "   " + edge.label
        drawn.append(Line(text, "accent" if selected == key else "body"))
        sub = indent + ("   " if prefix.startswith("└") else "│  " if prefix else "")
        links = children.get(key, [])
        for link in reversed(links):
            branch = "└" if link == links[-1] else "├"
            pending.append((link.target, sub, branch + ("┄┄ " if link.kind == "member" else "─→ "), link))
    return drawn if len(drawn) == len(edges) + len(roots) else []


def diagram_lines(w):
    if w.view == "architecture":
        yield Line(f"{APP_NAME}  /  只读分析", "head")
        yield Line("Skill → Codex / Pi → MCP ─┐", "code")
        yield Line("本地 CLI · TUI · GUI ─────┼→ DFT 分析核心", "code")
        yield Line("运行回执 · 日志 · 波形 ───┘", "code")
        yield Line("独立作业通道  /  需审批", "head")
        yield Line("现场审批 → Rust 监督器 → Tessent / 仿真", "warn")
    else:
        edges = w.links()
        if edges:
            yield Line("访问与互连  ·  按声明方向", "head")
            tree = _connection_tree(edges, w.selected)
            if tree:
                yield from tree
                return
            for edge in edges:
                member = edge.kind == "member"
                sym = " ┄ " if member else " → "
                yield Line(
                    f"{edge.source}{sym}{edge.target}   {edge.label}",
                    "accent" if w.selected in edge[:2] else "muted",
                )
        else:
            yield Line("实例与访问端口", "head")
            for node in w.scene["nodes"]:
                if node["controls"]:
                    for item in node["controls"]:
                        yield Line(
                            f"{item.get('entry') or '?'} → {node['id']} → {item.get('return') or '?'}",
                            "accent" if node["id"] == w.selected else "muted",
                        )
                else:
                    yield Line(f"{node['id']}   ·   {node['definition']}", "muted")


def inputs(w):
    from dft_agent.console.inputs import HINTS, LABELS

    listing = w.listing
    yield Line("从当前目录开始", "title")
    yield Line("仅按文件名查找，尚未读取文件内容。范围包括两层子目录。", "muted")
    if listing.summary:
        yield Line(listing.summary, "code")
    if listing.partial:
        yield Line("只显示部分结果。可进入目标目录再启动，或显式指定路径。", "warn")
    if w.query:
        yield Line("打开后继续排查  /  " + w.query, "accent")
    if w.selected:
        item = listing.items[w.selected]
        yield Line("选中文件  ·  " + LABELS[item.kind], "head")
        yield Line(item.relative, "accent")
        yield Line(HINTS[item.kind])
        yield Line("按 Enter 打开，或在列表中选择其他文件。", "muted")
    else:
        yield Line("没有找到可直接打开的文件。可指定其他路径，或先输入问题。", "warn")
    yield Line("接入工程", "head")
    yield Line("已有日志   dft --log 文件.log -q 'DRC'", "code")
    yield Line("工程描述   dft -p dft.project.json", "code")
    yield Line('规划架构   dft architect --top "$TOP" -q "EDT OCC"', "code")
    yield Line('搭建流程   dft flow build --spec design.json --out review', "code")
    yield Line('新建草稿   dft init --top "$TOP"', "code")
    yield Line("波形报告   dft --wave 文件.wave.json", "code")
    yield Line("本地检查", "head")
    yield Line("按 / 输入问题，按 4 查看功能，按 7 查看 Agent 架构。", "muted")
    yield Line("本地匹配检查步骤。接入模型请使用 dft connect 或 dft ask。", "muted")


def _flow_stage(s, row):
    from dft_agent.flow.explanation import STATUS, explain, stage_scope

    meta = row["flow"]
    state = meta["status"]
    obs = row.get("local_job")
    tag = obs["label"] if obs else STATUS[state]
    yield Line(f"{row['id']}  ·  {meta['title']}  ·  {tag}", "title")
    if obs:
        yield Line("本地作业    " + obs["exit"], obs["tone"])
        for detail in obs["details"]:
            yield Line(detail)
        for issue in obs["issues"]:
            yield Line(issue, "warn")
        if obs["log"]:
            yield Line("日志 SHA-256    " + obs["log"][:16] + "…", "muted")
    yield Line("设计  " + row["object"] + ("   实例  "+row["instance"] if row.get("instance") else ""))
    if meta.get("design_id"):
        previous = str(meta.get("previous_id") or "")
        yield Line("design_id    " + (previous + "  →  " if previous else "") + meta["design_id"], "accent")
    if meta.get("features"):
        yield Line("涉及功能    "+"  /  ".join(meta["features"]), "accent")
    for label, value in stage_scope(meta):
        yield Line(label + "    " + value, "accent")
    yield Line("前置依赖", "head")
    for dep in row["needs"]:
        yield Line(f"{dep}  →  {row['id']}", "code")
    if not row["needs"]:
        yield Line("流程入口", "muted")
    successors=[x["id"] for x in s["stages"] if row["id"] in x["needs"]]
    if successors:
        yield Line("直接下游    " + "  /  ".join(successors), "muted")
    for db in meta.get("tsdb_reads",[]):
        yield Line("读取 TSDB    "+db,"code")
    if meta.get("tsdb_output"):
        yield Line("输出 TSDB    "+meta["tsdb_output"],"code")
    yield Line("交付与复核", "head")
    yield Line(meta["deliverables"])
    yield Line(meta["verify"])
    yield Line(meta.get("script") or meta["directory"] + "/stage.json", "code")
    if meta.get("source_sha256"):
        yield Line("原工程脚本    "+meta["source_script"],"code")
        yield Line("原脚本 SHA-256    " + meta["source_sha256"], "muted")
    if meta["missing"]:
        yield Line("待补齐", "head")
        for gap in meta["missing"]:
            yield Line("·  "+explain(gap),"warn")
    elif row["state"]=="BLOCKED":
        yield Line("前置阶段仍有缺件。","warn")
    if obs:
        yield Line("作业来自本地独立记录。来源与完整 TSDB 未认证，未签核。","muted")
    elif s.get("flow_origin")=="profile":
        yield Line("仅核对原工程依赖与脚本引用。完整设计输入、作业和验收仍由原工程管理。","muted")
    else:
        yield Line("只读草稿，待绑定现场作业与验收条件。未执行，未签核。","muted")


def details(w):
    r, row, s = w.current, w.row(), w.scene
    if w.browsing:
        yield from inputs(w)
    elif w.view == "overview":
        if w.is_directory:
            yield Line("尚未载入证据。按 h 选择文件，或用 --log、-p 指定输入。", "warn")
        if w.query:
            yield Line("问题  /  " + w.query, "muted")
        yield from guidance(r)
    elif w.view == "tools":
        if w.pinned and w.pinned != w.selected:
            for key in (w.selected, w.pinned):
                step = action(key)
                yield Line(step["name"], "title")
                yield Line(step["target"], "muted")
                yield Line(step["first"])
                yield Line(step["caution"], "warn")
            yield Line("当前功能的完整检查步骤", "head")
        yield from tool(r["action"])
    elif w.view == "architecture":
        name, tech, purpose, limit = LAYERS[w.selected]
        yield Line(name + "  ·  " + tech, "title")
        yield Line(purpose)
        yield Line("权限与边界", "head")
        yield Line(limit, "warn")
        yield Line("组件图示意集成边界，不代表当前机器已接入对应服务。", "muted")
    elif w.view == "wave":
        if not w.cursor:
            yield Line("尚未载入波形分析结果", "title")
            yield Line("使用 w 打开诊断 JSON，或从命令行传入 dft --wave result.json。")
            yield Line("可读取 debug、trace-x 和 diagnose-pattern 生成的受支持报告。", "muted")
            yield Line("为避免混用证据，工程模式不加载示例波形。", "warn")
            return
        wave = w.cursor.wave
        yield Line(wave.title, "title")
        yield Line(wave.origin + " · 独立观察，不计入工程通过状态", "warn")
        yield Line(wave.summary)
        for note in wave.notes:
            yield Line(note)
    elif not row:
        yield Line(EMPTY, "muted")
    elif w.view == "design":
        yield Line(f"{row['id']}  ·  {row['definition']}", "title")
        if row["controls"]:
            yield Line("测试访问条件", "head")
            for c in row["controls"]:
                yield Line("   ".join(f"{k}={v}" for k, v in c.items() if v is not None), "code")
        for switch in s["switches"]:
            if row["id"] in switch["instances"]:
                yield Line(
                    f"{switch['mux']} · 静态成员  {'、'.join(switch['instances'])} · 连通性待实测", "warn"
                )
        if len(s["nodes"]) > 6 or len(s["edges"]) > 4:
            for link in w.links():
                if row["id"] in link[:2]:
                    arrow = " ┄ " if link.kind == "member" else " → "
                    yield Line(link.source + arrow + link.target + "   " + link.label, "code")
        yield Line("关联能力  ·  " + " / ".join(action(k)["name"] for k in row["routes"]), "muted")
        yield from facts([f for f in s["facts"] if row["id"] in f.get("instances", [])], "实例证据")
        yield from guidance(r)
    elif w.view == "stages" and s.get("flow_draft"):
        yield from _flow_stage(s,row)
    elif w.view == "stages":
        state = row["state"]
        desc, tone = STATES.get(state, (state, "muted"))
        yield Line(f"{row['id']}  ·  {desc}  {state}", "title")
        yield Line(f"设计  {row['object']}    实例  {row.get('instance') or '未指定'}", tone)
        if row["attempt"] is not None:
            yield Line("尝试  " + str(row["attempt"]))
        if row["needs"]:
            states = {a["id"]: a["state"] for a in s["stages"]}
            yield Line("前置依赖", "head")
            for sid in row["needs"]:
                st = states.get(sid, "UNKNOWN")
                yield Line(f"{sid}   →   {row['id']}     {st}", STATES.get(st, ("未知", "warn"))[1])
        successors = [x["id"] for x in s["stages"] if row["id"] in x["needs"]]
        if successors:
            yield Line("直接下游  " + ", ".join(successors), "muted")
        yield from facts([f for f in s["facts"] if f.get("stage") == row["id"]], "阶段证据", True)
        yield Line(f"建议检查  {r['action']['name']}", "head")
        yield Line(r["next_check"])
        yield Line(r["action"]["caution"], "warn")
    else:
        yield Line(f"{row['id']}  ·  {row['title']}", "title")
        yield Line(f"{group(row)[0]}  /  {ORIGINS.get(row['origin'], row['origin'])}", group(row)[1])
        yield Line(row["detail"])
        yield Line("定位依据", "head")
        yield Line(row["ref"], "code")
        if row.get("stage"):
            yield Line("阶段  " + row["stage"])
        if row.get("instances"):
            yield Line("实例  " + ", ".join(row["instances"]))
        yield Line("适用检查", "head")
        yield Line(" / ".join(action(k)["name"] for k in row["routes"]))
        yield Line(r["next_check"])
        yield Line(r["action"]["caution"], "warn")


def plain(w):
    parts = [
        f"{APP_NAME}  /  {w.title}  /  {w.origin}  /  只读",
        w.stats,
        "本地输入" if w.browsing else f"{VIEWS[w.view]}   {w.selected or ''}",
    ]
    if w.view in ("design", "architecture"):
        parts.extend(line.text for line in diagram_lines(w))
    if w.view == "wave" and w.cursor:
        c = w.cursor
        parts.append(f"游标 {c.time} ps  /  窗口 {c.wave.start} – {c.wave.end} ps")
        for row in c.wave.rows:
            ref = c.wave.at(row.name, c.time, True)
            other = f"  参考 {ref}" if ref is not None else ""
            parts.append(
                f"{row.name}  {row.at(c.time)}{other}   " + "  ".join(f"{t}={v}" for t, v in row.points)
            )
    parts.extend(x.text for x in w.detail())
    if w.browsing and w.choices():
        parts.append("\n可选文件  ·  -p 工程   --log 日志   --wave 波形报告")
        for item in w.choices():
            parts.append("  " + item.tag + "   " + item.key)
    elif w.view != "overview":
        parts.append(f"\n{VIEW_LABELS[w.view]}   ·   --select ID")
        titles = {x["id"]:x["flow"]["title"] for x in w.scene["stages"]} if (
            w.view=="stages" and w.scene.get("flow_draft")) else {}
        for item in w.choices():
            parts.append(
                ("> " if item.key == w.selected else "  ")
                + pad(clean(item.key), 22)
                + "  "
                + titles.get(item.key,item.label)
                + "  "
                + item.tag
            )
    parts.append("本地只读   dft ui --help   ·   未执行作业，未授予签核")
    return "\n".join(clean(x) for x in parts) + "\n"
