## 在工程目录直接打开 Codex

安装后先运行 `dft setup codex --help` 检查版本。源码版请使用安装目录下 `dft` 的绝对路径，以免误用工程里的同名命令。接入一次后，切换工程只需要后两行。Codex 提供模型，无需在 Harness 中再设置模型地址或密钥。

```sh
dft setup codex --global
cd /path/to/your/design
codex
```

在 Codex 中输入 `/mcp`，检查 `dft` 的工具列表。输入 `$tessent-dft-assistant` 可以选中 Skill，也可以直接问「Tessent 报 C4 时钟负载违规，第一项检查和反证分别是什么？请注明知识卡片和版本范围。」建议核对回答是否引用了 `debug.drc.playbook`，并区分通用建议和工程证据。模型是否主动选用工具取决于宿主和模型。

| 范围 | 写入位置 | 适用情况 |
| --- | --- | --- |
| `dft setup codex --global` | `$CODEX_HOME/config.toml`，默认 `~/.codex/config.toml`，以及 `~/.agents/skills/tessent-dft-assistant/` | 个人常用。切换工程无需改动工程目录。 |
| `dft setup codex --project` | 当前目录的 `.codex/config.toml` 和 `.agents/skills/tessent-dft-assistant/` | 只在这个工程启用。已有同版个人 Skill 时复用它，工程内仅保存管理记录和 MCP 配置。 |

两种接入默认都只注册 `dft`，开放 `dft_capabilities` 和 `dft_lookup`。服务只查随包的已审阅卡片，不扫描所在目录，也不启用示例。对单片、2.5D 和 3D IC 均可直接问方法。工程授权与宿主自身的读文件、终端、联网权限要分别管理。接入不会创建 `AGENTS.md`，不会改动 Codex 信任记录。

### 让 Codex 查询已获批的工程证据

在工程根目录执行，`DISCLOSURE` 指向站点和项目均已批准的授权文件。需要核对某份日志时可以再加 `--log "$LOG"`。其他输入见 `dft setup codex --help` 和下文的[工程授权说明](#接入真实项目)。

```sh
dft setup codex --project -p ./dft.project.json --disclosure "$DISCLOSURE"
dft host
codex
```

检查配置后按站点要求处理信任提示。用 `/mcp` 分别核对两个服务。`dft` 提供通用知识，`dft_project` 仅开放当前授权与输入共同支持的工具。先问「本会话能核对哪些工程事实？缺少哪些材料？」如果服务列出了 `dft_recommend`，可以进一步询问「这个阶段失败后，最先查什么？引用证据编号。」模型不能根据当前目录名称推断项目已接入。

工程参数只能用于 `--project`。配置包含绝对路径和摘要，请保存在受控区域，不要提交到公共仓库。更换安装位置、工程描述或授权后，用原范围及完整参数重新接入。单独执行 `dft setup codex --project` 会将本工具管理的工程接入切回知识模式。配置变化后结束旧会话，再打开 Codex。移除配置不能撤销已运行的进程，撤销授权还需按站点流程处理原授权文件。

### 按工程生成 Flow

多设计共用一个工作区时，在工程根目录运行 `dft setup codex --project --flow --flow-root blocks/cpu`，将盘点限制在选定的子目录。路径必须是已存在的相对子目录，不能带 `..` 或经过符号链接。文件清单内部的路径以该子目录为基准。核对返回的 `flow_root`，在新会话的 `/mcp` 查看 `dft_flow`。此模式不启用 `--auto-check`，因为提示钩子要求工作目录与盘点目录一致。独立指定的审阅文件、方法卡和输出目录由各自的参数约束。此限制只适用于 Harness 的 Flow 服务，不会改变宿主自带的文件权限。

在允许模型接触设计信息的工程根目录，用可信安装的绝对路径运行 `dft`。只做盘点和预览时用 `dft setup codex --project --flow`。希望让 AI 在复核后生成脚本并准备单个作业时，明确给出两个尚不存在的目录。可先加 `--dry-run` 检查配置。

```sh
cd /path/to/your/design
dft setup codex --project --flow --flow-out .dft-review --flow-job .dft-job
dft host
codex
```

在新会话用 `/mcp` 查看 `dft_flow`。可以直接说「按当前工程和团队方法先搭 RTL DRC。列出顶层、库、时钟的来源和冲突，只追问影响本阶段的问题。先给我看 dofile，等我确认再写。」AI 可先查 `dft_lookup`，再依次使用以下工具。

| 接入参数 | 增加的工具 | 工程师看到的结果 |
| --- | --- | --- |
| `--flow` | `dft_flow_discover`、`dft_flow_plan` | 候选文件、模块与输入端口、时钟、来源行号、冲突、方法卡、阶段依赖、缺件和受限预览 |
| 再加 `--flow-window-checks` | `dft_flow_window` | 只对已提供的单窗口采样计算，不接收路径，不清除作业限制 |
| 再加 `--flow-out` | `dft_flow_build` | 按上次方案摘要重新核对后，将脚本与清单写入固定目录。目标已存在时不覆盖 |
| 再加 `--flow-job` | `dft_flow_prepare` | 复核单个目标的生成清单，复制经校验的输入与 dofile 到独立作业目录 |

`--flow` 是单独的授权范围。它会向宿主提供工程的相对路径、设计标识、信号、周期、脚本预览和选定的卡片内容，不受 `dft_project` 的逐字段披露单控制。站点只允许特定字段时请使用 `dft_project`，不要启用 `--flow`。模型不能通过这组工具指定新的工程根、输出位置或任意终端命令。作业目录含真实设计副本，须按原工程保护。将接入配置与所有输出排除在版本控制之外。

已有分层设计或多裸片定义时，增加 `--flow-spec /protected/design.json`。可重复添加 `--flow-card /protected/rtl-method.md`。接入时记录文件摘要。模型用 `unit` 选择一个有源定义，用 `stage` 选择最终目标。先检查 `preview_stage` 和 `preview_truncated`，完整脚本需在评审目录核对。跨会话继续准备时用同样的参数重做规划，已有目录与新计划完全一致才会返回 `existing_manifest_sha256`。变更工程或方法后用新目录重新规划。方法卡格式、输入限制与审批步骤见 [Flow 指南](FLOW.md#从已有-rtl-生成并运行单个目标)。

`dft_flow_plan` 用 `can_build` 表示可生成草稿，`preparation.missing` 单列准备作业的限制。`single_target` 要求指定目标，`stage_inputs` 表示阶段仍需复核，`job_directory` 要求一个已登记且未使用的私有新目录。跨设计或额外站点工具请按 Flow 指南独立交接。

对于 `tsdb_outputs`，先核对已经生成的复核目录。操作员在外部副本中逐项声明 TSDB 输出和消费者的读取清单，再用以下参数重新接入。若原命令使用 `--flow-spec`、`--flow-card` 或下文成对的站点审核参数，继续带上它们。模型无法自行指定绑定清单。服务会核对配置、需求、方法和绑定的变更，并在准备时重新验证脚本与设计输入。

```sh
dft setup codex --project --flow --flow-out .dft-review --flow-job .dft-job \
  --flow-bindings "$REVIEWED_BINDINGS"
```

#### 接入站点审核记录

先在 `/mcp` 查看可用工具。仅有离线知识服务时，`dft_capabilities` 返回 `scope=knowledge` 并说明未绑定工程。既有 `--flow` 配置省略下列参数时只按原方法盘点和规划，端口名和边沿提示都不能确认信号语义。没有模型、EDA 工具或许可时，可信操作员仍可在授权目录用本地 CLI 只读盘点、规划和复核已有材料。缺少工程授权时停在通用方法。

向站点审核人索取已审核的只读记录 `DFT_REVIEW`、经独立渠道确认的文件原始字节摘要 `DFT_REVIEW_SHA` 和适用的设计声明 `DFT_SPEC`。仅可信操作员可登记或更换这些材料。文件自述和自行计算的摘要无法授予权限。以下三个入口各自使用，均不启动 EDA。

```sh
# 只在当前工程登记 Codex 服务
dft setup codex --project --flow --flow-review "$DFT_REVIEW" --flow-review-sha256 "$DFT_REVIEW_SHA"

# 在其他宿主的受控配置中单独启动此 stdio 进程
dft flow serve --root "$PWD" --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"

# 在同一根目录本地规划
dft flow plan --discover --spec "$DFT_SPEC" --stage rtl.drc --format json \
  --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
```

要对照上述 CLI 结果，第一条加 `--flow-spec "$DFT_SPEC"`，第二条加 `--spec "$DFT_SPEC"`，可用 `--spec-sha256` 固定设计声明。`dft_flow_plan` 也指定 `stage=rtl.drc`。两端的工程根、源文件与顺序、定义、信号选择、方法卡、审阅记录和其他输入须完全一致。核对 `proposal_sha256`、规则修订、可见判定与阻断。在本地按组号查原始证据。需要输出目录时只由操作员按上文另行配置。

站点文件是严格的 UTF-8 JSON，至多 1 MiB。顶层含 `schema=1`、`subject`（`design`、`instance`、`version`、`topology`、`release`、`sources`）、`groups`（1 至 64 组）和 `observations`（最多 4096 条）。每组登记 `rule`、`revision`、`role`、`mode`、`domain`、`stage`、`protocol`、`window`、`view`、`source_kind`、`level`、`review`、`validation`、`action`、`candidates`、`complete`、`applies`。每条观察含 `id`、`group`、`candidate`、`field`、`value`、`origin`、`ref`。核对[字段取值与证据范围](FLOW.md#站点记录格式)后再登记。`reviewed` 只提示，`verified` 可计算，`required` 仅限制站点选定的动作。

`dft_flow_discover` 只盘点，`dft_flow_plan` 自动复核。先看 `expert.holds.build`、`expert.holds.prepare` 和 `preparation.missing`。`expert.pending` 中的调查动作只给出下一步。每条 `expert.findings` 回答一个命题。

| 状态 | 工程师下一步 |
| --- | --- |
| `conflict` | 保留矛盾双方，核对同一事件的协议和来源 |
| `refuted` | 回到本地核对反例，撤回被推翻的选择或假设 |
| `unknown` | 补齐适用范围、协议或端点观测 |
| `deferred` | 到指定阶段再查，届时仍缺材料按缺证处理 |
| `supported` | 继续查其余条件、真实连接和受影响阶段 |
| `not_applicable` | 保留不适用的范围，切换实例或模式后重新规划 |

盘点最多列出 256 个输入或双向端口。`input_ports_truncated` 为真时不能推荐唯一端口。宿主最多看到 32 条判定，`expert` 下的 `total`、`returned`、`truncated` 和 `incomplete_groups` 分别说明展示与输入覆盖，阻断项完整保留。`evidence_ref` 中的 `G0` 指第 0 组。`expert_coverage_gaps` 只列 `instances` 或 `signals` 类别。

绑定审核记录后，`signals_filtered`、`clocks_filtered`、`edge_inputs_filtered` 和 `evidence_filtered` 标记因端口披露范围而隐藏的信息。`stages_filtered` 标记隐藏的阶段，含实例名的判定和待办项会将 `stage` 置为 `null` 并标记 `stage_filtered`。若 `preview_filtered` 为真，须在受控目录复核完整脚本。审核文件从盘点和可选输入中排除，不能兼作设计输入。

宿主工具不接收或返回审核文件路径。`expert` 视图不返回原始观察、内部候选名和私有引用。启动配置本身含路径与摘要，须限制宿主账号的文件和终端权限。`dft_project`、`dft_flow`、`dft_runner` 分别授权，不能互相扩大范围。

重连时重新提供所有原参数并再次规划。旧目录只有与重新生成的清单完全一致才可继续。删除或替换站点文件会使现有会话失效，即使换成同内容的新文件也要重连。撤回时停止旧进程，撤销站点授权并移除登记。Codex 可用 `dft setup codex --project --remove`，其他宿主移除对应 stdio 配置。保留历史材料。需要回退时用仍获批准的修订和新目录重做方案，禁止省略参数复用原草稿。更改方案须重新冻结并独立审批，原违规与时钟、移位、捕获和相关下游均需[复验](FLOW.md#离线复核两次-rtl-drc)。

#### 准备前的必需审核

操作员可给本次工程登记增加独立于审核文件的最低要求。以下命令只预览设置，应用时去掉 `--dry-run`，同时带上该工程需要保留的其他接入参数。

```sh
dft setup codex --project --flow --dry-run \
  --flow-spec "$DFT_SPEC" --flow-review "$DFT_REVIEW" --flow-review-sha256 "$DFT_REVIEW_SHA" \
  --flow-require-review scan_en=SIG-03 --flow-out .review --flow-job .job
```

每个角色和规则组合写一次，例如再加 `--flow-require-review reset=SIG-06`。只接受设计支持的信号角色和可计算规则 SIG-01、02、03、04、06、07。直接用 CLI 时，给 `flow plan --discover`、`flow build --discover`、`flow bind` 和 `flow prepare` 传相同的 `--require-review scan_en=SIG-03`。预检与 stdio 服务也接受 `--require-review`。这些参数由操作员指定，模型没有改写选项。重装时需保留所有要求。

- 同一设计定义及目标阶段依赖范围内，至少要有一个适用组。每个相关适用组都需要是 `required`，候选范围完整，所选端口可见且判定为 `supported`。仍有未覆盖实例时也不能准备。
- 未绑定审核记录、仅建议、反例、缺测、冲突、阶段未到期或只证明另一个候选都不能满足要求。规划结果的 `review_policy.missing` 列出缺项。可先看草稿。已有的生成限制仍优先生效。
- 方案摘要包含策略，生成时要指定 `--proposal-sha256`。绑定和准备核对原目标、清单摘要及审核材料并重新计算。省略或变更策略需要重新规划。未启用该选项时仍按原策略复核。待审副本不含运行或签核授权。

#### 采样窗口与只读卡片

在一份记录中只放同一个对象、同一模式和同一比较窗口的对齐采样。以下命令创建临时合成样本，直接用本地 CLI 复核，无需模型、EDA 许可证或 Node。

```sh
demo=$(mktemp -d)
printf '%s\n' '{"kind":"x","unit":"ns","complete":true,"rows":[[0.212,"AND",0,1],[0.216,"OR","?",1],[0.243,"OR",1,1]]}' > "$demo/x.json"
dft flow window --record "$demo/x.json"
dft flow window --record "$demo/x.json" --format openui > "$demo/x.openui"
```

这组数据在 212 ps 和 243 ps 对源的两次替换输出相同，216 ps 缺少支路值。应返回 `unknown`、`at_ps=216`、`sample_branch`。保留原始位置，不能据此确认根因。

| 字段 | X 敏感性 | Scan 输入选择 |
|---|---|---|
| 类型 | `"kind":"x"`，源在检查点为 X | `"kind":"scan"`，检查沿上可区分且 Q 符合所选源 |
| 定位 | `unit` 为 `ns` 或 `ps`，时刻严格递增，可精确换算为整数 ps | `edge` 为 `r` 或 `f`，原始行从 1 起数，包含非有效沿 |
| 每行 | `[时刻,门,支路,比较使能]`，门为 AND、OR、XOR 或 MUX。使能为 0、1 或 `"?"` | 五字符字符串，依次为沿、SE、SI、D、沿后 Q。SE=1 取 SI，SE=0 取 D |
| 数据 | 支路为整数 0、1 或字符串 `"?"`、`"X"`、`"Z"`。MUX 的源是选择脚，字符串 `"10"` 表示 D0=1、D1=0，单值表示两路同值 | 沿后四位用 `0/1/X/Z/?`。缺测用 `?`。同值 SI、D 不能证明选择。已知选中输入的 X/Z 或 Q 错配按异常处理 |
| 判断 | 至少有一个已启用且输出确定不同的点才能支持敏感性。关闭比较的点不计 | 首个明确异常优先于更早的缺证，`first_gap_row` 单独保留早期缺口 |

两类都必须声明 `complete` 布尔值，覆盖未确认时写 `false`。无有效观察时返回未知。窗口未覆盖完整时，不能断言全程无敏感点或 Scan 全部正确。样本示例 `{"kind":"scan","edge":"r","complete":true,"rows":["f0010","r1010","r0100","r1101","r0010"]}` 的首错在原始第 5 行，选中 D。单个本地文件最多 4 MiB、65,536 行。

要让宿主按需调用，给 `setup codex --project --flow` 增加 `--flow-window-checks`，或给 `flow serve` 增加 `--window-checks`。工具 `dft_flow_window` 的唯一参数 `record` 是不超过 600 字符的 JSON 字符串。只传允许宿主处理的已有采样。不能为凑长度截断后宣称完整。工具只做计算，`evidence=caller_supplied` 不证明样本来自登记工程。不能替代真实波形追踪、原生 DRC、强制审核或执行授权。

`flow window`、`flow assist --question` 和 `flow investigate` 均可用 `--format openui` 输出 OpenUI Lang 文本，供支持内置组件的本地渲染器使用。终端默认仍输出 JSON。卡片只显示程序算出的摘要和建议，不包含操作按钮、自动执行、模型推理或网络调用。卡片可能含已授权端口名和状态，仅在许可范围内保存或渲染。

#### 提问时自动核对

在已获准向宿主提供工程信息的根目录，给 `dft setup codex --project --flow` 加上 `--auto-check`，工程师就能用自然语言问「当前工程 rtl.drc 的 scan_en 选对了吗，能准备作业吗？」。提问钩子会在模型回答前调用本地只读规划，和 MCP 使用同一个检查器。即使模型没调用 MCP，也能得到独立生成的结论。

```sh
# 先预览。首次接入没有站点材料时可以省略下面三项文件和摘要参数。
dft setup codex --project --flow --auto-check --dry-run \
  --flow-spec "$DFT_SPEC" --flow-review "$DFT_REVIEW" --flow-review-sha256 "$DFT_REVIEW_SHA"

# 只在选定工程登记，不改变用户的全局设置
dft setup codex --project --flow --auto-check \
  --flow-spec "$DFT_SPEC" --flow-review "$DFT_REVIEW" --flow-review-sha256 "$DFT_REVIEW_SHA"
dft host
codex
```

根据 [Codex 的 hooks 说明](https://developers.openai.com/codex/hooks/)，在受信任的工程里打开新会话，用 `/hooks` 检查项目级 `UserPromptSubmit` 的程序、目录和登记参数，确认后再信任。命令变化时重新审阅。`/mcp` 列出服务。`dft host` 只说明本地登记情况。仅安装知识服务不会启用提问检查。重新安装时带上需要保留的所有接入参数，省略 `--auto-check` 可关闭提问检查。`dft setup codex --project --remove` 移除整套受管接入。

**本轮读取意图**　自动预检只接受明确指向已登记工程的简短核对请求。如「检查当前工程的 scan_en 映射」或「本工程 SE 脚的移位协议对得上吗」。只问方法、拒绝读取、另指工程或实例、混合了未知限定词、指定的阶段与登记不符时，钩子不启动工程预检。未知表述也可能漏掉正常请求，可以改用短问句或直接在获准目录执行本地规划。提问不能切换登记的设计、版本、实例或模式。已登记的设计声明和站点记录仍要通过原有的摘要与范围核验。

这条边界只控制提问钩子和 `flow assist --question`。已授权的独立 MCP 服务启动时会验证登记材料。宿主也可以自行调用工具或读取文件。需要严格隔离时，只接入知识服务并限制宿主对工程目录的访问。核验失败应先复查登记摘要、版本和输入，不能据此推断尚未接入。

**核对范围**　默认固定 `rtl.drc`。例如针对已登记的有源子设计，加 `--auto-unit die_a --auto-stage die_a.rtl.drc`。操作员选择该范围，问题中的参数或路径不会改变它。从其他目录发起的钩子请求不会读取工程。只在读工程和向宿主提供摘要均获准时启用。

| 提问或状态 | 会发生什么 |
|---|---|
| 指定当前工程的扫描使能、测试时钟或 RTL DRC 规划 | 按登记的输入重新盘点与核验。给宿主和模型一份包含当前选择、唯一推荐、阻断和准备缺件的摘要。 |
| 未登记规则 | 提示未绑定，列出待确认的规划字段。信号名不能证明功能。 |
| 文件摘要不符、实例范围不符或无法规划 | 提示核验失败，不返回旧推荐。核对原件后重新接入。 |
| 询问原理、OCC 脉冲、EDT 通道、MBIST 读回、IJTAG 访问或 Scan 断链 | 提供条件式检查顺序、需要的证据和可推翻推断的情形。工程失败或修复仍需独立记录。 |
| 无关请求 | 不附加上下文。 |

匹配基于有限的中英文词组，可能漏掉代称或误判语义。自动核对事件上限为 256 KiB。宿主可能因超时、禁用或信任策略跳过钩子。缺少摘要时请调用 `dft_flow_plan` 或运行下方本地命令。钩子不检查最终回答的所有自然语言内容。以程序的选择、限制和缺件为准。生成或准备时仍需单独登记目标目录，在实际操作前重新核对材料和强制项。

```sh
dft flow assist --root "$PWD" --question '当前工程的 scan_en 选对了吗？' \
  --spec "$DFT_SPEC" --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
```

`assist` 只做本地问答预检。`--out` 和 `--job-out` 与接入参数对应，仅用于检查目录状态。它不创建草稿、作业或日志，不改写 RTL，不发送模型请求。钩子从标准输入读取事件，不记录原始问题，也不读取历史对话。问题文本不会进入钩子的 shell 参数。宿主自身的模型请求、历史记录和日志需要另行管控。摘要可能包含可见端口名、阶段、阻断规则和数字位置。只在站点允许提供这些字段时使用。钩子不向模型返回原始位串、私有事件名或完整脚本。

**Claude Code 与 Pi**　从相同输入生成接入片段，输出到终端供审阅。以下命令不会改动现有配置。可按需补充相同的 `--unit`、`--stage`、`--method-card`、`--out`、`--job-out` 和 `--bindings`。这些钩子独立于已有 stdio 登记。

```sh
dft flow assist --root "$PWD" --emit-hook claude --spec "$DFT_SPEC" \
  --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
dft flow assist --root "$PWD" --emit-hook pi --spec "$DFT_SPEC" \
  --expert-review "$DFT_REVIEW" --expert-sha256 "$DFT_REVIEW_SHA"
```

在 Claude Code 中把审阅过的 [UserPromptSubmit 条目](https://code.claude.com/docs/en/hooks#userpromptsubmit) 合并到 `.claude/settings.local.json`，保留其他条目。Pi 的输出可保存为新的 `.pi/extensions/dft-check.ts`，通过 [before_agent_start](https://github.com/badlogic/pi-mono/blob/main/packages/coding-agent/docs/extensions.md#before_agent_start) 提供同一摘要。重新加载会话后在授权根目录验证。配置含本地路径和摘要，不要提交。撤回时删除本次新增的条目或扩展，并重启会话。

#### 从已审核的计划运行 Tessent

由操作员在独立受控环境中完成 `dft flow freeze`、站点配置和审批。只把已核对的计划与摘要交给独立的 `dft_runner` 服务。仅在能隔离操作员权限的环境中接入。模型如能以该账号读写控制文件或使用任意 shell，就不能用该账号直接启动 Agent。

```sh
dft setup codex --project --runner-plan "$PLAN" --runner-sha256 "$PLAN_SHA256"
```

在独立执行会话中先让 AI 调用 `dft_flow_job`，核对运行编号、目标、有序阶段和计划摘要。`SITE`、`GRANT`、`EXPIRED`、`PLAN` 等状态会给出下一步。`READY` 只表示预检允许尝试启动。确认本次允许消耗计算和许可后，明确指示 AI 调用 `dft_flow_run`。监督器会再次验证实际计划、输入和审批。让 AI 用 `dft_flow_result` 轮询并复核本次证据。`verified=true` 表示复核记录一致，失败的作业也可能满足此条件。按 `state` 区分 `PASS`、`FAIL`、`RUNNING`、`INCOMPLETE` 和 `BLOCKED`。保留原始日志，用返回的规则、行号、版本和摘要定位。缺少条件时禁止绕过监督器。

Claude Code、Pi 或内网 MCP 客户端可在受控配置中将以下命令分别登记为 stdio 服务。使用受信绝对路径，将命令与各参数分开传递，替换变量为实际值。授权范围、输出与执行账号按上文分别设置。

```sh
dft flow serve --root "$ROOT_DIR" --out "$REVIEW" --job-out "$JOB"
dft flow runner --plan "$PLAN" --plan-sha256 "$PLAN_SHA256"
```

只读盘点时去掉 `--out` 与 `--job-out`。固定需求与方法卡时使用 `--spec`、`--spec-sha256` 和成对的 `--method-card`、`--method-sha256`。已有评审目录需额外 TSDB 输出时指定 `--bindings` 与 `--bindings-sha256`。重新运行 `setup codex` 会按本次全部参数更新受管配置。需要保留其他已授权服务时，同时带上其原参数。

### 检查、迁移和移除

```sh
dft host
dft setup codex --project --dry-run
dft setup codex --project --remove
```

- `dft host` 只检查本地配置和随包知识，不会启动 MCP、模型或 EDA。`codex mcp list` 查看客户端配置，实际可用性以新会话中的 `/mcp` 和工具调用结果为准。
- `--dry-run` 预览本次命令将写入的服务和位置。移除时只带范围及 `--remove`，也可先加 `--dry-run`。全局移除使用 `dft setup codex --global --remove`。复用过个人 Skill 的工程如需独立保留它，移除后重跑本工程原接入命令。
- 同一范围内已有手写 `dft`、`dft_project`、`dft_flow`、`dft_runner`、同名 Skill，或受管内容被编辑时，先核对原文件。工具不会接管手写服务。Python 3.9 和 3.10 对复杂 TOML 采用保守检查，必要时可用 Python 3.11+ 运行接入命令。
- 工程配置是否生效与 Codex 版本、工程根目录、信任和组织策略有关。若已有全局同名服务，尤其是手写启动器或合成案例，核对本次 `/mcp` 列表和服务返回的范围后再使用证据。移除工程配置后，原全局服务可能重新生效。
- 开发者可在源码根目录执行 `make test-codex`，用临时配置和真实 Codex CLI 检查 Skill、离线查询、工程字段过滤，以及自造 RTL 的盘点、规划、生成和准备。该测试不会验证你的实际工程或模型是否自动选用工具。

## 用单独目录验证 Codex、Claude Code 或 Pi

以下可选步骤适用于 `dft connect`。先检查配置、执行文件与参数，再按站点要求信任接入目录并重新打开客户端。配置生成器不会写入任何信任记录。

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

检查 `dft host` 输出中的配置来源。合成案例只用于连通性测试。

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

下列命令为沿用 `connect` 的宿主生成独立目录。Codex 直接接入可以使用上文的 `setup codex --project`，其 `dft_project` 共用同一套输入校验和字段限制。下例变量指向项目描述、设计根目录和已批准的披露文件。建议在现场限制接入目录的访问权限。移动安装目录或更新授权后请重新生成。

```sh
python3.9 -IB dft.pyz connect -p "$PROFILE" --root "$ROOT_DIR" \
  --disclosure "$DISCLOSURE" --out dft-host
```

可按实际情况增加 `--run-dir`、`--log`、`--delivery`。单独日志只用于定位，未绑定的材料不能证明通过。绑定波形时，请使用已安装波形依赖的 Python 3.10 或 3.11 解释器。根据任务选用 `--case`、`--x-case`、`--pattern-case` 或 `--wave-case` 中的一项，补充匹配的网表、波形、参考和库。完整参数见 `connect --help`。

要让模型主动核对已绑定的 X 比较窗口或 Scan 移位段，先在授权的本机通过 [波形调查与复验](integrations/wave-mcp/REVIEW.md) 核对清单，再给项目连接加上 `--wave-case`、`--wave`、`--netlist` 以及可选的 `--recheck`。站点和项目需共同批准 `dft_wave_review` 的具体字段。该工具只返回启动时生成的受限快照，不能接收路径或代为运行仿真。更换证据后重新绑定并重启服务。默认知识服务和仅启用 `--flow-window-checks` 的连接都不会读取波形。

披露模板由 `owner init` 生成，初始 expires_at 为 0，不能直接启用。只读 MCP 使用 schema 1，project_id 绑定项目名，版本为正整数，到期时间为 UTC 秒。site.mcp 和 project.mcp 都应声明 recipient 为 stdio、purpose 为 query、model 为空串和获批的 fields。两端精确叶字段、接入允许清单与当前资料共同决定可用内容。配置中只出现可用的命令与路径，授权文件留在原位置。每次取数核对到期时间和完整文件摘要。原始错误行、任意脚本、凭据和原始日志不属于接入允许清单。推荐结果仍可能包含工程标识、阶段名和测量值，只能交给获准模型。未授权字段在返回中省略，不能解释为零或通过。

用 `flow build` 生成的审阅工程也可以作为 `-p` 输入。启动时将 `PROFILE` 指向审阅目录下的 `dft.project.json`，`ROOT_DIR` 指向该审阅目录。站点和项目均明确批准后，可用 `dft_plan.draft_only`、`dft_plan.stages.id`、`dft_plan.stages.needs` 以及 `dft_plan.stages.flow.status`、`dft_plan.stages.flow.missing`、`dft_plan.stages.flow.features` 和 `dft_plan.stages.flow.fault` 解释依赖与缺件。单阶段的对应前缀为 `dft_stage.stage.flow.`，并可单独授权 `dft_stage.order`。生成的严格连接不开放脚本和 TSDB 路径。模型可以建议补齐条件，写入新目录和作业绑定是本地 CLI 操作，参见 [流程搭建](FLOW.md)。

接入目录还会锁定外部项目描述、核级清单、运行元数据及诊断清单的文件摘要，服务查询时复核。更换这些文件后须重新生成接入目录。该校验不覆盖所有网表、日志和波形文件，运行目录与调试材料应使用同一版停止写入的只读副本。

若 `intent.target` 已指定，`dft_plan` 列出目标及其依赖，`dft_stage` 可查询其中任何阶段。查询范围外的阶段会返回错误，申请目标保持原值。`dft_review` 与工作台共同核验运行对当前工程的适用性。`run.full_flow.total` 是全部项目阶段的数量，不能用本次返回的记录数代替。指定对象无法确认时，`dft_recommend` 的 `basis` 为 `unresolved`，`next_check` 提示核对编号或路径。以上内容均受字段授权限制。

手动 `query` 与 `mcp` 调用 `dft_delivery` 也会核对项目范围。范围不符时拒绝。清单未声明项目范围且未指定运行时，最多返回待确认状态和条目标识。在绑定 `--run-dir` 的情况下，需要同一范围与同一设计版本的现场原生运行，历史归档不能用来补签。

宿主控制模型请求、用户聊天、上下文、工具、扩展、遥测和数据留存。MCP 字段限制只适用于此服务。它不能约束宿主直接读文件、自带终端或把提示词传给别处。请由站点限制模型出口和宿主权限。部署目录、配置和策略受信任是前提，使用独立账户与只读安装。本地工作台、模型意见、MCP 查询均不具有批准权。正式 EDA 作业走站点批准的原生监督路径。

[Codex MCP](https://developers.openai.com/codex/mcp/) 和 [Agent Skills](https://developers.openai.com/codex/skills/) 说明项目接入范围。[Pi MCP](https://docs.pi.dev/latest/mcp)、[技能](https://docs.pi.dev/latest/skills) 和 [模型配置](https://docs.pi.dev/latest/models-configuration) 说明对应的工具与 API 条件。
