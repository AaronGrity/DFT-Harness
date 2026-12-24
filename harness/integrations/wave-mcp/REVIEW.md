# 从门级波形定位 X 与 Scan 异常，再核对修复后的窗口

`dft flow wave` 读取工程师指定的自包含网表和 VCD 或单文件 FST。它在本机按有效沿取样，列出首个可见异常、证据缺口和修复建议。提供复验波形后，工具逐个核对相同窗口的有效沿。结论始终为 `OPEN`，无权修改 RTL、启动工程仿真、授权作业或签核。

## 运行已有仿真的分析

使用装有波形依赖的 CPython 3.10 或 3.11。源码安装可用 `./install.sh --wave --prefix "$HOME/.local/dft-wave"`。在已安装的版本中用 `dft doctor --require wave` 检查依赖。源码启动器可通过 `DFT_PYTHON` 选择波形环境。Python 3.9 仍可使用无需读取波形的 `dft flow window --record samples.json`。

```sh
dft flow wave --case review.json --netlist chip.sv --wave fail.vcd \
  --recheck fixed.vcd --backend wellen
```

- 只看基线时，去掉 `--recheck` 和清单中的 `recheck_sha256`。单元库用 `--library` 按清单顺序重复传入。
- `--backend wellen` 可直接读取 VCD 或 FST。默认 `both` 同时使用 Wave MCP 和 Wellen。双读时所有选定信号的跳变必须一致。Wave MCP 读取 VCD 还需 GTKWave 的 `vcd2fst`，可用 `VCD2FST_BIN` 指定其绝对路径。
- 默认 JSON 包含本机私有的信号层次和输入摘要。加 `--format openui` 可向本地宿主输出简化的只读卡片。卡片不提供执行按钮。
- 只选停止写入的小切片。窗口终点应有选定信号的记录支持。每个信号最多 256 个窗口事件，时间使用整数 ps。WLF 和 FSDB 请先在站点导出。转储中已丢失的事件和同一时间戳内的仿真调度顺序无法恢复。

## 清单由工程师确认

下面是自建电路的 X 窗口示意。请用实际的 `sha256sum` 结果替换占位符。摘要核对输入字节，波形与设计版本、图样及延时设置的对应关系仍由站点确认。两次实验共用一份映射和同一版网表。改变网表、图样或时序角后需要另立基线。

```json
{
  "schema": 1,
  "origin": "synthetic",
  "kind": "x",
  "project_id": "flat",
  "design": "chip",
  "mode": "shift",
  "pattern_set": "shift-two",
  "assembly": "single",
  "dut": "tb.dut",
  "clock": "/ck",
  "target": "/y",
  "edge": "posedge",
  "start_ps": 1,
  "end_ps": 40,
  "strobe_ps": 4,
  "enable": "/en",
  "expected": "01",
  "netlist_sha256": "<chip.sv>",
  "library_sha256": [],
  "wave_sha256": "<fail.vcd>",
  "recheck_sha256": "<fixed.vcd>"
}
```

实际工程填写 `origin=simulation`。路径从 DUT 开始，时钟和端口为标量。可选 `timescale` 指定编译默认时间单位。`edge` 取 `posedge` 或 `negedge`。窗口起点仅提供初值。`strobe_ps` 是有效沿到比较点的正偏移量，须早于下一个有效沿。

### X 比较

`enable` 指向高有效比较使能。`expected` 按有效沿逐个写 `0`、`1` 或 `-`，最后一种要求现场比较使能为 0。至少要有一个启用的比较点。使能缺失、与掩码冲突或目标在比较时刻跳变时保留证据缺口。复验不能改变时钟、使能或无关输入。仅允许已追到的边界候选在原先 X 或 Z 的时段内变为已知值。

`before.first_observed_x_ps` 是窗口内首次观测到 X 的时刻。`before.first_failure.at_ps` 是首个启用的异常比较点。`before.trace` 从首个启用的 X 或 Z 比较点沿组合逻辑回溯，保留所有候选、路径和屏蔽证据。目标在窗口开始时就未知，起点只能记为未知。需跨寄存器或核对 SDF 时，使用 [trace-x](XTRACE.md) 或 [diagnose-pattern](PATTERN.md)。可选的 `boundaries` 与 trace-x 一致。

### Scan 移位

沿用上述公共字段，把 `kind` 改为 `scan`，把 `target` 改为链输出。删除 `enable` 和 `expected`，加入以下字段。

```json
{
  "scan_in": "/din",
  "registers": {"/a": "sdff", "/b": "sdff"},
  "models": {
    "sdff": {
      "q": "Q", "ck": "CK", "si": "SI", "d": "D",
      "se": "SE", "se_active": "1", "edge": "posedge", "cq_ps": 2
    }
  }
}
```

工具从 SO 沿直连、零延时同相缓冲或端口反推至 SI，要求覆盖全部已声明寄存器。一次限同相时钟、同沿、单段纯移位，最多 32 个声明单元及 128 个标量。声明的单元模型、极性和延迟需由工程师核实。`strobe_ps` 要大于各单元的 `cq_ps`。有异步复位的模型还需填写 `reset`、`reset_active`、`reset_value`、`reset_ps`。含复位动作、同刻输入变化、混合时钟、反相、锁存器、压缩逻辑或不可见节点时，请缩小窗口或改用分段调查。

- `before.chain` 从 SI 排到 SO。`samples` 逐沿列出前级驱动、SE、SI、D、Q 及采样时刻。每个沿前 1 ps 读取输入，沿后按偏移读取 Q。
- `LINK_MISMATCH` 表示前级已知值和本级 SI 不同。`CAPTURE_MISMATCH` 表示本级 Q 与本次选择的 SI 不同。`OUTPUT_MISMATCH` 表示末级 Q 和 SO 不同。多个异常同刻出现时按链序列出，不能据此断定物理断线。
- `local_checks` 单独核对各级选路。即使本级正确捕获了 SI，SI 本身也可能错误。SI 与 D 相同的沿无法证明选路，需可区分的激励。复验会比对链入口、初始 Q、时钟、D、SE 和复位条件，并检查两次采样间未预期的 Q 跳变。

## 如何读复验结果

| `recheck.status` | 含义 | 退出码 |
|---|---|---|
| `NOT_RUN` | 仅核对基线 | 一致 0，有异常 1，证据不足 2 |
| `WINDOW_MATCHES` | 复验满足同一窗口的检查条件 | 0 |
| `STILL_FAILING` | 复验仍有异常，查看 `after.first_failure` | 1 |
| `SCOPE_CHANGED` | 可观测的对照条件变化，查看 `reason` | 2 |
| `NO_BASELINE`、`INCONCLUSIVE` | 缺少基线异常、输入核验失败或证据不足 | 2 |

先看 `first_gap` 和 `first_failure`。已有缺口时，最早观测到的异常可能晚于实际发生时间。结合 `repair_hint` 检查现场设计和激励，修正确认的问题后用经批准的仿真流程重放。保留原比较条件。局部窗口一致仍需回查完整图样、日志、覆盖率和下游结果。

## 让 Codex、Claude Code 或 Pi 主动调用

在已授权的项目根目录，给 Codex 工程配置绑定已核实的快照。使用安装了波形依赖的启动器。

```sh
dft setup codex --project -p dft.project.json --disclosure "$DISCLOSURE" \
  --wave-case review.json --netlist chip.sv --wave fail.vcd \
  --recheck fixed.vcd --backend wellen
```

Claude Code 与 Pi 可使用 `dft connect --out NEW_DIR` 替换命令开头的 `dft setup codex --project`，保留后续参数。站点和项目必须共同批准具体字段，例如 `dft_wave_review.finding`、`dft_wave_review.edge_ps`、`dft_wave_review.at_ps`、`dft_wave_review.gap`、`dft_wave_review.origin`、`dft_wave_review.repair_hint`、`dft_wave_review.recheck_status`、`dft_wave_review.next_check`。默认知识服务不会获得项目访问权。

重启后查看工具列表。可问“请核对绑定的移位波形，定位第一个分歧，说明证据缺口和复验结果”。`dft_wave_review` 无参数，只查询启动时的快照。内部路径、原始数据和输入摘要留在本机。更换波形后重新生成摘要、绑定清单并重启服务。

## 在源码仓库重现合成实验

另需 `iverilog`、`vvp`。以下脚本只编译自带的小型测试电路，并向新目录写入输入和仿真波形。请在仓库根目录运行。

```sh
python3 harness/integrations/wave-mcp/simulate_review.py /tmp/new-wave-demo
demo=/tmp/new-wave-demo
for kind in x scan
do
  ./dft flow wave --case "$demo/$kind.json" --netlist "$demo/chip.sv" \
    --wave "$demo/fail.vcd" --recheck "$demo/fixed.vcd" --backend wellen
done
make test-wave-review PYTHON="$DFT_PYTHON"
```

最后的集成测试需使用波形环境中的解释器并提供 `vcd2fst`，会重新仿真并检查 CLI、MCP、摘要不匹配及反例。此例通过移除仿真故障注入生成复验波形，未运行商业 EDA 工具。
