# Tessent DRC 调试包

本包对日志、网表和波形做只读检查。附带的日志是手写测试数据，两个 VCD 由 Icarus Verilog 10.2 独立仿真生成。案例不含客户网表、商业工具或模型凭据。工作台发行包也提供独立的原生监督器，本节只做只读分析。

## 先看两组仿真

在工作台发行目录运行 `./dft --log "$LOG" -q 'C27'`，其中 `LOG` 指向待查日志。先根据引用核对模式、负载和上游驱动。若已有匹配的控制窗口诊断报告，用 `./dft --wave "$REPORT"` 在终端查看，或用 `./dft gui --wave "$REPORT"` 启动原生窗口。`REPORT` 是诊断输出 JSON，原始波形要先交给下方的 `debug` 命令分析。

要对照两种合成激励，请显式运行 `./dft --example flat --view wave --select drc-overlap` 或 `./dft --example flat --view wave --select drc-control`。终端按 `g` 输入 `1200` 后回车，检查 Q 和复位脚。两组记录与现场设计无关。以下命令从解压后的调试包目录运行。只查日志用 Python 3.9 即可。

```sh
sha256sum -c SHA256SUMS
python3.9 -IB dft.pyz debug reset/synthetic.log
```

结构与波形复核使用独立的 Python 3.10 或 3.11。依赖文件列出已锁定的版本及哈希。Python 3.10 使用 `requirements-py310.txt`，Python 3.11 使用 `requirements.txt`。隔离网可用已审核的 wheel 目录，给 pip 增加 `--no-index --find-links=/path/to/wheels`。使用 Wave MCP 读取 VCD 需要 GTKWave 的 vcd2fst 在 PATH 中或通过 VCD2FST_BIN 提供可信程序的绝对路径。单文件 FST 无需转换。只有 Wellen 时，把下面的 `--backend both` 改为 `--backend wellen`。

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
.venv/bin/python -IB dft.pyz debug reset/synthetic.log --case reset/trace.json --netlist reset/chip.sv
for run in overlap control; do
  .venv/bin/python -IB dft.pyz debug reset/synthetic.log --netlist reset/chip.sv \
    --case "reset/$run.json" --wave "reset/$run.vcd" --backend both > "$run.json"
done
```

| 观察项 | overlap | control |
|---|---|---|
| 告警点在 500 和 1500 ps 的电平 | 1、1 | 1、1 |
| 告警点低脉冲 | 1030 到 1150 ps | 该窗口未观察到 |
| 右支路寄存器 R 高脉冲 | 1045 到 1165 ps | 该窗口未观察到 |
| Q 在 1200 ps 的电平 | 0，1053 ps 从 1 变为 0 | 1 |
| DRC 状态 | OPEN | OPEN |

这里的两组激励只交换 a 下降和 b 上升的先后顺序。缓冲器、反相器与寄存器延时由测试电路指定。使用以下步骤可在副本里重新仿真，prepare.py 仅更新本例的文件摘要。

```sh
cd reset
iverilog -g2012 -s tb -o overlap.vvp chip.sv tb.sv && vvp overlap.vvp
iverilog -g2012 -s tb -DCONTROL -o control.vvp chip.sv tb.sv && vvp control.vvp
python3.11 -IB prepare.py
```

## 接入工程

1. 先运行 `debug 当前日志`，同名 .exit 是退出记录。检查 log_status、工具版本、设计、模式及失败行。没有退出记录时 CLI 退出 2，日志失败时退出 1。详细报告以 `drc_findings` 记录 C2 时钟、C3 和 C4 相邻的源端与报错端、A6 过程与时点、A14 和 A16 所涉及的 RAM、C27 负载与报告中的上游驱动。`drc_groups` 只在同一轮检查内按对象分组，没有检查行时按各次详细报告分开。编号如 `C27@177` 仅在同一日志摘要内有效。当前解析覆盖本地 2025.4 日志所用的英文格式。缺失明细时沿用汇总计数。C3、C4、A6、A14、A16 每类最多保留 512 条，C2 与 C27 每类 100 条，C27 对象共 4096 个。详报正文累计 4 Mi 字符，单行 32 Ki 字符。drc_truncated 或 complete=false 不能用来证明覆盖完整。
2. 参考 `reset/trace.json` 另建清单。将 origin 设为 netlist，指定 design 与工程 project_id。用 sha256sum 取得当前原始日志、插入后网表和库的 SHA-256。targets 列出同一日志中要查的 id、mode 和 pin。通过 `--netlist` 和按顺序重复的 `--library` 传入自包含 Verilog，library_sha256 顺序须一致。如确需补充缺失时标，可按工程实际设置 timescale，例如 `1ns / 10ps`。该设置只用于结构展开。
3. 明确登记顺序单元的控制类型 kind（reset 或 set）、控制引脚 port、有效电平 active（字符串 0 或 1）、非反相输出 q 和可选时钟 clock。通过单元示例为 `"through":{"INV":{"input":"A","output":"Y","invert":true}}`。程序还会核对库里的单个 buf 或 not 原语。查看每个 trace 的 paths、unresolved 和源单元内的 primitives。保留原始层次名，依据完整路径核对输入端、反相次数及上层连接。仅检查报告列出的负载。c27_comparison 比较报告中的路径集合，不代表独立根因数量。
4. 有匹配仿真时才将 origin 设为 simulation。参考 `reset/overlap.json` 加入 window，提供 id、完整负载路径 load、波形中的设计实例 dut、wave_sha256、起止和标记时间。由程序按同层次的源引脚、寄存器控制端、Q 和时钟生成四个路径。max_delay_ps 用于匹配两端脉冲的前后沿，需由工程师根据本次条件指定，不能当作最小脉宽或时序签核阈值。工程师仍需核对快照、装配构型、图样、模式、库角、延时回标和波形来源。
5. 核对 `investigation.status`。PATHS_MATCHED 仅表示报告负载路径均已核对，WINDOW_OBSERVED 表示获得该窗口的观察。缺证据、多个驱动、路径无法解析、X/Z、边界不完整、重叠时钟、Q 变化方向与控制类型矛盾、降采样或两种读数不一致时保留 INCONCLUSIVE。查看 reason 和各负载的 unresolved。程序不会关闭 DRC、修改约束、运行 Tessent 或派发修改。零退出码仅表示本次读取完成。

## 给本地 Agent 的只读查询

由工程师在服务启动时绑定文件，查询仅接受来自 dft_debug 的 finding_id。模型不能自行指定命令、路径、模式或时间。可用 `query` 查看实际授权结果。只有同时获站点和项目授权的精确叶字段会返回。示例策略默认过期，复制为 `disclosure.json` 后由审批人设置 expires_at 为批准的未来 UTC 秒。示例 flat 是合成演示使用的项目标识。

```sh
.venv/bin/python -IB dft.pyz query -p examples/flat.json --disclosure disclosure.json \
  --log reset/synthetic.log --case reset/overlap.json --netlist reset/chip.sv \
  --wave reset/overlap.vcd --backend wellen dft_inspect_window C27@7
.venv/bin/python -IB dft.pyz mcp -p examples/flat.json --disclosure disclosure.json \
  --log reset/synthetic.log --case reset/overlap.json --netlist reset/chip.sv \
  --wave reset/overlap.vcd --backend wellen
```

- dft_explain_rule 返回本条日志的位置、明细完整性与下一步检查。C2/C3 可以仅绑定日志。
- dft_trace_path 给出报告中的负载数量、匹配数量、未解析数量、原语种类及反相次数。
- dft_inspect_window 给出已选择的一条负载的时间窗观察、两个读取器是否一致和获准的时间值。

在服务启动时计算一次已绑定的调查。输入变更需重启，策略按每次请求复核。对外使用前先检查上线账号、项目映射、权限交集和响应内容。不要向模型开放通用文件读取能力。完整本地日志、JSON 与网表含工程细节，应留在受控端。

## 当前适用范围

- 面向可信、自包含的小型门级切片。支持可解析的标量引脚、简单组合原语、向上跨越输入端口以及登记的缓冲器和反相器。Q 可以接到总线单比特。控制路径的复杂表达式、层次跳转、未支持的 generate、黑盒和未验证的库模型均可能使结构检查停止。源单元内部最多核对 32 个原语，每条路径最多 128 步。
- 波形为 VCD 或单文件 FST，暂限同名简单标量层次，每路窗口最多 256 条记录，跳变按整数 ps 表达。波形缺失或路径改名时保留未知。读取同一份转储不能发现转储本身缺失的事件，同一时间戳内的调度顺序也无法由结果推断。
- 只有单个完整源脉冲和至多一个控制脉冲才尝试关联。时钟沿读数是该时刻转储值。Q 同时刻变化会额外标记 same_tick_as_control。无脉冲结论只适用于选定窗口。脉冲与 Q 的时间关系不能证明真实 DRC 的根因。需要结合目标模式的真实激励和时序复核。
