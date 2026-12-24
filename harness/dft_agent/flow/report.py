"""Text, DOT and machine-readable views of the same review-only flow."""

import json

from dft_agent.core.errors import require
from dft_agent.flow.binding import template
from dft_agent.flow.draft import review_profile
from dft_agent.flow.explanation import METRICS, STATUS, explain, stage_scope
from dft_agent.flow.graph import design_units
from dft_agent.flow.spec import resolve_features


_FOLLOW_UP = {
    "conflict": "对照同一范围的冲突来源，先解决约定或观测差异。",
    "refuted": "对照协议与实测，复查反例涉及的条件。",
    "unknown": "补齐当前实例的约定、候选清单和同窗观测。",
    "deferred": "在到期阶段核对实际交付和观测。",
    "supported": "复查其余条件及独立验收项。",
    "not_applicable": "保留适用范围，条件变化时重新核对。",
}


def _signal_review(doc):
    if "review_policy" in doc:
        policy = doc["review_policy"]
        yield "准备前必需审核    " + "、".join(policy["required"])
        if policy["missing"]:
            yield "暂停准备与绑定    " + "、".join(policy["missing"])
    if "expert" not in doc:
        yield doc["discovery"]["signal_scope"]
        return
    expert = doc["expert"]
    scope = expert["subject"]
    yield (f"核对范围    {scope['design']}    实例 {scope['instance']}    {scope['version']}    "
           f"{scope['topology']}    Tessent {scope['release']}")
    yield "站点审阅 SHA-256    " + expert["pin"]
    for key, label in (("uncovered_instances", "未覆盖实例"), ("uncovered_roles", "未覆盖映射")):
        if expert[key]:
            yield label + "    " + "、".join(expert[key])
    for action, rules in expert["holds"].items():
        if rules:
            yield f"缺少必需证据    暂停 {action}    " + "、".join(rules)
    rows = sorted(expert["findings"], key=lambda r: tuple(_FOLLOW_UP).index(r["state"]))
    if not any(r["state"] not in ("deferred", "not_applicable") for r in rows):
        yield "当前阶段没有适用的信号判定覆盖，未核对信号语义。"
    for row in rows[:32]:
        detail = ""
        if row["counterexample"]:
            detail = "    反例 " + ",".join(row["counterexample"])
            if row["rule"] == "SIG-03":
                detail += f"    预期 {row['expected']}    观测 {row['observed']}"
        if not row["complete"]:
            detail += "    候选范围不完整"
        yield (f"G{row['group']}    {row['rule']} 修订 {row['revision']}    {row['role']}={row['candidate']}    "
               f"{row['mode']} / {row['domain']} / {row['protocol']} / {row['window']}    "
               f"视图 {row['view']}    来源类型 {row['source_kind']}    "
               f"到期 {row['stage']}    {row['state']}{detail}    下一步    {_FOLLOW_UP[row['state']]}")
    if len(rows) > 32:
        yield f"仅显示 32 / {len(rows)} 项，请在本地 flow.json 或计划 JSON 核对完整证据。"
    for item in expert["pending"]:
        action = "核对内部来源，需现场交接。" if item["handoff"] else "复核适用范围和调查依据。"
        step = doc["guidance"].get("investigations", {}).get("G" + str(item["group"]))
        if step:
            action = f"仅作条件调查    {step['action']}    禁止推断    {step['forbidden']}"
        yield (f"G{item['group']}    {item['rule']} 修订 {item['revision']}    {item['role']}    "
               f"到期 {item['stage']}    下一步    {action}")
    for role, candidate in expert["choices"].items():
        yield f"范围内建议    {role}={candidate}    需单独确认映射。"


def summary(doc):
    a = doc["architecture"]
    yield f"DFT  /  {doc['name']}  /  {a['topology']}  ·  只读规划，未执行或签核"
    if doc["synthetic"]:
        yield "合成材料，仅供演练。"
    if doc["origin"] == "profile":
        yield "原工程引用    仅比对声明的脚本，实际作业与输入由原工程管理。"
    if a["features"]:
        yield "能力    " + "  ".join(a["features"])
    if "discovery" in doc:
        facts = doc["discovery"]["facts"]
        yield "工程盘点    " + (facts.get("top") or "待确定顶层") + f"    {len(facts.get('rtl', []))} 份 RTL"
        for pin, ns in facts.get("clocks", {}).items():
            yield f"时钟    {pin}    {ns} ns"
        yield from _signal_review(doc)
        for q in doc["guidance"]["questions"][:8]:
            yield f"待核对    {q['stage']}    {q['ask']}"
        yield "方案 SHA-256    " + doc["proposal_sha256"]
    if a["implied"]:
        yield "建议补入    " + "  ".join(a["implied"]) + "    需按设计确认"
    if a["counts"]:
        yield "输入    " + "    ".join(f"{k}={v}" for k, v in sorted(a["counts"].items()))
    for k, v in a["metrics"].items():
        yield f"{METRICS[k]}    {v}"
    for item in a["assumptions"]:
        yield "假设    " + item
    for k, v in a["risks"].items():
        yield f"风险    {k}    {v}"
    if a["missing"]:
        yield "待确认    " + "、".join(a["missing"])
    for row in a["decisions"]:
        yield f"  {row['id']}    {row['recommendation']} {row['reason']}"
    yield ""
    yield f"阶段    {len(doc['stages'])}    待补齐    {len(doc['blockers'])}"
    for s in doc["stages"]:
        parents = " + ".join(s["needs"]) or "入口"
        yield f"  {parents}  →  {s['id']}    {s['title']}  ·  {STATUS[s['status']]}"
        if s["missing"]:
            yield "    缺少    " + "、".join(s["missing"])
    first = next((s for s in doc["stages"] if s["missing"]), None)
    if first:
        yield "\n先检查    " + first["id"] + "    " + explain(first["missing"][0])
    yield "仅生成设计建议和复核草稿。实际 EDA 作业仍需绑定脚本、输入输出、验收条件和现场授权。"


def _markdown(doc):
    a = doc["architecture"]
    yield "# " + doc["name"] + " · DFT 架构复核"
    yield f"\n{a['topology']} · {len(doc['stages'])} 个阶段 · {len(doc['blockers'])} 处待补齐"
    yield "\n本文件是规划快照。脚本草稿、原脚本引用和完整性校验均不代表工具运行或流片通过。"
    if doc["synthetic"]:
        yield "\n**合成演练，禁止用于工程结论。**"
    if doc["origin"] == "requirements":
        yield "\n编辑 `config/design.json` 的外部副本后重新生成。补齐脚本与交付路径时，另复制 `config/bindings.json`。"
    else:
        yield "\n已导入原始依赖和脚本摘要。本次核对不涵盖原工程的所有设计和数据库文件。"
    yield "\n## 范围与假设\n"
    yield "- 来源  `" + doc["origin"] + "`"
    yield "- 目标  `" + (doc["target"] or "全部目标") + "`"
    if a["features"]:
        yield "- 规划能力  " + "、".join(a["features"])
    if a["implied"]:
        yield "- 由规则补入，需核实  " + "、".join(a["implied"])
    for k, v in sorted(a["counts"].items()):
        yield f"- {k}  {v}"
    for t in a["assumptions"]:
        yield "- " + t
    for k, v in a["metrics"].items():
        yield f"- {METRICS[k]}  {v}"
    for k, v in a["risks"].items():
        yield f"- **{k}**  {v}"
    if a["decisions"]:
        yield "\n## 取舍与独立复核\n"
        yield "| 对象 | 建议 | 依据 | 复核动作 |\n|---|---|---|---|"
        for c in a["decisions"]:
            yield f"| {c['id']} | {c['recommendation']} | {c['reason']} | {c['verify']} |"
    if "guidance" in doc:
        yield "\n## 信号核对\n"
        for line in _signal_review(doc):
            yield "- " + line
        yield "\n## 工程依据与方法\n"
        yield "来源仅记录文件位置，含义需按当前设计、工具版本和现场约束复核。"
        for item in doc["discovery"]["evidence"]:
            pos = f" L{item['line']}" if item.get("line") else ""
            yield f"- {item['field']}  `{item['path']}`{pos}"
        for card in doc["guidance"]["cards"]:
            yield f"\n### {card['id']}  {' / '.join(card['versions'])}\n"
            label = "版本与拓扑匹配" if card["applicability"] == "matched" else "适用条件未确认，仅供定位"
            yield label + "    " + "、".join(card["design_types"]) + "\n"
            yield card["review"].replace("## ", "#### ")
            if card["truncated"]:
                yield "节选至此，请按卡片 ID 复核全文。"
        if doc["guidance"]["gaps"]:
            yield "\n版本或知识缺口    " + "、".join(doc["guidance"]["gaps"])
    yield "\n## 阶段交付\n"
    for row in doc["stages"]:
        yield f"### {row['id']} · {row['title']} · {STATUS[row['status']]}\n"
        if "guidance" in doc and doc["guidance"]["stages"][row["id"]]:
            yield "- 复核卡片  " + "、".join(doc["guidance"]["stages"][row["id"]])
        yield "- 依赖  " + ("、".join(row["needs"]) or "入口")
        if row.get("design_id"):
            yield "- design_id  `" + row["design_id"] + "`"
        if row.get("instance"):
            yield "- 实例  `" + row["instance"] + "`"
        for label, value in stage_scope(row):
            yield f"- {label}  `{value}`"
        for path in row.get("tsdb_reads", []):
            yield "- 读取 TSDB  `" + path + "`"
        if row.get("tsdb_output"):
            yield "- 输出 TSDB  `" + row["tsdb_output"] + "`"
        if row.get("read_artifacts"):
            yield "- 定名输入  " + "、".join(row["read_artifacts"])
        if row.get("write_artifacts"):
            yield "- 定名输出  " + "、".join(row["write_artifacts"])
        for key, file in row.get("site", {}).items():
            yield "- 待审现场脚本  " + key + "  `" + file + "`"
        if row.get("script"):
            yield "- 草稿  `" + row["script"] + "`"
        if row.get("reference"):
            yield "- 源脚本  `" + row["reference"]["path"] + "`"
            yield "- 源脚本摘要  `" + row["reference"]["sha256"] + "`"
        yield "- 交付  " + row["deliverables"]
        yield "- 核验  " + row["verify"]
        for gap in row["missing"]:
            yield "- 待补  " + explain(gap)
        if row["blocked_by"]:
            yield "- 前置未满足  " + "、".join(row["blocked_by"])
        yield ""


def _dot(rows):
    yield "digraph flow {"
    yield '  graph [rankdir=LR, bgcolor="white", nodesep=0.3, ranksep=0.6];'
    yield '  node [shape=box, style="rounded,filled", fontname="sans-serif", fontsize=10];'
    for s in rows:
        sid = s["id"]
        fill = "#fff0d9" if s["status"] == "blocked" else "#dcf3f0"
        yield f'  "{sid}" [fillcolor="{fill}",label="{sid}\\n{s["title"]}"];'
        for dep in s["needs"]:
            yield f'  "{dep}" -> "{sid}" [color="#557189"];'
    yield "}"


def _make(rows):
    yield "# Local inspection only. No EDA commands."
    yield ".DEFAULT_GOAL := plan"
    yield ".PHONY: plan check " + " ".join("stage-" + s["id"] for s in rows)
    yield "plan:\n\t@cat reports/flow.txt"
    yield "check:\n\t@sha256sum -c SHA256SUMS"
    for s in rows:
        yield "stage-" + s["id"] + ": " + " ".join("stage-" + i for i in s["needs"])
        yield "\t@printf '%s\\n' '" + s["id"] + "  " + s["status"] + "  " + s["directory"] + "/stage.json'"


def editable_design(spec, arch):
    """Show empty fields for the expected handoff. Never assign a design fact."""
    from copy import deepcopy


    data = deepcopy(spec)
    for k in ("top", "level", "version", "input", "release", "manufacture", "topology"):
        data.setdefault(k, None)
    if arch["topology"] != "flat":
        data.setdefault("blocks", [])
    if arch["topology"] not in ("flat", "hierarchical"):
        data.setdefault("links", [])
    for u in (data, *data.get("blocks", [])):
        if u.get("role") == "passive":
            continue
        features = resolve_features(u)
        for k in ("libraries", "simulation_libraries"):
            u.setdefault(k, [])
        if u.get("input") in ("rtl", None):
            for k in ("rtl", "timing_libraries", "sdc"):
                u.setdefault(k, [])
        else:
            u.setdefault("netlist", [])
        if u.get("input") in ("scanned", "post_layout"):
            u.setdefault("tsdb", None)
            u.setdefault("design_id", None)
        if "mbist" in features:
            u.setdefault("memory_libraries", [])
        for key in ("clocks", "signals", "site", "modes", "bench_tops"):
            u.setdefault(key, {})
        for k in ("edt", "occ", "ssn"):
            if k in features:
                u.setdefault(k, {})
        if "scan" in features:
            u.setdefault("scan_mode", None)
    return data


def bundle(doc, spec, scripts, source=None):
    files = {k: v.encode() for k, v in scripts.items()}

    def put(path, rows):
        files[path] = ("\n".join(rows) + "\n").encode()

    def data(path, value):
        files[path] = (
            json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n"
        ).encode()

    data("flow.json", doc)
    require(len(files["flow.json"]) <= 64 * 2**20, "流程文件超出读取上限，请缩小规划范围")
    if source is None and doc["origin"] == "requirements":

        data("config/bindings.json", template(doc, spec, files))
    data("dft.project.json", review_profile(doc, spec, source))
    data("config/architecture.json", doc["architecture"])
    data("config/design.json", editable_design(spec, doc["architecture"]) if source is None else spec)
    data("config/inputs.json", doc["inputs"])
    clocks = {name: u.get("clocks", {}) for name, u in design_units(spec).items()} if source is None else {}
    data("config/clocks.json", clocks)
    for row in doc["stages"]:
        data(row["directory"] + "/stage.json", row)
    put("reports/architecture.md", _markdown(doc))
    put("reports/flow.txt", summary(doc))
    put("reports/flow.dot", _dot(doc["stages"]))
    put("Makefile", _make(doc["stages"]))
    revision = (
        "从原始工程描述重新运行 `dft flow build -p`。这里仅保留脚本引用和只读摘要。"
        if source is not None
        else '复制 `config/design.json` 到自己的工作目录编辑，再执行 `dft flow build --spec design.json --root "$DESIGN_ROOT" --out next-review`。'
    )
    if source is None:
        revision += (
            "\n\n将 `config/bindings.json` 复制到审阅目录外。先审核脚本、声明所有输入输出与验收条件，"
            '再用 `dft flow bind . --root "$DESIGN_ROOT" --stage 阶段ID --bindings 外部副本.json --out 新工程.dft.json`'
            " 建立待审配置。只可选择已补齐的阶段及其依赖。详见安装目录 FLOW.md。"
        )
    if "expert" in doc:
        revision = (
            "重新生成时请保留原盘点选项，用 `dft flow plan --discover` 另行复核方案，再用 "
            "`dft flow build --discover --proposal-sha256 方案摘要 --out 新目录` 写入新目录。"
            "每步均需指定 `--expert-review 站点文件 --expert-sha256 站点摘要`。"
            "绑定和准备仅限原目标，另需指定 `--manifest-sha256 清单摘要`。"
        )
    if "review_policy" in doc:
        flags = " ".join("--require-review " + item for item in doc["review_policy"]["required"])
        revision = ("规划、生成、绑定和准备须沿用站点必需条件 `" + flags + "`。"
                    "未绑定强制审核证据或条件不满足时，先完成审核，再从原盘点输入生成新方案。"
                    + (revision if "expert" in doc else "本草稿未绑定审核证据，不能准备作业。"))
    files["README.md"] = f"""# {doc["name"]} · DFT 流程草稿

先读 [架构与缺件](reports/architecture.md)，再检查每步的 `stage.json`。本目录不包含 RTL、商业库、既有脚本内容或批准记录。{revision}

```sh
make
make check
dft flow check . --root "$DESIGN_ROOT"
dft -p dft.project.json --view stages
dft gui -p dft.project.json --view stages
```

- `make stage-{doc["stages"][-1]["id"]}` 按依赖打印该目标的记录位置。所有 Make 目标仅供查看或校验。
- 清单检查生成文件是否变化。提供 `--root` 后另核对已登记输入。TSDB 仅确认目录存在，需独立检查具体版本、树清单与元数据。
- 现场提供 `DESIGN_ROOT`。生成的 Tcl 路径相对隔离作业根目录。每个阶段准备独立副本，按依赖传递同版 TSDB、相对输入、results/ 和 constraints/。先核对写入清单，禁止跨尝试复用或并发修改同一数据库。
- 缺少输入或上游条件时脚本首条指令会停止。请补齐事实并重新生成。需要项目专用方法的节点在脚本之外保留交付要求，须另编受审脚本。
- 完整性通过不授予执行权。真实作业通过独立的工程配置绑定脚本和检查项，冻结并取得现场批准后再运行。
""".encode()
    return files
