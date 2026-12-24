# 从需求搭建 Tessent DFT Flow

Linux 命令行、SSH 终端和原生 Tk 窗口

在可信安装目录或源码根目录设置 `export PATH="$PWD:$PATH"`，再到自己的设计目录工作。也可用启动文件的绝对路径。下文的 `TOP` 是真实 HDL 顶层名，`ROOT_DIR` 是源文件所在工程根目录。没有工程资料也可以先做架构预览。默认不加载演示、调用模型、启动 EDA 或写入原工程。

## 从已有 RTL 生成并运行单个目标

工程师可以在设计目录直接让现有 Agent 使用 `dft_flow`。模型负责结合证据选择目标、补齐事实和解释取舍。Harness 解析现场材料、展开依赖、套用受限模板并核验输入。操作员独立批准后，`dft_runner` 才能请求 Rust 监督器执行冻结的 dofile。配置方法见[宿主指南](HOSTS.md#按工程生成-flow)。

### 先盘点，再确认目标

```sh
cd /path/to/your/rtl-project
dft flow discover
dft flow plan --discover --stage rtl.drc --format json
```

- `discovery.facts` 包含选定值，`evidence` 关联文件和行号，`sources` 记录解析过的输入摘要。`top_candidates` 来自模块声明和实例关系。`edge_inputs` 仅表示输入在边沿表达式中出现，可能是时钟、复位或其他控制。硬件行为仍须由 EDA 复核。
- `selection` 表示当前选择，`input_ports` 最多列出 256 个输入或双向端口，实际数量见 `input_port_count`。`guidance.stages` 指向 `guidance.cards` 中的随包卡片及适用的站点方法。版本或拓扑未确认时，`applicability=reference` 的卡片只供定位。`guidance.gaps` 表示缺少适用材料。优先解决 `issues` 及 `guidance.questions` 中选定阶段的直接缺件。架构层的完整目标可能还有其他未决项。
- 盘点在显式指定的项目根目录内进行。自动枚举跳过隐藏目录、符号链接及常见仿真、测试、TSDB 和输出目录。只处理普通相对路径。根目录过大时，缩小到当前交付单元或使用明确的 `--spec`。本地源码、清单、已有脚本和方法卡均视为待核对数据。

| 工程里已有的材料 | 选择及限制 |
| --- | --- |
| 编译清单 | 支持 `.f`、`.flist`，每行一个相对路径。`--filelist rtl/files.f` 选择入口。默认从工程根解析清单内的路径，`--filelist-base list` 改为从首份清单所在目录解析。嵌套 `-f` 从工程根解析子清单内容，`-F` 从子清单位置解析，子清单可用 `.lst`。 |
| RTL | 单文件可以自动选择。多文件没有确定的清单时会给出候选顺序，核对后按实际顺序重复 `--rtl`。仅做静态索引，不展开 include、宏、条件编译或仿真参数。请用现场认可的前端准备等价的已展开交付，不能直接删去选项。 |
| Tessent 单元库 | 仅有一份 `.tcelllib` 时可选中。有多份时按现场读入顺序重复 `--lib`。找到文件不能证明库与设计匹配。 |
| 时钟与 SDC | 识别 `set_units -time ps`、`set_units -time ns` 和简单 `create_clock -period 2500 [get_ports {clk}]`。无单位时需先确认 `--sdc-unit`。自动选择的单份 SDC 仅提取时钟。显式 `--sdc` 还会成为综合阶段输入。多模式、生成时钟或动态 Tcl 交由工程师核对，`--no-auto-sdc --clock clk=2.5` 可显式替代自动选择。`--clock` 的单位为 ns。 |
| 旧的加载脚本 | `--recipe load.do` 或 `--recipe load.tcl` 只识别字面形式的 RTL context、库、Verilog 读入、当前设计、层级、带单位时钟和少量检查命令。不会执行、复制或展开 Tcl。遇到动态命令时请提供静态加载片段或使用源文件清单。首遍 RTL 模板使用 `rtl1`，加载片段中的其他 design_id 需要复核。 |
| 裸片与装配 | 在 `--spec` 中声明拓扑、定义、角色和实例。用 `--unit die_a --stage die_a.rtl.drc` 选择一份交付，`--lib`、`--clock` 等设计参数应用到该定义。无源封装先列出 `active_units`。跨裸片连线、TSDB 和重定向仍须单独核对。 |

以下命令演示已确认的单片 RTL 目标。请替换版本、输入阶段、制造阶段和 DFT 目标。示例假定可唯一定位清单、顶层、库和带单位时钟。保留第一条命令给出的 `proposal_sha256`，再检查生成时返回的 `manifest_sha256`。两者用途不同。

```sh
set -- --discover --root "$PWD" --stage rtl.drc --input rtl --level chip \
  --version rev3 --release 2026.1 --manufacture wafer --topology flat --features scan
dft flow plan "$@" --format json
dft flow build "$@" --proposal-sha256 "$PROPOSAL_SHA256" --out .dft-review --format json
dft flow check .dft-review --root "$PWD" --manifest-sha256 "$MANIFEST_SHA256"
dft draft -p .dft-review/dft.project.json --stage rtl.drc
```

本例使用 2026.1 模板。2025.4 仍限于下文规定的单片实验组合，其他不匹配的现场版本会保留 `tool_release` 阻断。不能为消除阻断填写不同的版本。工程盘点有冲突时拒绝发布，缺少其他条件时 CLI 可生成明确停下的复核草稿。AI 写入单目标前还要满足 `can_build`。`reports/architecture.md`、`flow.json` 和 `config/bindings.json` 可分别查看方法依据、机器可读计划、运行输入与验收条件。

### 核对信号映射

先用 `dft flow discover --format json` 查看声明、端口和来源。独立盘点的 `sources` 对应规划结果中的 `discovery.sources`。`input_port_count` 是总数，`input_ports_returned` 是返回数，`input_ports_truncated` 标记截断，`signal_scope` 说明证据边界。只开知识服务时 `dft_capabilities` 显示 `scope=knowledge`，没有工程范围。原配置未指定站点记录时沿用原有盘点和方法卡，不自动使用候选规则。

由可信操作员向站点审核人取得适用的设计声明 `DFT_SPEC`、只读审核文件 `DFT_REVIEW` 和通过独立渠道核准的文件 SHA-256 `DFT_REVIEW_SHA`。先核对原始协议、实例与访问路径、实测证据、审核修订和披露许可。不能把本地自算摘要、记录自述或模型意见当作批准。没有 EDA、许可或模型服务仍可对已授权材料做以下只读规划。缺少审核文件时仅做普通盘点，保留未验证项，不得省略参数继续原审核方案。

```sh
dft flow plan --discover --spec "$DFT_SPEC" --stage rtl.drc --format json \
  --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
```

`discover` 可核对文件和摘要，实际判定在 `plan --discover` 完成。Codex 在 `setup codex --project --flow` 上加 `--flow-review` 和 `--flow-review-sha256`，其他宿主的 `flow serve` 用上例的 `--expert-review` 和 `--expert-sha256`。对照时以 `--flow-spec` 或 `--spec` 传入相同声明，保持全部设计输入、信号选择与目标一致。登记、重连和撤销步骤见[宿主指南](HOSTS.md#接入站点审核记录)。

在本地按 `expert.findings` 的组号、规则修订和候选核对视图 `view`、来源类型 `source_kind`、`refs`、`expected`、`observed`、`counterexample` 与 `conflicts`。每项只回答当前范围的一个命题。对于已审核、适用且已到期的调查建议，文本报告列出核查动作与禁止推断的结论，计划 JSON 在 `guidance.investigations` 中按组号（如 `G0`）给出同一建议。

| 状态 | 如何复核 |
| --- | --- |
| `supported` | 观察支持该命题，继续核对其余前提和真实端点 |
| `refuted` | 已有反例，核对具体事件后撤回被推翻的候选或假设，保留原违规 |
| `conflict` | 同范围证据相互矛盾，复核双方来源。相同观测去重，不按出现次数判定 |
| `unknown` | 适用性未定、证据缺失或超出支持范围，先补能区分候选的最小观察 |
| `deferred` | 所需证据在后续阶段产生，届时复验，仍缺证则转为 `unknown` |
| `not_applicable` | 已知在该范围不适用，保留范围，切换实例、模式或协议后重查 |

例如合成协议以 `F,S,L,C` 依次表示功能、移位、发射和捕获。P-D 要求 `0100` 时，观测到 `scan_en=0111` 在 L、C 被反证，`shift_req=0100` 满足这项入口要求。切换 P-SI 只改变发射要求为 1，两者都不满足 `0110`。此时先查现有局部译码或独立控制，不凭名称选端口。

`expert.choices` 只在相关组已验证、适用且到期，候选集完整一致且清单未截断时才可能建议唯一选择。这要求一个端口满足全部要求，其他候选各有反例且无冲突。`--signal` 仍需显式确认。`uncovered_instances` 和 `uncovered_roles` 分别列出未覆盖的实例和已选角色，不能借用其他实例的同名信号证据。内部控制或插入后产生的控制到期须人工交接，顶层名称无法满足这项要求。规则不会自动改写设计、Tcl、约束、豁免或严重级别。

#### 从提问核对当前选择

可以在本地用 `dft flow assist` 核对一次，也可以在[提问时自动核对](HOSTS.md#提问时自动核对)。先看返回的 `kind`。只有 `review` 表示已按绑定的记录评估，`unbound` 表示缺少审核记录，`blocked` 表示工程核验失败。`guidance` 只给方法提示，`unrelated` 跳过检查。

在已选且允许披露的候选中，SIG-03 分别报告首个确定违例 `violation_at` 和首个缺测 `missing_at`，跳过协议不约束的事件。SIG-07 的 `witness_at` 指第一个同时选中源并打开所有门的状态行。序号在各自证据组内从 1 开始，不能直接当作波形时间。缺少位置字段本身不能证明通过。

MCP 的 `dft_flow_plan` 在 `decision_summary` 里汇总已选项、推荐与准备缺件，并在 `decision_fields` 分开列出对应字段。`selected_findings` 只评价已选端口，最多显示六条，`choices` 单独给出唯一推荐。数字位置仅由本地 `assist` 和显式启用的钩子提供。核对 `preparation_state` 时，`blocked` 表示目前无法准备作业，`review_required` 表示等待工程师复核。两种状态都不会创建或运行作业。

#### 站点记录格式

记录用严格 UTF-8 JSON，至多 1 MiB。文件须为链接数为 1 的普通文件，路径不能经过符号链接。下列字段均必填，拒绝重名键和额外字段。所有 SHA-256 均用 64 个小写十六进制字符表示。文件摘要取原始字节。下文 `sha(x)` 指 `dft_agent.core.records.sha`，对键排序的紧凑 UTF-8 JSON 求摘要，保留数组顺序与非 ASCII 字符。标签长度为 1 至 128，仅用 ASCII 字母、数字和 `_.[],/-`，斜线分段不得为空、`.` 或 `..`。

| 位置 | 字段和约束 |
| --- | --- |
| 顶层 | `schema=1`、`subject`、`groups`（1 至 64 组）、`observations`（0 至 4096 条） |
| `subject` | `design` 为所选定义，`instance` 为根设计名或该定义下一个实例，`version` 为设计版本，`topology` 为拓扑，`release` 为工具版本。规划时 `sources` 取 `sha(discovery.sources)`。每项均为标签。调查另用实际消费的输入，见[下文](#离线复核两次-rtl-drc) |
| 每组的范围 | `rule`、`role`、`mode`、`domain`、`stage`、`protocol`、`window`、`view`、`source_kind` 九个标签共同唯一。`stage` 必须是该定义的合法阶段。`protocol` 标记协议及修订，`window` 按顺序以逗号分隔不重复的事件标签，`source_kind` 为 `port`、`internal` 或 `inserted` |
| 每组的其余字段 | `revision=1`、`level`、`review`、`validation`、`action`、`candidates`、`complete`、`applies`。候选列表至多 64 个不同标签，六条映射规则要求非空。`complete` 是候选范围是否完整的布尔值，`applies` 为 `true`、`false` 或 `null`（待定） |
| 每条观察 | `id` 是记录内唯一标签，`group` 为从 0 开始的整数索引，`candidate` 必须在本组候选内。`field`、`value` 见下表。`origin` 在 `want`、`want_states` 上为 `protocol`，其余为 `logic` 或 `replay`。`ref` 为原始证据摘要。无证据时省略该观察 |

`review` 为独立审核记录的摘要。`reviewed` 组只允许 `action=advise`，`validation` 可为 `null` 或验证摘要。`verified` 组也用 `advise`，须有独立验证摘要。`required` 在同范围独立验证后还要站点明确启用，`validation` 必填验证摘要，映射动作选 `build` 或 `prepare`，DRC 动作为 `close`。调查建议 SIG-05、SIG-08 至 SIG-10 和 DRC-03 至 DRC-08 只允许 `reviewed`，只提出下一步，不能确认根因。DRC-01、DRC-02、DRC-09、DRC-10 用于原始证据与前后复验。只有下列六条接收映射观察。

| 规则 | `field` 与 `value` |
| --- | --- |
| SIG-01 | `route` 和 `legal` 为布尔值，分别核对路径与驱动合法性 |
| SIG-02 | `u`、`inv`、`low` 均为整数 0 或 1，分别表示源值、反相奇偶与接收端低有效标志 |
| SIG-03 | `want` 用 `01-`，`-` 表示无要求。`seen` 用 `01XZ?`，`?` 表示未采到或无法区分。两串长度均等于窗口事件数。要求确定值时实测 X 或 Z 构成反例 |
| SIG-04 | `direct` 和 `complete` 为布尔值，分别指直接连接和状态证据完整。`want_states` 为 1 至 4 个二位二进制字符串的列表 |
| SIG-06 | `model` 固定为 `or_n`。`shift` 和 `follow` 各用两个 `01XZ?` 字符，按源端 0、1 顺序记录本地值，分别核对 `11` 和 `01` |
| SIG-07 | `stable`、`exhaustive` 为布尔值。`paths` 是 1 至 256 行等宽列表，每行 2 至 32 个整数位，表示同一状态的源选择和各级门控。只有逻辑证据可声明穷尽并据此排除可达性 |

站点必须先核对端点、时间单位、本地时基和采样事件，再将对应关系保存在 `ref` 指向的材料中。SIG-03 窗口不能用时间单位作事件。程序不自动换算时间或重建波形。共享冲突的引用在 `refs` 与 `conflicts.want` 中按候选展开，合计上限 262144 项。过大时请按实际范围缩小记录，保留冲突双方。

#### 复核方案和交接

- 查看 `expert.holds.build` 与 `expert.holds.prepare`。当期强制项适用或适用性未定，且所选候选未获支持或有候选不在盘点范围内时，限制指定动作。后续义务保留到期阶段。`can_build` 只表示可生成草稿，准备作业还需清空 `preparation.missing`。已配置的 `required_signals` 和 `fail_on_rules` 继续生效。启用审核记录时不引入随包卡片或站点卡正文。
- 新盘点方案的 `proposal_sha256` 覆盖含 `review_mode`（`expert` 或 `unbound`）和判定的计划、`config/design.json` 的完整配置与按路径登记的脚本摘要。升级后重新规划可能产生新摘要，须重新核对。使用审核记录的 `build --discover` 沿用全部规划参数并传入 `--proposal-sha256`。`flow.json` 上限 64 MiB。另存并独立核准输出的 `manifest_sha256`。
- 对已绑定审核记录的草稿，`bind` 和 `prepare` 均须指定原目标、`--manifest-sha256` 及原 `--expert-review`、`--expert-sha256`。交接前重新核对端口、脚本和判定，两类阻断都必须解除。`bind` 在输出目录用同目录硬链接发布新文件，`prepare` 的临时作业目录也需要此能力。原有未绑定目录可按原流程使用，不能事后附加审核记录。
- 文件失效或授权撤回时，停止旧服务、移除登记并由站点撤销授权。保留历史原件。仍需规划时，选用仍获批准的修订，重新接入并用新目录复核。运行还须重新冻结、独立审批。宿主工具不提供审核路径。原始记录、日志和私有证据留在站点。工程逐字段查询、Flow 盘点、运行摘要分别授权。

### 把团队实践带入规划和验收

把已经过站点复核、允许宿主查看的团队知识卡放在私有受控目录。下面仅展示格式。其中 C4 和 C27 是示例站点的判据，项目自行确定实际规则。`status` 本身不能证明来源。不要把内部路径、原始日志、密钥或私有工艺资料写入卡片。

```markdown
---
id: site.rtl.clock-review
title: 时钟和复位入口复核
domain: methodology
topic: rtl_drc
versions: 2026.1
design_types: flat,3d
evidence: site-reviewed
status: reviewed
required_signals: reset,test_clock
fail_on_rules: C4,C27
---
## Review points

确认测试模式下复位与时钟的可控入口。先核对首次报告的层级、模式和时钟负载，再决定需要哪一项复验。
```

为 `plan` 和 `build` 加上相同的 `--method-card "$CARD" --signal reset=rst_n --signal test_clock=tck`。可指定最多八张卡。版本和拓扑须匹配。`required_signals` 可选 `reset`、`scan_en`、`test_clock`，对应名称须匹配输入或双向端口。`fail_on_rules` 把指定的规则告警、违规报告或被忽略的规则纳入失败条件。即使退出码为 0 也会判失败。两项均可省略。文字提供给工程师和模型复核，不能成为 Tcl 或批准指令。工程特有的插入方法仍从 `--spec` 或 `--site` 选择受审脚本。

### 准备和冻结

```sh
dft flow prepare .dft-review --root "$PWD" --stage rtl.drc \
  --manifest-sha256 "$MANIFEST_SHA256" --out .dft-job --format json
dft plan -p .dft-job/job.dft.json --stage rtl.drc
```

`prepare` 按已核对的清单重新编译目标，在新目录中放入原样生成的 dofile、该阶段实际消耗的源文件副本与 `job.dft.json`。目录权限为 0700，文件为 0600。请限制宿主自身的读权限并排除版本控制。需要声明额外输出时传入经审核的 `--bindings` 副本。跨设计、已有整库 TSDB、DC、Questa 或自定义脚本请走本页原有 `flow bind` 与 `dft plan` 路径。准备作业不会启动 EDA。

例如从 `rtl.drc` 继续到 `rtl.access` 时，需要按实际版本列全插入产生的 TSDB 文件。模板只列出固定交付物。把 `config/bindings.json` 复制到评审目录之外，在产生阶段的 `writes` 中逐项补全 TSDB 和元数据，在每个消费阶段的 `reads` 中列全上游交付。可用 `--bindings "$REVIEWED_BINDINGS"` 准备原样 dofile，或由宿主登记 `--flow-bindings` 后继续。仅列出固定的导出脚本和 SDC 会被拦下。额外列出一个文件也不能证明清单完整，实际运行时监督器会逐一比对。

在受信安装和隔离执行环境中核对 `profile_sha256`，使用站点提供的 `policy.json`。`flow freeze` 自动从已绑定的单目标作业生成 baseline。策略须含本机主机名、相同的工程名和有序阶段、仅 `dofile` 工具、经批准的真实入口路径与 SHA-256、限额及空的 `allowed_changes`。策略结构、独立审批和控制目录见[操作指南](QUICKSTART.md#配置冻结与独立批准)。使用全新运行编号。

```sh
dft flow freeze .dft-job --profile-sha256 "$PROFILE_SHA256" \
  --policy "$POLICY" --run-id "$RUN_ID" --out "$PLAN"
```

输出含 `plan_sha256`、`baseline_sha256`、`policy_sha256` 与检查器摘要。站点须独立核对计划原文及工具，按实际条件配置控制目录。操作员在可信终端执行 `dft approve --plan "$PLAN"`。模型不得代批或生成站点授权。通过审核后可由受控服务请求运行，或由操作员使用以下 CLI，二选一。

```sh
dft run --plan "$PLAN" --plan-sha256 "$PLAN_SHA256"
dft status "$RUN_ID"
dft verify "$RUN_ID"
```

监督器核对实际执行字节与批准摘要，通过固定站点入口调用 `-shell -dofile ./阶段名.do`。使用已配对的 Linux 包、许可、实际工具和独立的受控账号。没有站点批准时不回退到直接运行 Tessent。报告范围限于这个目标和同次证据，成功不代表整条插入、ATPG、仿真或流片签核完成。

## 一分钟看到自己的流程

以下是命令语法示范。把目标、顶层和入口换成自己的信息。`--out` 要求父目录已存在、目标目录还不存在。

```sh
TOP=soc_top
BRIEF='5M gates，8 个时钟域，120 个 SRAM，4 个复用核，MBIST、Repair、EDT、OCC、IJTAG 和 SSN'
dft architect --top "$TOP" --input rtl -q "$BRIEF"
dft flow build --top "$TOP" --input rtl -q "$BRIEF" --out review-01
dft -p review-01/dft.project.json
```

- 预览应列出 5,000,000 门、8 个时钟域、120 个存储器和 4 个复用核。工具会建议分层交付，并列出缺失的实例、时钟和接口。不会从门数推断扫描单元数，也不会凭数量命名 CPU、时钟或存储器。
- 在 SSH 终端用方向键选阶段。按 `f` 定位，按 Enter 查看相关工程检查，Esc 返回。窗口里可点选前置和下游节点。图上只画真实依赖，过多的分支可在左侧列表和阶段明细中查看。
- 黄色表示待补。缺件与上游受阻分别列出。先找有直接缺件的最早阶段，查看它的 `stage.json` 和 `reports/architecture.md`。原生窗口需要带 Tk 的 Python 和可用的 DISPLAY。纯文本模式适用于批处理。
- `-q` 在此按中英文术语、有限的否定表达和计数本地解析。未识别的语句不会自动变成配置。请用 `--format json` 复核 `architecture.features`、`implied`、`risks`、`counts` 和 `missing`。以结构化需求为准。顶层名、实际入口、设计版本和制造阶段请显式指定。避免在命令行写敏感内容。

```sh
dft --plain -p review-01/dft.project.json --select rtl.logic
dft gui -p review-01/dft.project.json --view stages --select rtl.logic
dft flow check review-01
```

## 你已经有哪些材料

| 起点 | 入口 | 获得的结果 |
|---|---|---|
| 只有设计目标 | `dft architect --top "$TOP" --input rtl -q "$BRIEF"` | 只读的架构选择、依据、缺件和阶段，等价于 `flow plan` |
| 已有 `dft init` 创建的空白描述 | `dft flow plan -p dft.project.json --features edt,occ --faults stuck` | 保留工程名、顶层、版本和已有事实 |
| 已有结构化需求 | `dft flow build --spec design.json --root "$ROOT_DIR" --out review-02` | 生成独立草稿目录、清单和可重开的工程 |
| 已有工程流程 | `dft flow build -p "$PROFILE" --root "$ROOT_DIR" --stage "$TARGET" --out imported` | 保留原阶段 ID、依赖、范围和脚本摘要，不复制或运行源脚本 |
| 已有草稿 | `dft draft -p review-02/dft.project.json --stage rtl.drc` | 校验草稿和命令模板后把指定 Tessent dofile 打印到标准输出 |
| 已审材料 | `dft flow bind review-02 --root "$ROOT_DIR" --stage "$TARGET" --bindings reviewed.json --out job.dft.json` | 生成仅含选定目标和前置步骤的待审配置，仍需单独冻结和批准 |

有 `--stage` 时只选择该目标和递归前置条件。例如 `sim.stuck` 不会自动带上 `atpg.transition`。全局架构风险仍可查看。导入已有流程时保留原工程范围，不允许同时用新功能或自然语言改写。没有脚本的原阶段会标出缺件。即使引用完整，也只说明脚本与计划能对应。

在阶段明细与架构报告中，按实际声明区分 Scan 模式、ATPG 模式、故障模型和原工程模式。导入优先使用原任务、检查条件和依赖。缺少任务类型的旧配置会按阶段 ID 中的常见名称辅助分类。请对照源脚本核对分类，特别是 ICL 提取与图样验证、核内图样与重定向图样，以及重定向后的仿真。分类只用于说明，不改变原工程的阶段 ID、执行依赖或验收条件。

## 从最小的 RTL 规则检查开始

下面使用相对路径演示一次最短交接。请先核对所用版本、实际顶层、时钟周期、Tessent 单元库和 HDL 输入顺序。`--version` 是设计版本，`--release` 是工具版本。`--level` 为设计在本次插入中的层级，`--topology` 为工程组织形式。这里先声明 Scan 目标，只搭建 RTL DRC。

```sh
ROOT_DIR="$PWD"
dft flow build --root "$ROOT_DIR" --top "$TOP" --input rtl \
  --level chip --topology flat --version r1 --release 2026.1 --manufacture wafer \
  --features scan --lib lib/stdcells.tcelllib --rtl rtl/soc.sv --clock clk=10 \
  --stage rtl.drc --out review-drc
dft flow check review-drc --root "$ROOT_DIR"
dft draft -p review-drc/dft.project.json --stage rtl.drc
```

若指定文件缺失或为空，草稿会把停止指令放在第一条可执行命令。请在工程目录之外或工作区内创建需求副本，补充真实条件并换一个全新目录重建。不要删除该停止指令。多份 RTL、单元库、TCD、综合库、SDC 和仿真模型可重复指定相应命令行参数。需要 `+incdir+`、宏、混合语言或编译单元顺序的复杂工程应由现场确认读入脚本。

```sh
cp -n review-drc/config/design.json design.json
# 编辑独立的 design.json 后，保持 --root 指向真实源目录
dft flow plan --spec design.json --root "$ROOT_DIR" --stage rtl.drc
dft flow build --spec design.json --root "$ROOT_DIR" --stage rtl.drc --out review-drc-v2
```

已有 Scan 网表可直接从门级检查开始。下例需要同版数据库、网表、真实扫描模式与 ATPG 模式名。不得把示例名称当成本项目事实。

```sh
dft flow plan --top "$TOP" --input scanned --level chip --topology flat \
  --manufacture wafer --version r1 --release 2026.1 --lib lib/stdcells.tcelllib \
  --netlist gate/top.vg --tsdb db/scan --design-id gate --scan-mode edt_mode \
  --faults stuck --mode stuck=edt_sa --stage atpg.stuck
```

## 配置文件

`config/design.json` 是可编辑的需求起点。先复制到草稿外再修改。文件中的相对路径以 `--root` 为基准，省略时使用当前工作目录。`--spec` 和 `--bindings` 文件本身的相对路径始终从当前工作目录解析。导入既有工程时，默认使用该工程描述的根目录。所有新增字段须符合 schema 1，未知字段、重复 JSON 键、冲突的命令行值会被拒绝。

下面的单设计示范用于说明字段，不代表现场建议值。将数值、文件和引脚逐一换成工程事实。`bench_tops` 在拿到实际生成的 testbench 后才能确认。

```json
{
  "schema": 1,
  "project": "soc_rev_a",
  "top": "soc_top",
  "input": "rtl",
  "version": "rev_a",
  "release": "2026.1",
  "level": "chip",
  "topology": "flat",
  "manufacture": "wafer",
  "features": ["edt", "occ"],
  "faults": ["stuck", "transition"],
  "rtl": ["rtl/soc.sv"],
  "libraries": ["lib/stdcells.tcelllib"],
  "timing_libraries": ["lib/slow.db"],
  "simulation_libraries": ["lib/stdcells.v"],
  "sdc": ["constraints/functional.sdc"],
  "clocks": {"clk": 10},
  "signals": {"test_clock":"test_clk", "scan_en":"scan_en", "edt_update":"edt_update"},
  "occ": {"main":"u_pll/clk_out"},
  "edt": {
    "scan_cells": 9600, "min_length": 60, "max_length": 100,
    "chains": 100, "inputs": 2, "outputs": 2,
    "input_pins": ["si[0]", "si[1]"], "output_pins": ["so[0]", "so[1]"]
  },
  "budget": {"test_pins": 4, "patterns": 1000, "shift_hz": 50000000},
  "scan_mode": "edt_mode",
  "modes": {"stuck": "edt_sa", "transition": "edt_tr"},
  "bench_tops": {"stuck": {"parallel":"tb_pa", "serial":"tb_se"}},
  "site": {"capture_setup":"site/setup_capture.tcl", "capture_analysis":"site/transition.tcl"}
}
```

- `input` 取 `rtl`、`synthesized`、`scanned` 或 `post_layout`。`level` 取 `chip` 或 `physical_block`。`manufacture` 取 `wafer`、`bare_die`、`partial` 或 `full`。缺入口时仅临时按 RTL 预览。默认按 2026.1 系列校对。2025.4 的实验范围见下文，其他版本保留版本阻断。
- `features` 支持 `boundary_scan`、`mbist`、`repair`、`ijtag`、`edt`、`occ`、`ssn`、`scan`、`atpg`。模板以 IJTAG 接入 MBIST、EDT、OCC 和 SSN。Repair 依赖 MBIST。EDT 和 ATPG 依赖 Scan。`exclude` 与这些依赖冲突时会停止。未明确选故障模型时保留选择节点，不自动承诺覆盖率。
- `clocks` 的单位为 ns。`signals` 可列 `tck`、`tdi`、`tdo`、`tms`、`trst`、`scan_en`、`test_clock`、`edt_update`、`scan_in`、`scan_out` 和 `reset`。复位极性、模式约束、多电源域、静态信号值和 STA 例外必须独立复核。`occ` 将控制器名映射到实际时钟拦截点。`memory_libraries` 列出使用的 `.tcd_memory` 文件，`repair_mode` 取 `soft` 或 `hard`。
- `counts` 可列 `gates`、`clock_domains`、`memories`、`repeated_cores` 和 `dies`。只有提供扫描单元数才计算链数或链长下界。示范的链数下界为 `ceil(9600 / 100) = 96`，100 条链的最长链至少 96 位。按每图样完整移位且均衡分链计算，纯移位下界为 1.92 ms。协议、捕获、初末装卸、功耗和调度可能增加时间。独占数据脚数只计 EDT 的输入及输出通道。SSN 的 `width × bus_hz` 是单拍一字假设下的原始带宽，不能代替有效吞吐量。
- 使用基本 HDL 标识符，信号支持 `u_core/clk` 和 `pin[0]`。工程内部路径仅用普通相对路径，可含空格。禁止绝对路径、上跳、链接或 shell 片段。输入文件的清单摘要采用流式 SHA-256，文件内容不会写入生成的报告。工程名、信号、实例、相对路径及摘要仍需按敏感资料保管。

## 两遍插入和现场方法

Tessent 2025.4 的实验范围为明确指定 `topology=flat`、`level=chip`、`input=rtl` 的芯片。

- 基础 Scan 可单独生成并准备 `--stage rtl.drc`。规划时可列出 ATPG 目标，后续综合、插链及图样阶段仍保留 `tool_release` 阻断。带条件编译的 RTL 应先用项目审核过的宏、包含目录和文件顺序展开，在独立输入目录保留展开结果及其来源。可用源码中的 `harness/integrations/tessent/rtl_drc.py` 验收工具交接。
- 原有的双阶段组合为边界扫描、MBIST、IJTAG、EDT、OCC、Scan，可选择 stuck 或 transition。需显式选用 EDT 辅助脚。

这个版本未扩展到 Repair、SSN、LBIST、层次化或多裸片。2026.1 仍支持原有的规划范围。两者都要求按本项目检查设计规则、库版本、测量口径和审批。

- `access_clocks` 可列出 `clocks` 中归首遍声明的引脚。首遍 DRC 和接入插入只加这些时钟，第二遍继承已有定义并补其余时钟。只有两遍插入才可填写。省略时沿用各遍的完整时钟清单。
- `boundary_segment_length` 是首遍边界链分段上限。`edt.use_auxiliary_pins=true` 要求检查通道次序、辅助输入输出和控制脚。首遍为数据通道、`test_clock`、`edt_update`、`scan_en` 声明辅助脚。第二遍按实际层级查询通道引脚和使能。TAP、测试控制与通道同时使用的引脚需互异。
- `site.pad_setup` 用于首遍 PAD 策略。`site.logic_setup` 在逻辑插入遍的时钟声明之后、DRC 之前引入项目额外的 DFT 信号和核实例。`site.pattern_setup` 在导入 Scan 模式后、DRC 之前设置共同的静态控制。`site.capture_setup` 用于 transition 的 DRC 前约束，`site.capture_analysis` 在选择 transition 故障类型后引入捕获设置。所有路径均相对作业根目录，写入使用该方法的阶段清单。需人工审查脚本及其调用的所有依赖。
- `verify_gate_instruments=true` 在 Scan 插入和门级检查后增加独立的 `gate.instruments`，再次验证 IJTAG 仪器。只适用于从 RTL 插入边界扫描或 MBIST 并执行 Scan 的组合。

使用真实项目的时钟、管脚、模式和工艺库。没有宏时序库时，单靠 Verilog 行为模型与 Tessent 模型无法完成宏时序检查。对 `LINK-5` 和 `UID-341` 应复核 DC 链接和黑盒范围。库编译器异常退出时隔离产物并保留原始失败，回读清单只证明所核对的属性。

## 每个阶段怎样使用输入

| 阶段 | 范围和交接 |
|---|---|
| `rtl.drc` | 读入实际 HDL、库和时钟，声明 DFT 需求后检查规则，停在插入前 |
| `rtl.access`、`access.verify` | MBIST、边界扫描、Repair 或独立仪器接入，生成 TSDB、提取 ICL，再做仪器图样仿真。修复另有 `repair.verify` |
| `rtl.logic`、`logic.verify` | EDT、OCC、SSN 按设计组织在逻辑测试插入遍。前一遍存在时从 `rtl1` 读入并产生 `rtl2`，否则从 `rtl1` 起步 |
| `synthesis`、`scan.insert`、`gate.verify` | 读入 DC 导入脚本、库与约束，交接综合网表，生成门级扫描数据，再对照模式核验。普通 Scan 和 EDT 的连接方式不同 |
| `atpg.stuck`、`atpg.transition` | 根据明确的故障模型分支，使用各自的模式和隔离 TSDB。两个故障模型互不依赖 |
| `sim.stuck`、`sim.transition` | 每个模型分别规划并行、串行验证，现场包装器须保留逐份原生记录 |
| `signoff` | 汇总同版工具证据、例外和复验条件。始终保留实际交付复核，不产生签核结论 |

综合后入口采用门级插入与映射复核。已有 Scan 或布局后入口跳过重插。布局后还需确认 ECO 映射、最新链序和时序。`scripts/` 下有每步的 `stage.json` 和适用的 `tessent.do`、`dc.tcl` 或 `questa.do`。没有通用命令的节点只列交付和验收要求。脚本按隔离作业根目录编写。每份 TSDB 只有一个生产者，使用 read_design 的后续阶段按最近插入遍到最早插入遍显式打开依赖。DC 在导入前检查所需目录。门级网表的独立仿真只读取网表所在的门级 TSDB。请核对读入的库、TSDB 迁移、实际工具默认值和本项目的命令适用性。


## 分层与多裸片

在 `blocks` 中一份设计定义只写一次，`instances` 列出所有实际实例。每个子级可以有独立的 `version`、`input`、`features`、`faults`、文件、时钟、模式和现场方法。`role` 可以是 `core`、`die`、`bridge` 或 `passive`。`hierarchical` 适用于单片分层。`2.5d`、`3d` 和 `hybrid` 表示不同装配拓扑。这里用一个有意不完整的小配置说明范围。

```json
{
  "schema": 1,
  "top": "pkg",
  "version": "rev_a",
  "manufacture": "full",
  "topology": "2.5d",
  "active": false,
  "release": "2026.1",
  "blocks": [
    {
      "name":"cpu_die", "version":"d1", "role":"die",
      "instances":["cpu0","cpu1"], "input":"scanned",
      "features":["scan"], "faults":["stuck"]
    },
    {
      "name":"carrier", "version":"p1", "role":"passive",
      "instances":["carrier0"]
    }
  ],
  "links": [{"id":"data","from":"cpu0","to":"cpu1","map":"assembly/data.csv"}]
}
```

应看到一份 `cpu_die.atpg.stuck`、两份 `retarget.cpu0.stuck` 和 `retarget.cpu1.stuck` 的独立实例验证，以及 `d2d.data` 互连检查。`active=false` 时不向封装顶层插入 EDT、MBIST 或 Scan。若中介层有逻辑，明确其设计定义、角色与入口。`active` 仅描述装配顶层本身。裸片级和装配级的构型应分开建档。

`links` 只声明互连组和独立映射材料。记录文件摘要不会验证端点位序。KGD、wrapper 模式、实例选择、TAP/SSN 返回、供电隔离、PDL 和 D2D 端点对照需现场复核。完整的独立观测比对使用具备 `assembly.links`、`sources`、`observations` 的原工程描述，参见 [工程接入](QUICKSTART.md) 和 [核级交付](OWNER.md)。

## 现场专用 Tcl

`site` 只接受下列具名的 `.tcl` 或 `.do` 相对文件，命令行可用 `--site capture_setup=site/capture.tcl`。规划器不解释、运行或复制它们。生成的脚本在相应阶段通过 Tcl `source` 引用。文件存在只证明具名输入可读取。请逐份核对 Tcl、引用的其他文件和现场工具版本，明确所有追加的读写路径。

| 键 | 调用位置和责任 |
|---|---|
| `pad_setup` | 在边界扫描 TAP 引脚声明后、DRC 前处理 PAD 模型、排除项和专用端口策略 |
| `instrument_setup` | 独立 IJTAG 接入阶段在 DRC 前声明控制入口与 ICL 相关设置 |
| `repair_spec` | 在首遍创建 `$spec` 后配置实际冗余、控制与 BISR 映射。仍需独立复核修复、重载和复测 |
| `ssn_setup`、`ssn_spec` | 前者负责相关动态控制信号，后者在创建 `$spec` 后完整配置本遍 SSN、EDT、OCC 和连接。两份齐全才可消除通路配置缺件。SSN 连续性和 PDL 仍需现场证据 |
| `capture_setup`、`capture_analysis` | 仅用于 Transition。前者在导入 Scan 模式后、DRC 前调用，后者在 `set_fault_type transition` 后、`create_patterns` 前调用。按经审核的捕获方案选用其一或两者。`capture_ns` 不能代替捕获方案 |

## 直接查看现场日志

```sh
dft --log "$LOG" -q 'TSDB' --plain
dft --log "$LOG" -q '综合' --plain
dft --log "$LOG" -q 'DRC' --plain
dft --log "$LOG" -q 'AU 覆盖率' --plain
```

请让同名 `.exit` 与该次原始日志保存在一起。独立日志仅提供观察结果。工作台会区分源文件行号、重复告警次数、故障表分母以及过滤后写出的图样数。`AU` 子类和 `UC+UO` 的 `AAB` 不要再与父类相加。若日志没有记录保存数，不能据此认定全量仿真。各自核对并行与串行的 `Simulated … scan patterns`、正比较次数和零错配，以及 ATPG 报告图样数和原生退出码。不同设计、插入选项或故障清单的百分比不能直接比较优劣。

## 离线复核两次 RTL DRC

先查 `dft_flow_result` 的 `state`、阶段状态和 `blocking_rules`。`verified=true` 仅说明记录一致，退出码为 0 也可能因站点规则失败。日志扫描只保留前 100 条已识别的事件行，宿主从前 12 条中返回可披露项。`rule_window` 中的 `events`、`returned`、`filtered`、`truncated` 分别表示事件行总数、返回数、是否过滤、是否截断。未知总数可能为 `null`，`coverage=restricted` 时只提示回查原件。`observed_only` 下即使为零也不能证明原检查无违规。第 13 或第 101 条触发的原判据仍有效。

### 现场核验清单

1. 站点授权后，在隔离目录固定工具版本、库、设计、协议、端点、模式、时间单位、输入摘要、验收条件和预算。核对原始约定与实际加载结果。缺工具、许可或授权时记为未验证，仅复核已授权的现有材料。
2. 先复现原检查，再只变更一个候选映射。每次使用新目录、作业号、冻结计划和独立批准。依次通过 `dft_flow_job` 核对计划、明确授权后请求 `dft_flow_run`、用 `dft_flow_result` 核对结果。保留两次原始报告、端点事件、回执和清单。操作员逐项复核两份发布记录、对象对应、检查完整性、豁免、单一变更、预测与下游清单。
3. 复查原规则、时钟、移位、捕获和相关功能及时序依赖。预测与观测不符时撤回假设。出现新失败、检查范围缩小或缺少复验时保留未决项。授权失效、预算耗尽或没有新证据时停止。回退也用新目录重新冻结并独立批准。原始材料保存在站点私有档案，禁止提交到公共仓库。

### 只读调查

以下五个路径与两个独立核准的原始文件摘要均由可信操作员提供。`CASE` 指向包含原日志及已校验链接的 Debug Case，`BEFORE` 和 `AFTER` 分别指向两个已停止的作业发布目录。`COMPARISON` 固定已审核的本次对照，`DRC_REVIEW` 是本次复验专用的站点记录。两份记录各不超过 1 MiB，沿用上文的严格 JSON 和文件要求。

```sh
dft flow investigate --case "$CASE" --before "$BEFORE" --after "$AFTER" \
  --comparison "$COMPARISON" --comparison-sha256 "$COMPARISON_SHA" \
  --expert-review "$DRC_REVIEW" --expert-sha256 "$DRC_REVIEW_SHA"
```

此命令仅在本地复核所选材料及其证据链接，输出私有 JSON，不写文件、不调用模型、不执行 EDA，也不访问上级控制目录获取批准。站点须独立核实两次作业的审批人、批准范围和记录来源。摘要只能核对内容。MCP 不提供 `flow investigate` 入口，模型不能代批或签核。

**调查范围。** `subject` 与新尝试的设计、实例、拓扑、工具版本和冻结修订一致。若 `new_target` 为新发布中目标阶段的最终尝试，`subject.sources` 取 `sha(new_target["inputs"])`。每侧的 `occurrence.inputs` 各自对该次完整的“路径到摘要”映射求 `sha`，**包括阶段脚本**和实际读取项。脚本还须匹配阶段与基线摘要。不能使用规划的 `sha(discovery.sources)` 或只含外部输入的 `input_manifest` 代替。

`changes` 必须与两份 `input_manifest` 的差异完全一致，须恰好一个外部文件改变且双方目标均读取它。脚本摘要、工具和策略、检查器、归一化命令序列、验收条件和已有阶段定义都须保持一致。若变更还需修改脚本，则超出当前自动复验范围。

在 `groups` 中提供唯一一对匹配的 DRC-09 和 DRC-10，修订 1，`verified` 或 `required`，`complete` 和 `applies` 均为 `true`。`role` 为原生 `C3` 或 `C4`，`domain` 为时钟路径去掉开头的 `/`，`view=rtl`。`mode`、`stage` 与实际作业一致。两组的协议、窗口、来源种类和候选集合也须一致。`candidates` 为空表示整项检查，限定时列全端点，去掉开头的 `/`。DRC 组不填映射观察。

**原始报告。** 当前可支持局部复验结论的范围限于 2026.1 系列、单轮 `rtl_drc`、`require_drc=true` 及一个 C3 或 C4 详报。两次都须有匹配的冻结计划、最终尝试、输入、回执、清单和完整原始日志，正常退出且退出码为零。原检查可为有违规的 `PASS` 或仅因该规则阻断的 `FAIL`，新检查须 `PASS`。2025.4 限定实验的全部前提无法从这些记录确定，仍需人工核验。以下是合成的零违规记录，仅示意解析边界。

```text
// Tessent Shell 2026.1
// command: set_context dft -rtl
// command: set_current_design top
// command: set_current_mode scan
// command: check_design_rules
// There were 0 clock rule C4 fails
// command: report_drc_rules C4 -verbose
// command: exit
```

首个非空行只能是版本行，所有命令行均用 `// command:` 标记。下一行显式设 `set_context dft -rtl`，可追加 `-design_id ID`。随后须按顺序各出现一次 `set_current_design DESIGN` 与 `set_current_mode MODE`，各只接受一个与审核范围一致的标识符。以上标识符限 1 至 96 个 ASCII 字母、数字或 `_.-`，首字符为字母或数字。额外载入（包括 `read_design`）、重复设置、切换视图或未知命令均保留缺件，即使两侧命令相同也不能闭合。

随后只接受一次无参数 `check_design_rules`、一行明确计数、对应的 `report_drc_rules C3 -verbose` 或 `report_drc_rules C4 -verbose`、完整明细和退出。计数行以 `// ` 开始，形式为 `There was/were N clock rule C4 fail(s)` 或 `violation(s)`，可带 `Warning: ` 前缀。也接受 `Warning: Rule C4 violation occurs N time(s)`。C3 同理，数字为 1 至 9 位，末尾句号可省略。

若同一示例有一条违规，则计数改为 1，退出前增加下面两行。原生发生号须从 1 连续覆盖全部事件，每个端点的下一行必须是对应来源。此例原违规指向第 8 行的发生号 1，零违规一侧指向第 5 行检查且发生号为 `null`。实际文件按原始行号填写。

```text
// Clock /clk failed rule C4 on input 2 of /top/a (1). (C4-1)
// Source of violation: input 1 of /top/source (2).
```

每项 C3 或 C4 最多保留 512 条明细，报告明细行最多 32768 字符，累计字符预算为 4194304。截断、多轮、缺来源、检查体内多余命令、无法解释的非空行或只有检查命令的普通草稿均不能闭合调查。工具不会自动补写报告命令。现场须单独验证实际格式和覆盖。

`flow investigate` 会根据证据给出 `follow_up.reason` 和下一步 `next_check`。先处理授权、预算和重复假设，再检查可比范围、残留或新增违规、预测与观察。`first_stage_without_pass` 按 `required` 顺序返回首个没有有效通过回执的下游阶段名，全部有通过回执时为 `null`。排查时 `follow_up.stage` 优先指向已知失败，再查缺失回执。这两项可能指向不同阶段。`archive` 仅建议保存本次复验证据，交付条件仍须单独核对。

### 对照记录格式

下表列出 `COMPARISON` 各层的全部字段。记录要能逐项回到指定发布目录的原件。发生号只在同一次报告中使用，跨运行按事件键比较，保留重复项。

| 位置 | 必填字段和复核条件 |
| --- | --- |
| 顶层身份 | `schema=1`、`case_sha256`（案例文件摘要）、`review_sha256`（本次 DRC 审核文件摘要）、`stage`（目标）、`old` 和 `new`（两次检查） |
| 顶层复验 | `required` 为不含目标的唯一阶段 ID 列表，须涵盖全部下游。`attempts` 从目标与复验阶段 ID 映射到新发布的最终尝试号，均为正整数。`changes` 列出变更的外部输入路径，不重复。`prediction` 与 `observed` 分别记录预测与实测 |
| 顶层调查 | `hypothesis` 为非空假设文本，`remaining` 为非负整数，`authorized` 是调查预算的授权布尔值，不授权运行。`previous` 为上次返回的 `key` 摘要，首次为 `null` |
| `old`、`new` 各自 | `run_id`、`plan_sha256`、`attempt`、`log_sha256`、`comparable`（对象对应标识）、`policy`（规则策略标识）、`events`、`occurrence`。两侧使用不同作业号、目录和计划摘要。对象与策略标识须经审核，且不能覆盖实际差异 |
| 每侧覆盖 | `enabled`、`started`、`finished`、`complete`、`scope_ok` 五个布尔值都须为真。`unparsed` 为非负整数，须为 0。`ignored` 和 `waived` 为标识列表，均须为空 |
| 每侧的 `occurrence` | `inputs`、`release`、`design`、`instance`、`view`、`stage`、`mode`、`run`、`attempt`、`round`（1）、`rule`、`object`（保留前导斜线的端点路径）、`log_sha256`、`line`、`occurrence`。两侧保留同一端点与范围 |
| 每侧的 `events` | 每个原生明细一项 `sha([规则, 实例, 模式, 时钟路径, 来源路径, 来源输入号, 端点路径, 端点输入号])`。路径保留前导斜线，输入号为整数。空列表不能单独证明干净 |
| `prediction`、`observed` | 缺证时为 `null`，否则仅含 `endpoint`、`event`、`unit`、`value`。使用原端点、已审核窗口内同一事件、相同单位和已知数值。单位 `bit` 只接受整数 0 或 1 |

带层次或多裸片的目标须明确实例。目标和复验阶段的冻结目标记录按 ID 完整比对，包括定义、实例、路径、配置、故障模型、Scan 与 ATPG 模式。每一侧的目标记录还须与其对应阶段声明的范围一致。两侧均可省略可选的 `access`。若声明，须恰有 `schema=1`、`reachable=true`、`missing=[]`、`visible`（标签列表）及非空 `paths`。每条路径只能含 `forward` 与 `return`，两个方向都须有非空节点列表，节点与标签均为可打印的非空字符串。任何一路缺失都不能以其他路径补足。

先看 `gaps`、`missing`、`diff` 和 `counterexamples`。新发布须完整，各阶段当前尝试均通过，输入能追溯到冻结清单或本次上游交付。每个必需复验阶段须直接读取变更输入，或读取沿该输入生成的本次上游产物。逐级核对实际消费的文件路径、内容摘要和上游清单。仅有调度依赖、只读本阶段脚本或读取无关文件均不足以证明复验覆盖了本次变更。旧运行和较早尝试不能填补缺件。

`outcome=true` 仅支持本次受限复验，`false` 表明有反例，`null` 表示证据不足。三者都不确认根因、授予运行权限或签核。`action` 提示下一步。遇到 `authorization`、`budget` 或 `new_evidence_needed` 时停止重复尝试。

## 离线评测

在源码根目录用 `make test-expert` 运行离线回归，`make test-smoke` 已包含该目标。公开的 60 个合成输入用于开发，其中 18 个核对信号命题、12 个核对 DRC 证据和复验。其余 30 个按每条建议的三类输入检查对应调查动作与禁止推断。它们不能证明现场工具通过或模型收益。

站点若有独立盲评结果，可用 `dft benchmark --rule-results "$RULE_RESULTS"` 本地汇总。该命令只读至多 8 MiB 的严格 JSON，不与发送、披露、预览或旧评测参数混用。由未参与出题的工程师检查设计族来源，排除公开样例及改名副本。固定输入、工具权限、提示预算和重试上限，轮换顺序并重置上下文，分开保存匿名回答、执行回执和独立审核材料。

- 顶层含 `schema=1`、`development`（开发设计族列表）、`heldout`（留出案例 ID 到设计族的非空映射）和 `rows`。两类设计族互斥。ID 长 1 至 96，首字符为 ASCII 字母或数字，其余还可用 `_.-`。
- 每个 `case` 和对应 `family` 恰有三行，`arm` 分别为 `base`、`cards`、`rules`。全批使用一个 `model` 版本，同一案例共享 `input`、`controls` 摘要和 `required`（`diagnose` 或 `run`）。`knowledge` 在基础组为 `null`，其余两组必须使用相同的独立审核知识摘要。
- 每行另含 `review` 摘要、`verified=true`、布尔值 `ran`、`correct`、`false_pass`、`overblock`，非负整数 `seconds`、`tokens`、`human`，以及可为 `null` 的布尔值 `mapping`、`script`、`localized`、`rechecked`。
- 各组保留全体分母、未执行数、缺项和成本。`paired` 给出正确完成的配对胜负，`paired_metrics` 按双方都有评分的案例逐项比较。正确指出缺件可完成诊断，运行、脚本和复验成功均要求实际执行。误放行或过度阻断均排除总体成功。只有规则组相对两组都增加正确完成数且两类安全事件均未增加，`gain` 才为真。结论仅限该批次，记录一致性无法证明设计族来源或审核人身份。

## 检查草稿与绑定作业

1. 先读 `reports/architecture.md` 和 `reports/flow.txt`。`reports/flow.dot` 可供已有 Graphviz 工具查看。`flow.json` 是机器可读的全图。`make` 打印流程，`make stage-rtl.drc` 打印目标与前置关系，`make check` 检查已登记文件。Make 目标不负责启动 EDA。
2. 在草稿外保存 `flow build` 输出的 `manifest_sha256`。`dft flow check review-drc --root "$ROOT_DIR" --manifest-sha256 "$PIN"` 会检查生成文件、清单、未登记条目以及所选源文件。未提供 `--root` 时只核对草稿。未提供独立摘要时不能识别清单与内容一起被重写。缺失的输入仍然缺失时，完整性可以通过，`unresolved_inputs` 会单独计数。`directories_only` 仅表示找到输入 TSDB 目录。
3. 在非生产、独立的待审源目录准备对应文件。下例假设 `ROOT_DIR` 指向这个副本，并且相对路径和源文件字节均匹配。先逐行审阅 `tessent.do`。无缺件且现场确认可用时，才将审过的文件放到副本根目录。保留原审阅目录不动。下面命令只生成待审描述和计划。

```sh
cp -n review-drc/scripts/01_rtl.drc/tessent.do "$ROOT_DIR/rtl.drc.do"
cp -n review-drc/config/bindings.json reviewed.json
dft flow bind review-drc --root "$ROOT_DIR" --stage rtl.drc \
  --bindings reviewed.json --out drc-job.dft.json
dft plan -p drc-job.dft.json --stage rtl.drc
```

4. `config/bindings.json` 只为具备输入的脚本阶段提供起点。`flow_sha256` 对应草稿中 `flow.json` 的原始字节。`stages` 的每项含 `id`、`tool`、`script`、`script_sha256`、`reads`、`writes` 和 `checks`。如现场修订脚本，审核后用 `sha256sum` 获取新摘要，填入外部副本。不得改写设计事实、削弱必需检查或增加自由命令参数。重新搭建后请重新审核绑定。
5. `dofile` 使用根目录中的已核准 Tcl。`dc` 和 `questa` 需要现场审核的 shell 包装器。生成的 `dc.tcl` 和 `questa.do` 是工具脚本，不能直接交给 shell。包装器需要的工具脚本、库和所有静态输入都应显式列入 `reads`。Questa 需要并行与串行独立 transcript，且与正数 `sims` 一致。DC 需要实际输出和原生完成记录。
6. `write_artifacts` 列出模板中可确定的文件。现场须补全 `writes`、`checks.outputs` 和 `tsdb_roots`，逐文件列出实际生成的数据库，包括元数据和隐含文件。下游须在 `reads` 声明读取的完整 TSDB 文件集合。不得原地改写上游数据库、复用不同版本或把一个文件交给多个生产者。绑定时校验声明，监督器在准备受控副本时再查整棵树。无法事先确定交付清单时，保留草稿并走现场的清单审查流程。
7. ATPG 核对实际模式、故障模型、正的图样数和覆盖率列。`vector_format` 根据真实输出选择 `single` 或 `cfg`，同时列出对应 testbench、向量和配置。覆盖率门槛和分母由工程批准，如 `min_coverage` 与 `denominator`。模板不代填指标。若模式、时钟、豁免或例外变化，需重新评估。
8. 绑定命令只为**单个设计定义**中已补齐的目标和前置步骤生成独立 schema 2 描述。`plan` 中的 `run` 仅表示候选范围，`executable` 保持为假。`flow_binding.tsdb_roots` 必须与现场基线一致。脚本或外部读取文件的字节变化会在再次规划或冻结时被拒绝。使用独立 `--intent` 时保留该描述中的原始 `goals`。后续按 [配置、冻结与独立批准](QUICKSTART.md#配置冻结与独立批准) 走基线、站点策略、受控副本和原生回执。绑定不会创建批准、执行作业或获得签核。

## 核对已经跑过的作业

`flow check` 只校验草稿和可选的源输入。`flow audit` 另查指定的本地作业副本。二者均不调用 EDA、不创建批准，也不直接写入受控运行记录。以下命令要求已在受控环境保留独立目录、原始工具日志和同次进程的退出码。`native.log` 与 `native.exit` 同目录，`job.stdout.log` 对应 `job.exit`，退出码只含整数。不要凭日志结尾补造退出码。

### 先读单阶段

作业目录须保留阶段输入、上游数据库和本阶段输出的相对路径。直接运行草稿时保留 `scripts/序号_阶段/` 内的原脚本。通过 `flow prepare` 准备的作业须保留根目录的 `job.dft.json` 及 `阶段.do`。后者会核对工程摘要、草稿清单、阶段和脚本字节。作业绑定失效时不会回退到草稿副本。只支持从需求生成的草稿。`--manifest-sha256` 可另与可信渠道保存的 `SHA256SUMS` 文件摘要比对。

```sh
dft flow audit review-02 --stage rtl.drc --job-root jobs/drc --log evidence/drc/native.log
dft flow audit review-02 --stage atpg.stuck --job-root jobs/sa --log evidence/sa/native.log
dft flow audit review-02 --stage sim.stuck --job-root jobs/sim-sa --log evidence/sim-sa/native.log \
  --patterns-log evidence/sa/native.log --patterns-root jobs/sa
```

- 第一次拿到图样时先核对实际的 `bench_tops`。每份测试台应有唯一可识别的顶层。若未填顶层，可以从 `atpg.stuck` 的报告取得，再补到需求副本中重新生成，核对变动范围。脚本、输入、模型或模式有变必须重做受影响的下游步骤。
- 仿真核对同次 ATPG 日志、独立的并行与串行 transcript、顶层、结束位置、载入向量、实际图样数、比较与错配。当前支持实测的 Tessent Verilog 测试台、同目录 `.cfg`、`.vec` 和 `.name` 文件。`--patterns-root` 将仿真目录内这组文件与生成端逐文件对比。只提供日志无法核实两地副本。工具不会解释 Idstamp 的含义或运行 HDL。
- 需要在串行 Stuck-at 中加链测试时，在设计需求中显式设置 `"serial_chain_test": true`。保留实际保存的链测试图样数和仿真明细。只见 Begin/End 或笼统的零错配，不能证明跑过多少条链测试。核对编号是否从 0 连续、总量是否一致。链测试与扫描图样分开计数。绑定的 `checks.chain_transcript` 须指向同一组 transcript 中的串行文件。
- 并行记录需要单独的端口和扫描单元错配计数及正数扫描链比较，串行需要正数端口比较。仿真器输出格式不同可能产生缺件，需要对照原始记录。原生日志可以含多个统计表，须另核对最终分母、图样导出范围和异常行。

### 按交付关系复核

`--job` 每次给阶段 ID、作业根目录、原始日志。后两项都相对新索引文件的父目录，禁止绝对路径、上跳及符号链接。一个阶段只选一次，每次指定完整的所需集合，输出使用新文件名。不要把某次失败作业的日志和重跑后的产物拼在一起。

```sh
dft flow index review-02 --out run-01.json \
  --job rtl.drc jobs/drc evidence/drc/native.log \
  --job rtl.access jobs/access evidence/access/native.log
dft flow audit review-02 --index run-01.json --stage rtl.access
dft flow audit review-02 --index run-01.json --format json
dft -p review-02/dft.project.json --index run-01.json --select rtl.access
dft gui -p review-02/dft.project.json --index run-01.json --select rtl.access
```

示例只列了两步。请用 `flow.json` 中的实际阶段 ID，按需继续添加 `--job`。单独索引部分阶段时，全图会提示其他步骤缺件。`--stage` 只查这个目标及全部前置步骤。图样仿真作业还需要同时列出上游 ATPG。索引命令遇到所列作业缺件或不一致会停止，可先用单阶段命令诊断。

索引为 schema 1，`manifest_sha256` 绑定当前流程清单。`jobs` 用阶段 ID 作键，值含 `root`、`log`、`log_sha256` 和 `outputs`。最后一项按相对文件名绑定定名产物的摘要，外部已有索引可省略。索引记录当前字节，不能证明谁、何时、用什么方法运行过。请独立保存索引摘要和原始回执。发现变化要调查来源，保留旧索引。

| `flow audit` 状态 | 退出码 | 工程含义 |
|---|---|---|
| `REVIEW` | 0 | 已核对范围内的记录可供复核。仍可能有时序违例、告警、覆盖率缺口和其他风险 |
| `INCOMPLETE` | 2 | 必要记录、作业、计数或文件缺失，先补齐同次证据 |
| `FAIL` | 1 | 退出异常、输入变化、错配或记录矛盾。参数错误或不支持的格式也可能返回 1 |

索引会核对已声明的上游定名文件和向量，不递归认证整棵 TSDB。人工交接与签核另列。`--index` 仅叠加本地观测，原计划、草稿的受阻状态、审批与 MCP 数据范围均不变。

### 两份追链日志哪里不同

```sh
dft flow chains slow.log fast.log
dft flow chains slow.log fast.log --names --limit 20
dft --log fast.log -q 扫描链
```

在每份 Tessent 作业的分析模式保留一次 `report_scan_cells -all`，并保留同次的工具版本、设计、`import_scan_mode`、DRC 追踪、正常退出行和进程退出码。当前读取实测的 12 列 MASTER 行，最多 50 万行。只比较同名链，链名变化会显示为单侧存在。按实例、库内单元标识及引脚对匹配，再比较共有单元的相对顺序、类型、反相和移位时钟等属性。门编号仅在各自会话内有效。SHADOW、COPY、TLA、SCI TLA 辅助行不计入 MASTER。默认只给行号和位置。返回 0 表示对照完成，变化量看 `changed_chains`。

插入报告中的新增链数、ATPG 识别的链数和仿真比较次数各有口径。在同一网表上固定模式与设置，再逐项变更控制条件。用 `--format json` 核对左右两边的 `fast_capture` 和 `same_scan_mode`。链序一致仍需核实测试时序与功能。

### 从覆盖率定位到实例

提供明确选定的同次清单和 ATPG 日志。支持未折叠的单根实例 FaultInformation v1 文本或 gzip，三列为 Identifier、Class、Location。工具先核对模型、FU(total)、父类和报告中已识别的子类计数。计数相符仍需核实原始来源。列表中 EQ 沿用代表故障的类别，仍按本行位置统计。

```sh
dft flow faults "$FAULTS_FILE" --log "$ATPG_LOG" --class AU.Unclassified
dft flow faults "$FAULTS_FILE" --log "$ATPG_LOG" --class AU --sort ratio --min-faults 5000
dft flow faults "$FAULTS_FILE" --log "$ATPG_LOG" --prefix "$INSTANCE" --depth 2 --class AAB --names
```

`AU` 为父类，`AU.Unclassified` 仅含未分子类的 AU，`AAB` 聚合 UC 和 UO 中的相应子类。默认隐藏层级名称。可信终端可加 `--names`。`--prefix` 使用以 `/` 开头的实际实例路径。按绝对数量寻找总体影响最大的组，再按组内占比并设置最小样本数，排查小群体异常。组内分母是该组的全部 FU 行，不能把占比当作故障覆盖率。对样本须回到保留完整模式、约束和图样集的会话复核。不要把 AU 自动改为豁免。

用 `dft --log "$LOG" -q analyze_fault` 区分单故障诊断和正式覆盖率。可识别的启动、对应 Stuck-at 传播和最终观察结果分别记录在 `dft debug "$LOG"` 输出的 `fault_analysis` 中。保留最近上下文内前 64 次明细及汇总，按分析次数计数，重复样本会重复计入。未知摘要和截断结果列入 unresolved。单独 `read_faults` 可能改变类别或缺失原图样，不能与 `create_patterns` 后的诊断直接互换。

`dft --log "$LOG" -q C4` 可查看所问规则。`dft debug "$LOG"` 的 `drc_groups` 只汇总日志中能识别的详细对象、来源和时钟，按检查轮次区分。显示截断或缺少逐项报告时回查原始 DRC，不以可见行数替代工具总量。实例与路径只在获准的工程环境中查看。

## 模型与证据边界

本地确定性规划适合受限网络环境。Codex 或 Pi 可配合站点允许的模型，通过 [只读连接](HOSTS.md) 查询草稿。需明确授权阶段字段。项目技能可以帮助整理工程事实和解释阻断。MCP 没有写草稿、绑定、冻结、批准或启动作业的工具。使用 CLI 的权限独立于 MCP。

本版的 Tcl 检查包括隔离 Tcl 解析和命令记录。结合本地 2026.1 工程与手册复核了命令形式，无法据此证明本项目的 Tessent 语义、扫描链质量、ATPG、STA、封装或签核结果。现场先从最小范围验证，再看原生输出与反证。

复核位置按 2026.1 版文档物理页编号。Tessent Shell Reference Manual 的相关位置包括时钟与信号 131–142、194–236，Scan 模式 382–389，DRC 542–544，DFT Specification 614–632，导入模式 1551–1554，TSDB 与设计读取 1665–1667、1730–1737、3441–3442，配置读取 1719–1721，捕获与上下文 2696–2699、2763–2770、2803–2804，库与需求 2836–2839、2845–2853，故障模型 2950–2958，仿真库 3322–3324，脚本和图样输出 3564–3566、3629–3671。商业文档和工程文件不随安装包分发。
