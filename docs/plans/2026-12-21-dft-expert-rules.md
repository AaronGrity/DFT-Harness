# DFT 信号决策与 RTL DRC 调查 Implementation Plan

> **执行说明**　评审后按选定方式逐项实施。推荐分任务开发并独立复核，也可在同一会话按序实施并在最后独立复核。用下方复选框跟踪每一步。

**Goal**　让调用工程工具的内网模型根据受审协议和可复查的观察选择 DFT 信号，解释反例，定位 RTL DRC 并验证修复。

**Architecture**　复用现有工程盘点、受限模板、作业核验和调查记录。确定性判断只接受结构化输入，模型只接收允许披露的判断和下一步。运行资格由原有独立审批与 Rust 监督器控制。

**Tech Stack**　Linux、Python 3.9 至 3.11 标准库、unittest、JSON、MCP stdio。已有 Rust 监督器用于兼容性回归。

**Spec**　开工前同时阅读 [决策设计](../designs/2026-12-21-dft-expert-rules-design.md) 和 [20 条规则与 60 个判断样例](../designs/2026-12-21-dft-golden-rules.md)。行号以 `136a302` 为准，插入点以函数名为准。这份计划尚未执行。

## 评审速览

| 评审重点 | 预期工程行为 | 验收任务 |
| --- | --- | --- |
| 模型会不会把名字当证据 | 有端口名仍要查协议和实际端点。可能出现两个候选都不匹配 | T2、T3、T7 |
| 模型会不会漏看 DRC | 两级摘要都报告局限。工具复验失败仍显示失败 | T1、T4、T12 |
| 找到线索后能否继续 | 明确下一项可证伪的检查，按对象和依赖复验 | T5、T6、T10 |
| 工程能否直接接入 | 复用已有工具。一个项目只需站点登记一次受审材料，正常调用自动关联 | T8、T9 |
| 能否证明模型有进步 | 用独立留出工程和三个等预算组同时检查正确率、错放和误阻 | T11 |

第一期把“复算命题”和“批准某项规则对现场生效”分开。表中的程序片段给出要在各函数中加入的关键逻辑，不能从计划直接加载到产品。无规则权限的场景维持原有工程功能，并显示证据缺口。

## Global Constraints

- 第一期覆盖 DFT 信号选择和 RTL DRC 调查。只处理当前支持的版本、目标和模板。在单芯片、层次化、2.5D 和 3D 中按实例、访问路径、模式独立判断。
- 本期规则只从明确的协议、电路逻辑和可复现实验推导。书籍、手册和衍生笔记不参与规则编写、自动选取或评测。来源无法独立核实的旧卡也不进入本期决策依据。
- SIG-01 至 SIG-04、SIG-06、SIG-07 用于映射比较。DRC-01、DRC-02、DRC-09、DRC-10 用于证据和对比。其余 10 条仅提出调查步骤。初始修订为 1。公开的 60 个样例只用于开发。
- 已批准的是设计。所有规则仍为候选。模型、文件自述、出现次数和摘要都不能授予审核资格。默认不向模型注入候选规则。测试的站点授权只能作用于合成输入。
- 候选端口不等于已确认映射。每个结论只回答一个命题。`verified=true` 只能说明记录核对一致。任何局部结论都不授予签核。
- 离线规则计算不调用模型 API。不自动改源文件、约束、豁免或严重级别。更改方案须新建目录、重新冻结、独立批准。禁止用旧运行补全新运行。
- `dft_project` 的逐字段授权、`dft_flow` 的工程盘点范围和 `dft_runner` 的受限摘要彼此独立。原始项目材料留在站点。只在临时目录用合成数据运行测试。
- 保留 CLI 与 MCP 现有参数、已批准的验收条件、监督器合同和版本边界。新增 Python 模块须按字典序登记在 `harness/modules.txt`。不增加依赖或部署服务。

## Review Focus

1. 同名信号跨实例，或重复证据只换了引用。相同值去重，冲突双向保留，其他实例不能代填。见 T2、T7。
2. 协议只改发射沿，采样含 X，或者候选清单超过 256 项。判定随事件改变，不能用缺失数据猜唯一端口。见 T3、T7。
3. 第 13 条和第 101 条违规、带下划线的规则名、未知格式与脱敏。摘要必须暴露覆盖限制，不得泄露被过滤的文本。见 T1、T4。
4. 绑定后撤回规则、替换证据、重连既有目录或省略命令行参数。旧摘要失效，不能经 bind/prepare 绕开当前要求。见 T6、T8、T9。
5. 旧运行弥补下游失败、同一电路改名进入留出集、只统计成功执行项。分别保留缺件、拒绝污染且固定分母。见 T5、T10、T11。

---

## 交付顺序与文件分工

一个端到端工程目标，分成三个可独立验收的部分。T1–T6 验证离线判断和调查动作。T7–T10 接到工程、作业和本地调查。T11–T12 评估同一组决策并验证发行兼容性。依赖顺序为 T1→T4→T5，T2→T3，T2→T6，T3 至 T6→T7→T8→T9，T5 至 T7→T10，最后 T11、T12。建议依序合入，每项完成先复核再进入下项。

| 文件，相对 `harness/dft_agent/` | 责任 |
| --- | --- |
| `diagnostics/logs.py`、`checks/evidence.py`、`cli/flow_runner.py` | 流式记录检查覆盖程度，核验时保留完整计数，按权限返回摘要 |
| 新建 `checks/claims.py`、`checks/signals.py` | 同一命题的证据归并、六种状态和六条信号判据 |
| 新建 `checks/drc_review.py`、`checks/recheck.py` | 单轮检查与发生项身份、跨运行差异及复验 |
| 新建 `advice/investigations.py`、`checks/review_input.py` | 十条只读调查路径、来源与外部受审记录校验 |
| 新建 `checks/mapping.py`、`advice/decision_view.py` | 候选集合、动作条件、允许返回的证据引用和排序 |
| `cli/flow_input.py`、`cli/flow.py`、`flow/binding.py`、`flow/report.py` | 工程接入、重复核对、生成与准备条件 |
| `cli/flow_service.py`、`cli/arguments.py`、`cli/codex.py` | 绑定现场文件和摘要，限制模型参数及返回体 |
| 新建 `advice/investigation_review.py`，复用 `diagnostics/debug_case.py`、`runs/history.py`、`advice/experience.py` | 本地只读调查、停止条件与私有候选复盘 |
| 新建 `advice/rule_evaluation.py`，接 `advice/benchmark.py`、`cli/advice.py` | 三组离线配对评估，保留已有两组评测行为 |

各项列出精确路径。新文件均由上表标明。测试文件不存在时创建在列出的现有测试包中。命令从独立仓库根目录执行。用 `unittest.TestCase` 方法承载测试片段，导入片段中对应接口，固定变量与断言见各任务。所有命令用单独 shell 运行。无现场权限也能完成离线部分，现场结果只在相应环境验证后填写。

**测试命令约定**　先运行 `git status --short --branch` 和 `make check PYTHON=python3.9`。测试环境缺少某个解释器时记录实际版本，禁止将未跑的版本标成通过。文中的固定数量上限是本次实现的资源限制，达到限制时拒绝或明确返回覆盖不足，不能截断后作完整判定。

### Task 1　让运行摘要指明遗漏范围

**文件**　`harness/dft_agent/diagnostics/logs.py`、`harness/dft_agent/checks/evidence.py`、`harness/dft_agent/cli/flow_runner.py`、`harness/tests/runs/test_rule_summary.py`

**接口**　`scan_lines(lines, code, details=None, *, event_stats=False) -> dict` 保留旧默认值。核验路径增添 `event_stats`。`_stage(row: dict) -> dict` 保留原字段并增加 `rule_window`。

- [ ] **先写失败用例**

在新文件使用 `from dft_agent.diagnostics.logs import scan_lines`、`from dft_agent.cli.flow_runner import _stage` 和 `import json`。
```python
def test_summary_is_only_a_window(self):
    for n in (12, 13, 100, 101):
        ids = ["C2"] * (n - 1) + ["C4"]
        lines = ["// Warning: Rule %s violation occurs 1 time\n" % r for r in ids]
        facts = scan_lines(lines, 0, event_stats=True)
        out = _stage(dict(facts, id="rtl.drc"))
        self.assertEqual(facts["warning_rules"]["C4"], 1)
        self.assertEqual(out["rule_window"]["events"], n)
        self.assertEqual(out["rule_window"]["truncated"], n > 12)
        self.assertEqual(len(out["rules"]), 12)

def test_full_names_and_no_raw_text(self):
    rows = [dict(rule=k, line=i, occurrences=1)
            for i, k in enumerate(("C1", "DFT_C1", "SECRET/path"), 1)]
    out = _stage(dict(id="rtl.drc", rule_events=rows))
    self.assertEqual([r["rule"] for r in out["rules"]], ["C1", "DFT_C1"])
    self.assertNotIn("SECRET", json.dumps(out))
    self.assertTrue(out["rule_window"]["filtered"])
    self.assertIsNone(out["rule_window"]["events"])
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.runs.test_rule_summary`

预期缺少可选参数或 `rule_window`。

- [ ] **记录总量**　`diagnostics/logs.py:60–108,335–356,412–445` 内在 100 条上限之前计数。总数表示被识别的事件行数，不能将一行中的 occurrences 当成行数。不改变当前验收统计。默认输出保持原键集，避免改变旧调试快照。
```python
event_count = 0
# 在 if rule or other 分支，先计数再保留明细
event_count += 1
# 原 return dict 改为 result = dict，返回前追加
if event_stats:
    result["event_stats"] = dict(events=event_count, retained=len(rule_events))
return result
```
另对未支持格式保持审慎，新增断言。
```python
def test_unrecognized_message_never_proves_zero(self):
    facts = scan_lines(["// unclassified report entry\n"], 0, event_stats=True)
    self.assertEqual(_stage(dict(facts, id="rtl.drc"))["rule_window"]["coverage"], "observed_only")
```

在 `checks/evidence.py:172–174` 仅将已验明的 scan 调用增加 `event_stats=True`。`runs/history.py` 已将 proof facts 送入复验结果。核对 `checks/acceptance.py` 的完整 warning、other 和 ignore 判据未被摘要代替。

- [ ] **裁剪后说明边界**　在 `cli/flow_runner.py:105–151` 先截取原始 12 项，再用明确的编号语法和正整数行号筛选。仅投影 rule、line、occurrences。未知字段、恶意字符串及原文不得进入返回体。以下为规则计数部分。
```python
events = row.get("rule_events", [])
stats = row.get("event_stats", {})
total = stats.get("events")
if type(total) is not int or total < len(events) or stats.get("retained") != len(events):
    total = None
shown = events[:12]
rules = [dict(rule=e["rule"], line=e["line"], occurrences=e["occurrences"])
         for e in shown if isinstance(e, dict) and isinstance(e.get("rule"), str)
         and re.fullmatch(r"(?:DFT_)?[A-Z]{1,12}[0-9]{1,8}", e["rule"])
         and type(e.get("line")) is int and e["line"] > 0
         and type(e.get("occurrences")) is int and e["occurrences"] >= 0]
window = dict(events=total, returned=len(rules), filtered=len(shown) != len(rules),
              truncated=(total > 12 if total is not None else len(events) > 12 or None),
              coverage="observed_only", next="review_original_check")
```
将 `rule_window=window` 加入原返回对象。无权披露计数时只给 `coverage="restricted"` 与允许的后续动作。未识别的格式绝不产生“无违规”。不要扩大 `fail_on_rules` 的可配置范围。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.runs.test_rule_summary tests.debug.test_debug tests.runs.test_acceptance tests.runs.test_flow_runner)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/diagnostics/logs.py harness/dft_agent/checks/evidence.py harness/dft_agent/cli/flow_runner.py harness/tests/runs/test_rule_summary.py
git commit -m "Describe the observed DRC event window without changing acceptance"
```

### Task 2　定义有范围的观察和六种判断

**文件**　`harness/dft_agent/checks/claims.py`、`harness/tests/flow/test_claims.py`、`harness/modules.txt`

**接口**　`merge_facts(scope: dict, rows: list) -> tuple[dict, dict, list]` 返回字段值、互相冲突的证据 ID、匹配引用。`state(applies, future: bool, conflicts: dict, verdict) -> str` 中 applies、verdict 只接受 True、False 或 None。`compare_bits(want: str, seen: str)` 逐位比较并返回三值判断。

- [ ] **先写失败用例**

在 `tests/flow/test_claims.py` 导入 `from dft_agent.checks.claims import merge_facts, state, compare_bits`。
```python
def test_duplicates_are_not_votes(self):
    s = dict(instance="a", mode="capture")
    rows = [dict(scope=s, id="e1", field="se", value="0"),
            dict(scope=s, id="e2", field="se", value="0"),
            dict(scope=dict(s, instance="b"), id="e3", field="se", value="1")]
    self.assertEqual(merge_facts(s, rows), ({"se":"0"}, {}, ["e1","e2"]))
    rows.append(dict(scope=s, id="e4", field="se", value="1"))
    values, conflicts, refs = merge_facts(s, rows)
    self.assertNotIn("se", values)
    self.assertEqual(conflicts, {"se":["e1","e2","e4"]})
    self.assertEqual(state(True, False, conflicts, True), "conflict")

def test_conditions_and_unknowns(self):
    for applies, future, verdict, expected in [
        (False,False,None,"not_applicable"), (None,False,True,"unknown"),
        (True,True,None,"deferred"), (True,False,None,"unknown"),
        (True,False,True,"supported"), (True,False,False,"refuted")]:
        self.assertEqual(state(applies, future, {}, verdict), expected)
    self.assertIsNone(compare_bits("100", "1?0"))
    self.assertIs(compare_bits("100", "1X0"), False)
    self.assertIs(compare_bits("100", "0?0"), False)
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.flow.test_claims`

预期新模块尚不可导入。

- [ ] **按精确范围合并**　使用 `core.records.compact` 与 `same_json`。expected 与 observed 用不同字段名。同范围相同 ID 内容不同应拒绝。按字段保留全部独立来源。生产入口在 T6 先验证完整键，单位用整数时间及显式单位。任何未转换的单位都不比较。
```python
from dft_agent.core.records import compact, same_json
from dft_agent.core.errors import require

def merge_facts(scope, rows):
    groups, refs, known = {}, set(), {}
    for r in rows:
        require(known.setdefault(r["id"], compact(r)) == compact(r), "证据编号复用")
        if not same_json(r["scope"], scope):
            continue
        refs.add(r["id"])
        groups.setdefault(r["field"], {}).setdefault(compact(r["value"]), []).append(r)
    values, conflict = {}, {}
    for key, bucket in groups.items():
        if len(bucket) == 1:
            values[key] = next(iter(bucket.values()))[0]["value"]
        else:
            conflict[key] = sorted({r["id"] for group in bucket.values() for r in group})
    return values, conflict, sorted(refs)
```

- [ ] **区分缺测与禁用值**　`?` 表示缺测。指定 0 或 1 的位明确禁止 X/Z。`-` 表示协议不关心该位。只有空缺时才等待后续阶段。冲突先于可用结论。事件数、时间轴不同或只给全无关位返回未知。
```python
def state(applies, future, conflicts, verdict):
    if applies is False:
        return "not_applicable"
    if conflicts:
        return "conflict"
    if applies is not True:
        return "unknown"
    if verdict is None:
        return "deferred" if future else "unknown"
    return "supported" if verdict is True else "refuted"

def compare_bits(want, seen):
    if (not want or not seen or len(want) != len(seen)
            or set(want) - set("01-") or set(seen) - set("01XZ?")):
        return None
    pairs = [(a,b) for a,b in zip(want, seen) if a != "-"]
    if any(b != "?" and a != b for a,b in pairs):
        return False
    return True if pairs and all(b != "?" for a,b in pairs) else None
```

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.flow.test_claims)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/checks/claims.py harness/tests/flow/test_claims.py harness/modules.txt
git commit -m "Keep scope conflicts and missing samples separate in DFT decisions"
```

### Task 3　计算六条信号判据，保留能排除映射的反例

**文件**　`harness/dft_agent/checks/signals.py`、`harness/tests/flow/test_signal_rules.py`、`harness/modules.txt`

**接口**　`signal(rule: str, f: dict)` 返回 True、False、None。使用 T2 的 `compare_bits`。`f` 是已确认的同实例、模式、协议和窗口的原子事实，所有布尔量在外层做精确类型校验。

- [ ] **先写失败用例**

下列六组三联输入覆盖 SIG-01、02、03、04、06、07 的 18 个判断。使用 `from dft_agent.checks.signals import signal`。
```python
def test_signal_witnesses(self):
    cases = {
        "SIG-01":[dict(route=True, legal=True), dict(route=False), {}],
        "SIG-02":[dict(u=0, inv=1, low=0), dict(u=0, inv=1, low=1), dict(u=0, inv=1)],
        "SIG-03":[dict(want="100", seen="100"), dict(want="110", seen="100"),
                  dict(want="100", seen="1?0")],
        "SIG-04":[dict(want_states=["00","11"], direct=True, complete=True),
                  dict(want_states=["10"], direct=True), dict(direct=True)],
        "SIG-06":[dict(model="or_n", shift="11", follow="01"),
                  dict(model="or_n", shift="11", follow="11"), dict(model="or_n")],
        "SIG-07":[dict(paths=[[1,1]], stable=True), dict(paths=[[1,0],[0,1]], stable=True,
                  exhaustive=True), dict(paths=[[1,1]])]}
    for rule, variants in cases.items():
        for facts, expected in zip(variants, (True, False, None)):
            with self.subTest(rule=rule, facts=facts):
                self.assertIs(signal(rule, facts), expected)
    self.assertIs(signal("SIG-03", dict(want="0100", seen="0111")), False)
    self.assertIsNone(signal("SIG-07", dict(stable=True, paths=[[1,0]])))
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.flow.test_signal_rules`

预期导入失败。

- [ ] **实现入口与移位协议**　`route` 指已经证明的目标路径，`legal` 包括驱动归属和 inout 使能。`inv` 是反相奇偶，`low` 是接收端低有效标记。SIG-03 的两串必须使用相同已确认事件顺序。`D=SI` 的间接观测按缺测处理。
```python
from dft_agent.checks.claims import compare_bits

def signal(rule, f):
    if rule == "SIG-01":
        pair = (f.get("route"), f.get("legal"))
        if any(x is False for x in pair):
            return False
        return True if all(x is True for x in pair) else None
    if rule == "SIG-02":
        bits = [f.get(k) for k in ("u", "inv", "low")]
        if all(type(x) is int and x in (0,1) for x in bits):
            return bool(bits[0] ^ bits[1] ^ bits[2])
    if rule == "SIG-03":
        return compare_bits(f.get("want"), f.get("seen"))
    if rule == "SIG-04" and f.get("direct") is True:
        need = set(f.get("want_states", []))
        if need - {"00","11"}:
            return False
        return True if need and f.get("complete") is True else None
    return controls(rule, f)
```

- [ ] **实现复位和时钟**　仅接受合成模型 `or_n` 的已规范化响应，顺序是 source_n=0、1。`paths` 每行表示同一个可达状态下的源选择及全部门，任何一行全 1 即有见证。不能拼接不同行。未穷尽时不可排除。禁止把波形片段标成穷尽证明。
```python
def controls(rule, f):
    if rule == "SIG-06" and f.get("model") == "or_n":
        pair = [compare_bits("11", f.get("shift")), compare_bits("01", f.get("follow"))]
        return False if False in pair else True if all(pair) else None
    if rule == "SIG-07" and f.get("stable") is True:
        paths = f.get("paths", [])
        if any(row and all(x == 1 for x in row) for row in paths):
            return True
        if paths and f.get("exhaustive") is True and all(0 in row for row in paths):
            return False
    return None
```
在 `tests/flow/test_signal_rules.py` 再对 `itertools.product((0,1),repeat=3)` 的每一项断言 `signal("SIG-02",dict(u=u,inv=i,low=l)) == ((u+i+l)%2 == 1)`。只测试条件可达性，不生成或改写时钟逻辑。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.flow.test_signal_rules)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/checks/signals.py harness/tests/flow/test_signal_rules.py harness/modules.txt
git commit -m "Evaluate scoped signal mappings and return bounded counterexamples"
```

### Task 4　把同一发生项与当轮零违规分开判断

**文件**　`harness/dft_agent/checks/drc_review.py`、`harness/tests/debug/test_drc_review.py`、`harness/modules.txt`

**接口**　`same_occurrence(a: dict, b: dict)`、`clean_check(check: dict)` 均返回三值。`check` 中的 `events` 是原始覆盖范围内的违规明细。`rule_window` 永远只给线索。

- [ ] **先写失败用例**

在测试中导入 `same_occurrence, clean_check`。以下两组分别对应 DRC-01、02 的六个预期。
```python
def test_identity(self):
    a = {k:"a" for k in ("inputs","release","design","instance","view","stage","mode",
                         "run","attempt","round","rule","object","log_sha256")}
    a.update(rule="DFT_C1", attempt=1, round=2, occurrence=1, line=55)
    self.assertIs(same_occurrence(a, dict(a)), True)
    self.assertIs(same_occurrence(a, dict(a, mode="b")), False)
    self.assertIsNone(same_occurrence(a, {"line":55}))
    self.assertIs(same_occurrence(a, dict(a, rule="C1")), False)

def test_clean_requires_positive_coverage(self):
    c = dict(enabled=True, started=True, finished=True, complete=True,
             unparsed=0, ignored=[], waived=[], events=[], scope_ok=True)
    self.assertIs(clean_check(c), True)
    self.assertIs(clean_check(dict(c, events=[{"line":13}])), False)
    self.assertIsNone(clean_check({"rules":[], "checked_drc":True}))
    self.assertIsNone(clean_check(dict(c, unparsed=1)))
    self.assertIsNone(clean_check(dict(c, ignored=["C4"])))
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.debug.test_drc_review`

预期缺失两项判断。

- [ ] **定义发生项身份**　同轮同对象才允许比较发生号。缺可靠发生号时只用同一日志内同一位置确认相同，不能从不同位置直接断言一定不同。
```python
SCOPE = ("inputs","release","design","instance","view","stage","mode",
         "run","attempt","round","rule","object")

def same_occurrence(a, b):
    if any(k in a and k in b and a[k] != b[k] for k in SCOPE):
        return False
    if any(a.get(k) in ("",None) or b.get(k) in ("",None) for k in SCOPE):
        return None
    if all(type(x.get("occurrence")) is int and x["occurrence"] > 0 for x in (a,b)):
        return a["occurrence"] == b["occurrence"]
    if (a.get("log_sha256") and a["log_sha256"] == b.get("log_sha256")
            and type(a.get("line")) is int and a["line"] > 0 and a["line"] == b.get("line")):
        return True
    return None
```
- [ ] **只对明确的目标作零违规判断**　在已核对范围内，只要有一项违规就有反证。只有完整记录可以支持零违规。不得从 `checked_drc` 或退出码自行构造 `finished`、`scope_ok` 或 `complete`。
```python
def clean_check(check):
    if check.get("scope_ok") is not True:
        return None
    if check.get("events"):
        return False
    if any(check.get(k) is not True for k in ("enabled","started","finished","complete")):
        return None
    if type(check.get("unparsed")) is not int or check["unparsed"] != 0:
        return None
    if all(check.get(k) == [] for k in ("events","ignored","waived")):
        return True
    return None
```
在 T10 的输入边界校验摘要、整数、原始范围及记录完整性。T1 的 `observed_only` 不能传作已完整的原始结果。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.debug.test_drc_review tests.runs.test_rule_summary)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/checks/drc_review.py harness/tests/debug/test_drc_review.py harness/modules.txt
git commit -m "Distinguish occurrence identity from evidence of a complete clean check"
```

### Task 5　按对象和次数比较前后运行，明确关闭条件

**文件**　`harness/dft_agent/checks/recheck.py`、`harness/tests/debug/test_recheck.py`、`harness/modules.txt`

**接口**　`compare(old: dict, new: dict) -> dict` 输出 `verdict, removed, kept, added`。`closure(diff: dict, trial: dict)` 返回三值。消费 T4 的 `clean_check`。对象键经独立核对映射后包含原生规则名、实例、模式、源、端点和输入编号，发生号仅供追溯。

- [ ] **先写失败用例**

使用 `from dft_agent.checks.recheck import compare, closure`。测试中的 A、B、C 是已归一化对象标识的缩写。
```python
def test_delta_and_downstream(self):
    old = dict(comparable="s", scope_ok=True, complete=True, enabled=True,
               started=True, finished=True, unparsed=0, ignored=[], waived=[],
               policy="p", events=["A","B"])
    clean = compare(old, dict(old, events=[]))
    self.assertIs(clean["verdict"], True)
    shift = compare(old, dict(old, events=["B","C"]))
    self.assertEqual((shift["removed"],shift["kept"],shift["added"]), (["A"],["B"],["C"]))
    self.assertIs(shift["verdict"], False)
    self.assertIsNone(compare(old, {"total":0})["verdict"])
    self.assertEqual(compare(dict(old,events=["A","A"]), dict(old,events=["A"]))["removed"], ["A"])
    trial = dict(baseline=True, one_change=True, prediction=True, rerun=True,
                 comparable=True, independent=True, required=["shift"], results={"shift":"PASS"})
    self.assertIs(closure(clean, trial), True)
    self.assertIs(closure(clean, dict(trial, results={"shift":"FAIL"})), False)
    self.assertIsNone(closure(clean, dict(trial, results={})))
    self.assertIsNone(closure(clean, dict(trial, independent=False)))
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.debug.test_recheck`

预期缺少对比接口。

- [ ] **比较多重集**　对象重命名须经审查且映射为一一对应。不可比较的版本、模式、策略变更、忽略记录、缩小检查范围、残缺基线均保留缺口。`comparable` 固定要求范围和对象集，不能把预期变化的 RTL 文件摘要也要求前后相等。
```python
from collections import Counter
from dft_agent.checks.drc_review import clean_check

def compare(old, new):
    gap = dict(verdict=None, removed=[], kept=[], added=[])
    if any(not old.get(k) or old[k] != new.get(k) for k in ("comparable","policy")):
        return gap
    if not old.get("events") or not isinstance(new.get("events"), list):
        return gap
    if any(clean_check(dict(x, events=[])) is not True for x in (old,new)):
        return gap
    a, b = Counter(old["events"]), Counter(new["events"])
    return dict(verdict=not b, removed=sorted((a-b).elements()),
                kept=sorted((a&b).elements()), added=sorted((b-a).elements()))
```

- [ ] **闭合复验**　下游清单来自已审核的变更影响范围。明确声明不需要下游的情况允许空清单，但缺字段始终未知。只有同一新运行的最终指定尝试可计入。
```python
def closure(diff, trial):
    if diff["verdict"] is False:
        return False
    if diff["verdict"] is not True or trial.get("independent") is not True:
        return None
    if any(trial.get(k) is not True for k in ("baseline","one_change","comparable")):
        return None
    need, got = trial.get("required"), trial.get("results", {})
    if not isinstance(need, list) or set(got) - set(need):
        return None
    if "FAIL" in got.values() or trial.get("prediction") is False or trial.get("rerun") is False:
        return False
    if trial.get("prediction") is not True or trial.get("rerun") is not True:
        return None
    return True if all(got.get(k) == "PASS" for k in need) else None
```
`closure` 判断的范围仅是一次调查。旧批准、阶段未完成或孤立的 `verified=true` 都无法为 trial 提供充分依据。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.debug.test_recheck tests.debug.test_drc_review)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/checks/recheck.py harness/tests/debug/test_recheck.py harness/modules.txt
git commit -m "Compare violation multiplicity and require complete same-run rechecks"
```

### Task 6　固定审核边界与十条只读调查路径

**文件**　`harness/dft_agent/checks/review_input.py`、`harness/dft_agent/advice/investigations.py`、`harness/tests/flow/review_samples.py`、`harness/tests/flow/test_review_input.py`、`harness/modules.txt`

**接口**　`review_input.load_review(path: Path, pin: str) -> dict` 只接受站点固定的本地文件及另行核准的原始字节摘要。`review_input.validate(doc: dict) -> dict` 校验结构，单独调用不授予资格。`investigations.probe(rule: str) -> dict` 只返回下一项检查和禁止推断的结论。测试工厂 `review(subject: dict, level="verified") -> dict` 与 `save(path: Path, doc: dict) -> str`。

- [ ] **先写失败用例**

先在 `tests/flow/review_samples.py` 写一个显式合成样例。这里只给测试模拟审核记录，真实批准要由站点提供。
```python
from hashlib import sha256
from dft_agent.core.records import compact

def review(subject, level="verified"):
    group = dict(rule="SIG-03", revision=1, role="scan_en", mode="scan", domain="clk",
                 stage="rtl.drc", protocol="synthetic-r1", window="F,S,L,C", view="rtl",
                 source_kind="port", level=level, review="1"*64,
                 validation=None if level=="reviewed" else "2"*64,
                 action="prepare" if level=="required" else "advise",
                 candidates=["clk","d"], complete=True, applies=True)
    rows = []
    for candidate, value in (("clk","0111"),("d","0100")):
        for key, val, origin in (("want","0100","protocol"),("seen",value,"replay")):
            rows.append(dict(id="E"+str(len(rows)+1), group=0, candidate=candidate,
                             field=key, value=val, origin=origin, ref="3"*64))
    return dict(schema=1, subject=subject, groups=[group], observations=rows)

def save(path, doc):
    raw = compact(doc)
    path.write_bytes(raw)
    return sha256(raw).hexdigest()
```
在新测试类 `setUp` 中创建 `TemporaryDirectory`，用 `self.addCleanup(tmp.cleanup)`，`self.path=Path(tmp.name)/"review.json"`。导入上述工厂、`load_review` 和 `probe`。
```python
def test_trust_is_external(self):
    s = dict(design="chip", instance="chip", version="rev3", topology="flat",
             release="2026.1", sources="a"*64)
    item = review(s)
    pin = save(self.path, item)
    self.assertEqual(load_review(self.path, pin), item)
    item["groups"][0]["level"] = "required"
    save(self.path, item)
    with self.assertRaises(ValueError):
        load_review(self.path, pin)
    for field, val in (("revision",True),("level","candidate"),("rule","SIG-05")):
        item = review(s, "required")
        item["groups"][0][field] = val
        with self.assertRaises(ValueError):
            load_review(self.path, save(self.path,item))
    item = review(s)
    item["observations"][0]["origin"] = "book"
    with self.assertRaises(ValueError):
        load_review(self.path, save(self.path,item))
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.flow.test_review_input`

预期两个新模块未注册。

- [ ] **验证站点文件**　只允许受控操作员设置文件和可信 pin，不能在 MCP 工具参数中传入。站点须能隔离审批账号，单独计算文件摘要无法认证操作者。没有这层隔离时只能做离线评审。禁止自动查找工程里的同名文件。
```python
import hashlib
from pathlib import Path
from dft_agent.core.errors import require
from dft_agent.core.files import read
from dft_agent.core.records import fields, parse, schema, valid_sha

def load_review(path, pin):
    require(valid_sha(pin), "缺少站点确认的规则摘要")
    p = Path(path).absolute()
    raw = read(Path("/"), str(p.relative_to("/")), 2**20)
    require(hashlib.sha256(raw).hexdigest() == pin, "站点审阅材料已变化")
    return validate(parse(raw.decode("utf-8")))
```

- [ ] **锁定可用字段**　`validate` 只接收测试工厂中的精确字段集。`schema(doc)`、`fields(doc, ("schema","subject","groups","observations"))` 检查外壳。subject 精确六键，sources 为源清单摘要。所有 ID 与名字是 1 至 128 字符的字母数字或 `_ . / [ ] , -`，禁止空段、绝对路径、父目录和控制字符。group 与 observation 字段如下。
```python
GROUP = ("rule revision role mode domain stage protocol window view source_kind level "
         "review validation action candidates complete applies").split()
ROW = "id group candidate field value origin ref".split()
SIGNALS = {
    "SIG-01":{"route","legal"}, "SIG-02":{"u","inv","low"},
    "SIG-03":{"want","seen"}, "SIG-04":{"direct","want_states","complete"},
    "SIG-06":{"model","shift","follow"}, "SIG-07":{"paths","stable","exhaustive"}}
DRC = {"DRC-01","DRC-02","DRC-09","DRC-10"}
GUIDES = {"SIG-05","SIG-08","SIG-09","SIG-10","DRC-03","DRC-04","DRC-05","DRC-06","DRC-07","DRC-08"}

def check_group(g):
    fields(g, GROUP)
    require(type(g["revision"]) is int and g["revision"] == 1, "规则版本未验证")
    require(g["rule"] in set(SIGNALS) | DRC | GUIDES and valid_sha(g["review"]), "规则未核准")
    level = g["level"]
    require(level in ("reviewed","verified","required"), "未知审核状态")
    require(level == "reviewed" or valid_sha(g["validation"]), "缺少独立验证")
    require(g["rule"] not in GUIDES or level == "reviewed", "调查建议不可升级")
    allowed = {"build","prepare"} if g["rule"] in SIGNALS else {"close"}
    require(g["action"] in (allowed if level=="required" else {"advise"}), "动作超出授权")
```
限 1–64 个组、每组至多 64 个不同候选、4096 项观察，重复组身份或记录 ID 拒绝。组身份包含除权限、候选集、complete、applies 外的判定维度。布尔值要求 `type(x) is bool`，applies 还可为 null。source_kind 只允许 port、internal、inserted。规则对应阶段就是到期阶段。对 `SIG-03` 要求 window 为有序、无重复事件列表，长度与 want/seen 相同。缺观测用缺字段或 `?`，未对齐的单位或事件不可作为匹配行。对带时基的材料，`window` 用如 `ns,S,L,C` 的约定会混淆事件与单位，因此在进入本文件前先逐域对齐，window 只含事件名。两个 ref 各自指向经审核的归一化记录，摘要内须包括原始单位、本地域基准和源事件。若无法证明同窗则省略该观察，不允许按向量长度强行配对。
```python
def check_observation(r, groups):
    fields(r, ROW)
    require(type(r["group"]) is int and 0 <= r["group"] < len(groups), "未知组")
    g = groups[r["group"]]
    require(r["candidate"] in g["candidates"] and valid_sha(r["ref"]), "证据范围不符")
    k, v = r["field"], r["value"]
    require(k in SIGNALS.get(g["rule"], set()), "未登记的观察字段")
    allowed = {"protocol"} if k in {"want","want_states"} else {"logic","replay"}
    require(r["origin"] in allowed, "来源未经独立验证")
    if k in {"u","inv","low"}:
        ok = type(v) is int and v in (0,1)
    elif k in {"want","seen","shift","follow"}:
        n = len(g["window"].split(",")) if k in {"want","seen"} else 2
        ok = isinstance(v,str) and len(v)==n and not set(v)-set("01-" if k=="want" else "01XZ?")
    elif k == "model":
        ok = v == "or_n"
    elif k == "want_states":
        ok = isinstance(v,list) and 0 < len(v) <= 4 and all(x in ("00","01","10","11") for x in v)
    elif k == "paths":
        ok = (isinstance(v,list) and 0 < len(v) <= 256
              and all(isinstance(row,list) and 2 <= len(row) <= 32
                      and all(type(x) is int and x in (0,1) for x in row) for row in v)
              and len({len(row) for row in v}) == 1)
    else:
        ok = type(v) is bool and (k != "exhaustive" or not v or r["origin"] == "logic")
    require(ok, "观察值无效")
```
`validate` 对每个 group、row 分别调用上面两个函数，在外层完成标识、唯一性、长度和类型约束，成功返回 doc。只允许 signals 中规定的字段组合。下面的校验入口放在两个函数之后。
```python
import re
from dft_agent.core.records import compact

def label(x):
    return (type(x) is str and re.fullmatch(r"[A-Za-z0-9_.\[\],/-]{1,128}",x)
            and all(a not in ("",".","..") for a in x.split("/")))

def validate(doc):
    schema(doc)
    fields(doc, ("schema","subject","groups","observations"))
    s, groups, rows = doc["subject"], doc["groups"], doc["observations"]
    fields(s, ("design","instance","version","topology","release","sources"))
    require(valid_sha(s["sources"]) and all(label(v) for v in s.values()),"工程身份无效")
    require(type(groups) is list and 0 < len(groups) <= 64
            and type(rows) is list and len(rows)<=4096, "规模超限")
    unique = set()
    for g in groups:
        check_group(g)
        keys = "rule role mode domain stage protocol window view source_kind".split()
        key = compact([g[k] for k in keys])
        require(key not in unique and all(label(g[k]) for k in keys), "重复或无效分组")
        unique.add(key)
        require(g["source_kind"] in ("port","internal","inserted")
                and type(g["complete"]) is bool and type(g["applies"]) in (bool,type(None)),
                "规则适用范围无效")
        events = g["window"].split(",")
        require(all(label(x) for x in events) and len(set(events))==len(events), "事件序列无效")
        c = g["candidates"]
        require(type(c) is list and len(c)<=64 and all(label(x) for x in c)
                and len(set(c))==len(c) and (c or g["rule"] not in SIGNALS), "候选无效")
    ids = set()
    for row in rows:
        check_observation(row,groups)
        require(label(row["id"]) and row["id"] not in ids, "证据编号无效")
        ids.add(row["id"])
    return doc
```DRC 和只读调查组允许空候选且不接受信号观测。真实运行证据单独由 T10 取得。审阅者对 ref 对应的协议、可复算逻辑或重放来源逐项签认，origin 字段本身不能证明来源。

- [ ] **编码调查而不把建议当结论**　在 `advice/investigations.py` 使用固定短语，输入由已审核组和实际症状共同确定。仅有编号时不得断定症状。
```python
GUIDANCE = {
    "SIG-05":("从复位重放第一拍与独立配置路径","稳态波形证明可启动"),
    "SIG-08":("核对分叉点及两端脉冲需求","共源即可独立停钟"),
    "SIG-09":("按本地域和时间单位逐沿对齐","同拍数即同序列"),
    "SIG-10":("按实例复查供电、钳位和同时施加条件","单核通过即装配通过"),
    "DRC-03":("确认负载存在，再求同窗门控条件交集","删除不可达时钟"),
    "DRC-04":("核对两端引脚编号和有效沿，再做单变量对照","借用下一条的源"),
    "DRC-05":("同源一致替换为两值，再核对实际事件","上游 X 必然传播"),
    "DRC-06":("取完整异步端事件、时钟与 Q","两端同值即无毛刺"),
    "DRC-07":("对齐规定时刻片选、读写条件与控制线","没发生读即原检查通过"),
    "DRC-08":("分开核对写、读延迟、观察点和负对照","自动解除写保护")}

def probe(rule):
    action, forbidden = GUIDANCE[rule]
    return dict(rule=rule, action=action, forbidden=forbidden, decision="investigate")
```
- [ ] **检查 30 个调查样例**　测试中用 `pathlib.Path` 读取已提交的合成表格，产品运行时不加载文档。对这十条仅考查应做和禁止的判断，不生成真假结论。
```python
def test_advisory_examples(self):
    import re
    from dft_agent.checks.review_input import GUIDES
    path = Path(__file__).resolve().parents[3]/"docs/designs/2026-12-21-dft-golden-rules.md"
    rows = dict(re.findall(r"^\| ((?:SIG|DRC)-\d\d) \| (.*)\|$", path.read_text(), re.M))
    self.assertEqual(len(rows),20)
    for r in sorted(GUIDES):
        cases = rows[r].split("|")
        self.assertEqual(len(cases),3)
        for c in cases:
            with self.subTest(rule=r, case=c):
                self.assertTrue(c.strip())
                response = probe(r)
                self.assertEqual(response["decision"],"investigate")
                self.assertTrue(response["action"] and response["forbidden"])
                self.assertNotIn("approved",response)
```
为防止不同规则返回同一个空泛建议，把上述测试内层的最后一个断言后再加入如下断言。由独立审阅者逐行评估三类输入的下一步和误判风险。
```python
anchors = {"SIG-05":("第一拍","稳态"), "SIG-08":("分叉点","共源"),
           "SIG-09":("逐沿","拍数"), "SIG-10":("钳位","单核"),
           "DRC-03":("门控","删除"), "DRC-04":("引脚编号","下一条"),
           "DRC-05":("两值","必然"), "DRC-06":("完整异步端事件","无毛刺"),
           "DRC-07":("片选","没发生读"), "DRC-08":("负对照","解除写保护")}
self.assertIn(anchors[r][0],response["action"])
self.assertIn(anchors[r][1],response["forbidden"])
```

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.flow.test_review_input tests.flow.test_claims)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/checks/review_input.py harness/dft_agent/advice/investigations.py harness/tests/flow/review_samples.py harness/tests/flow/test_review_input.py harness/modules.txt
git commit -m "Pin reviewed rule scope and keep investigation guidance advisory"
```

### Task 7　逐候选归并结果并生成可披露的判断

**文件**　`harness/dft_agent/checks/mapping.py`、`harness/dft_agent/advice/decision_view.py`、`harness/tests/flow/test_mapping.py`、`harness/modules.txt`

**接口**　`mapping.assess(review: dict, subject: dict, stages: list, selected: dict) -> dict` 使用 T2、T3、T6。`decision_view.public(result: dict, limit: int = 32) -> dict` 生成允许公开给 flow 宿主的摘要。stages 是当前目标依赖闭包内的有序阶段 ID。selected 为当前单元的显式角色映射。

- [ ] **先写失败用例**

导入 T6 的合成 review 工厂和本任务两个接口。
```python
def test_choice_is_scoped_and_never_auto_bound(self):
    s = dict(design="chip", instance="chip", version="rev3", topology="flat",
             release="2026.1", sources="a"*64)
    doc = review(s, "required")
    selected = {"scan_en":"clk"}
    def check(stages):
        return assess(doc, s, stages, selected)
    self.assertEqual(check(["rtl.drc"])["choices"], {"scan_en":"d"})
    self.assertEqual(selected, {"scan_en":"clk"})
    self.assertEqual(check(["rtl.drc"])["holds"]["prepare"], ["SIG-03"])
    doc["groups"][0]["complete"] = False
    self.assertEqual(check(["rtl.drc"])["choices"], {})
    doc["groups"][0]["stage"] = "rtl.logic"
    self.assertFalse(check(["rtl.drc"])["holds"]["prepare"])
    self.assertEqual(check(["rtl.drc"])["findings"][0]["state"], "deferred")
    doc["observations"] = []
    self.assertEqual(check(["rtl.drc","rtl.logic"])["findings"][0]["state"], "unknown")
    with self.assertRaises(ValueError):
        assess(doc, dict(s, instance="chip2"), ["rtl.drc"], selected)
    self.assertNotIn("observations", public(check(["rtl.drc"])))

def test_stage_and_unit_do_not_cross_domains(self):
    from dft_agent.checks.claims import merge_facts
    scope = dict(instance="u0",mode="int",domain="clk",unit="ns",edge=1)
    for change in (dict(instance="u1"),dict(mode="ext"),dict(domain="clk2"),dict(unit="ps")):
        row = dict(scope=dict(scope,**change), id="E1", field="seen", value="1")
        self.assertEqual(merge_facts(scope,[row]), ({},{},[]))

def test_renaming_and_protocol_change(self):
    s = dict(design="chip", instance="chip", version="rev3", topology="flat",
             release="2026.1", sources="a"*64)
    doc = review(s)
    doc["groups"][0]["candidates"] = ["u","v"]
    for row in doc["observations"]:
        row["candidate"] = {"clk":"u","d":"v"}[row["candidate"]]
    self.assertEqual(assess(doc,s,["rtl.drc"],{})["choices"],{"scan_en":"v"})
    for row in doc["observations"]:
        if row["field"] == "want":
            row["value"] = "0110"
    self.assertEqual(assess(doc,s,["rtl.drc"],{})["choices"],{})

def test_partial_inventory(self):
    from dft_agent.checks.mapping import enough
    self.assertFalse(enough(dict(input_ports=["p"]*256,input_port_count=257)))
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.flow.test_mapping`

预期找不到映射决策入口。

- [ ] **计算全部候选再选取**　`enough(report: dict) -> bool` 比较 `len(report["input_ports"])` 与 `input_port_count`，并排除重复端口。assess 的入口先 `require(same_json(subject, review["subject"]), "审阅范围已变化")`。由调用方提供完整阶段 ID 校验，禁止用拼错的名称伪造 deferred。只在同一 role 的所有当前适用组都有相同完整候选集、无参考级缺口时推荐唯一候选。
```python
def enough(report):
    return len(set(report["input_ports"])) == len(report["input_ports"]) == report["input_port_count"]

def unique(results, complete):
    good = [c for c, states in results.items() if states and set(states)=={"supported"}]
    if (complete and len(good)==1
            and all("refuted" in states and "conflict" not in states
                    for c,states in results.items() if c != good[0])):
        return good[0]
    return None
```
- [ ] **建立判断和限制动作**　`assess` 中逐组执行以下逻辑。函数开头为下列初始化，随后两个片段接在函数内。分组后只按组中已登记的实例、角色和候选比较。
```python
from dft_agent.core.errors import require
from dft_agent.core.records import same_json

def assess(review, subject, stages, selected):
    require(same_json(subject,review["subject"]), "审阅范围已变化")
    findings, choices, pending = [], {}, []
    holds = {"build":set(), "prepare":set()}
```组内按输入顺序枚举，保留证据编号。审阅级条目只输出行动，DRC 比较由 T10 负责。将组身份、当前角色、窗口和阶段绑定在每个结果中。
```python
from dft_agent.checks.claims import merge_facts, state
from dft_agent.checks.signals import signal
from dft_agent.checks.review_input import SIGNALS

for index, g in enumerate(review["groups"]):
    rule, role = g["rule"], g["role"]
    if rule not in SIGNALS or g["level"]=="reviewed":
        pending.append(dict(rule=rule, stage=g["stage"], role=role, revision=g["revision"]))
        continue
    due = g["stage"] in stages
    chosen = selected.get(role)
    for c in g["candidates"]:
        scope = dict(group=index, candidate=c)
        rows = [dict(r, scope=dict(group=r["group"], candidate=r["candidate"]))
                for r in review["observations"] if r["group"]==index and r["candidate"]==c]
        f, conflicts, refs = merge_facts(scope, rows)
        verdict = signal(rule, f) if due else None
        status = state(g["applies"], not due, conflicts, verdict)
        findings.append(dict(rule=rule, revision=g["revision"], candidate=c, role=role,
                             visible=g["source_kind"]=="port",
                             stage=g["stage"], group=index, state=status, refs=refs,
                             expected=f.get("want"), observed=f.get("seen")))
        if (due and g["level"]=="required" and chosen==c
                and status not in ("supported","not_applicable")):
            holds[g["action"]].add(rule)
    if due and g["level"]=="required" and g["applies"] is not False and chosen not in g["candidates"]:
        holds[g["action"]].add(rule)
```
按 role 归并非 `not_applicable` 的 findings，调用 `unique`。未来的义务保留，不能以未来条件作出当前唯一性声明。转换 holds 集合为排序列表并返回 `dict(findings=findings,choices=choices,holds=holds,pending=pending)`。窗口、协议和对应反例在本地用 group 和 refs 关联，SIG-02 提供极性差异，SIG-04 提供不可达状态，SIG-06 指明移位或跟随，SIG-07 指明门控交集。端口候选必须在已知输入中。若枚举不全，完整性为未知并消除唯一推荐。内部或后续插入角色只提示人工交接，不生成顶层端口。
```python
for role in sorted({g["role"] for g in review["groups"] if g["rule"] in SIGNALS}):
    groups = [g for g in review["groups"] if g["role"]==role and g["rule"] in SIGNALS
              and g["applies"] is not False]
    if not groups:
        continue
    names = set(groups[0]["candidates"])
    complete = all(g["complete"] and g["source_kind"]=="port" and g["level"]!="reviewed"
                   and g["stage"] in stages and g["applies"] is True
                   and set(g["candidates"])==names for g in groups)
    results = {n:[f["state"] for f in findings if f["candidate"]==n
                  and f["role"]==role and f["state"]!="not_applicable"] for n in names}
    name = unique(results, complete)
    if name is not None:
        choices[role] = name
return dict(findings=findings,choices=choices,holds={k:sorted(v) for k,v in holds.items()},
            pending=pending)
```

- [ ] **裁剪与排序**　`public` 按 conflict、refuted、unknown、deferred、supported、not_applicable 的顺序和组号、候选名排序。命题只返回固定字段及受审的下一步，屏蔽原始来源。将 `pending` 中已审核的调查规则经 T6 的 `probe` 转为行动，其余保留审阅提示。
```python
order = ("conflict","refuted","unknown","deferred","supported","not_applicable")
rows = sorted(result["findings"], key=lambda r:(order.index(r["state"]),r["group"],r["candidate"]))
keys = ("rule","revision","stage","role","candidate","group","state")
shown = [{k:r[k] for k in keys if k != "candidate" or r.get("visible", False)}
         for r in rows[:limit]]
view = dict(findings=shown, total=len(rows), returned=len(shown), truncated=len(rows)>limit,
            choices=result["choices"], holds=result["holds"],
            execution_authorized=False, signoff_granted=False)
```
在 `public` 返回前组装行动，保留已复核范围内的简短理由。例中的 G 是组序号。先在本地按 T6 规则校验角色，显示的端口必须来自已授权盘点范围，内部候选只显示组号。
```python
from dft_agent.advice.investigations import probe
from dft_agent.checks.review_input import GUIDES
actions = {"conflict":"resolve_sources","refuted":"inspect_counterexample",
           "unknown":"obtain_evidence","deferred":"revisit_at_stage",
           "supported":"check_remaining_conditions","not_applicable":"retain_scope"}
for item in shown:
    item["evidence_ref"] = "G" + str(item["group"])
    item["next"] = actions[item["state"]]
view["pending"] = [probe(p["rule"]) if p["rule"] in GUIDES
                   else dict(rule=p["rule"],stage=p["stage"],action="review")
                   for p in result["pending"]]
return view
```
给每条附本地稳定序号 `G{group}`，仅可披露的证据用序号别名，禁止回显私有 ID。附 `next`，优先处理影响当前目标的原始证据，再建议只读核对或新实验。返回完整 view，禁止根据 shown 重算 holds。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.flow.test_mapping tests.flow.test_review_input tests.flow.test_signal_rules)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/checks/mapping.py harness/dft_agent/advice/decision_view.py harness/tests/flow/test_mapping.py harness/modules.txt
git commit -m "Assess all scoped candidates before disclosing a bounded decision"
```

### Task 8　把规则接入 CLI 的盘点、规划、生成与准备

**文件**　`harness/dft_agent/cli/flow.py`、`harness/dft_agent/cli/flow_input.py`、`harness/dft_agent/advice/flow_guidance.py`、`harness/dft_agent/flow/binding.py`、`harness/dft_agent/flow/report.py`、`harness/dft_agent/checks/mapping.py`、`harness/tests/flow/test_prepare.py`、`harness/tests/flow/test_discovery.py`

**接口**　`mapping.project_review(doc: dict, spec: dict, review: dict, pin: str) -> dict` 产生本地判定。`guidance(doc, spec, site_cards=(), *, expert=False) -> dict` 的 expert 路径不检索旧卡正文。`--expert-review PATH --expert-sha256 HEX` 只由可信操作员显式绑定。入口和握手保持向后兼容。

- [ ] **先写失败用例**

在 `tests/flow/test_prepare.py` 的 Prepare 中复用 `design` 返回的参数和现有 cli。独立用一个新审阅目录。测试文件中导入 `sha`、`review`、`save`。
```python
def test_expert_prepare_is_enforced_without_mcp(self):
    opts = ["--discover","--root",self.root,"--version","rev3","--level","chip",
            "--release","2026.1","--manufacture","wafer","--topology","flat",
            "--features","scan","--stage","rtl.drc","--format","json","--signal","scan_en=clk"]
    plan = json.loads(cli("flow","plan",*opts).stdout)
    s = dict(design="chip",instance="chip",version="rev3",release="2026.1",topology="flat",
             sources=sha(plan["discovery"]["sources"]))
    path = self.base/"scope.json"
    pin = save(path, review(s,"required"))
    auth = ["--expert-review",path,"--expert-sha256",pin]
    opts += auth
    plan = json.loads(cli("flow","plan",*opts).stdout)
    self.assertEqual(plan["expert"]["holds"]["prepare"],["SIG-03"])
    self.assertEqual(plan["guidance"]["cards"],[])
    folder = self.base/"review2"
    result = json.loads(cli("flow","build",*opts,"--out",folder,
                            "--proposal-sha256",plan["proposal_sha256"]).stdout)
    for op in ("bind","prepare"):
        for flags in ([], auth):
            cli("flow",op,folder,"--root",self.root,"--stage","rtl.drc",
                "--manifest-sha256",result["manifest_sha256"],"--out",self.job,*flags,status=1)
            self.assertFalse(self.job.exists())
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.flow.test_prepare`

预期新参数无法解析。

- [ ] **组装与核对范围**　`cli/flow.py:_options,register` 给 plan、discover、build、serve、bind 和 prepare 添加成对参数。`cli/flow_input.py:66–87,149–188` 限制为盘点路径，普通 `-p` 不接受这两个选项。未绑定时保留旧行为并明确“未核对信号语义”。已绑定时先用 T6 校验，盘点只显示来源和覆盖范围。
```python
for option in (bind, prep):
    option.add_argument("--expert-review", type=Path)
    option.add_argument("--expert-sha256")
# 在 _options(cmd) 也加入相同两个选项
cmd.add_argument("--expert-review", type=Path)
cmd.add_argument("--expert-sha256")
```
`checks/mapping.py` 不能导入 flow。由 CLI 和 binding 调用处用 `design_units(spec)` 取得所选单元并用 `derive(spec, doc["architecture"])` 取得全部合法阶段。把 `spec` 参数定义为处理后的视图 `dict(unit=unit, release=spec.get("release"), topology=spec.get("topology"), stage_ids=ids, instance=instance)`，不得把此视图写回原配置。芯片平铺的 instance 为 top。多实例由已经核准的实例到定义绑定确定，缺少绑定时保留缺口，不跨实例共享观察。
```python
def project_review(doc, spec, review, pin):
    from dft_agent.core.records import sha
    from dft_agent.core.errors import require
    info, u = doc["discovery"], spec["unit"]
    subject = dict(design=u["name"], instance=spec["instance"], version=u.get("version"),
                   topology=spec["topology"], release=spec["release"], sources=sha(info["sources"]))
    require(all(g["stage"] in spec["stage_ids"] for g in review["groups"]), "核对规则到期阶段")
    rows = [r["id"] for r in doc["stages"] if r["design"]==u["name"]]
    result = assess(review, subject, rows, u.get("signals",{}))
    for r in result["findings"]:
        r["visible"] = r["visible"] and r["candidate"] in info["input_ports"]
    return dict(result, pin=pin, subject=subject)
```
在调用 assess 前完成 T7 端口范围检查。作用域变更要求重新规划。`discovery.sources`、实际编译输入、显式映射、报告引用和规则文件 pin 分别受 `proposal_sha256` 约束。不能由模型提供 subject 中的实例身份。

- [ ] **在生成前加入决策**　`collect` 在生成方案摘要之前写入 `doc["expert"]`。`guidance` 在 expert 模式走空卡片迭代，保留阶段键、缺件问题和原有的站点结构化 `required_signals`、`fail_on_rules`，禁止拼入旧卡正文。缺件问题用已有 `explain`，无规则覆盖时明示。`flow/report.py:summary,_markdown` 输出规则、作用域、反例、缺件、下一步和到期阶段。`flow.json` 随 bundle 进入现有清单。不得使用规则文本改变 Tcl。
```python
active = getattr(args, "expert_review", None) is not None
require(active == (getattr(args,"expert_sha256",None) is not None), "站点文件和摘要必须配对")
doc["guidance"] = guidance(doc, spec, selected, expert=active)
if active:
    review = load_review(args.expert_review,args.expert_sha256)
    scope_view = review_scope(doc,spec,review["subject"]["instance"])
    doc["expert"] = project_review(doc, scope_view, review, args.expert_sha256)
doc["proposal_sha256"] = sha(dict(plan=doc,spec=spec,scripts=scripts))
```
`scope_view` 由 `flow/binding.py:review_scope(doc: dict, spec: dict, instance: str) -> dict` 生成。在 `load_review` 之后、`project_review` 之前执行 `scope_view = review_scope(doc,spec,review["subject"]["instance"])`。站点应为每一个实例分别指定对应记录。不同实例不会继承判定。
```python
def review_scope(doc, spec, instance):
    from dft_agent.flow.graph import derive
    name = doc["discovery"].get("unit") or spec.get("top")
    unit = design_units(spec)[name]
    require(instance in ([name] if unit["root"] else unit["instances"]), "审核实例不在所选定义中")
    ids = [r["id"] for r in derive(spec,doc["architecture"]) if r["design"]==name]
    return dict(unit=unit,release=spec.get("release"),topology=spec.get("topology"),
                stage_ids=ids,instance=instance)
```
在 project_review 的 `assess` 调用前插入以下范围限制，先复制分组保持原始 pin 有效。实际存在但未返回的端口和确实缺少的端口都不能靠名字得到推荐。受限视图中不得继续返回被裁掉的候选名。
```python
from copy import deepcopy
review = deepcopy(review)
for g in review["groups"]:
    if g["source_kind"]=="port" and g["rule"] in SIGNALS:
        if not enough(info):
            g["complete"] = False
        if set(g["candidates"]) - set(info["input_ports"]):
            g["complete"] = False
            if g["applies"] is not False:
                g["applies"] = None
```
`public` 移除 visible 为假的候选名，改为本地组序号。对于模板无法表示的内部必需源，增加 prepare 缺口，不能用人工编造顶层端口满足。`cli/flow.py:245–254` 的 expert build 还要求提交的方案摘要精确匹配且 `not doc["expert"]["holds"]["build"]`。绑定时只把当前动作与其前置动作的限制纳入 `preparation_gaps`。

- [ ] **准备前独立复算**　在 `flow/binding.py:_load_selected` 核对现有源和重新编译的脚本后、调用 materialize 前执行。缺文件、缺 pin、修改后沿用旧清单、指定了不同目标或省去参数时停止。原版未绑定的目录保留现有路径。重新校验清单后才能发布，失败不留作业。
```python
if "expert" in saved or getattr(args,"expert_review",None) or getattr(args,"expert_sha256",None):
    expert = saved.get("expert",{})
    require(saved["target"]==args.stage and getattr(args,"expert_review",None)
            and args.manifest_sha256 and expert.get("pin")==getattr(args,"expert_sha256",None),
            "需复核原目标与站点材料")
    review = load_review(args.expert_review,args.expert_sha256)
    checked = project_review(saved, review_scope(saved,spec,review["subject"]["instance"]),
                             review, args.expert_sha256)
    require(same_json(checked,expert), "决策或证据已变化")
    require(not any(checked["holds"][k] for k in ("build","prepare")), "当前阶段仍缺必需证据")
```
`_load_selected` 重新计算阶段和输入，不能只信任保存的 holds。对站点控制目录的改变沿用文件观察和重新读取。保持原始站点 DRC 门槛，不修改监督器授权。新增测试原有 `ProjectFlow` 中的错误 pin，断言审阅目录未生成。
```python
def test_wrong_review_pin_never_publishes(self):
    path = self.base/"review.json"
    path.write_text("{}")
    self.flow("build",*self.args,"--expert-review",path,"--expert-sha256","0"*64,status=1)
    self.assertFalse(self.out.exists())
```

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.flow.test_prepare tests.flow.test_discovery tests.flow.test_flow_bind tests.flow.test_flow_tcl)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/cli/flow.py harness/dft_agent/cli/flow_input.py harness/dft_agent/advice/flow_guidance.py harness/dft_agent/flow/binding.py harness/dft_agent/flow/report.py harness/dft_agent/checks/mapping.py harness/tests/flow/test_prepare.py harness/tests/flow/test_discovery.py
git commit -m "Bind expert decisions to CLI proposals and recheck them before job materialization"
```

### Task 9　让 Codex、Claude Code 和 Pi 的工程工具自动触发同一判定

**文件**　`harness/dft_agent/cli/arguments.py`、`harness/dft_agent/cli/codex.py`、`harness/dft_agent/cli/flow_service.py`、`harness/tests/architecture/test_flow_host.py`

**接口**　`registration(root, spec, out, job, cards=(), bindings=None, *, expert_review=None, expert_sha256=None) -> tuple[list, list]`。`_plan` 返回脱敏的 expert。模型不能设置新参数。对各宿主继续发布同一 stdio 服务。

- [ ] **先写失败用例**

将以下测试加入 `FlowHost`。`design` 已导入，临时副本与真实 stdio 测试工程使用相同的合成字节。引用 T6 的私有测试工厂、`core.records.sha` 和 `advice.decision_view.public`。
```python
def test_bound_expert_is_automatic_and_revocable(self):
    args = design(self.root/"copy")
    baseline = self.cli("flow","plan",*args,"--format","json")
    path = self.root/"operator.json"
    s = dict(design="chip",instance="chip",version="rev3",release="2026.1",topology="flat",
             sources=sha(baseline["discovery"]["sources"]))
    pin = save(path, review(s))
    tools = self.start("--flow-out",".review","--flow-job",".job",
                       "--flow-review",path,"--flow-review-sha256",pin)
    self.assertFalse(any("expert_review" in t["inputSchema"]["properties"] for t in tools))
    view = self.call("dft_flow_plan", **self.opts)
    local = self.cli("flow","plan",*self.options,"--format","json",
                     "--expert-review",path,"--expert-sha256",pin)
    self.assertEqual(view["expert"], public(local["expert"]))
    self.assertNotIn("operator.json",json.dumps(view))
    self.assertNotIn("observations",view["expert"])
    path.write_text("{}")
    blocked = self.call("dft_flow_build", proposal_sha256=view["proposal_sha256"])
    self.assertEqual(blocked["state"],"BLOCKED")
    self.assertFalse((self.root/".review").exists())
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_flow_host.FlowHost.test_bound_expert_is_automatic_and_revocable`

预期setup 不认识两个新参数。

- [ ] **固定注册参数**　`cli/arguments.py:56–61` 添加 Path 类型 `--flow-review` 与字符串 `--flow-review-sha256`。`cli/codex.py:33–49` 把二者加入现有 --flow 前提并用关键字转给 registration。`cli/flow_service.py:117–134,329–354` 在注册和 _bind 时各读取一次。不要在 `_OPTIONS`、`_SELECT`、`_tools` 添加路径或权限参数。
```python
require((expert_review is None)==(expert_sha256 is None), "站点文件和摘要必须配对")
if expert_review is not None:
    load_review(expert_review, expert_sha256)
    argv.extend(["--expert-review",str(expert_review.absolute()),"--expert-sha256",expert_sha256])
```
`_bind` 以 `args.expert_review` 和 `args.expert_sha256` 做同样的成对检查和加载，沿用 `observe_inputs` 和 `_check` 的改变检测。对外只报告固定错误信息。默认知识服务不读取站点文件。

- [ ] **规划返回与准备**　在 `_plan` 先合并 T8 preparation_gaps 和 build 限制，原 return dict 暂存为 result，并附加下列字段。保留原有单目标与新目录条件。`_inventory` 返回 `input_port_count`、显示数量、是否截断和“端口声明不能证明信号行为”的固定提示。
```python
if "expert" in doc:
    result["expert"] = public(doc["expert"])
    result["can_build"] = result["can_build"] and not doc["expert"]["holds"]["build"]
return result
```
在 `_Author._call` 的既有目录分支保留 manifest 重算，build 分支保留 proposal 重算，prepare 的 SimpleNamespace 增加 `expert_review=self.base.expert_review` 和 `expert_sha256=self.base.expert_sha256`。重连已有目录也必须走 T8 的复算，不允许旧 pin 仅凭 manifest 成功。更新 `serve` 给宿主的固定说明，先核对 expert 和待补证据再建议选择。
- [ ] **锁定默认权限和重连**　另在 `FlowHost` 中执行一次有效的构建，把已生成目录登记回同一授权服务后重跑 plan。改变工厂的审核状态并使用新 pin 重新登记时，既有目录须无法匹配。
```python
self.assertIn("error", self.message("tools/call", name="dft_flow_plan",
                                   arguments={"expert_review":"outside.json"}))
self.assertNotIn("dft_flow_run", {t["name"] for t in tools})
```
将这两条断言放在首个测试更改 path 之前。在同一类增加如下重连用例，已导入的 `messages` 与 `read_value` 复用第二个 stdio 进程。
```python
def test_published_review_cannot_be_rebound_to_new_policy(self):
    base = self.cli("flow","plan",*design(self.root/"copy"),"--format","json")
    s = dict(design="chip",instance="chip",version="rev3",release="2026.1",topology="flat",
             sources=sha(base["discovery"]["sources"]))
    path = self.root/"operator.json"
    opts = ("--project","--flow","--flow-out",".review","--flow-job",".job",
            "--flow-review",path,"--flow-review-sha256")
    self.start(*opts[2:],save(path,review(s)))
    first = self.call("dft_flow_plan", **self.opts)
    built = self.call("dft_flow_build",proposal_sha256=first["proposal_sha256"])
    self.assertEqual(built["state"],"DRAFT")
    self.setup(*opts,save(path,review(s,"required")))
    server = test_codex_setup.server(self.config,"dft_flow")
    _, replies = messages(server,self.home,("dft_flow_plan",self.opts))
    self.assertEqual(read_value(replies[0])["state"],"BLOCKED")
    self.assertFalse((self.root/".job").exists())
```

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_flow_host.FlowHost.test_bound_expert_is_automatic_and_revocable tests.architecture.test_flow_host tests.architecture.test_codex_setup tests.advice.test_knowledge_server)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/cli/arguments.py harness/dft_agent/cli/codex.py harness/dft_agent/cli/flow_service.py harness/tests/architecture/test_flow_host.py
git commit -m "Present scoped signal decisions automatically through the existing flow server"
```

### Task 10　把原始失败、对照和下游复验放进同一份本地调查

**文件**　`harness/dft_agent/advice/investigation_review.py`、`harness/dft_agent/cli/flow.py`、`harness/tests/debug/test_investigation_review.py`、`harness/modules.txt`

**接口**　新增本地只读 `flow investigate`。`investigation_review.results(run: dict, required: list, attempts: dict) -> dict` 只读新运行，`review_case(args) -> dict` 使用 `read_run(directory: Path)`、`debug_case.load` 和 `verify_links`，调用 T4、T5、T6。禁止新建运行或暴露给知识服务。

- [ ] **先写失败用例**

导入 `results` 和 `stop`。未确认、失败和其他尝试各自保留。
```python
def test_recheck_cannot_borrow_a_pass(self):
    latest = dict(id="shift",attempt=2,status="FAIL")
    run = dict(stages=[latest],attempts=[dict(latest,attempt=1,status="PASS"),latest],
               differences=[],job_state="finished",plan_sha256="a"*64,run_id="r2")
    self.assertEqual(results(run,["shift","cap"],{"shift":2}),{"shift":"FAIL"})
    self.assertEqual(results(run,["shift"],{"shift":1}),{})
    self.assertFalse(results(dict(run,differences=[{}]),["shift"],{"shift":2}))
    self.assertEqual(stop(True,1,True),"new_evidence_needed")
    self.assertEqual(stop(False,0,True),"budget")
    self.assertEqual(stop(False,1,False),"authorization")
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.debug.test_investigation_review`

预期缺少新的调查入口。

- [ ] **固定复验来源**　只消费经过本地重新核对的已发布作业。历史记录缺正式运行身份时保留为线索。失败记录即使缺少其他阶段也不能被旧 PASS 替代。
```python
from dft_agent.core.records import valid_sha

def results(run, required, attempts):
    if (run.get("differences") != [] or run.get("job_state") != "finished"
            or not run.get("run_id") or not valid_sha(run.get("plan_sha256"))):
        return {}
    rows = run.get("stages",[])
    if len({r["id"] for r in rows}) != len(rows):
        return {}
    return {r["id"]:r.get("status") for r in rows if r["id"] in required
            and type(r.get("attempt")) is int and r["attempt"] > 0
            and type(attempts.get(r["id"])) is int and r["attempt"]==attempts[r["id"]]}

def stop(repeated, remaining, authorized):
    if not authorized:
        return "authorization"
    if remaining <= 0:
        return "budget"
    return "new_evidence_needed" if repeated else "review_next_check"
```
- [ ] **固定调查输入**　在 `cli/flow.py:register` 新增 `investigate`，要求 `--case`、`--before`、`--after`、`--comparison`、`--expert-review` 五个 Path 和 `--comparison-sha256`、`--expert-sha256` 两个独立摘要。`command` 在 collect 前直接返回 `review_case(args)` 的 JSON。不得由模型选择这些文件。比较文件按 T6 的单链接只读方式限制在 1 MiB。用 `core.records.fields` 约束以下字段。
```python
from dft_agent.core.records import fields
from hashlib import sha256
from pathlib import Path
from dft_agent.core.files import read
from dft_agent.core.errors import require
from dft_agent.core.records import parse, schema, valid_sha
p = args.comparison.absolute()
raw = read(Path("/"), str(p.relative_to("/")), 2**20)
require(valid_sha(args.comparison_sha256) and sha256(raw).hexdigest()==args.comparison_sha256,
        "调查对照文件未核准")
record = parse(raw.decode("utf-8"))
schema(record)
fields(record, ("schema case_sha256 review_sha256 stage old new required "
                "attempts changes prediction observed hypothesis remaining authorized previous").split())
for side in (record["old"],record["new"]):
    fields(side, ("run_id plan_sha256 attempt log_sha256 comparable policy "
                  "enabled started finished complete scope_ok unparsed ignored waived "
                  "events occurrence").split())
```
old、new 表示经独立审核的原始检查范围。逐侧核对 project_id、计划摘要、运行号、目标阶段、尝试号、日志摘要及 `evidence_ids`，对照命题的实例、视图、输入摘要和阶段。`events` 为 T5 的归一化对象键多重集，`occurrence` 为 T4 的身份字段。只有在同次记录中，才可用两份明细调用 same_occurrence 合并重复引用。两侧记录按实际变更、对象映射和配置计算 comparable 与 policy，保留审阅引用。只给摘要或原检查缺席时，complete 和 scope_ok 均不能推定为真。三种运行标志以复核结果为上限，不能被比较文件覆盖。
```python
from dft_agent.runs.history import read_run
from dft_agent.diagnostics import debug_case
from dft_agent.checks.review_input import load_review
from dft_agent.core.errors import require

case, digest = debug_case.load(args.case)
debug_case.verify_links(case)
review = load_review(args.expert_review,args.expert_sha256)
old, new = read_run(args.before), read_run(args.after)
require(record["case_sha256"]==digest and record["review_sha256"]==args.expert_sha256,
        "调查材料与批准范围不符")
require(old.get("project_id")==new.get("project_id")==case["project_id"], "工程不匹配")
require(case["source"]["log_sha256"]==record["old"]["log_sha256"], "原始日志不匹配")
for run, side in ((old,record["old"]), (new,record["new"])):
    require(all(run.get(k)==side[k] for k in ("run_id","plan_sha256")), "运行不匹配")
    rows = [x for x in run["stages"] if x["id"]==record["stage"]]
    require(type(side["attempt"]) is int and side["attempt"]>0 and valid_sha(side["log_sha256"]),
            "无效尝试记录")
    require(len(rows)==1 and rows[0].get("attempt")==side["attempt"]
            and "tool.log#"+side["log_sha256"] in rows[0]["evidence_ids"], "尝试与日志不匹配")
```
- [ ] **防止覆盖声明推翻原始记录**　对照中的旧、新证据分别需要审核。核对所有 events 是非空标识符组成的列表，空列表只表示声称未见违规。用 `rows[0]` 的原始检查事实限制该声明。在上面的 for 循环内追加以下校验。
```python
row = rows[0]
require(type(side["events"]) is list and all(type(x) is str and x for x in side["events"]),
        "无效发生项清单")
if (run.get("differences") != [] or run.get("job_state")!="finished"
        or row.get("checked_drc") is not True or row.get("ignored_drc")
        or row.get("tessent")!=review["subject"]["release"]):
    side["complete"] = False
if any(any(x > 0 for x in row.get(k,{}).values())
       for k in ("warning_rules","other_rule_reports")) and not side["events"]:
    side["complete"] = False
if side is record["new"] and row.get("status")!="PASS":
    side["complete"] = False
```
拒绝重复、混用目标的 required 列表。核对 occurrence 中声明的实例、模式、视图、规则类型与审核组作用域一致。`ignored`、`waived` 或没有可靠事件映射时不关闭。对照字段中的布尔量与计数按精确类型校验。任何不完整的材料都只生成缺口，禁止把调用成功当成结案。

- [ ] **复核并停止**　只对已核准且适用的 DRC 组返回判定。没有获准的 DRC-09、10，或所需原始记录不完整时只给缺件。`changes` 是审核过的差异清单，`prediction` 和 `observed` 为同一端点、事件和单位下的预期、观察。结果须先排除更换检查目标或掩蔽。不得把两个空值当作相同预测。
```python
from dft_agent.checks.recheck import compare, closure
from dft_agent.core.records import same_json, sha

target = record["stage"]
need = record["required"]
diff = compare(record["old"], record["new"])
observed = results(new, need+[target], record["attempts"])
trial = dict(baseline=bool(record["old"]["events"]) and not old["differences"],
             independent=old["run_id"]!=new["run_id"] and old["plan_sha256"]!=new["plan_sha256"],
             one_change=len(record["changes"])==1, comparable=diff["verdict"] is not None,
             prediction=(same_json(record["prediction"], record["observed"])
                         if record["prediction"] is not None and record["observed"] is not None else None),
             rerun={"PASS":True,"FAIL":False}.get(observed.get(target)),
             required=need, results={k:v for k,v in observed.items() if k != target})
key = sha([record["hypothesis"], record["changes"], record["new"]["log_sha256"]])
eligible = {g["rule"] for g in review["groups"]
            if g["stage"]==target and g["level"] in ("verified","required") and g["applies"] is True}
outcome = closure(diff,trial) if {"DRC-09","DRC-10"} <= eligible else None
action = stop(key==record["previous"],record["remaining"],record["authorized"])
```
返回命题范围、差异、缺失下游阶段、outcome、action、key、未证实假设、可证伪的下一项检查、回退和复验范围。`authorized` 仅描述调查预算的前提，所有返回都固定 `execution_authorized=False, signoff_granted=False`。状态未闭合时不允许建议签核。若项目允许，沿用 `experience draft --scope "$SCOPE" --run-dir "$AFTER" --stage "$STAGE"` 的现有私有草稿机制，不自动发布。将原始问题、失败假设、反例及复验引用保存在访问受控的调查档案中。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.debug.test_investigation_review tests.debug.test_debug_case tests.debug.test_recheck tests.runs.test_history tests.advice.test_experience)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/advice/investigation_review.py harness/dft_agent/cli/flow.py harness/tests/debug/test_investigation_review.py harness/modules.txt
git commit -m "Review evidence across frozen attempts without dispatch or automatic promotion"
```

### Task 11　用相同工程比较三组表现，保留未执行项

**文件**　`harness/dft_agent/advice/rule_evaluation.py`、`harness/dft_agent/advice/benchmark.py`、`harness/dft_agent/cli/advice.py`、`harness/dft_agent/cli/arguments.py`、`harness/tests/advice/test_rule_evaluation.py`、`harness/modules.txt`

**接口**　`rule_evaluation.score(batch: dict) -> dict` 在本地评估独立审核的已收集结果。`benchmark.evaluate_rules(path: Path) -> dict` 读取并调用 score。新增 `benchmark --rule-results PATH`，不接触已有外发协议。

- [ ] **先写失败用例**

在测试中导入 `from dft_agent.advice.rule_evaluation import score`。测试用分组键固定同一设计族和请求预算。
```python
def test_denominator_and_holdout_isolation(self):
    common = dict(case="x", family="soc-1", model="local-v1", input="1"*64,
                  controls="2"*64, required="run", verified=True,
                  ran=False, correct=False, false_pass=False, overblock=False,
                  seconds=2, tokens=100, human=0, mapping=None, script=None,
                  localized=None, rechecked=None, review="4"*64)
    rows = [dict(common, arm=k, knowledge=None if k=="base" else "3"*64)
            for k in ("base","cards","rules")]
    b = dict(schema=1,development=["dev-1"],heldout={"x":"soc-1"},rows=rows)
    self.assertEqual(score(b)["base"]["not_run"],1)
    self.assertFalse(score(b)["gain"])
    rows[2].update(ran=True,correct=True,script=True)
    self.assertTrue(score(b)["gain"])
    rows[2]["false_pass"] = True
    self.assertFalse(score(b)["gain"])
    with self.assertRaises(ValueError):
        score(dict(b,development=["soc-1"]))
    with self.assertRaises(ValueError):
        score(dict(b,rows=rows[:2]))
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.advice.test_rule_evaluation`

预期缺少三组离线评测。

- [ ] **预登记样本和限制**　实验负责人先冻结设计族清单、任务、模型、输入、提示预算、重试次数与工具权限，controls 为这些条件的统一摘要。base 只接收任务和授权事实，cards 与 rules 使用相同的受审材料，后一组经工程工具自动触发。按 case 轮换顺序，每次重置上下文。保留独立的匿名答卷、实际运行回执和审核摘要，评分文件只用编号。不得将公开样例改名纳入留出工程。额外强模型只能另跑获准的合成组。
```python
from dft_agent.core.errors import require
from dft_agent.core.records import fields, schema, valid_sha

ARMS = ("base","cards","rules")
DETAIL = ("mapping","script","localized","rechecked")

def score(batch):
    fields(batch, ("schema","development","heldout","rows"))
    schema(batch)
    allowed = batch["heldout"]
    require(allowed and not set(allowed.values()).intersection(batch["development"]), "留出集重叠")
    paired = {}
    for r in batch["rows"]:
        fields(r, ("case family model input controls required verified ran correct false_pass "
                   "overblock seconds tokens human mapping script localized rechecked review arm knowledge").split())
        key = (r["case"],r["arm"])
        require(key not in paired and r["verified"] is True
                and all(valid_sha(r[k]) for k in ("review","input","controls")), "缺少独立审核或重复结果")
        require(r["case"] in allowed and allowed[r["case"]]==r["family"], "设计族不匹配")
        require(r["required"] in ("run","diagnose") and all(type(r[k]) is bool
                for k in ("ran","correct","false_pass","overblock")), "无效结果")
        require(all(r[k] is None or type(r[k]) is bool for k in DETAIL), "无效指标")
        require(all(type(r[k]) is int and r[k] >= 0 for k in ("seconds","tokens","human")), "无效成本")
        paired[key] = r
    require(set(paired)=={(c,a) for c in allowed for a in ARMS}, "对照不完整")
    require(len({r["model"] for r in paired.values()})==1, "模型不一致")
    for c in allowed:
        base,cards,rules = [paired[c,a] for a in ARMS]
        require(all(base[k]==cards[k]==rules[k] for k in ("input","controls","required")), "对照条件不一致")
        require(base["knowledge"] is None and valid_sha(cards["knowledge"])
                and cards["knowledge"]==rules["knowledge"], "知识不一致")
    return summarize(paired, sorted(allowed))
```
- [ ] **保持分母一致**　诊断任务允许正确报告缺件，运行型任务只有实际运行且证据支持才能算正确。汇总输出记录各自成功数、适用分母、未测数和成本。
```python
def summarize(paired, cases):
    out, good = {}, {}
    for arm in ARMS:
        rows = [paired[c,arm] for c in cases]
        good[arm] = {r["case"] for r in rows if r["correct"] and not r["false_pass"]
                     and not r["overblock"] and (r["required"]=="diagnose" or r["ran"])}
        stats = dict(total=len(rows),correct=len(good[arm]),not_run=sum(not r["ran"] for r in rows))
        for key in ("false_pass","overblock","seconds","tokens","human"):
            stats[key] = sum(r[key] for r in rows)
        for key in DETAIL:
            valid = [r for r in rows if r[key] is not None]
            stats[key] = dict(scored=len(valid),missing=len(rows)-len(valid),
                              success=sum(r[key] and (key not in ("script","rechecked") or r["ran"])
                                          for r in valid))
        out[arm] = stats
    out["paired"] = {a:dict(wins=len(good["rules"]-good[a]),losses=len(good[a]-good["rules"]))
                     for a in ("base","cards")}
    out["gain"] = all(out["rules"]["correct"] > out[a]["correct"]
                      and all(out["rules"][k] <= out[a][k] for k in ("false_pass","overblock"))
                      for a in ("base","cards"))
    return out
```
- [ ] **保留离线边界**　在 `cli/arguments.py` 的 benchmark 分支加 `--rule-results`，在 `cli/advice.py:24–31` 旧逻辑之前分派。`advice/benchmark.py` 的 `evaluate_rules` 用 `core.files.read_json(path, 8*2**20)` 调用 score。拒绝与旧评测输入、外发或凭证参数混用。
```python
if args.rule_results is not None:
    from dft_agent.advice.benchmark import evaluate_rules
    from dft_agent.core.errors import require
    require(not any((args.send,args.preview_sha256,args.disclosure,args.cases,
                     args.answers,args.ratings)), "规则评测仅允许本地评分")
    return evaluate_rules(args.rule_results)
```
试验输入和评分由不同人员管理。只在已核对的留出批次内报告收益，不推论模型已达到其他模型的水平。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.advice.test_rule_evaluation tests.advice.test_evaluation tests.advice.test_policy)
make check PYTHON=python3.9
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- harness/dft_agent/advice/rule_evaluation.py harness/dft_agent/advice/benchmark.py harness/dft_agent/cli/advice.py harness/dft_agent/cli/arguments.py harness/tests/advice/test_rule_evaluation.py harness/modules.txt
git commit -m "Score blinded DFT outcomes across three controlled offline arms"
```

### Task 12　完成无许可回归、操作说明和现场核验清单

**文件**　`Makefile`、`ARCHITECTURE.md`、`README.md`、`README.zh-CN.md`、`harness/FLOW.md`、`harness/HOSTS.md`、`harness/tests/architecture/test_maintenance.py`、`harness/tests/runs/test_flow_runner.py`

**接口**　`make test-expert` 跑完所有离线判断与 CLI、MCP 契约，`make test-smoke` 包含此目标。另用既有合成 dofile 监督测试验证第 13 项违规及退出码为零的行为。

- [ ] **先写失败用例**

在 `Maintenance` 中新增文档与回归入口测试，在 `FlowRunner` 中新增第二个测试。合成现场的 C4 站点门槛沿用该类现有 `method=True` 的设置。
```python
def test_expert_coverage_is_reachable(self):
    src = (ROOT/"Makefile").read_text()
    self.assertIn("\ntest-expert:", src)
    self.assertIn("tests.advice.test_rule_evaluation",src)
    for rel in ("harness/FLOW.md","harness/HOSTS.md"):
        self.assertIn("--expert-review",(ROOT/rel).read_text())

def test_blocking_rule_after_preview_is_still_a_failure(self):
    extra = "\n".join(["echo '// Warning: Rule C2 violation occurs 1 time'"]*12+
                      ["echo '// Warning: Rule C4 violation occurs 1 time'"])
    self.frozen(extra=extra, method=True)
    self.approve(self.plan)
    result = self.launch_runner()
    self.assertTrue(result["verified"])
    self.assertEqual(result["state"],"FAIL")
    stage = result["stages"][0]
    self.assertTrue(stage["rule_window"]["truncated"])
    self.assertIn("C4",stage["blocking_rules"])
    self.assertEqual(stage["exit"],0)
```

- [ ] **确认失败**

`cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_maintenance.Maintenance.test_expert_coverage_is_reachable`

预期缺少 test-expert 目标和文档。

- [ ] **纳入回归**　在 Makefile 增加目标，并将现有 `test-smoke: test-architecture` 的依赖扩为 `test-architecture test-expert`。保留原有配方。命令行前为制表符。
```makefile
.PHONY: test-expert
test-expert: check
	cd harness && "$(PYTHON)" -EsB -m unittest -v tests.runs.test_rule_summary \
		tests.flow.test_claims tests.flow.test_signal_rules tests.debug.test_drc_review \
		tests.debug.test_recheck tests.flow.test_review_input tests.flow.test_mapping \
		tests.flow.test_prepare tests.flow.test_discovery tests.debug.test_investigation_review \
		tests.advice.test_rule_evaluation tests.architecture.test_flow_host
```

- [ ] **更新使用入口**　`ARCHITECTURE.md` 记录模块职责、审核分层及判定路径。两份 README 在首选宿主接入段链接 FLOW 与 HOSTS。两份指南列出站点字段、如何获取已审核材料、旧配置的默认行为、缺工具时的只读路径、六种状态、复验动作和撤销方法。示例环境变量由站点提供，不能把自己生成的摘要写成批准。命令示例只计划，不运行 EDA。
```bash
dft setup codex --project --flow --flow-review "$DFT_REVIEW" --flow-review-sha256 "$DFT_REVIEW_SHA"
dft flow serve --root "$PWD" --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
dft flow plan --discover --spec "$DFT_SPEC" --stage rtl.drc --format json \
  --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
```
第一行是 Codex 注册，第二行是其他宿主单独配置的 stdio 进程，第三行是 CLI。比较两种调用结果须给出完全一致的设计输入和阶段。注册时若需要设计声明也传 `--flow-spec "$DFT_SPEC"`，serve 相应传 `--spec "$DFT_SPEC"`。说明站点文件和授权只允许可信操作员配置，宿主工具不暴露其路径。只启用离线知识时显示缺少工程范围。

- [ ] **核对交付**　检查一次 P-D 切换到 P-SI、一次控制信号同步改名、一次带内部模式与独立实例的合成任务。检查每条实际断言，不能把 60 个表格输入当成 60 个真实 EDA 案例。记录解释器、用例数、跳过原因、失败项和修复后的重跑。使用独立临时 HOME 和合成测试夹具，不访问真实芯片目录。

- [ ] **核验交付**

```bash
(cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_maintenance.Maintenance.test_expert_coverage_is_reachable tests.runs.test_flow_runner.FlowRunner.test_blocking_rule_after_preview_is_still_a_failure)
make check PYTHON=python3.9
make test-expert PYTHON=python3.9
make test-expert PYTHON=python3.10
make test-expert PYTHON=python3.11
make test-smoke PYTHON=python3.11
cargo build --offline --locked --manifest-path supervisor/Cargo.toml --target-dir supervisor/target
make test-rust
(cd harness && python3.11 -EsB -m unittest -v tests.runs.test_flow_runner)
make test PYTHON=python3.11
```

预期上述命令全部通过。

- [ ] **只提交本任务改动**

```bash
git add -- Makefile ARCHITECTURE.md README.md README.zh-CN.md harness/FLOW.md harness/HOSTS.md harness/tests/architecture/test_maintenance.py harness/tests/runs/test_flow_runner.py
git commit -m "Document scoped DFT decisions and exercise the complete offline contract"
```

## 验收记录与停止边界

| 范围 | 验证方式 | 结论限制 |
| --- | --- | --- |
| 工程事实、极性与协议 | T2、T3、T7 的 18 个确定性信号输入及边界回归 | 只说明相应局部命题 |
| 规则身份、报告完整性、差异、复验 | T1、T4、T5、T10 的 12 个 DRC 输入及运行来源回归 | 未覆盖的工具格式保留缺件 |
| 调查路径 | T6 的十条行动 × 三类输入，并单列审核结论 | 只表示下一项调查有依据，不能确认根因 |
| CLI、MCP 和审批 | T8、T9、T12 同源对照、重连、失效、合成作业 | 现场操作员保留批准权，模板支持范围不扩张 |
| 内网模型收益 | T11 独立留出集，配对胜负与成本 | 没有独立数据时只报告评测工具可用性 |

### 现场验证独立记录

- [ ] 站点授权后在隔离目录固定实际工具版本、库、设计、协议、端点、模式、预算和输入摘要。缺许可或权限时记为未验证，继续保留离线结果。
- [ ] 对比原始协议和实际加载结果。先跑获准的原始检查，再只改变一个候选映射。每次使用新目录、新作业号、新冻结与独立批准。按 `dft_flow_job`、明确授权后的 `dft_flow_run`、`dft_flow_result` 顺序核对状态。
- [ ] 保留原始报告与端点事件。复查 DRC、受影响的时钟、移位、捕获与适用的功能及时序依赖。预期不符则撤回假设，达到预算或无新证据就停止。不要把原始材料提交到公共仓库。
- [ ] 只有独立复核和同范围验证均完成后，站点才可按规则修订选择确定性强制项。撤回时移除已失效的登记，使用经审核的历史修订重新规划。保留撤回前的报告与历史原貌。

当前计划只授权评审。上述复选框由后续执行者按实际结果勾选。
