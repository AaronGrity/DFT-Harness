# DFT Harness

[English](README.md) · [快速上手](#快速上手) · [首选 MCP 接入](#首选-mcp-接入) · [搭建流程](#从需求搭建-dft-流程) · [CLI 与 GUI](harness/CONSOLE.md) · [离线知识](#离线-dft-知识) · [架构](ARCHITECTURE.md) · [参与贡献](CONTRIBUTING.md#参与改进)

**面向芯片可测性设计（DFT）的 AI Agent Harness，支持 Siemens Tessent。** 通过 SSH 搭建测试流程，从 DRC 告警定位到日志原文，按故障模型核对 ATPG 覆盖率。

**推荐[通过 MCP 接入已有 Agent](#首选-mcp-接入)。** 运行一次 `dft setup codex --global`，以后直接在工程目录启动 Codex。宿主提供模型，DFT Harness 提供 Tessent Skill 和离线知识卡片。要让 AI 读取当前 RTL、按团队经验规划阶段并生成脚本，请在授权工程启用[工程 Flow](#从需求搭建-dft-流程)。Claude Code、Pi 和内网 Qwen 也能使用同一组 [stdio 服务](harness/HOSTS.md)。

随附的示例工程、日志和波形均由本项目自行构造。已有工程描述时可通过 `-p` 查询。新接手 RTL 时可从 `dft flow discover` 开始。[查看示例来源与复验步骤](docs/development.md#示例来源与复验)。

## 时钟沿之间的 120 ps 脉冲

一份[合成的 C27 报告](harness/integrations/wave-mcp/reset/synthetic.log#L5-L12)提示 `/gate/Y` 可能产生毛刺。两个时钟上升沿的读数都是 `1`，复位脚上真的出现了脉冲吗？

![C27 重叠激励波形。两个时钟上升沿之间出现了 120 ps 的低脉冲，复位脚在 1045 ps 拉高，Q 在 1053 ps 拉低。](docs/assets/c27-reset.svg)

**重叠组确实出现了脉冲。** 1045 ps 时复位脚拉高，8 ps 后 Q 拉低。对照组在同一窗口内没有观察到脉冲。这条 DRC 仍需工程师复核。

> 如果这个案例对你有用，欢迎点个 **★ Star**，也可以[分享我们漏掉的场景](CONTRIBUTING.md#参与改进)或[参与代码评审](CONTRIBUTING.md#参与代码评审)。

## 安装

在 Linux 上准备 Python 3.9+，从源码根目录执行以下命令即可把核心 CLI 安装到当前用户目录。无需联网、pip、Rust 或管理员权限。

```sh
./install.sh --offline
export PATH="$HOME/.local/bin:$PATH"
dft doctor
```

交互终端启动时显示本机环境摘要。运行 `dft doctor --text` 查看缺少的命令和修复建议。脚本可用 `dft doctor --require ai --require tessent`，指定项缺失或配置无效时返回 2。可选项包括 `ai tessent dc lc questa wave vcd csh pdf`，默认输出 JSON。

检查只读取本机配置，不会发起模型请求、启动 EDA 工具或占用许可证。AI 检查针对内置 API 的 `DFT_API_URL` 和 `DFT_API_MODEL`，鉴权服务还需 `DFT_API_KEY`。宿主 Agent 的模型独立配置。作业使用站点批准的工具路径，可能与 PATH 不同。

也可直接运行 `./dft`，或在虚拟环境里用 `python -m pip install .` 安装。需要预编译监督器时，请查看 [Releases](https://github.com/AaronGrity/DFT-Harness/releases) 中的 Linux 压缩包。真实波形分析和离线依赖见[安装与离线部署](docs/development.md#安装与离线部署)。

## 首选 MCP 接入

**直接在芯片工程目录打开 Codex。** 使用 Codex 自己的模型和凭据，无需配置 `DFT_API_URL` 和 `DFT_API_MODEL`。每个用户只需接入一次，以后进入任意工程目录运行 `codex` 即可。

```sh
dft setup codex --global
cd /path/to/your/design
codex
```

在 Codex 中输入 `/mcp` 检查 `dft` 服务。可以直接提问，也可以输入 `$tessent-dft-assistant` 选中 Skill。试着问「Tessent 报 C4 时钟负载违规，第一步查什么？请引用知识卡片，列出还缺的工程证据。」

默认服务只提供 `dft_capabilities` 和 `dft_lookup`。它检索随包的已审阅卡片，不读取设计、不运行 EDA，也不加载示例。宿主自己的读文件和终端权限由宿主另行管理。在终端运行 `dft host` 可以查看配置。

| 需求 | 操作 |
| --- | --- |
| 只给当前工程接入 | 在工程根目录运行 `dft setup codex --project`，检查配置后按站点规则处理 Codex 的信任提示。 |
| 让 AI 根据现有 RTL 规划 | `dft setup codex --project --flow` 授权盘点工程并向宿主返回设计元数据、相对路径和脚本预览。加 `--flow-out .dft-review` 才能写入新草稿。 |
| 只盘点一个设计 | 在工程根目录运行 `dft setup codex --project --flow --flow-root blocks/cpu`。盘点和预览范围限于该子目录。 |
| 提问时自动查证 | 在获准的工程根目录运行 `dft setup codex --project --flow --auto-check`，在 `/hooks` 审阅。可配合站点审核材料，直接看到当前映射、唯一推荐和阻断。[Codex、Claude Code 与 Pi 配置](harness/HOSTS.md#提问时自动核对) |
| 准备作业前强制审核 | 在工程 Flow 登记参数中增加 `--flow-require-review scan_en=SIG-03`。所选端口必须有完整且适用的强制证据。缺记录或仅有建议会阻止准备。[适用范围](harness/HOSTS.md#准备前的必需审核) |
| 核对 X 敏感性和 Scan 有效沿 | 用 `dft flow window --record samples.json` 离线计算。加 `--format openui` 输出本地只读卡片。要让 Agent 调用，可在工程 Flow 登记时加 `--flow-window-checks`。[样本格式与边界](harness/HOSTS.md#采样窗口与只读卡片) |
| 核对候选控制信号 | 可信操作员可用 `--flow-review` 和 `--flow-review-sha256` [接入站点审核记录](harness/HOSTS.md#接入站点审核记录)。参见 [Flow 指南](harness/FLOW.md#核对信号映射)，按实例查看反例和缺件，离线复核 RTL DRC 失败。 |
| 增加已获批的工程证据 | 运行 `dft setup codex --project -p ./dft.project.json --disclosure "$DISCLOSURE"`。独立服务 `dft_project` 只开放获批且具备输入的查询。 |
| 预览或移除 | 在对应范围的命令后加 `--dry-run` 或 `--remove`，变更后重新打开 Codex。 |
| 使用 Claude Code、Pi 或独立的 Codex 目录 | 参见[接入已有 Agent](#接入已有-agent)。可选的 `dft connect --example` 连通性测试只使用合成数据。 |

使用 [Release 安装包](https://github.com/AaronGrity/DFT-Harness/releases/latest)前，先检查 `dft setup codex --help`。`v0.1.0` 尚未提供这条命令。在本版源码根目录可直接运行 `./dft setup codex --global`。配置范围、手写服务、工程绑定和迁移步骤见[宿主指南](harness/HOSTS.md)。

从 0.2.0 起，可以用 `dft --version` 或 `dft doctor` 中的 `harness_version` 核对安装版本。具备 Tessent 2025.4 运行许可和本地单元库时，可用[可选 RTL DRC 验收脚本](harness/integrations/tessent/README.md)在自建电路上复现缺少模块定义的错误，在脚本与库不变的条件下复跑并核对结果。

## 快速上手

在仓库根目录运行以下命令。只需 **Linux 和 Python 3.9+** 标准库。案例使用自带的合成数据，无需 EDA 许可或真实工程。

```sh
demo=harness/integrations/wave-mcp
./dft --plain -q C27 \
  --log "$demo/reset/synthetic.log"

./dft --plain --example flat \
  --view wave --select drc-overlap
./dft --plain --example flat \
  --view wave --select drc-control
```

`--log` 命令分析日志。两条 `--example` 命令回放[同一测试平台](harness/integrations/wave-mcp/reset/tb.sv)在两种输入时序下的已记录结果。

| 激励 | `/right/state/` 的复位脚 | 1200 ps 时的 Q |
| --- | --- | --- |
| [重叠组](harness/integrations/wave-mcp/reset/overlap.vcd) | 1045 ps 拉高，1165 ps 拉低 | `0` |
| [对照组](harness/integrations/wave-mcp/reset/control.vcd) | 观察窗口内未见脉冲 | `1` |

要分析原始 VCD 或 FST，请按[波形调试指南](harness/integrations/wave-mcp/DEBUG.md)准备读取器和输入。

## DFT Harness 能帮你核对什么

以下场景来自合成回归测试，点击问题即可查看对应的测试代码。

| 工程问题 | DFT Harness 如何核对 |
| --- | --- |
| [5 条 C4 违规就是 5 个端点吗？](harness/tests/console/test_light_facts.py#L40-L51) | 按源端分组并去重后剩 4 个端点。最大的两组共享 1 个端点，合计关联其中 3 个。 |
| [94.25% 是 transition 覆盖率吗？](harness/tests/console/test_light_prompt.py#L643-L652) | 交互问答识别到报告属于 stuck-at。问 transition 时不引用这个数字，切回 stuck-at 才给出读数。 |
| [重定向为什么选错了实例？](harness/tests/advice/test_host_setup.py#L199-L240) | MCP 示例返回证据 `E1`。[路径选择值](harness/examples/tam.json#L16-L27)预期为 `2`，实际读到 `1`，可以先核对访问路径。 |

覆盖率示例使用交互式 `dft`。`--plain` 展示报告摘要。比较已索引作业的覆盖率之前，请先[核对阶段和分母](harness/CONSOLE.md)。

## 从需求搭建 DFT 流程

在允许模型接收工程元数据和生成脚本的 RTL 工程根目录执行。`.dft-review` 和 `.dft-job` 必须是新目录。后者会包含选定的设计输入副本，应保存在私有区域。

```sh
dft setup codex --project --flow --flow-out .dft-review --flow-job .dft-job
dft host
codex
```

> 按当前工程已有的文件清单、RTL、时钟约束和团队方法，先搭建 `rtl.drc`。列出顶层、时钟、库的依据和缺件，展示 .do。确认后生成草稿，先不要运行。

`dft_flow` 会按阶段关联已审阅的方法卡。用 `--flow-spec design.json` 提供已确认的工程事实，用 `--flow-card team.md` 指定允许发给模型的站点卡片。重复配置时请带全需保留的参数并重开会话。**执行需独立授权。** 站点冻结计划并由操作员批准后，`dft_runner` 可让 AI 请求这一次 Tessent 作业，回读退出码、DRC 规则与日志行号。详见[从工程生成到受控运行](harness/FLOW.md#从已有-rtl-生成并运行单个目标)。

### 只做架构评估

给出顶层模块、输入阶段、测试功能和故障模型。以下命令会在仓库外新建一个复核目录。

```sh
review="$(mktemp -d)/review"
./dft flow build --top soc_top \
  --input rtl \
  --features mbist,edt,occ \
  --faults stuck,transition \
  --out "$review"
./dft flow check "$review" \
  --format json
```

打开复核目录里的 `reports/architecture.md`。这组需求会生成 **13 个阶段**。报告会标出按规则补入、需要你确认的 IJTAG、Scan 和 ATPG，列出缺少的时钟和库，并为 stuck-at 和 transition 分别安排 ATPG 与仿真。

`intact: true` 表示生成的文件与清单一致。此时仍是 `executable: false`、`signoff_granted: false`。准备作业前，先[核对工程输入和阶段交接](harness/FLOW.md)。

## 在自己的工程里使用

在仓库根目录执行一次 `export PATH="$PWD:$PATH"`，再进入任意设计目录运行 `dft`。输入 `/quit` 退出。默认从当前目录开始，只有显式选择时才加载示例。

| 任务与指南 | 命令示例，请换成自己的路径 |
| --- | --- |
| [排查时钟违规](harness/CONSOLE.md) | `dft --log logs/scan.log -q C4` |
| [查看工程拓扑和阶段](harness/CONSOLE.md) | `dft gui -p dft.project.json` |
| [把一次运行与计划对照](harness/FLOW.md) | `dft -p dft.project.json --index run.json` |
| [追踪 X 传播](harness/integrations/wave-mcp/XTRACE.md) | `dft trace-x --help` |
| [从 VCD/FST 定位 X、Scan 链间分歧并复验](harness/integrations/wave-mcp/REVIEW.md) | `dft flow wave --help` 或项目工具 `dft_wave_review` |
| [排查图样错配](harness/integrations/wave-mcp/PATTERN.md) | `dft diagnose-pattern --help` |
| [准备核级交付材料](harness/OWNER.md) | `dft owner --help` |

工程模型覆盖单片、层次化 SoC、2.5D Chiplet 和 3D 堆叠。原生 GUI 需要 Tk 和显示环境。已登记的 Tessent Visualizer 和 Questa SIM Wave 会话可以分别定位受支持的电路和波形对象，详见[适用版本与范围](harness/EDA.md)。

## 接入已有 Agent

需要独立接入目录时，`dft connect` 会在新目录中生成 Codex、Pi 和 Claude Code 的 MCP 配置，以及配套的 [DFT Skill](harness/skills/tessent-dft-assistant/SKILL.md)。在仓库根目录可以先用合成的测试访问机制（TAM）案例试用。

```sh
host_dir="$(mktemp -d)/dft-host"
./dft connect --example \
  --out "$host_dir"
printf '%s\n' "$host_dir"
```

启用前先检查生成的 `.codex/config.toml`、`.pi/mcp.json` 和 `.mcp.json`。可以用 Codex、Pi 或 Claude Code 打开生成目录，再按[接入指南](harness/HOSTS.md)确认 DFT MCP 服务后提问。

生成目录还会提供 `DFT-HARNESS.md` 能力面板、Codex 用的 `AGENTS.md` 和 Claude Code 用的 `CLAUDE.md`。进入目录后运行 `dft host` 可以直接看到当前接入配置、Skill、MCP 工具和只读边界。宿主会话仍需在 Codex、Pi 或 Claude Code 内单独确认。

| 宿主 | 在生成目录中启动 | 检查 DFT MCP 服务 |
| --- | --- | --- |
| Codex | `codex` | `codex mcp list` 或 `/mcp` |
| Pi | `pi` | `pi mcp list` |
| Claude Code | `claude` | `claude mcp list` 或 `/mcp` |

> 请用 `dft_recommend` 查一下 TAM 的 `FIR_2` 为什么无法重定向，给出证据编号和第一项检查。

预期结果指向路径 `p2` 的证据 `E1`。先检查选择寄存器是否正确更新，再查核内图样。

通过 `connect` 查询真实工程时，需要工程描述和已批准的披露策略。这个查询服务只读。工程盘点、生成和单计划执行各有独立入口。宿主自带工具的权限需要单独核对。不要把现场路径、授权材料或作业副本提交到公共仓库。

## 离线 DFT 知识

随包知识库包含经过审阅、带版本范围的通用卡片，覆盖 Tessent Shell、Scan、ATPG、OCC、EDT、MBIST、IJTAG、SSN、多裸片访问、DRC、波形 X、首个错配、覆盖率、链调试和签核。卡片提供检查顺序、证据边界和停止条件，工程项目证据仍然优先。

```sh
./dft knowledge check
./dft knowledge list
./dft knowledge search "C4 clock load"
```

接入 Agent 后，遇到版本敏感的 Tessent 语义、DRC/C4、波形 X、首个错配、ATPG 或 coverage、MBIST、IJTAG/SSN、多裸片访问、ECO 复验、交付和 signoff 问题时，模型应主动调用 `dft_lookup`。返回的是知识卡片引用，不是当前项目观测或签核结论。没有命中时会返回 `knowledge_gap`，这表示本地资料缺口，不能自行编造命令。

可阅读[知识包设计](docs/designs/2026-12-19-offline-dft-knowledge-pack-design.md)和[实现计划](docs/plans/2026-12-19-offline-dft-knowledge-pack.md)了解审阅与打包约定。

## 构建与验证

运行 `./dft doctor` 查看安装状态，运行 `make test-smoke` 做常规离线检查，运行 `make test-closed-loop` 验证从规划到 Debug Case 的闭环链路。闭环测试使用合成文件，不会启动 EDA。纯源码检出时 `pair_compatible: false` 属于预期，可以直接规划流程和分析日志。构建配套 Rust 监督器后可再检查配对状态。

[构建与升级](docs/development.md) · [按改动找代码](ARCHITECTURE.md#按改动找代码) · [术语](GLOSSARY.md) · [验证边界](harness/VALIDATION.md)

## 一起改进下一个版本

**欢迎加入代码评审。** 在[开放的 PR](https://github.com/AaronGrity/DFT-Harness/pulls) 中挑一个熟悉的问题。比如，改动能否检出复位脉冲，同时让对照组保持不变？核对这一点，留下一条中文或英文评论就很有帮助。[第一次如何评审](CONTRIBUTING.md#参与代码评审) · [报名参与后续评审](https://github.com/AaronGrity/DFT-Harness/issues/new?template=03-reviewer.yml)

日志解析错了、波形跳变漏了、流程少了一条依赖？欢迎用中文或英文[提交一个合成案例](CONTRIBUTING.md#参与改进)。如果已有相同 Issue，可以补充反例，或试用修复并反馈结果。企业可以自行决定是否分享内部改动。

## 许可证

DFT Harness 采用 [Apache 许可证 2.0](LICENSE)（Apache-2.0）开源。你可以使用、修改和分发本项目，包括用于商业用途。

分发时请附上许可证，保留适用的声明，并在修改过的文件中显著标明改动。随附字体和 Rust 依赖的许可见[第三方声明](THIRD_PARTY_NOTICES.txt)。

DFT Harness 是独立项目。商业 EDA 工具和许可由使用方提供。执行作业需要独立批准，工程签核由项目团队负责。

### 统一调试入口

`dft debug` 会先读取日志，再按已提供的证据协调 DRC、Pattern mismatch、C27 和 X 传播调查。它不会启动 EDA 工具、修改设计或替工程师批准修复。

```sh
# 只分析日志，保持兼容的详细 JSON 输出
./dft debug path/to/run.log

# 输出给工程师阅读的调查摘要
./dft debug path/to/run.log --format text

# 绑定 X 传播调查并保存完整证据包
./dft debug path/to/run.log --x-case case.json \
  --netlist inserted.v --wave capture.fst --out debug-session.json
```

完整调查结果包含日志摘要、分类、证据摘要、调查状态、限制条件和下一步动作。没有波形时不会推断 X 的历史起点。

日志旁边需要保留同次运行的 `.exit` 文件。`exit=0`、日志含有 `check_design_rules` 和正常 `exit` 时，调试会话会标为 `REVIEW`，并显示可进入人工复核。这个状态仍不等于阶段签核，仍需核对 DRC 报告、TSDB 产物和项目验收条件。

需要 AI 复核时，先生成本地预览。该步骤不会联网：

```sh
./dft debug path/to/run.log --question '请根据证据分析首个失败点' --format text
```

发送前必须准备已批准的披露策略，并使用预览摘要确认精确请求：

```sh
./dft debug path/to/run.log \
  --question '请根据证据分析首个失败点' \
  --disclosure policy.json --project-id chip-a \
  --send --preview-sha256 PREVIEW_SHA256
```

### 把调试、修复和回归串成一个 Debug Case

需要把一次问题从首错追到回归结果时，先生成不可变清单。清单只保存有界证据和 SHA-256，不会替代审批，也不会把模型输出直接变成执行命令。

```sh
# 生成初始清单
./dft debug path/to/run.log --session --case-out case.json

# 先绑定 AI 复核和冻结计划
./dft case link case.json --kind advice --file structured-advice.json --out case-advice.json
./dft plan -p project.json --stage gate.verify --debug-case case-advice.json \
  --baseline baseline.json --policy policy.json --run-id run1 --out frozen-plan.json
./dft case link case-advice.json --kind plan --file frozen-plan.json --out case-plan.json

# 首次运行失败后，再串联候选修复、运行和验证结果
./dft propose --plan frozen-plan.json --advice structured-advice.json \
  --debug-case case-advice.json > candidate.json
./dft case link case-plan.json --kind proposal --file candidate.json --out case-proposal.json
./dft case link case-proposal.json --kind run --file run/published.json --out case-run.json
./dft case link case-run.json --kind verification --file verify.json --out case-final.json
./dft case link case-final.json --kind signoff --file signoff.json --out case-signed.json
./dft case show case-signed.json
```

`dft suggest --task debug --debug-case case.json` 可以基于同一份有界证据生成结构化建议。`propose --debug-case case-advice.json` 会检查建议文件是否属于该清单。`plan --debug-case case-advice.json` 会要求已有 advice 链接，并把清单摘要哈希写入冻结计划。Rust 监督器只读取原有严格执行字段，不读取 Debug Case 内容。

`dft debug --question` 的模型输出是证据复核，默认不会生成可执行候选。候选文件仍需来自带引用的结构化建议和工程师复核。只有冻结计划中已经绑定父清单的文件才能作为 `plan` 链接加入后续清单。

结构化建议示例

```sh
./dft suggest '请提出最小修复候选' -p project.json --task debug \
  --release R1 --object top --assembly chip --debug-case case.json \
  --disclosure policy.json --send --preview-sha256 PREVIEW_SHA256
```
