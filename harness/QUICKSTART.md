# DFT Harness 操作指南

## 在工程目录打开 Codex

已安装 CLI 时，运行一次 `dft setup codex --global`，以后在工程目录执行 `codex`。只接入当前工程时，在该目录使用 `dft setup codex --project`。进入新会话，用 `/mcp` 检查 `dft`，直接问「如何排查 C4？请引用知识卡片，指出缺少的工程证据」。

`dft host` 可查看本地配置。默认只查知识，不需示例、设计资料或单独的模型 API。允许查询工程材料时，按[宿主指南](HOSTS.md)显式绑定 `dft_project`。

接手已有 RTL 时，经授权在设计根目录运行 `dft setup codex --project --flow --flow-out .dft-review --flow-job .dft-job`，重开 Codex。可以直接说「根据当前文件清单和约束生成 rtl.drc，先确认缺件和脚本」。只要预览时省略两个输出选项。AI 可获得相对路径、设计元数据和生成命令。作业目录包含私有输入副本。工程盘点、方法卡、冻结和独立批准后的执行见 [Flow 指南](FLOW.md#从已有-rtl-生成并运行单个目标)。

## 第一次使用工作台

先在源码根目录或安装目录执行 `export PATH="$PWD:$PATH"`，再切换到设计目录运行 `dft`。下文的 `./dft` 表示部署目录中的启动文件，在自己的设计目录请用 `dft`。直接输入 `C4` 或 `规划 Flow`，回车提交。可用 `选文件`、`打开 路径` 和 `换日志` 切换材料。数字键只选择屏幕上最近列出的操作或候选文件。`/help` 看帮助，`/quit` 退出。

`./dft gui` 打开原生窗口，需要 Tk 和图形显示。`./dft workbench` 保留完整 TUI。`./dft --plain` 打印纯文本后退出。详见 [键位与案例](CONSOLE.md)。

普通问答只使用本地规则，不联网、不提交 EDA 作业。在原工具会话内查看电路或波形时，按 [EDA 定位](EDA.md) 登记，输入 `关联现场 登记号`。复核单的 `actual_observation` 和 `remaining_risk` 留给现场补充。

### 检查和检索离线知识

```sh
dft knowledge check
dft knowledge list
dft knowledge search "first miscompare"
```

知识卡片是经过审阅的通用方法和手册定位。遇到版本敏感命令、DRC/C4、波形 X、首个错配、ATPG/coverage、MBIST、IJTAG/SSN、多裸片、ECO 复验或交付签核问题时，接入的模型应先调用 `dft_lookup`。回答中要区分知识卡片、当前项目证据和模型推断。没有检索就不能声称看过本地知识。`knowledge_gap` 表示没有合适的本地卡片，不能用猜测补齐。

**核对已有索引时**，运行 `./dft -p review/dft.project.json --index run.json`。输入 `阶段`，复制本工程的阶段名。若清单包含 `sim.transition`，输入 `sim.transition 失败原因` 检查仿真。查 ATPG 时输入 `atpg.transition 覆盖率`，再输入 `relevant` 和 `看依据`。只有通过本地一致性检查的对应作业才提供分母和读数。遇到材料变化先 `刷新`，遇到现场失效先重新登记。详见 [连续追问](CONSOLE.md)。

## 从自己的 DFT 目标搭建流程

从可信安装目录运行 `export PATH="$PWD:$PATH"`。切换到设计目录，将 `TOP` 和 `BRIEF` 分别设为实际顶层与简短需求。下列命令预览架构并创建全新的审阅目录。

```sh
dft architect --top "$TOP" --input rtl -q "$BRIEF"
dft flow build --top "$TOP" --input rtl -q "$BRIEF" --out review-01
dft flow check review-01
dft -p review-01/dft.project.json
```

先看 `reports/architecture.md` 和首个缺件阶段。将 `config/design.json` 复制到目录外，补齐真实文件、时钟、模式和实例后用 `--spec` 重建。已有流程用 `dft flow plan -p "$PROFILE" --stage "$TARGET"` 核对依赖。本文后续的作业冻结步骤需要已审核的工程配置。草稿不能直接运行。按 [搭建与交接手册](FLOW.md) 完成 `flow bind` 后再复核。

## 先做一次只读定位

在可信安装目录设置 `export PATH="$PWD:$PATH"`，进入自己的工作目录。以下变量分别表示日志路径、顶层名和可选的已批准字段授权。用现有日志开局只需前两行。

```sh
dft --log "$LOG" -q '为什么失败？'
dft --log "$LOG" -q C4
dft --plain --log "$LOG" -q 'ATPG 覆盖率'
dft --log "$LOG" -q 'C27' --export review.json
dft ask '请列出已知证据、第一项检查和反证' --log "$LOG"
```

`-q` 和直接输入的问题都在本地匹配检查方法。完整工作台可用 `/` 输入问题。`ask` 不加 `--send` 只在本机打印请求预览。涉及真实工程的模型访问须按 [宿主说明](HOSTS.md) 配置。检查来源、行号、执行范围和缺件，再确认是否需要波形、网表或同次运行回执。独立日志不能证明流片条件已满足。

要规划项目时，可从自己的工程根目录新建描述草稿。已有描述时跳过 `init`。

```sh
dft init --top "$TOP"
dft -p dft.project.json --view design
dft plan -p dft.project.json
```

默认只声明顶层，输出 `missing` 和未授权状态。可在命令行补充 `--name`、`--version`、`--input`、`--manufacture`。`--out` 可以把描述存入工程之外的受控位置。按下文“查看真实输入和缺件”补齐目标与独立来源。演示数据只在显式选择时进入交互界面。`dft --example ssn --view wave --select clock` 可用于离线核对操作。

## 从项目生成独立视图

以下命令从部署目录运行，输出文件必须全新。`PROFILE` 设为自己的 JSON 描述文件，`ROOT_DIR` 指向设计根目录。前两条命令仅使用合成输入。

```sh
python3.9 -IB dft.pyz recommend "TAM 选错实例" -p examples/tam.json --format text
./dft -p examples/tam.json --view design --select top/FIR_2
./dft -p "$PROFILE" --root "$ROOT_DIR" --view stages
python3.9 -IB dft.pyz workbench -p "$PROFILE" --root "$ROOT_DIR" \
  --format json --out project.json
```

- `./dft`、`./dft gui`、`recommend` 和 `workbench` 支持 `--run-dir`、`--log` 和 `--bundle`。运行须来自同一工程。核级材料和运行一起使用时还要匹配原生范围与设计版本。单独日志仅作现象描述，不能改变通过结论。
- 直接问「FIR_1 的访问路径」「fir.transition 的覆盖率」「第 8 步」。先匹配原始 ID。数字阶段没有精确匹配时才尝试忽略前导零，并且必须唯一。指定阶段或实例不存在、匹配多个或路径不一致时，界面会提示核对范围。导出的复核单中 `scope_issue` 为 `not_found` 或 `ambiguous`，`evidence` 为空。`blockers` 保留项目级提醒，不能作为该对象的实测结果。
- 原生运行和旧归档都要核对项目、当前脚本和外部输入。摘要缺失或不一致时，受影响阶段及其下游的历史通过不计入当前版本。前后无关的阶段仍可分别核验。历史通过数见快照 `archive.passed`，原始记录可用 `verify` 或 `owner brief` 单独查看。
- `./dft --example ssn` 和 `./dft --example stack` 使用手工构造的阶段、故障数和仿真记录，仅供练习。检查自己的设计时改用 `-p` 和本地文件路径。
- 阶段名称相同，但测试对象、构型或故障模型与项目基线不同的运行须单独用 `verify` 查看。拓扑图只画已声明的关系。大规模装配可按 `f` 或使用侧栏筛选定位实例。
- `workbench --format json --out` 仍能导出离线核对快照。界面直接读取工程描述和受支持的报告。更新工程后按 `r` 或点刷新重新读取。
- 波形页可单独导入本机 `diagnose-pattern` 的 CANDIDATES、`trace-x` 的已知结果，以及 `debug` 的 C27 控制窗口 JSON。只有原始日志时不会推断波形。命令示例见 [图样首错](integrations/wave-mcp/PATTERN.md)、[X 传播](integrations/wave-mcp/XTRACE.md) 和 [DRC](integrations/wave-mcp/DEBUG.md)。导入外部文件不会改变项目快照中的证据。
- 快照、终端记录、复核单都可能包含工程标识和测量值。请在获准环境保存。客户工程和现场凭据均不需要写入发行目录。

## 为 Codex、Claude Code 或 Pi 创建独立接入目录

```sh
python3.9 -IB dft.pyz connect --example --out dft-lab
python3.9 -IB dft.pyz connect --out dft-host -p "$PROFILE" --root "$ROOT_DIR" \
  --disclosure "$DISCLOSURE"
```

第一条只绑定合成案例。第二条需要已批准的字段授权。请检查新目录中的 HOSTS.md、.agents/skills、.codex/config.toml 和 .pi/mcp.json，再按客户端与站点要求处理信任。生成器不改全局配置。真实 API 与项目接入见 [宿主说明](HOSTS.md)，预算、ECO 和交接见 [核级手册](OWNER.md)。

## 调试版本的只读扩展

首错明细见 `debug 日志` 的 pattern_debug。比较报告和时间单位完整时，使用 `diagnose-pattern 日志 --case 清单 --netlist 网表 --wave 失败波形 --reference 正常波形 --sdf 已核实的切片`。根据清单选择参考波形及延时文件。查 first、scan_cell、captures、hypotheses、timing、recheck。MCP 启动时提供 --log 和 --pattern-case，显式授权 dft_diagnose_mismatch，再无参数调用。结果保留 OPEN。独立查询使用 Python 3.10 或 3.11 的调试环境，示例在 integrations/wave-mcp/pattern。详见 PATTERN.md。

独立的 X 传播查询使用 `trace-x --case 清单 --netlist 网表 --wave 波形`。从目标首段 X 出发，按相应输入时刻和门延时回溯。查看 candidates、steps、masked 和 opened_by。证据编号仅在本次调查中有效。若 X 已存在于窗口起点，则扩大时间窗，不能将该时刻当作 X 的起因。给 MCP 预先绑定 `--x-case` 可提供无参数的 dft_trace_x 工具。详见调试包 XTRACE.md。

用 `python3.9 -IB dft.pyz debug stage.log` 读取本次日志与同名 .exit。含详细报告时，drc_findings 返回 C2 的不可达时钟、C3 的源端与报错端或 C27 的负载和上游驱动。按日志摘要和编号共同指定对象，编号只在该日志中有效。drc_truncated 为 true 或明细不完整时先取回报告。c27_comparison 只对同一设计范围下不同模式的完整对象集合做比较。

可选 `debug 日志 --case 清单 --netlist 网表 --library 库` 需要单独的 Python 3.10 或 3.11 和 pyslang 环境。加入 `--wave 波形` 时，按清单指定的寄存器和时间窗交叉复核，默认读 Wave MCP 与 Wellen。仅分析工程师准备的自包含输入。工具无法判断是否应豁免 DRC。当前工作台发行目录已包含这些功能，原试点发行包保留历史状态。

## 安装后先离线使用

在可信 Linux 主机上，把发行目录整体复制到独立、无链接的路径。请向发布人独立核对 SHA256SUMS 自身的摘要和版本来源，再验证内容。本地校验和无法认证发布者。安装目录及父目录只允许管理员或受信操作员修改，禁止组和其他用户写入。不要在工程目录、模型写区或共享账号下部署控制端。

```sh
INSTALL=/opt/dft/console
DFT_APP="$INSTALL/dft.pyz"
export DFT_APP
dft_cli() { python3.9 -I -B "$DFT_APP" "$@"; }
(cd "$INSTALL" && sha256sum -c SHA256SUMS)
dft_cli doctor
dft_cli guide
for project in flat tam chiplet hybrid; do
  dft_cli plan -p "$INSTALL/examples/$project.json"
done
```

示例均为合成数据，分别演示单芯片、双实例 TAM、2.5D 和复合装配。缺监督器时仍能离线规划、查询和 `verify 目录`。Python 3.9+ 只需标准库。实际运行还要求固定的 /usr/bin/python3.9、兼容的 Linux 架构和动态库、支持 openat2、close_range 和 renameat2 的内核及文件系统、/proc、可信本地持久卷和独占 UID。doctor 只检查静态配对、版本、可见程序及配置存在性，不启动工具，不验证许可证、站点授权或 ABI。配对归档内有监督器摘要，缺少 versions.json 或替换监督器会拒绝执行。执行前须核对 pair_compatible、worker_available 和实际环境。

仅构建机需要源码、Rust（本地验证用 1.88）、C 工具链及锁定的离线 Cargo 缓存。在目标平台同构机器上从源码根目录构建原生 release，禁止混入 debug 监督器。输出路径必须全新。

```sh
umask 077
cargo build --offline --locked --release --manifest-path supervisor/Cargo.toml
python3.9 -B harness/build.py --cli-only --engine supervisor/target/release/dft-supervisor --out "$PWD/dft-release"
(cd dft-release && sha256sum -c SHA256SUMS)
```

## 查看真实输入和缺件

假设自己的工程描述中有 `flat.insert` 阶段。在私有工作目录准备 `project.json`，按本地设计填写脚本和依赖，把下面的根目录和阶段名换成实际值。

```sh
FLAT=/path/to/your/design
dft_cli plan -p "$PWD/project.json" --root "$FLAT" --stage flat.insert
```

使用不含符号链接的绝对路径。每个工程独立使用一个受控工作目录、一个新 run_id 和对应策略。每步列出 id、needs、tool、script、reads、writes、outputs 和判据。reads 和 writes 都列工程根下的相对文件名，禁用通配、链接、回写输入、多生产者、跨尝试拼接和自由参数。上游交付也须声明为下游 reads。缺写清单时仅采用 outputs。脚本单独固定摘要。不要把脚本所在目录误当成工程根。

* 冻结时脚本与输入必须为非空、独立的普通文件。零字节标记文件不能作为输入。必需输出也必须非空。若工具依赖这类标记，先停在预览并请项目负责人审查交付方式，不要临时填充内容绕过核验。
* 冻结阶段的 context 保留设计与模式。DC 查原生完成标志和网表，Questa 查逐份仿真记录。只有 Tessent 或 dofile 默认核对设计命令。生成的逻辑、互连图样和重定向等阶段按目标核对模式与故障模型，综合、准备和仿真阶段不会继承这些日志要求。明确写在 checks 里的判据仍须满足。生成的 simulation 任务必须给出正数 sims，Questa 还要列出等量且不同的 transcripts，Tessent 或 dofile 也允许填 reported。
* Flat 插入阶段须核对实际设计名、DRC、脚本、仿真库和 ICL/TCD 文件。请按本地脚本入口选择 tessent 或 dofile。注释中的命令不能证明工具已完成检查。
* SSN 的综合阶段在 `reads` 中声明批准的库。为 stuck 和 transition 分别填写模式、故障模型、覆盖率分母、bench、向量及配置。仿真阶段逐项读取这些文件，按计划声明独立的 transcript。堆叠设计各阶段的仿真数量由项目方确认。试点复核所需的 `pilot_inputs` 见[验证指南](VALIDATION.md#试点要求)。
* 每个 TSDB 在 baseline.tsdb_roots 登记独立相对目录，不得嵌套。读取或交付时清点整棵树，逐文件声明。不得混合不同来源的库，也不能原地修改上游库。需要更新时先设计独立输出目录和相应受审脚本。未厘清产物清单或无法满足副本约束时停在预览。
* 新项目可仿照 examples 中 schema 2 的定义、实例、装配、路径和 intent。按规划生成的阶段 id 在 stages 补运行元数据。真实项目不接受合成内联观测。用 `"observations":{"schema":1,"declaration":"spec","source":"access","verify_instances":true,"configuration":"wafer"}` 关联 sources。登记项包含 schema 1、id、version、reviewed 为 true、ancestors（原始来源用空数组）。独立观测项另含相对 path 和原始文件 sha256，文件结构为 `{"schema":1,"paths":{"direct":{"instance":"logic_shell","entry":"scan_in","return":"scan_out","clock":"scan_clk","reset":{"reset_n":1},"mode":"internal"}}}`。SSN 另填 ssn_access。核验实例时另登记 CSV，列为 configuration,path,definition。相同文件、共同来源或预期表转存不能充当独立观测。装配链路可用 source 指向登记项，默认取装配的 source。链路内重复的版本、审核状态和来源谱系必须与登记项一致。规划结果 link_comparisons 按目标列出端点、位序、来源和 CSV 行号，shared_sources 表示共同来源，contradictions 表示登记冲突。检查 blockers、missing_inputs、unverified、reuse，全部解除才可冻结。

## 配置、冻结与独立批准

以下演示单个 Flat 目标。先在私有空目录准备经审查的 project.json（按上节填写）和预算。每个程序都要审核真实路径和内容。监督器在脚本所在副本目录启动，清空环境，仅设置 PATH=/usr/bin:/bin、LC_ALL=C。工具入口接收的参数如下。

| tool | 固定参数 |
|---|---|
| dofile | -shell -dofile ./脚本 |
| tessent | ./脚本 |
| dc | -e -o pipefail ./脚本 |
| questa | -ef ./脚本 |

许可证地址、工具路径或建目录如需适配，只用固定且获批的站点包装器，保留原生退出码和完整标准输出。不要接收任意命令。包装器和它实际调用的程序、库、版本均由站点复审。监督器只固定入口摘要，不能隔离恶意脚本或提供许可证服务。未获批的主机不得本地回退或投递队列。

```sh
umask 077
export DFT_SOURCE="$FLAT" DFT_PROJECT="$PWD/project.json" DFT_STAGE=flat.insert
export DFT_ID=flat001 DFT_PLAN="$PWD/flat001.plan.json"
export DFT_TOOL=/opt/site/bin/approved-tessent
printf '%s\n' '{"schema":1,"target":"flat.insert","approved_stages":["flat.insert"]}' > intent.json
dft_cli plan -p "$DFT_PROJECT" --root "$DFT_SOURCE" --stage "$DFT_STAGE" --intent intent.json --out preview.json
```

只给 intent 和 out 得到不可执行预览。下面生成 baseline.json、policy.json 和供站点独立审核的 site-proposal.json。先按真实修订、主机、许可和预算修改示例。多步工程把 tools 扩展为所有使用的工具映射，逐个给出规范路径和 SHA-256。示例关闭候选复验。允许时每阶段最多一次候选，初跑加复验至少需两次额度，另需明确批准可改字段和模板。

```sh
python3.9 -I -B - <<'PY'
import hashlib, json, os, socket
from pathlib import Path
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(name, data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False).encode()
    with open(name, "xb") as f:
        f.write(raw)
    return hashlib.sha256(raw).hexdigest()
p = json.loads(Path("preview.json").read_bytes())
root = Path(os.environ["DFT_SOURCE"]).resolve(strict=True)
tool = Path(os.environ["DFT_TOOL"]).resolve(strict=True)
limits = dict(queue_seconds=0, run_seconds=900, total_seconds=1200, concurrency=1,
              max_attempts=1, candidate_retries=0, license_features=["tessent"])
tools = {"dofile":{"path":str(tool),"sha256":sha(tool)}}
baseline = dict(schema=1, revision="reviewed-r1", root=str(root), tsdb_roots=["tsdb_outdir"],
                scripts={s["script"]:sha(root/s["script"]) for s in p["stages"]},
                checker_sha256=sha(os.environ["DFT_APP"]))
common = dict(schema=1, host=socket.gethostname(), limits=limits, tools=tools, allowed_changes=[])
policy = dict(common, project_id=p["project"], stages=p["run"])
site = dict(common, principal="uid:"+str(os.getuid()), compute=True, isolated_account=True,
            private_storage=True, baseline_sha256=save("baseline.json",baseline),
            policy_sha256=save("policy.json",policy))
save("site-proposal.json", site)
PY
dft_cli plan -p "$DFT_PROJECT" --root "$DFT_SOURCE" --stage "$DFT_STAGE" \
  --intent intent.json --run-id "$DFT_ID" --baseline baseline.json --policy policy.json --out "$DFT_PLAN"
sha256sum baseline.json policy.json "$DFT_PLAN" "$DFT_APP" "$DFT_TOOL"
```

站点核对项目、脚本、每个 input_manifest 项、工具、授权范围和实际主机，独立重算摘要。baseline 和 policy 使用上面无换行的紧凑 UTF-8 编码，与冻结计划内对象字节一致。计划摘要包括末尾换行。只有确实满足 compute、isolated_account 和 private_storage 才可批准。站点在操作账号 passwd 主目录下预置 .dft-supervisor（0700）及独立审批的 site.json（0600，字段同提案），归该 UID 所有。不能直接信任工程生成的提案。控制目录和项目完全分离。若同账号的外部助手能执行命令，只允许其读取材料和提供离线建议，审批执行应交给隔离账号。

```sh
CONTROL="$(python3.9 -I -c 'import pwd,os; print(pwd.getpwuid(os.getuid()).pw_dir)')/.dft-supervisor"
DFT_RUN="$CONTROL/runs/$DFT_ID"
dft_cli approve --plan "$DFT_PLAN" && dft_cli run --plan "$DFT_PLAN" "$DFT_RUN"
dft_cli status "$DFT_ID"
dft_cli verify "$DFT_RUN"
```

在可信终端核对摘要和范围，按提示输入过期 UTC 秒及 `APPROVE flat001`。授权文件为控制目录下的 flat001.grant.json。站点、项目与本次授权共同限制运行，计划或敏感条件变更需重新批准。其他目标按实际阶段名分别准备新计划、授权及目录。不要在作业仍需恢复时更换站点配置。

核对 request.complete 和 full_flow.complete，查看 stages、attempts、differences 与 risks。请求通过不代表工程完成。退出 1 表示失败或命令错误，2 可表示参数问题、阻塞或证据不完整。从预留开始计入阶段时限 run_seconds，从首次预留开始计入 total_seconds，均包含准备时间。即使控制进程中断，包装进程也会在任一时限到达时向原生进程组发送 TERM，一秒宽限后仍在运行则发送 KILL。超时记录保存在对应令牌的 .timeout 文件。监督器中断后用 `dft_cli resume "$DFT_ID"` 对账，取消用 `dft_cli cancel "$DFT_ID"`，随后查询 status。待核实期间冻结占用，不重投、不复用写区、不判通过。不自动合入修改。离线复核保存整个可信快照，严禁外发私有控制目录或完成凭据。

## 可选的只读查询和模型预览

默认无需模型。下面是 disclosure.json 的最小只读示例，把 expires_at 替换为审批的未来 UTC 秒。站点与项目分别批准，按字段交集放行。这里只公开合成样例阶段名。

```json
{"schema":1,"project_id":"flat","version":1,"expires_at":0,
 "site":{"mcp":{"recipient":"stdio","purpose":"query","model":"","fields":["dft_plan.stages.id"]}},
 "project":{"mcp":{"recipient":"stdio","purpose":"query","model":"","fields":["dft_plan.stages.id"]}}}
```

```sh
dft_cli query -p "$INSTALL/examples/flat.json" --disclosure disclosure.json dft_plan
dft_cli mcp -p "$INSTALL/examples/flat.json" --disclosure disclosure.json
```

第二条由本地 MCP 客户端通过标准输入输出启动，客户端只查已绑定的数据，无执行权限。模型通道另建 model.json，格式同上，project_id 改为 local，site 和 project 各用以下对象代替 mcp 配置，审批接收方、模型和允许披露的原文范围。完整 HTTPS 地址与模型名必须匹配环境，密钥由内网密钥工具注入 DFT_API_KEY。

```json
{"model":{"recipient":"https://llm.corp.example/v1/chat/completions","purpose":"ask","model":"approved-model","fields":["question","evidence.line"]}}
```

```sh
export DFT_API_URL=https://llm.corp.example/v1/chat/completions DFT_API_MODEL=approved-model
dft_cli ask 'SSN 如何核查？' --disclosure model.json
```

人工逐条核对 requests 和重试内容，只有获准后才在原命令追加 `--send --preview-sha256 审核过的preview_sha256值`。权限或上下文变化后重新预览。benchmark 可离线查看合成题，联网时另批 project_id 和 purpose 为 benchmark、fields 为 question、choices.A、choices.B、choices.C、notes。经验发布、跨项目复用、文件导出分别审批。模型回复只作候选建议。

现场资格审核使用[验证范围](VALIDATION.md)中的记录格式和 `dft qualify` 命令。

## 结构化建议、受限复验和排查经验

用站点维护的 UTF-8 catalog.json 查同项目、对象、构型和版本的资料。以下为格式示例，字段须替换为已审来源。origin 只接受 manual、standard、snapshot。经验从已审核目录查询。工具不认证目录作者。

```json
{"schema":1,"entries":[{"schema":1,"project_id":"local_ip","object":"core","assembly":"none","release":"2025.4","visibility":"project","origin":"snapshot","source":"review-1","text":"C27 需对照两个模式的负载。"}]}
```

```sh
dft_cli suggest C27 -p "$DFT_PROJECT" --root "$DFT_SOURCE" --task debug --docs catalog.json --release 2025.4 --object core --assembly none
```

task 可选 architecture、atpg、interconnect、debug。离线先看事实。请求内网 Qwen 前，按前节另设 project_id 为 local_ip、purpose 为 suggest、fields 至少含 evidence.text 的模型授权，加 `--disclosure suggest.json` 预览。获批后同一命令加 `--send --preview-sha256 已审摘要`，把返回 JSON 存为 advice.json。核对 evidence 引用、hypothesis、candidate 和 recheck_targets，模型异常或只有事实时停在人工分析。

复验需在首次冻结前设计专用环境。下面的独立示例适用于阶段 one、设计 core，请按自己的设计与策略调整。baseline 增加 trial 对象如下。

```json
{"template":"fix","stage":"one","file":"trial.json","original":{"schema":1,"target":"core","input_path":"old.dat","mode_mapping":"old","chain_count":50},"input_paths":["old.dat","new.dat"],"modes":["old","new_mode"],"chain_range":[40,60]}
```

在 TSDB 外用前述 save 函数将 original 单独写入 trial.json。仅该阶段 reads 含此文件和两个冻结输入。policy 和 site 的 allowed_changes 限于获批的 input_path、mode_mapping、chain_count 子集，candidate_retries 为 1，max_attempts 至少为 2。确认同一目标、别名和替代输入的测试语义。仅一个私有模板、一次副本候选，禁止改工具、脚本、阈值和访问条件。受审包装器必须在实际可归属的模板错误时仅报告以下三行（字段和设计按实际替换），原生退出 0、产物齐全且证据封存。不得掩盖工具失败、伪造日志或把崩溃转换成模板错误。

```text
Error: DFT_TEMPLATE input_path
// command: set_current_design core
// command: exit
```

```sh
dft_cli propose --plan "$DFT_PLAN" --advice advice.json > candidate.json
```

advice.json 必须保留 schema 1、独立的 evidence 编号映射及 suggestion 原文。只有建议正文或缺少映射时返回 DRAFT，引用未登记编号会报错。DRAFT 只供讨论。确认候选仅含 schema 1、run_id、stage_id、template、field、value 且符合授权后，由工程师执行下列操作。中断用 resume，保留失败和复验尝试。导出成功请求的差异供审阅，合入另批。

```sh
dft_cli trial "$DFT_ID" --candidate candidate.json
dft_cli verify "$DFT_RUN"
dft_cli export "$DFT_ID" > review.json
```

C27 经验草稿用 scope.json 指明 schema 1、project_id、assembly、object、release，版本与日志一致。使用独立的受控空目录 STORE。以下各步分别审核。

```sh
dft_cli experience draft --scope scope.json --run-dir "$DFT_RUN" --stage "$DFT_STAGE" > draft.json
python3.9 -I -c 'import json; print(json.dumps(json.load(open("draft.json"))["item"]))' > item.json
dft_cli experience publish --store "$STORE" --item item.json --approval publish.json
dft_cli experience reuse --store "$STORE" --publication "$HASH" --approval reuse.json
dft_cli experience export --store "$STORE" --publication "$HASH" --disclosure export.json --output "$OUT"
```

历史调试报告可将草稿的运行目录与阶段选项换成 `--report report.json`。publish.json 由审核人提供 schema 1、kind 为 investigation、project_id、item_sha256（紧凑编码）和 reviewer。HASH 取发布返回的 publication_sha256。检索时将 suggest 的 docs 换为 STORE。跨项目 reuse.json 需新批 schema 1、kind 为 reuse、reviewer、publication_sha256 及 source、target 两个 scope 对象，仅复用方法。导出另批 site.experience、project.experience，recipient 为全新文件 OUT 的绝对路径，purpose 为 export，model 为空字符串，fields 可选 method、fixed、pin、unique_loads、scope.release。审核投影后追加 `--preview-sha256 已审摘要` 才写文件。
