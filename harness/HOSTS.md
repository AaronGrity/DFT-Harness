## 先试一条完整查询

优先使用 `dft_recommend`，具体名称以客户端实际列出的工具为准。未信任项目时两个客户端都可能显示空列表。先检查配置、执行文件与参数，再按站点要求信任该接入目录并重新打开客户端。配置生成器不会写入任何信任记录。

在发行目录运行下列命令。已有接入目录时，直接在该目录检查配置即可。

```sh
python3.9 -IB dft.pyz connect --example --out dft-lab
cd dft-lab
```

接入目录会生成 `DFT-HARNESS.md`、`AGENTS.md` 和 `CLAUDE.md`。前者是可直接打开的能力面板，后两者让对应宿主在新会话里知道 Skill、MCP 工具和安全边界。也可以随时运行：

```sh
dft host
dft host --json
```

`dft host` 只读取当前目录的本地配置，不连接模型、不启动 EDA，也不读取工程日志。

### 查看离线知识包

知识卡片随 Harness 一起安装，宿主可以在不连接模型或 EDA 的情况下检查和检索它们。

```sh
dft knowledge check
dft knowledge list
dft knowledge search "DRC C4"
```

默认搜索只使用 `reviewed` 卡片。`dft_lookup` 的模型触发条件包括版本敏感命令、Tessent Shell 语义、DRC/C4、波形 X、首个错配、ATPG/coverage、MBIST、IJTAG/SSN、多裸片、ECO 复验和 handoff/signoff。知识卡片、项目 evidence 和 model inference 必须分开表述。没有调用 `dft_lookup` 时，模型不能声称查看过随包知识或本地卡片。没有命中时应保留 `knowledge_gap`，继续请求缺失资料。

合成案例不读取现场资料。建议问「TAM 的 FIR_2 为什么无法重定向？请给出证据、第一项检查和反证。」应当拿到 E1，路径 p2 期望选择 2，观察到 1。先核对选择寄存器更新和返回标记。不能据此断言核内图样损坏。

### Codex

检查 `.codex/config.toml`、`.agents/skills/tessent-dft-assistant/` 后，在这个目录打开已获准的 Codex。依据现场规则处理项目的信任提示。在已信任的项目中使用 `codex mcp list` 或会话中的 `/mcp` 确认 dft 服务。可用 `$tessent-dft-assistant` 显式选择技能，再输入问题。项目级配置的生效取决于客户端版本、项目根目录、信任与组织策略。

### Claude Code

检查 `.mcp.json`、`.agents/skills/tessent-dft-assistant/` 后，在这个目录启动已获准的 Claude Code。项目级 `.mcp.json` 使用标准 `mcpServers` 配置，首次启用时按 Claude Code 的工作区提示审核连接。用下面的命令检查服务状态。

```sh
claude mcp list
claude mcp get dft
```

进入会话后使用 `/mcp` 确认 `dft` 已连接，再输入与 Codex 相同的 DFT 问题。Claude Code 的项目级 MCP 配置会影响共享目录，生成目录中的命令和路径应先由工程师审核。需要临时启用时，也可以把 `.mcp.json` 中 `mcpServers.dft` 对象交给 `claude mcp add-json dft`，不要把站点披露文件或密钥放入命令行。

### Pi 与内网模型

在受信任目录用 `pi mcp list` 检查 `.pi/mcp.json`。检查项目技能和服务器的可执行路径后，再按本站流程建立信任。宿主自带的其他工具需要另行限制。使用支持 MCP 工具调用的获准模型。若站点有 OpenAI Chat Completions 兼容的 Qwen API，可参考 `models.example.json`。在受保护的用户配置目录按 Pi 的模型规范合并 providers.intranet。将 baseUrl 改为获准的 API 根地址，例如以 /v1 结尾，填写真实模型 ID 与上下文限制。凭据从受控环境变量 DFT_INTRANET_KEY 读取。生成器不会加载该示例或向配置写入密钥。

```sh
pi --model intranet/replace-with-site-qwen-id -ne -e builtin:mcp --tools 'mcp__dft__*' --no-session
```

在已读入技能的会话中可用 `/skill:tessent-dft-assistant` 后接问题。若宿主需要自行读取文件才能启用 Skill，先由操作员显式加载该技能。只开放 MCP 的模型不要尝试从其他文件中获取上下文。部分版本使用不同的工具暴露参数，按本地帮助核对工具列表。

## 接入真实项目

在安装目录使用已有的、经批准的项目披露文件。下例变量指向项目描述、设计根目录和披露文件。所有路径仅绑定在服务启动参数中。建议在现场创建只供宿主使用的新目录，限制访问权限。移动安装目录或更新授权后请重新生成。

```sh
python3.9 -IB dft.pyz connect -p "$PROFILE" --root "$ROOT_DIR" \
  --disclosure "$DISCLOSURE" --out dft-host
```

可按实际情况增加 `--run-dir`、`--log`、`--delivery`。单独日志只用于定位，未绑定的材料不能证明通过。绑定 C27、X 传播或图样首错时，请使用已安装波形依赖的 Python 3.10 或 3.11 解释器。按对应诊断命令准备 `--case`、`--x-case` 或 `--pattern-case`，三者选一，补充匹配的网表、波形、参考和库。完整参数见 `connect --help`。

披露模板由 `owner init` 生成，初始 expires_at 为 0，不能直接启用。只读 MCP 使用 schema 1，project_id 绑定项目名，版本为正整数，到期时间为 UTC 秒。site.mcp 和 project.mcp 都应声明 recipient 为 stdio、purpose 为 query、model 为空串和获批的 fields。两端精确叶字段、接入允许清单与当前资料共同决定可用内容。配置中只出现可用的命令与路径，授权文件留在原位置。每次取数核对到期时间和完整文件摘要。原始错误行、任意脚本、凭据和原始日志不属于接入允许清单。推荐结果仍可能包含工程标识、阶段名和测量值，只能交给获准模型。未授权字段在返回中省略，不能解释为零或通过。

用 `flow build` 生成的审阅工程也可以作为 `-p` 输入。启动时将 `PROFILE` 指向审阅目录下的 `dft.project.json`，`ROOT_DIR` 指向该审阅目录。站点和项目均明确批准后，可用 `dft_plan.draft_only`、`dft_plan.stages.id`、`dft_plan.stages.needs` 以及 `dft_plan.stages.flow.status`、`dft_plan.stages.flow.missing`、`dft_plan.stages.flow.features` 和 `dft_plan.stages.flow.fault` 解释依赖与缺件。单阶段的对应前缀为 `dft_stage.stage.flow.`，并可单独授权 `dft_stage.order`。生成的严格连接不开放脚本和 TSDB 路径。模型可以建议补齐条件，写入新目录和作业绑定是本地 CLI 操作，参见 [流程搭建](FLOW.md)。

接入目录还会锁定外部项目描述、核级清单、运行元数据及诊断清单的文件摘要，服务查询时复核。更换这些文件后须重新生成接入目录。该校验不覆盖所有网表、日志和波形文件，运行目录与调试材料应使用同一版停止写入的只读副本。

若 `intent.target` 已指定，`dft_plan` 列出目标及其依赖，`dft_stage` 可查询其中任何阶段。查询范围外的阶段会返回错误，申请目标保持原值。`dft_review` 与工作台共同核验运行对当前工程的适用性。`run.full_flow.total` 是全部项目阶段的数量，不能用本次返回的记录数代替。指定对象无法确认时，`dft_recommend` 的 `basis` 为 `unresolved`，`next_check` 提示核对编号或路径。以上内容均受字段授权限制。

手动 `query` 与 `mcp` 调用 `dft_delivery` 也会核对项目范围。范围不符时拒绝。清单未声明项目范围且未指定运行时，最多返回待确认状态和条目标识。在绑定 `--run-dir` 的情况下，需要同一范围与同一设计版本的现场原生运行，历史归档不能用来补签。

宿主控制模型请求、用户聊天、上下文、工具、扩展、遥测和数据留存。MCP 字段限制只适用于此服务。它不能约束宿主直接读文件、自带终端或把提示词传给别处。请由站点限制模型出口和宿主权限。部署目录、配置和策略受信任是前提，使用独立账户与只读安装。本地工作台、模型意见、MCP 查询均不具有批准权。正式 EDA 作业走站点批准的原生监督路径。

[Codex MCP](https://developers.openai.com/codex/mcp/) 和 [Agent Skills](https://developers.openai.com/codex/skills/) 说明项目接入范围。[Pi MCP](https://docs.pi.dev/latest/mcp)、[技能](https://docs.pi.dev/latest/skills) 和 [模型配置](https://docs.pi.dev/latest/models-configuration) 说明对应的工具与 API 条件。
