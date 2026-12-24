# DFT Harness 使用手册

**使用 Codex 时，运行一次 `dft setup codex --global`，以后在工程目录直接运行 `codex`。** 在会话里用 `/mcp` 确认 `dft` 服务。默认只查离线知识。只接入当前工程或增加已授权证据，参见[宿主接入](HOSTS.md)。

**在 SSH 里输入 `dft`，直接写问题。** 有日志时可从 `dft --log "$LOG" -q C4` 开始。先选检查轮次，再选具体发生号，输入 `看依据`、`去 Tessent` 或 `展开路径`。工程架构用 `dft gui`，完整终端工作台用 `dft workbench`。参见[终端与原生窗口](CONSOLE.md)。

电路交给已连接的 Tessent Visualizer，波形交给已打开的 Questa SIM Wave。只有选择 `准备定位` 才会生成一次性请求。历史日志只给人工复核信息。接入方式、适用版本和数据要求见 [EDA 定位](EDA.md)。

支持从需求搭建流程，能检查多遍 TSDB 交接、DC 链接告警和图样导出范围。`dft architect` 预览架构和缺件，`dft flow build` 写出可复核的流程、命令草稿和输入清单。`dft flow check` 校验目录，`dft flow bind` 将审过的单设计目标转为独立的待审配置。参见 [搭建与交接手册](FLOW.md)。

已有作业可用 `dft flow index` 记录同次日志与产物摘要，`dft flow audit` 按依赖复核。命令行和原生窗口用 `-p review/dft.project.json --index run.json` 查看本地作业。用 `dft flow chains` 对照两份扫描链报告，用 `dft flow faults` 定位故障分布。审核范围和命令见 [作业核对](FLOW.md#核对已经跑过的作业)。

输入 `选文件` 或 `打开 路径` 选择本地材料，输入 `/help` 查看操作。只有日志即可做第一次定位。新项目用 `dft init --top "$TOP"` 建立草稿。详见 [首次使用](QUICKSTART.md)。

完整工作台提供诊断、拓扑、阶段、功能、证据、波形和架构七个页面。命令行和 MCP 共用本地分析逻辑，Rust 监督器负责获批作业的执行与恢复。

## 选一个入口

| 想解决的问题 | 入口 |
|---|---|
| 从零规划或接手已有流程 | `dft architect --top "$TOP" --input rtl -q "$BRIEF"` 或 `dft flow plan -p "$PROFILE"` |
| 不熟悉功能名，想知道应该用哪个 | 工作台「功能」或 `recommend`。26 项功能按目标、证据和症状选择 |
| 需要离线检查自己的项目 | `./dft -p PROFILE.json` 进入工程，[安装及操作指南](QUICKSTART.md) |
| 希望继续用已有的 Agent | `dft setup codex --project` 接入当前目录。`dft connect` 给 Codex、Claude Code 或 Pi 生成独立目录，参见[宿主接入](HOSTS.md) |
| 要复查可疑复位、压缩器的 X、扫描错配 | 工作台「波形」读取本地诊断结果，详见 [DRC](integrations/wave-mcp/DEBUG.md)、[X 传播](integrations/wave-mcp/XTRACE.md)、[图样首错](integrations/wave-mcp/PATTERN.md) |
| 估算测试时间、准备核级材料或查 ECO | [核级交付与接收](OWNER.md) |
| 要确认哪些结果能用于现场 | [验证边界](VALIDATION.md) |

在已核对来源的解压目录执行以下命令，`ROOT_DIR` 和 `LOG` 分别指向当前工程目录及待核对日志。`PATH` 只在当前会话生效。

```sh
sha256sum -c SHA256SUMS
./dft doctor
export PATH="$PWD:$PATH"
cd "$ROOT_DIR"
dft
dft --log "$LOG" -q "为什么失败？"
```

`dft -q` 做本地匹配。`dft ask` 默认只预览，`connect` 仅创建新的宿主配置目录。案例保留给显式演示与回归。

## 能力如何分工

- **Codex、Claude Code 或 Pi** 管对话、上下文和工具调用。使用哪个模型由站点选择。只允许使用内网兼容 API 时，先试经批准的 Pi 和 Qwen 组合。
- **Skill** 给出取证顺序、反证和结论边界。**MCP** 提供离线知识或绑定工程的只读查询。以实际工具列表为准，有 `dft_recommend` 时可先查工程建议。
- **Python 核心** 重算工程事实、建议、预算和交付条件。界面共用同一份选型表与工程范围。波形分析使用独立可选环境。
- **Rust 监督器** 只在站点批准后调度受控副本。工作台、Skill 和只读 MCP 没有批准或调度接口。用户聊天、宿主自带工具和模型连接受现场环境约束。

## 源码与站点

持有源码时，在源码根目录运行 `./dft`。使用 `python3.9 -B harness/build.py --cli-only --out local.pyz` 可生成仅供本地检查的单文件。配套发布构建见操作指南。界面测试在 `harness/tests/console/`。持有源码时可从仓库根部进入 `ARCHITECTURE.md`，运行 `make test-smoke`。

假设安装目录是 `/opt/dft`，把它放在 `PATH` 最前面，再到任意设计目录运行 `dft`。配套应用与 Tcl 脚本位于 `/opt/dft/console`。使用其他位置时请替换为实际路径。可用 `DFT_PYTHON=/path/to/python-with-tk dft gui` 指定解释器。

切换安装后请在新会话使用同版终端和适配器重新登记，重新生成指向新安装的宿主配置。现场项目、许可和归档由使用方提供。随附的演示工程、日志和波形均为自行构造的合成数据。测试结果适用于列明的场景。
