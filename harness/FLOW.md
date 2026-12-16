# 从需求搭建 Tessent DFT Flow

Linux 命令行、SSH 终端和原生 Tk 窗口

在可信安装目录或源码根目录设置 `export PATH="$PWD:$PATH"`，再到自己的设计目录工作。也可用启动文件的绝对路径。下文的 `TOP` 是真实 HDL 顶层名，`ROOT_DIR` 是源文件所在工程根目录。没有工程资料也可以先做架构预览。默认不加载演示、调用模型、启动 EDA 或写入原工程。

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

Tessent 2025.4 的实验范围为明确指定 `topology=flat`、`level=chip`、`input=rtl` 的芯片。组合为边界扫描、MBIST、IJTAG、EDT、OCC、Scan，可选择 stuck 或 transition。需显式选用 EDT 辅助脚。这个版本未扩展到 Repair、SSN、LBIST、层次化或多裸片。2026.1 仍支持原有的规划范围。两者都要求按本项目检查设计规则、库版本、测量口径和审批。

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

作业目录须保留从根目录算起的相对路径，包括 `scripts/序号_阶段/` 内的原脚本、阶段输入、上游数据库和本阶段输出。只支持从需求生成的草稿。`--manifest-sha256` 可另与可信渠道保存的 `SHA256SUMS` 文件摘要比对。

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
