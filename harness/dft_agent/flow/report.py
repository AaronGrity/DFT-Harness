"""Text, DOT and machine-readable views of the same review-only flow."""

import json

from dft_agent.flow.binding import template
from dft_agent.flow.draft import review_profile
from dft_agent.flow.explanation import METRICS, STATUS, explain, stage_scope
from dft_agent.flow.graph import design_units
from dft_agent.flow.spec import resolve_features


def summary(doc):
    a = doc["architecture"]
    yield f"DFT  /  {doc['name']}  /  {a['topology']}  ·  只读规划，未执行或签核"
    if doc["synthetic"]:
        yield "合成材料，仅供演练。"
    if doc["origin"] == "profile":
        yield "原工程引用    仅比对声明的脚本，实际作业与输入由原工程管理。"
    if a["features"]:
        yield "能力    " + "  ".join(a["features"])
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
    yield "\n## 阶段交付\n"
    for row in doc["stages"]:
        yield f"### {row['id']} · {row['title']} · {STATUS[row['status']]}\n"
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


def _editable(spec, arch):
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
    if source is None and doc["origin"] == "requirements":

        data("config/bindings.json", template(doc, spec, files))
    data("dft.project.json", review_profile(doc, spec, source))
    data("config/architecture.json", doc["architecture"])
    data("config/design.json", _editable(spec, doc["architecture"]) if source is None else spec)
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
