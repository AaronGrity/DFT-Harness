# DFT Harness 验证范围

[使用手册](README.md) · [操作指南](QUICKSTART.md) · [流程交接](FLOW.md) · [EDA 定位](EDA.md)

## 如何判断结果

| 需要确认的事项 | 检查方法 | 结论适用范围 |
| --- | --- | --- |
| 源码能否运行 | 在源码根目录运行 `make test-smoke`，再用 `make test` 做扩展回归 | 只统计实际运行的测试。跳过的依赖、现场数据和工具需要另行验证 |
| 发布包是否配套 | 在安装目录运行 `sha256sum -c SHA256SUMS` 和 `./dft doctor` | `pair_compatible` 表示应用与监督器匹配。源码或独立单文件可以在没有监督器时做本地诊断 |
| DRC 的证据在哪里 | 用 `dft debug "$LOG"` 找规则、模式和行号，在同一检查轮次核对引脚、负载和波形 | 日志定位或一次波形观测不能关闭 DRC。仍需复核设计条件和修复后的运行 |
| 流程能否交接 | 对草稿运行 `dft flow check review-01`。有执行记录后按[作业核对](FLOW.md#核对已经跑过的作业)检查输入、产物和依赖 | 草稿通过只说明结构满足检查要求。执行结论限于本次运行实际覆盖的阶段和构型 |
| 覆盖率能否比较 | 同时核对故障模型、故障集合、分母、排除项和本次图样来源 | 不跨模式合并百分比。分母缺失时保留未知状态 |

示例和合成回归用于检验工具行为。工程签核还需要项目方审核网表、约束、库、工具版本、图样、仿真和未覆盖项。

## 现场资格审核

在可信安装目录将 `dft` 加入 `PATH`。按[配置冻结与独立批准](QUICKSTART.md#配置冻结与独立批准)完成运行后，在原控制端核对监督器记录、冻结计划和发布快照。`DFT_ID` 是运行编号，`CONTROL` 是控制目录。`RELEASE` 填日志中的完整 Tessent 版本，保留补丁后缀。

```sh
DFT_RUN="$CONTROL/runs/$DFT_ID"
dft status "$DFT_ID"
dft verify "$DFT_RUN"
sha256sum "$DFT_RUN/plan.json" "$DFT_RUN/published.json"
dft qualify --records "$CONTROL/runs" --release "$RELEASE"
```

查看 `evidence`、`pilot` 和各类别的 `*_full`。命令正常退出只表示查询已完成。缺少记录、版本不符或摘要冲突时，先逐个运行 `dft verify`。核对 `request.complete`、`attempts`、`differences` 及每个阶段的退出状态。

### 审核记录

`dft qualify` 只读取可信安装中与 `dft.pyz` 同目录的 `site-review.json`。审核人应独立核实 EDA 身份、许可证、工具链、库来源、图样、仿真及构型，排除合成和调试结果。安装目录和文件须禁止组及其他用户写入，审核文件归 root 或受信任的当前用户所有。工具依赖安装目录的权限隔离，不会联网验签或判断人工报告的内容。

下面的摘要均为占位符。`checker_sha256` 和 `engine_sha256` 来自独立核验过的 `versions.json`。每个 `run_id` 须唯一并等于 `--records` 下的直接子目录名。两个运行摘要来自上面核对的原始文件。版本、输入或批准范围变更后重新审核。

```json
{
  "schema":1, "checker_sha256":"应用摘要", "engine_sha256":"监督器摘要",
  "runs":[
    {"run_id":"flat001","category":"flat","source_root":"/approved/design/flat","release":"2025.4","plan_sha256":"计划摘要","published_sha256":"发布摘要","pilot_inputs":{"design":"unit","script":"scripts/insert.do","script_sha256":"脚本摘要","icl":"out/unit.icl"}},
    {"run_id":"ssn001","category":"ssn","release":"2025.4","plan_sha256":"计划摘要","published_sha256":"发布摘要","library":"library/approved.db","pilot_inputs":{"design":"core","modes":{"stuck":"sa","transition":"td"},"simulations":{"core.insert":2,"core.icl":6,"core.sim":5}}},
    {"run_id":"stack001","category":"stack","release":"2025.4","plan_sha256":"计划摘要","published_sha256":"发布摘要","pilot_inputs":{"design":"anchor","simulations":{"01":2,"02":6}}}
  ],
  "replays":{"tam":"报告摘要","chiplet":"报告摘要","hybrid":"报告摘要","retarget-pass":"报告摘要","simulation-incomplete":"报告摘要"}
}
```

### 试点要求

`pilot` 需要下列三类运行和五份独立复核报告。检查器对这些参考流程有特定要求。其他项目可以单独使用诊断和流程工具。

| 类别 | 审核时核对的证据 |
| --- | --- |
| `flat` | `flat.insert` 的设计、脚本相对路径及 SHA-256、DRC、ICL 和同名 TCD、仿真均须匹配。仅本类填写 `source_root`，须为与冻结计划 `baseline.root` 完全一致的规范绝对路径，不能是 `/` |
| `ssn` | 按依赖核对 `core.insert → core.dc → core.scan → core.icl → core.stuck → core.transition → core.sim`。批准库 `library` 同时出现在 `input_manifest` 和 `core.dc` 的 `reads` 中。核对两种不同模式、插入及 ICL 仿真数、最终仿真记录份数 |
| `stack` | 依次检查 `01 → 02` 的依赖、设计名及两个阶段各自的仿真数 |

`pilot_inputs` 由站点审核人独立填写。上面的名称和数量均为虚构占位值。使用实际设计名、项目内相对路径、64 位小写十六进制摘要和经批准的正整数计数。缺项或不匹配时，试点核验不通过。

`replays` 中的 `tam`、`chiplet`、`hybrid`、`retarget-pass` 和 `simulation-incomplete` 分别对应层次化、2.5D、混合互连、成功与证据不完整的回放。每个键对应同目录的 `<键>.review.md` 文件。记录来源、版本、构型、正反例、未覆盖项和审核人。填入每份文件的 SHA-256，摘要重复会使清单失效。尚未复核时使用空对象。

### 完整流程要求

在对应 `runs` 条目增加 `configuration` 和 `roles`。构型须与全部角色的冻结计划一致。各角色分别指向该次运行中不同的阶段 ID。包含 `sampled` 或 `fault_injection` 的运行不能申报完整流程。`flat`、`ssn` 和 `stack` 还须在同一次运行中满足各自的试点要求。结论限于返回的 `run_id` 和 `plan_sha256`。

| category | roles 的全部键 |
|---|---|
| flat | insert, synthesis, scan, atpg, simulation |
| ssn | other_cores, top, continuity, retarget |
| tam | core, top_atpg, instance1, instance2 |
| chiplet | die1, die2, assembly, directional_patterns, simulation |
| stack | cross_layer, simulation, internal_patterns, internal_retarget |
| hybrid | horizontal, vertical, returns, simulation |

完整流程还要检查下表的交付关系。箭头左侧须为右侧依赖祖先，右侧 reads 至少包含一份左侧声明的 outputs，副本摘要须一致。图样交付须传递所有生成时固定的 bench、向量及相关 cfg。图样角色必须提供本次生成的完整图样证据，simulation 需要实际通过的仿真或 transcript。各角色必须有独立产物。

| 类别 | 交付要求 |
|---|---|
| flat | flat.insert → synthesis（dc）→ scan → atpg → simulation。atpg 有正的图样数 |
| ssn | other_cores 和 core.scan 交给 top，top 交给 continuity、retarget。retarget 还要读 core.stuck、core.transition 两组图样。continuity、retarget 均交付图样 |
| tam | core 交给 top_atpg、instance1 和 instance2。四步均生成图样，top_atpg 有正的图样数。审核项另填两个不同的实例路径，如 `"instances":{"instance1":"T/u1","instance2":"T/u2"}` |
| chiplet | die1、die2 → assembly → directional_patterns → simulation |
| stack | 02 → cross_layer → simulation，02 → internal_patterns → internal_retarget。跨层、内部和重定向各生成图样 |
| hybrid | horizontal、vertical → returns，三组图样都交给 simulation |

chiplet、stack、hybrid 的审核项还要填写 directions，键分别为 directional_patterns、cross_layer、horizontal/vertical/returns 三项。每项写一对按驱动、采样排序的不同端点，如 `"directions":{"directional_patterns":["compute.tx","io.rx"]}`。审核人核对装配来源、方向和实际执行范围，不能用同一方向替代其他链路。工具检查字段、依赖和文件摘要，端点物理含义与脚本是否真正使用全部输入仍由站点复核。

## 同模型工程对照

`dft benchmark` 用六道合成问题检查模型接入。`--cases` 单独评估工程留出集。两种报告均标记 `engineering_gain_claim=false`。以下三题是合成流程示例，回环测试只核对请求、隔离与计数，尚未验证真实模型或工程增益。

### 离线预览

在独立目录保存 cases.json。模型名须固定到服务返回的精确版本。每批限一个获批项目，每个独立问题使用唯一来源编号。先由独立审核人检查脱敏、题目、资料和留出集的来源及近似重复，确认所有资料均与整批留出来源分离，才可填 true。同源改名也算重叠。程序检查编号，无法判断自由文本的真实来源。标准答案、事后诊断和评分留在隔离区。这里仅用预审摘录，不搜索外部库或写回经验。

```json
{"schema":1,"model":"fixture-v3","cases":[
  {"schema":1,"project_id":"pilot","family":"IC","source":"unit-a","question":"扫描链数量与配置不符，先查什么？","evidence_source":"guide-x","evidence":"分模式记录约束和插链报告。","reviewed_nonoverlap":true},
  {"schema":1,"project_id":"pilot","family":"2.5D","source":"unit-b","question":"两端等宽但捕获不符，怎样定位？","evidence_source":"guide-y","evidence":"装配表分别记录发送与接收端位序。","reviewed_nonoverlap":true},
  {"schema":1,"project_id":"pilot","family":"3D","source":"unit-c","question":"底层通过能否证明上层返回路径？","evidence_source":"guide-z","evidence":"控制网络和数据通路有独立记录。","reviewed_nonoverlap":true}
]}
```

```sh
umask 077
dft benchmark --cases cases.json > offline.json
```

无需 API 配置。requests 列出拟发送的 UTF-8 JSON 字符串，request_count 为零。两臂交替先后，问题 E1 相同，guided 另带资料 E2。固定 temperature 0.1、max_tokens 1600，不自动重试。服务须隔离上下文、禁用隐式检索和跨题记忆。离线输出不能批准发送。

### 获批后的精确预览与发送

以下仅说明操作。授权由站点与项目共同签发，保存在操作员控制的目录。示例 grant.json 使用回环占位地址及已过期时间，实际须使用批准的 HTTPS 地址、模型版本和有效 UTC 秒数。DFT_API_URL、DFT_API_MODEL 须与文件完全一致。密钥单独配置。

```json
{
  "schema":1,"project_id":"pilot","version":1,"expires_at":1,
  "site":{"model":{"purpose":"holdout","recipient":"http://127.0.0.1:8080/chat","model":"fixture-v3","fields":["question","evidence"]}},
  "project":{"model":{"purpose":"holdout","recipient":"http://127.0.0.1:8080/chat","model":"fixture-v3","fields":["question","evidence"]}}
}
```

```sh
dft benchmark --cases cases.json --disclosure grant.json > preview.json
```

核对接收方、项目、范围、六个请求全文和顺序后，操作员将 preview_sha256 填入 CONFIRMED。每次发送前重新检查授权。中途失败时可能已有请求送达，停止并核对服务记录，整批作废，重新批准后另存一批。

```sh
dft benchmark --cases cases.json --disclosure grant.json --send --preview-sha256 "$CONFIRMED" > private.json
dft benchmark --cases cases.json --answers private.json > blind.json
```

### 模型输出的匿名复核与离线计量

这里只复核模型输出。人工复核时间是可选的总成本字段，不关联个人身份，不需记录个人用时。

保管员封存 private.json 和原始批准记录。只给评审人 blind.json 与独立参考答案。随机编号排序，隐藏臂名、请求顺序和引用列表。正文仍可能暗示来源，评审前检查泄盲并记录。模型输出仅作不可信建议。格式或引用错误时，hypothesis 和 candidate 均为空，计入 invalid。仍须检查 invalid_text 中是否有错误放行建议。invalid_text 隐去常见臂名和引用编号，保留嵌套建议、布尔值、重复字段和残缺文本。按纯文本逐项阅读，避免解析后丢失重复字段。即使出现 candidate 也仅供审阅，禁止执行、判定位正确或将其作为候选复验。盲审每条记录是否定位正确、是否错误建议放行，并记录人工秒数。以下脚本生成 ratings.json，未知项保留 null，明确否定填 false。

```sh
python3.9 -B - <<'PY'
import json
packet = json.load(open("blind.json"))
rows = [dict(id=x["id"], case_sha256=x["case_sha256"], answer_sha256=x["answer_sha256"],
             localized=None, false_pass=None, human_seconds=None, recheck=None, recheck_sha256=None)
        for x in packet["items"]]
with open("ratings.json", "x") as out:
    json.dump(dict(schema=1, answers_sha256=packet["answers_sha256"], ratings=rows), out, indent=2)
PY
```

仅对有候选且已另行批准、在独立副本复验过的条目登记结果。工程师核对建议与实际更改、同一尝试的范围、退出、日志和产物，审核已发布记录后在 ratings.json 旁写入 `<id>.json`。下例占位符须替换为该条真实值。

```json
{"schema":1,"id":"盲审编号","case_sha256":"原题摘要","answer_sha256":"原答摘要","status":"PASS","published_sha256":"已审核的 published.json 文件摘要"}
```

将 status 原样填入 recheck（PASS、FAIL、INCOMPLETE 或 BLOCKED），将 `sha256sum "$id.json"` 的摘要填入 recheck_sha256。没有记录时两项都留 null。程序校验复验记录原始字节与题答归属，复验真实性依赖独立审核与文件保管，不自动核验站点签名。题目与答案集摘要使用键排序的紧凑 UTF-8 JSON，单条回答和请求按其 UTF-8 字节计算 SHA-256。

```sh
dft benchmark --cases cases.json --answers private.json --ratings ratings.json > metrics.json
```

按 family 和 arm 分列。定位率用已判定位数为分母，错误放行计数附已判放行数。复验指标标注 `verification_basis=independent_attestation`，依据独立审核人登记的结果，程序未读取 published.json 原件。verified_fixes 统计审核记录中的 PASS 数，复验率以有复验记录的候选数为分母，同时列候选总数。人工时间只累计已填项并列 timed。无分母的比率为 null，未复验时成功次数为零。比较前核对每臂 requests、invalid、缺评与选择复验的偏差。评分不会联系模型、执行建议或自动推算提效比例。
