# 核级 DFT 交付与上层接收

从一个具体目标开始。遇到普通问题直接使用工作台、`recommend` 或只读 Agent。重大技术决定可选择额外复核。所有入口都以工程证据为依据，不收集个人水平或给工程师打分。

## 一次离线演练

以下命令在解压后的发行目录运行。预留新的输出路径。

```sh
python3.9 -IB dft.pyz owner demo --format text
python3.9 -IB dft.pyz owner budget --plan examples/owner/budget.json
python3.9 -IB dft.pyz owner review --bundle examples/owner/rehearsal.json --format text
python3.9 -IB dft.pyz owner init -p examples/tam.json --out tam-review
./dft -p examples/tam.json --bundle tam-review/bundle.json
```

- 演练共 11 项。它核对覆盖率口径、比较范围、C27、原生回执、测试预算、局部授权、分次采集、重试、例外、ECO 和紧急排障。所有结果只用于检查软件。
- 两种故障模型都有可核验的演练记录。`REVIEW` 表示核级可复核。同时检查 `top.pending`，实例 inst1 在 wafer 构型上仍缺接收证据。
- TAM 例子的 p2 预期为 2，观察到 1。请先看 `scope.json` 和界面中的访问条件。另一实例即使可达也不能替代它。

## 按任务选择入口

| 手里有什么 | 先做什么 | 能解决的判断 |
|---|---|---|
| 报错或一个问题 | `recommend "C27 有毛刺吗" --log "$LOG" --format text` | 选检查方法、依据与反证 |
| 选型或预算 | `owner budget --plan "$BUDGET"` | 比较时间、引脚、通道、功耗、面积与评审缺口 |
| 一次运行的原目录 | `owner brief --run-dir "$RUN_DIR"` | 重新提取可核对的测量值、加载方式和未完成项 |
| 设计快照和交付范围 | `owner init` 后检查清单 | 固定输入、责任方、版本及接收目标 |
| 持续产生的原生记录 | `owner collect` 后 `owner review` | 保留原始失败和每次尝试，重核依赖和材料 |
| 两版基线 | `owner impact --before "$BEFORE" --after "$AFTER"` | 查看需复验的下游与接收范围 |
| 两份技术意见 | `owner decision compare` | 对照冲突证据、不可见证据与最小复验 |

表中子命令前加 `python3.9 -IB dft.pyz`。项目内已有 Codex 或 Pi 时按 [宿主配置](HOSTS.md) 接入同一套只读建议。

## 固定工程范围

```sh
python3.9 -IB dft.pyz owner init -p "$PROFILE" --root "$ROOT_DIR" \
  --block "$DESIGN" --snapshot "$REVISION" --out "$REVIEW_DIR"
python3.9 -IB dft.pyz owner review --bundle "$REVIEW_DIR/bundle.json" --format text
```

`--block` 选择设计定义及所需前置阶段，可省略以纳入整个计划。`scope.json` 同时保留项目全部阶段、本次选取范围和原有阻断。不要用局部成功清除其他实例的缺件。`--snapshot` 应与正式运行的设计版本一致。没有项目输入时生成的工作单属于演练。

| 输出 | 使用方式 |
|---|---|
| checklist.md | 逐项检查架构、Scan、EDT、OCC、MBIST、访问、ATPG、调试、时序和交接 |
| bundle.json | 草稿含 baseline 和 records。核实版本、审批角色、输入摘要、依赖、适用范围和门槛 |
| scope.json | 对照设计的完整目标、选择结果、缺失资料和计划阻断 |
| budget.json | 由现场提供上限、真实排程、来源及布线和覆盖评审状态 |
| disclosure.json | 到期时间为 0，初始不可用。模型披露与 MCP 字段授权独立 |
| opinion.json 与 resolution.json | 可选的独立技术意见和差异处置模板 |

`owner init` 会为各阶段记录可验证的脚本和显式 `reads` 中的外部文件摘要。上游产物沿依赖关系识别，目录中的同名旧文件不构成来源证明。缺失材料见 `scope.json` 的 `missing_inputs`。Tcl 动态打开但项目没有声明的文件无法自动识别，需按实际流程补齐。混合装配以项目目标的构型标识核对接收方，`TBD` 需要现场确认。

在采集首条材料前，按实际构型补全 `baseline.targets` 的 instance、configuration、path、receiver，替换占位值，核对 requirements 上的 owner 和 criteria。每个适用的条目都应有证据。只有明确标注 `applicable=false` 且附理由的条目能排除。设计变更时创建新基线，保留旧资料。

## 预算按时间段计算

区分初始化、移位、捕获、最后卸载、模式切换与重复次数。先按实际排程合并并发部分，同时工作的功耗采用同一时段实际峰值。每一段时间为 `cycles × repeat × 10^9 / hz + overhead_ns`。固定开销每段加一次。总时间使用精确分数求和，最后向上取整到 ns。未知项填 null，不能填 0 代替缺件。

示例 A 使用 200 组、每组 400 个周期。示例 B 每组缩到 220 个周期，图样却增加到 400 组。同为 20 MHz，加入开销后分别是 4.20 ms 和 4.51 ms，后者超过示例上限 4.50 ms。`known_time_ns` 是已知下界。已知超限优先返回 `OVER_LIMIT`，其他资料不完整返回 `NEED_EVIDENCE`。`WITHIN_LIMITS` 只表示输入数据符合声明条件。没有在这里求解布线、动态功耗或自动排程。

## 采集、复核和接收

在获准环境按 [操作指南](QUICKSTART.md) 运行。`owner collect` 只读原生发布。工作单所在目录须与该批次的 `runs/` 同级，即 `REVIEW_DIR/runs/RUN_ID/`。使用站点允许的、保留原目录布局的证据副本，禁止拼装来自不同运行的单个文件。

```sh
python3.9 -IB dft.pyz owner brief --run-dir "$REVIEW_DIR/runs/$RUN_ID"
python3.9 -IB dft.pyz owner collect --bundle "$REVIEW_DIR/bundle.json" \
  --run-dir "$REVIEW_DIR/runs/$RUN_ID" --out "$REVIEW_DIR/bundle-v2.json"
python3.9 -IB dft.pyz owner review --bundle "$REVIEW_DIR/bundle-v2.json"
python3.9 -IB dft.pyz owner impact --before "$REVIEW_DIR/bundle.json" \
  --after "$REVIEW_DIR/bundle-v2.json"
```

采集要求现场草稿、原生计划、发布记录、设计版本和匹配的阶段指纹。可以逐次向新文件添加真实尝试。下游记录须匹配其实际消费的上游清单。新材料让旧签核建议与接收回执失效，必须重新核对。文档条目使用有责任方、结论、理由、本地相对路径、文件摘要与独立复核人的记录。旧失败要有明确的原因、替代尝试和下游复验处置。

`owner impact` 会在同一时刻评估两份清单，分别从清单所在目录读取证据。即使基线摘要相同，新增成功重跑、替换上游记录、修改例外与关闭记录也会改变交付材料。按 `recheck` 顺序复验，查看 `reasons` 和 `unverified`。`review_reuse` 中的条目仍需评审。`renew_receipts` 为真时，请让接收方针对新的 `after_delivery_sha256` 重新核实。不应把旧回执复制到新清单。

新旧版本对同一批材料的核验结果可能不同，尤其是覆盖率实测范围与输入版本。升级后应重新读取已有证据并核对交付摘要。保留原始材料，审批与接收回执只对其原摘要有效。

核对每次运行的设计定义、实例、路径、模式、构型和输入摘要。要求中已指定的字段必须能从冻结计划验证。旧计划缺少对应字段时保留缺件。每次历史尝试保留自己的上游记录，最近的下游尝试还要对上最新有效上游。`recorded_status` 表示发布时记录，`raw_status` 表示本次重读判断。丢失日志不能抹去原失败。Questa 只统计本次冻结计划列出的独立 transcript，逐份核对完成状态、错误与比较摘要。

不同故障模型单独核对 test_coverage 与 fault_coverage，分别说明 total 和 relevant。ATPG effectiveness 不作覆盖率替代。比较链序、图样数、误比较计数、退出码和实测范围。例外仅适用于基线明列的可豁免覆盖率指标，必须绑定当次尝试、复核意见、风险、失效条件和到期时间。不能豁免退出证据缺失或把失败日志改成通过。

| core.state | 工程含义 |
|---|---|
| UNCONFIRMED | 基线或现场凭据未确认，只列已知结果 |
| HOLD | 存在失败或前置阻断，先处理对应条目 |
| NEED_EVIDENCE | 证据不足，不能提请交付 |
| REVIEW | 材料齐备，可由授权人复核 |
| RECOMMEND_SUBMIT / RECOMMEND_WITH_EXCEPTION | 具备提交流程的建议，实际签核仍由现场决定 |

单独查看 `top.accepted`、`top.pending` 和 `top.unexpected`。每个目标应有匹配的接收人、设计实例、构型、路径、基线与交付摘要。读入与重放提供独立原件及摘要。不可用一份重放结果抵多个目标。没有接收对象时程序也不会宣称顶层通过。

## 可选的高风险技术复核

普通排障直接查建议。涉及重大变更时，按现场流程选择人工独立复核，或让两个技术视角在隔离上下文中使用同一份固定事实。下例只演示建立问题和请求即时建议。

```sh
umask 077
python3.9 -IB dft.pyz owner decision prepare \
  --bundle examples/owner/rehearsal.json > example-case.json
python3.9 -IB dft.pyz owner decision start --case example-case.json --session decision.jsonl
python3.9 -IB dft.pyz owner decision urgent --session decision.jsonl
```

`urgent` 可随时用于尚未裁决的会话。已获得提示的判断不能再作为两份互相隔离的意见之一。若选择独立复核，另用新的受控问题、独立上下文和新会话，按以下次序处理。

1. `prepare` 提取必要事实。逐条审查 `evidence` 的 critical、model 和 text。不可披露的证据设为模型不可见，缺关键证据时按人工流程处理。申请特定例外时加 `--waiver REQUIREMENT_ID`。
2. `start` 固定问题。`first --session FILE --answer OPINION.json` 保存一份技术意见。`views` 以证据号为键，值用 support、oppose 或 unknown。recommendation 取 HOLD、MORE_EVIDENCE 或 PROCEED，并说明理由、反例、下一步和改变意见的条件。
3. 在授权环境用 `agent --session FILE --disclosure FILE` 预览将披露的事实。配置和完整请求经核对后，只有显式给出 `--send --preview-sha256 DIGEST` 才会调用独立的 API。此处使用受批准的 DFT_API_URL、DFT_API_MODEL 和 DFT_API_KEY。该调用与宿主的对话通道相互独立。`agent --answer FILE` 仅供离线回放。
4. `compare --session FILE` 检查冲突、不可见项和未核实项。完成复验后由授权人用 `resolve --session FILE --answer RESOLUTION.json` 记录处置。报告必须包含所有事实编号、作出决定的人、复验动作、观察和剩余风险。复核结果本身不授予执行或流片签核权。

会话文件由本机账户私有保存，追加记录之间有摘要关联。该机制可发现不一致，无法认证共享账号背后的身份或防止文件所有者整体重写。不要将它当作第三方签名。

## 现场可信边界

- `origin=exercise` 和合成数据仅供演练。不能通过修改 origin 把演练记录升级成现场证据。工作台和导出单均只读展示。它们不参加现场签核。
- `origin=field` 需要与配套安装一致、由受保护环境独立维护的 `owner-review.json`。发行包不提供任何现场授权。项目内自建同名文件没有效力。
- 安装侧 schema 1 登记表绑定 checker_sha256、engine_sha256 和 entries。每笔 entries 使用 `owner review` 输出的 bundle_sha256 作键，值逐项记录 project_id、kind 为 delivery、expires_at 和 reviewer。摘要基于排序的紧凑 UTF-8 JSON，对文件直接运行 sha256sum 得到的数字未必相同。站点必须独立审查整份记录和原始证据后再登记。记录过期、配对失效或项目包修改都会使其失效。
- 登记表与安装目录不可由组或其他用户写入。授权人身份、角色分离和审计仍由组织管理。没有受保护的安装和独立审批，就保持 `UNCONFIRMED`。
- 教程示例、历史归档和站点实跑分别记录。自有项目应以规范、工具版本和本次运行的同源证据为准。
