# 从 DFT 任务找到负责的代码

[仓库入口](README.md)　·　[中文首页](README.zh-CN.md)　·　[开发与部署](docs/development.md)

**DFT 信号与 RTL DRC**　[决策设计](docs/designs/2026-12-21-dft-expert-rules-design.md) · [Golden 规则候选集](docs/designs/2026-12-21-dft-golden-rules.md) · [实施计划](docs/plans/2026-12-21-dft-expert-rules.md)。已实现离线判定、宿主接入和本地复验。20 条规则仍为候选，默认不进入模型上下文。站点逐条审核后才能在指定范围启用。见[信号映射](harness/FLOW.md#核对信号映射)与[宿主配置](harness/HOSTS.md#接入站点审核记录)。

工程师在 SSH 里查 C4、在原生窗口查看同一发生号、再让宿主查询获准的字段，三条路径应指向同一份材料。本仓库把**工程事实、工程师能做的操作、对外可披露的内容**分开处理。

应用是一个按职责分包的 Python 程序。源码与 `dft.pyz` 使用同一套模块。Rust 监督器是独立进程，现场 EDA 工具保有自己的会话与对象。模型、图形窗口、波形后端均按需接入。没有为每个能力引入一套服务或插件协议。

## 独立仓库与工程边界

```text
设计 A/ ──┐                     ┌─ console/dft.pyz  +  dft-supervisor
设计 B/ ──┼─ PATH 调用 dft ─────┤
日志目录/ ─┘                     └─ 纯源码检出时走 harness/agent.py
     ↑                                 │
     └── 相对输入与明确请求的输出 ────────┘
```

1. [启动器](dft) 通过自身真实位置找到程序，保持当前目录不变。显式 `DFT_PYTHON` 优先于可选的本地运行环境和系统 Python。已有但残缺的配套目录会报错。
2. [资源加载](harness/dft_agent/core/resources.py) 只定位随程序分发的配置、适配器和数据。[工程解析](harness/dft_agent/project/profiles.py) 处理显式根目录、工程描述相对路径和按需选择的样例。二者之间没有“仓库上一级就是工程”的约定。
3. `runtime/`、`console/` 和 `exports/` 都是本地安装内容。源码、发布包和站点材料可以独立升级。宿主登记和 EDA 会话绑定选定的安装，迁移后按[接入手册](harness/HOSTS.md)重新生成配置。
4. [测试输入](harness/tests/samples.py) 默认在临时目录生成解析用的最小文本。`DFT_TEST_SITE` 仅供现场测试使用。旧解释器、项目归档和工程路径都不参与默认构建。

## 按改动找代码

| 我要改什么 | 先读 | 先跑哪组测试 |
| --- | --- | --- |
| 解析新 DRC 规则或区分新一轮检查 | [logs.read_log](harness/dft_agent/diagnostics/logs.py) 与 [drc.Details](harness/dft_agent/diagnostics/drc.py)，保留规则、发生号、行号和检查轮次 | [debug](harness/tests/debug/test_debug.py) · [追问](harness/tests/console/test_light_facts.py) |
| 串联一次调试、修复和回归 | [diagnostics.debug_case](harness/dft_agent/diagnostics/debug_case.py) 维护有界证据、外部文件摘要和不可变 successor 清单 | [Debug Case](harness/tests/debug/test_debug_case.py) |
| 新增设计入口、复用核或跨裸片路径 | [project.intent](harness/dft_agent/project/intent.py)、[project.access](harness/dft_agent/project/access.py) 和 [flow.graph](harness/dft_agent/flow/graph.py) | [工程](harness/tests/project/) · [依赖图](harness/tests/flow/test_flow_graph.py) |
| 加一种插入或 ATPG 阶段 | [spec.propose](harness/dft_agent/flow/spec.py) 确定前提，[graph.derive](harness/dft_agent/flow/graph.py) 生成依赖，[tcl](harness/dft_agent/flow/tcl.py) 给出草稿 | [Flow 矩阵](harness/tests/flow/test_flow_matrix.py) · [Tcl](harness/tests/flow/test_flow_tcl.py) |
| 处理某实例的 TC、FC 或 AU 异常 | [audit.jobs](harness/dft_agent/audit/jobs.py)、[comparison](harness/dft_agent/audit/comparison.py) 与 [metrics](harness/dft_agent/audit/metrics.py)。先核对对象、模式、故障模型和分母 | [作业](harness/tests/audit/test_flow_audit.py) · [索引](harness/tests/audit/test_flow_index.py) |
| 接波形读库或增加时延观测 | [波形桥](harness/integrations/wave-mcp/) 读数据，[wave.control_window](harness/dft_agent/wave/control_window.py) 和 [wave.gates](harness/dft_agent/wave/gates.py) 解释观测 | [波形集成](harness/integrations/wave-mcp/test_c27.py) · [时延](harness/tests/debug/test_scan_sdf.py) |
| 新增现场定位方式 | [eda.context](harness/dft_agent/eda/context.py) 定义返回值，[eda.session](harness/dft_agent/eda/session.py) 管理绑定，[eda.bridge](harness/dft_agent/eda/bridge.py) 对接 [Tcl](harness/eda/) | [原生适配器](harness/tests/eda/) |
| 改终端追问、页面或桌面显示 | [Conversation](harness/dft_agent/console/prompt.py) 维护对话，[Workspace](harness/dft_agent/console/workspace.py) 保存选择范围，[present](harness/dft_agent/console/present.py) 展示 | [交互](harness/tests/console/) |
| 从工程目录直接用 Codex | [cli.codex](harness/dft_agent/cli/codex.py) 选择范围和服务，[cli.codex_config](harness/dft_agent/cli/codex_config.py) 校验并更新受管配置，[cli.host](harness/dft_agent/cli/host.py) 显示本地配置 | [接入与移除](harness/tests/architecture/test_codex_setup.py) · [知识服务](harness/tests/advice/test_knowledge_server.py) |
| 接入另一个 Agent、模型或披露字段 | [cli.connect](harness/dft_agent/cli/connect.py)、[mcp.hosts](harness/dft_agent/mcp/hosts.py)、[disclosure](harness/dft_agent/advice/disclosure.py) 和 [advisor](harness/dft_agent/advice/advisor.py) | [宿主](harness/tests/advice/test_host_setup.py) · [披露](harness/tests/advice/test_policy.py) |
| 修改作业审批、重跑或交付依据 | [Rust 合同](supervisor/src/contract.rs)、[调度](supervisor/src/scheduler.rs)、[历史重验](harness/dft_agent/runs/history.py) 和 [交付](harness/dft_agent/owner/delivery.py) | [运行](harness/tests/runs/) · [核级交付](harness/tests/owner/) · [Rust](supervisor/src/tests/) |

## 代码与运行边界

下图按操作归类，箭头表示主要调用。虚线跨过进程、工具或网络边界。精确到每个文件的静态导入可用下文的检查器查看。

```mermaid
flowchart TB
    entry["./dft · agent.py · dft.pyz"] --> cli["cli · 参数、命令与退出码"]
    cli --> ui["console · SSH / TUI / Tk"]
    cli --> mcp["mcp · 知识与授权证据查询"]
    cli --> author["cli.flow_service · 工程生成服务"]
    author --> intake["flow.discovery · RTL、清单、约束"]
    author --> methods["advice.flow_guidance · 适用方法与缺件"]
    author --> build
    cli --> runner["cli.flow_runner · 单一计划服务"]
    cli --> build["flow · 规划、草稿、绑定"]
    cli --> model["advice · 显式模型请求"]
    ui --> read["inspection · 工程事实与导航"]
    mcp --> read
    mcp --> limits["advice.disclosure · 字段与票据"]
    model --> limits
    model -.-> api["站点批准的模型 API"]
    ui --> local["eda · 登记与单次定位"]
    local -.-> tool["已有 Tessent / Questa 会话"]
    read --> design["project + flow.planning · 工程与范围"]
    build --> design
    read --> facts["diagnostics · 日志与覆盖率"]
    mcp --> probe["wave · 受限调查"]
    probe --> facts
    read --> audit["audit · 作业与上游产物"]
    read --> handoff["owner · 交付与变更"]
    handoff --> runs["runs · 历史与资格"]
    cli -.-> native["dft-supervisor · Rust 审批与调度"]
    runner -.-> native
    native -.-> worker["dft.pyz --worker · checks"]
    audit --> checks["checks · 验收与冻结合同"]
    runs --> checks
    worker --> checks
    checks --> base["core · 文件、摘要、错误、资源"]
    facts --> base
```

### 每个包有一个主要责任

所有路径均相对 `harness/dft_agent/`。同一个模块可以有多个调用者。下层不能通过重新导入启动器来取配置、定位资源或调用命令。

| 包 | 负责 | 必须留在别处 |
| --- | --- | --- |
| [core](harness/dft_agent/core/) | 文件稳定性、JSON 记录、摘要、可展示错误、安装资源 | 工程选择和验收规则 |
| [diagnostics](harness/dft_agent/diagnostics/) | 提取日志轮次、首错、发生项、覆盖率单元格 | 授权或现场通过判定 |
| [wave](harness/dft_agent/wave/) | 连接关系、四态运算、时延、C27、X 和图样首错调查 | 控制现场窗口 |
| [checks](harness/dft_agent/checks/) | 冻结格式、一次尝试的证据和验收、只读 worker | 批准、调度或创建作业 |
| [project](harness/dft_agent/project/) | 定义、实例、工程意图、路径与观测、旧 stack 适配 | 界面、生成目录和模型建议 |
| [flow](harness/dft_agent/flow/) | 工程规划、依赖图、Tcl 草稿、评审目录和受限绑定 | 运行监督器 |
| [audit](harness/dft_agent/audit/) | 现有作业、索引、上游交接、扫描链和故障对比 | 签核、重新运行 EDA |
| [runs](harness/dft_agent/runs/) | 历史重验、当前输入与旧作业关联、站点资格和版本配对 | 从作业目录自行授予资格 |
| [advice](harness/dft_agent/advice/) | 本地参考、披露、模型请求、评测与建议 | 将模型输出直接执行或批准 |
| [owner](harness/dft_agent/owner/) | 核级预算、交付、独立复核和变更影响 | 操作界面和查询协议 |
| [inspection](harness/dft_agent/inspection/) | 汇合工程、日志、已核验材料，形成只读视图和下一步建议 | 生成绑定、发送请求、渲染控件 |
| [eda](harness/dft_agent/eda/) | 工具上下文、原生对象核对、登记、定位与撤销 | TUI 内绘制电路或控制仿真 |
| [mcp](harness/dft_agent/mcp/) | 绑定查询范围、过滤字段、处理 stdio | 模型发送、现场控制和审批执行 |
| [console](harness/dft_agent/console/) | 终端对话、显式选择、完整 TUI、可选原生窗口 | 自行重算验收、签核或覆盖率 |
| [cli](harness/dft_agent/cli/) | 参数、错误和退出码、命令组装、显式监督器交接 | 领域判据和共享状态 |

## 从五条链路理解关键约束

**1　设计请求和完整工程各有自己的范围。** `project.profiles.profile` 选定根目录和描述，`flow.planning.plan_view` 计算目标及依赖。`project_details` 为查看全工程补充观测与阶段，并核对工程范围摘要。终端、MCP 和交付读取同一套结果。查看其他实例不会把它加入可执行范围。`flow.spec`、`flow.graph` 与 `flow.draft` 编译需求，`flow.report` 组织交付文件，只有明确调用 `flow.publish` 才发布评审目录。`flow.contracts` 校验约束，`flow.binding` 只为支持的目标产生待审核配置。草稿不自带批准。

**2　同一个 C4 可能有多轮和多个端点。** `diagnostics.logs` 保留来源与检查轮次，`diagnostics.drc` 解释所选发生项。`console.scope` 解析发生号、行号或当前报告序号，`console.prompt` 持有本页可用选择。只有旧日志时返回可复查的人工线索。工程师明确准备定位后，`eda.session.Binding` 为已经登记的工具生成一次性请求。Tcl 端消费时，适配器重新核对进程、材料和原生目标。材料改变时废弃关联。WLF 标记与离线 VCD、FST 调查使用不同入口。

**3　宿主收到的数据和模型收到的数据分开控制。** `setup codex` 默认只注册 `dft`。`mcp.stdio.serve_knowledge` 只接受知识查询和能力查询，不构造工程上下文。显式绑定工程时，`dft_project` 和 `connect` 复用 `cli.connect.server` 生成参数，`mcp.startup.dispatch` 在配置和实际启动时按严格模式预检。`mcp.tools.query` 核对工程，`advice.disclosure` 只返回获批字段并在释放前复核。宿主控制自己的模型与其他工具。应用内显式模型请求单独走 `advice.advisor`。

**4　运行、核验与交付分层。** `cli.supervise` 显式交接到成对的 Rust 程序。[main.rs](supervisor/src/main.rs) 读取受信任位置的站点配置，[contract.rs](supervisor/src/contract.rs) 核对约束，[scheduler.rs](supervisor/src/scheduler.rs) 调度，[journal.rs](supervisor/src/journal.rs) 和 [recovery.rs](supervisor/src/recovery.rs) 记录与恢复。作业停止后，`--worker` 从压缩包直接进入 [checks.worker](harness/dft_agent/checks/worker.py)。`runs.binding.bind_run` 核对当前工程与历史记录。`audit.index.capture` 新建作业索引，`audit.jobs.audit` 只复核已提供的证据。交付结论还要满足 `owner.delivery` 的各项要求。已显示的指标不授予站点资格。

**5　从工程生成脚本到运行使用相互独立的权限。** [flow_input](harness/dft_agent/cli/flow_input.py) 将本地参数和模型选项归一化。[discovery](harness/dft_agent/flow/discovery.py) 记录设计证据与冲突，[flow_guidance](harness/dft_agent/advice/flow_guidance.py) 关联方法、适用版本和待确认项。[flow_service](harness/dft_agent/cli/flow_service.py) 只在显式指定目录时开放写入。方案摘要约束生成内容，清单摘要约束待审目录，[staging](harness/dft_agent/flow/staging.py) 只复制目标需要的文件。`flow freeze` 结合站点策略冻结作业。独立的 [flow_runner](harness/dft_agent/cli/flow_runner.py) 只接收一份计划与摘要，申请执行、查询发布记录并重验同次证据。两个服务共用 `mcp.stdio.session` 传输，分别声明工具。知识和证据查询入口无法调用生成或运行代码。只有受信操作员可以批准。见[宿主操作](harness/HOSTS.md#按工程生成-flow)与[运行测试](harness/tests/runs/test_flow_runner.py)。

## 从站点审核到单项判定

同一实例、访问路径、模式、协议版本和事件窗口内才可合并证据。站点独立审核原件和披露范围。`reviewed` 只提供建议，`verified` 要有独立验证，`required` 还要站点明确指定受限动作。文件中的级别、摘要或模型意见都不能代替审核。

| 步骤 | 模块职责 |
| --- | --- |
| 选择范围 | `cli.flow_input` 供 CLI 与 `cli.flow_service` 共用。`checks.review_input` 验证记录结构和指定摘要，`flow.binding.review_scope` 以盘点的定义、实例和合法阶段限定范围。未绑定的规划保留原行为。 |
| 核对映射 | `checks.claims` 区分同值、冲突和缺证。`checks.signals` 计算 SIG-01 至 SIG-04、SIG-06、SIG-07。`checks.mapping` 分候选匹配证据、标记反例和到期动作，再判断是否有唯一建议。`advice.investigations` 为其余四条 SIG 和 DRC-03 至 DRC-08 提供调查步骤，不能认定根因。 |
| 生成与交接 | `advice.decision_view` 仅裁剪宿主可见结果。`flow.report` 保存本地决策与草稿，`flow.binding` 在绑定和准备时复算方案、端口和当期要求。判断不自动改写 Tcl、约束、豁免或严重级别。 |
| 复验 | `diagnostics.logs` 统计已识别事件，`cli.flow_runner` 提供受限摘要，`checks.acceptance` 单独判定作业。`advice.investigation_review` 读取两次发布与指定材料，`runs.comparison` 追溯原始检查和下游输入，调用 `checks.drc_review` 与 `checks.recheck` 核对 DRC-01、DRC-02、DRC-09、DRC-10 涉及的身份、覆盖、差异与复验。`verified=true` 只表示记录一致。 |
| 评测 | `advice.rule_evaluation` 在本地汇总同一模型的三组盲评结果。公开的 60 个合成输入只用于开发。真实工具支持、站点验证、留出集收益和签核均须独立取证。 |

## 提问时的只读检查

[cli.prompt](harness/dft_agent/cli/prompt.py) 连接 Codex 和 Claude Code 的提问钩子及 Pi 扩展。[advice.flow_assist](harness/dft_agent/advice/flow_assist.py) 只用问题选择任务，不从自然语言接受路径、授权或目标。匹配工程请求后，`flow_service.preflight` 复用 MCP 的输入核对、编译和可披露视图，独立检查本次读取期间材料是否变化。[checks.signals](harness/dft_agent/checks/signals.py) 为可见的选中端口提供组内序号。提问检查不保留提案，写入和准备仍通过原入口重新核验。详见[提问时自动核对](harness/HOSTS.md#提问时自动核对)。

## 如何保持这种结构

从源码根执行。检查器使用标准库 AST 读取源码，不导入应用。`--packages` 每行列出该包直接使用的其他包。`--why` 的起点是模块，终点可以是模块或包。省略 `dft_agent.` 前缀。

```sh
make check
python3.9 -IB harness/tools/architecture.py --packages
python3.9 -IB harness/tools/architecture.py --why mcp.stdio flow.planning
python3.9 -IB harness/tools/architecture.py --why console.prompt cli
python3.9 -IB harness/tools/architecture.py --json
```

第一条查询可沿 `mcp.stdio → mcp.tools → flow.planning` 找到共享规划。第二条应输出 `no import path`。拼错的模块会返回参数错误。检查器发现违规时给出源位置或一条完整路径，并以非零码退出。

1. 按工程职责选位置，先在 [tests](harness/tests/) 的对应组补一个能失败的行为测试。共用数据和算法放在共同依赖的下层。例子可看 [eda.context](harness/dft_agent/eda/context.py) 和 [flow.explanation](harness/dft_agent/flow/explanation.py)。
2. 使用具名绝对导入。包初始化文件只保留说明。跨包消费公开接口，不改 `sys.path`，不用运行时别名修补导入。只有带连字符的可选 Wave-MCP 读取器使用已声明的动态入口。
3. 新增产品模块应明确登记到 [modules.txt](harness/modules.txt)，按路径排序。代码清单和资源清单都由 [build.py](harness/build.py) 校验或选取。临时文件、测试、现场输入和工具脚本不能借助递归收集进入发行包。
4. 新增包或确实改变单向依赖时，同步讨论 [ALLOWED 与 FORBIDDEN](harness/tools/architecture.py) 和本文的职责表。若形成环，先检查是哪条反向调用或哪份共享数据放错了位置。移到函数内的导入仍会被检查。
5. 先运行针对性测试，再执行 `make test-smoke`。修改发布、现场授权、原生交接或证据语义时，补相应的跨进程回归并在现场复验。

检查器覆盖 `harness/dft_agent/` 内可静态解析的导入，按有向模块对去重，包含函数体、条件和别名。它能识别文件环、包环、已定义的禁止路径和未登记的依赖。

同一作用域的多个分支若共用一个别名，检查器会保留各分支可能导入的对象。对模块的直接赋值会继续追踪。为避免歧义，给不同模块起不同的名字。不要把动态导入函数保存为变量或回调。波形读取例外仅用于直接调用 `import_module("integrations.wave-mcp.c27")`。检查器无法证明任意反射调用、容器内对象的传递、外部脚本、Tcl 或宿主的运行时行为。静态结果需和授权测试、打包对照与真实输入复核配合使用。

## 验证层次

| 范围 | 命令与前提 |
| --- | --- |
| 结构和分发 | `make test-architecture`。检查反例、包清单、清洁启动、源码与压缩包、入口帮助和文档链接 |
| 信号与 RTL DRC | `make test-expert`。离线核对规则、覆盖边界、CLI 与 MCP、调查和评测。含监督器的合成作业另见[运行测试](harness/tests/runs/test_flow_runner.py) |
| 新源码包 | `make test-smoke` 包含 `test-architecture` 和 `test-expert`，再测合成 Flow、DRC 和问答。Linux、标准库 Python 3.9+，不需要现场输入 |
| Codex 客户端 | `make test-codex`。需先安装 Codex CLI，在临时 HOME 和两个合成目录里验证 Skill、工具调用、字段范围和移除 |
| 指定行为 | 在 `harness/` 内运行 `python3.9 -EsB -m unittest -v tests.flow.test_flow_graph tests.debug.test_debug` |
| Rust 与安装 | `make test-rust`。按[构建指南](docs/development.md#构建-linux-配套安装)生成配套发行目录，核对 SHA256SUMS 和 `doctor`。完整脚本回归还需要构建 debug 二进制 |
| 通用回归 | `make test`。默认使用合成输入。构建 debug 和 release 二进制可启用监督器与安装测试，`DFT_TEST_GUI=1` 配合支持 Tk 的 Python 和独立显示器 |
| 本地工程 | `make test-site DFT_TEST_SITE="$SITE"` 只读规划 `$SITE/dft.project.json`。请显式提供自己的工程绝对路径。缺少输入会报错 |
| 可选集成 | [波形回放](harness/webtest/README.md)和[原生会话](harness/EDA.md)分别核对工具版本、依赖和输入材料 |

生产推荐 `--cli-only`，保留轻量终端、完整 TUI、原生 Tk、MCP 和 Tcl，排除网页资源。`harness/workbench/` 中还保留历史导出功能及交互端用到的只读数据。共享工作区的商业工程、运行归档和本机快捷脚本不属于通用运行依赖。
