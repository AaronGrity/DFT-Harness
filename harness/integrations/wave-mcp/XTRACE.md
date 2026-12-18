# DFT 调试 · 回溯首段 X

已有 `trace-x` 的可视化诊断 JSON 时，在工作台发行目录用 `./dft --wave "$REPORT"` 或 `./dft gui --wave "$REPORT"` 打开。`REPORT` 指向本次输出。原始 VCD 和 FST 需先按下方步骤分析。终端按左右方向键逐事件检查，按 `g` 跳到指定时刻。

要复核合成对照，可显式运行 `./dft --example flat --view wave --select x-single`。该波形由 Icarus Verilog 10.2 独立生成，未使用工程网表或客户图样。原始 VCD 和网表位于 `xtrace/`。C2、C3 与 C27 的用法见 [DRC 调试指南](DEBUG.md)。

## 在调试包目录复现

Linux x86_64 上使用 Python 3.10 或 3.11。Python 3.10 使用 `requirements-py310.txt`，Python 3.11 使用 `requirements.txt`。离线环境可给 pip 增加 `--no-index --find-links=/path/to/wheels`，使用经批准的本地 wheel 仓库。

```sh
sha256sum -c SHA256SUMS
python3.11 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
.venv/bin/python -IB dft.pyz trace-x --case xtrace/single.json \
  --netlist xtrace/chip.sv --wave xtrace/single.vcd --backend wellen
```

默认 `--backend both` 对比 Wave MCP 和 Wellen 的原始跳变、目标在上升沿的读数，同窗同信号。Wave MCP 读 VCD 依赖 GTKWave 的 vcd2fst，请将可信程序放在 PATH 或将 VCD2FST_BIN 设为其绝对路径。也可绑定单文件 FST。单读取器的 readers_agree 为 null。

| 样例 | 仿真观察 | 工具处理 |
|---|---|---|
| single | A 在 200 ps 起未知但未通过。B 在 350 ps 起未知，500 ps 放行 | AND 延时 10 ps，XOR 延时 5 ps，输出首段 X 为 [515,815) ps，600 ps 的上升沿读到 X |
| masked | 两路都被关闭 | 列出屏蔽输入、控制电平和观察时刻，仅说明目标在窗口内未读到 X |
| multi | 两路同时放行 | 保留两个候选。排序按当前未知段的可见起点，不能按先后排除任何一路 |
| highz | B 输入为 Z，经过门逻辑后输出为 X | 区分高阻与未知，不推断驱动缺失 |
| select | 选择器切到寄存器 Q，未选中的旁路也为 X | 追到 Q 即止。Q 在窗口开始时已经未知，起点未确定 |

前四例用 chip.sv，select 用 select.sv。切换时同时替换清单与 VCD。输出中 steps 按目标向上游排列。file 为逻辑来源名，netlist.v 对应命令行网表，library-0.v 等依次对应输入库。masked 记录屏蔽证据，opened_by 记录放行时刻。X1、X2 只在同一次查询中有效。

## 查自己的波形

1. 从同一设计、装配构型和仿真尝试取出能独立展开的网表与 Verilog 库、波形、图样和模式记录。复制 single.json，设置 origin 为 simulation，填写 project_id、design、mode 和 dut。dut 是仿真里设计实例的完整点分路径。清单上的模式和工程关联需人工确认。
2. target 与 clock 均从设计顶层开始用斜线分隔，例如 `/core/scan_out` 对应 `tb.dut.core.scan_out`。时钟用于给目标附加采样参照。窗口单位为整数 ps，要留足上游延时与先前稳定值的历史。导出全部可达的标量中间线及跨层端口。时钟或其他已选信号至少有一条记录需覆盖窗口尾端。
3. 用 sha256sum 更新 netlist_sha256、wave_sha256 和 library_sha256。按清单顺序重复传入 `--library 文件`。如需明确缺失的时标，可设置 timescale。哈希只能锁定文件内容。不要把不同版本、模式或仿真尝试拼在一起。
4. 寄存器、存储器或黑盒可通过 boundaries 显式声明停止的输出端口。写法见 select.json，取值为 register_output、memory_output 或 blackbox_output。程序验证端口路径与方向，类型由工程师标注。遇到 Q 需另查前一有效沿、D、异步控制、扫描使能及驱动时序。原有 boundaries 查询在此停止。需要跨拍回溯时，用 [跨寄存器清单](PATTERN.md) 的 registers 和 models，参照 pattern/cross.json。
5. 优先检查 observation 和 disposition。首次看到 X 与可确认的跳变时间分开记录。窗口开始已为 X 时不猜起点，x_end_ps 为空代表该段结束时刻未知。目标只出现高阻时标为 Z_AT_TARGET。多候选、高阻或 Q 边界都需要后续核实。

未解析驱动、组合环、多驱动、窗口截断、历史不足、读数冲突或门模型与时间点不符时为 INCONCLUSIVE，返回码 2。其他已完成的观察返回 0。各结果均保持 OPEN。采样沿的转储值不能证明真实触发器捕获了该值。软件不自动屏蔽 X、不修改约束、不关闭违规。

## 只读 MCP 与内网模型

工程师在本地启动时绑定一份调查。模型仅能无参数调用 dft_trace_x，拿到候选编号和已授权的摘要字段。程序在字段授权前移除信号路径、文件名、摘要指纹和原始波形。授权取站点与项目交集，每次请求复核。示例策略默认过期，获批后将副本 disclosure.json 的 expires_at 设置为批准的未来 UTC 秒，核对项目名、用途及允许的字段。

```sh
.venv/bin/python -IB dft.pyz query -p examples/flat.json --disclosure disclosure.json \
  --x-case xtrace/single.json --netlist xtrace/chip.sv --wave xtrace/single.vcd \
  --backend wellen dft_trace_x
.venv/bin/python -IB dft.pyz mcp -p examples/flat.json --disclosure disclosure.json \
  --x-case xtrace/single.json --netlist xtrace/chip.sv --wave xtrace/single.vcd --backend wellen
```

只读示例策略在 xtrace/disclosure.example.json。本地 trace-x 结果包含完整信号名，请留在工程环境。示例无需 Qwen API 或网络访问。MCP 本身不提供操作系统隔离，请只加载可信工程输入。

## 适用范围与复验

- 仅查目标的第一段可见 X。支持简单标量层次、端口、buf、not、and、nand、or、nor、xor、xnor 和简单连续赋值。连续赋值限单层标量连接、反相、位逻辑和条件选择。常量限可明确求值的单比特值。每次最多 48 个节点、256 个带时刻的访问状态、每路 256 条记录。
- 针对无延时和单位为 1 ps 的单个整数门延时，在目标时刻按声明延时向上游取值，核对逻辑和相关跳变前值。传统组合查询不使用 SDF。跨寄存器查询可核对指定的 SDF 切片。时序违例通知、模拟电气效应、同一时间戳内部调度、复杂表达式、总线位选和部分生成结构不在验证范围。只交叉检查已导出的数字波形，两种读取器可能共享同一份转储遗漏。
- 如需重做仿真，请在解压副本运行以下命令。prepare.py 只更新本样例的清单，重跑后 VCD 时间戳和文件摘要可能变化。

```sh
cd xtrace
for opt in SINGLE MASKED MULTI HIGHZ; do
  iverilog -g2012 -D"$opt" -s tb -o run.vvp chip.sv tb.sv && vvp run.vvp
done
iverilog -g2012 -s select_tb -o select.vvp select.sv select_tb.sv && vvp select.vvp
python3.11 -IB prepare.py
iverilog -g2012 -s logic_tb -o logic.vvp logic_tb.sv && vvp logic.vvp
```
