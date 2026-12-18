# DFT 调试 · 从首次错配回到采样沿

在工作台发行目录用 `./dft --log "$LOG" -q '仿真首错'` 定位日志中的异常。若已取得 `diagnose-pattern` 输出的 `CANDIDATES` 诊断 JSON，用 `./dft --wave "$REPORT"` 或 `./dft gui --wave "$REPORT"` 打开。`LOG` 和 `REPORT` 分别指向该次日志和报告。先看首次比较失败，再回到采样沿，按 `v` 切换参考。

若要先熟悉操作，运行 `./dft --example flat --view wave --select unknown`。12 组合成实验均可重放，门级代码、测试平台和 SDF 位于 `pattern/`。用下列命令可重新生成诊断结果。另见 [DRC](DEBUG.md) 和 [X 传播](XTRACE.md)。

## 从一个失败开始

Linux x86_64 使用 Python 3.10 或 3.11。Python 3.10 使用 `requirements-py310.txt`，Python 3.11 使用 `requirements.txt`。只读日志分析可使用标准库 Python 3.9 及以上。内网可在 pip 命令增加 `--no-index --find-links=/path/to/wheels`，并使用已获批的本地依赖。便携包中没有解释器、商业 EDA 或模型权重。

```sh
sha256sum -c SHA256SUMS
python3.11 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
py=.venv/bin/python

# 失败日志的预期返回码为 1
"$py" -IB dft.pyz debug pattern/unknown.log

"$py" -IB dft.pyz diagnose-pattern pattern/unknown.log \
  --case pattern/unknown.json --netlist pattern/chip.sv --sdf pattern/scan.sdf \
  --wave pattern/unknown.vcd --reference pattern/good.vcd --backend wellen
```

默认 `--backend both` 对 Wave MCP 和 Wellen 的跳变序列与采样结果做交叉核对。Wave MCP 读取 VCD 时需要可信的 vcd2fst 可执行文件，可设置 VCD2FST_BIN 绝对路径。支持单文件 FST。使用 wellen 时无需转换器，readers_agree 为空。

| 证据 | 本例观察 | 下一步 |
|---|---|---|
| first | 日志第 4 行，Pattern 7，Cycle 41，输出 so 应为 1，340 ps 实测 X | 核对使能、图样、模式、时间单位和装配版本 |
| scan_cell | 链 serial0 卸载顺序为 ff2、ff1、ff0，移位编号 2 映射到 ff0 | 沿每个 SI 实际连线验证。压缩输出不得套用这个编号 |
| first_divergence_ps | 输出从 309 ps 开始与对照不同 | 与比较时刻分开记录。窗口起点存在差异时无法确定更早的起点 |
| C1、C2 | ff2、ff1 在 300、200 ps 采样 SI，Q 在 305、205 ps 转为 X | 分别确认局部时钟、复位和 SE |
| C3 | ff0 在 100 ps 采样 D，Q 在 105 ps 变为 X | 从 D 按门延时向上游查 |
| H1 | data 从 70 ps 开始未知。另一路 noise 在观察时被屏蔽 | 用同图样核对上游驱动、初始化及使能。若 D 在建立窗口内始终已知，回查延时模型和通知器 |

G 为组合或端口证据，C 为时序事件，H 为待检验假设。编号只在同次查询中有效。记录从比较点向上游排列。按因果路径保留多个候选，不按出现时间猜测唯一根因。opened_by 区分放行控制和已存在的 X，masked 只说明该时刻已检查到的屏蔽。假设的 check、falsify 分别给出复核步骤和可能推翻该解释的证据。

## 其余实验与复验

unknown、multi、wrong、enable、se_x、clock、mainclock、reset、timing 可同时替换命令里的同名日志、清单和失败波形。good.vcd 是典型角参考。

| 样例 | 重点观察 |
|---|---|
| multi | 两个输入同时影响输出，正常与失败波形中都为 X 的 noise 只在失败运行被放行 |
| wrong | 已知 0 与期望 1 的差异，必须有正常对照才回溯 |
| enable、se_x | 第一级 SE 选错或取值未知。核对 D 与 SI 是否真的不同 |
| clock、mainclock | 中间级 200 ps 或末级 300 ps 缺少有效沿。对照时间轴的其他偏移会阻止归因 |
| reset | 135 至 150 ps 的复位脉冲位于两个采样沿之间，Q 在 138 ps 改变 |
| timing | D 在 97 ps 变成 X，距 100 ps 仅 3 ps。切片要求 6 ps。保留时序与输入 X 两个候选 |
| min、max | 使用 unknown.log 和各自同名的清单、波形，省略 --reference。输出进入 X 的时刻为 307 和 311 ps |
| recheck | 独立重跑仍在 70 ps 注入 X，80 ps 恢复有效数据，核对相同采样沿和比较点。保留最初失败记录 |

```sh
"$py" -IB dft.pyz diagnose-pattern pattern/unknown.log \
  --case pattern/recheck.json --wave pattern/unknown.vcd --reference pattern/good.vcd \
  --netlist pattern/chip.sv --sdf pattern/scan.sdf --backend wellen \
  --recheck pattern/replay.vcd --recheck-log pattern/replay.log

# 只有波形时可直接追第一段可见 X
"$py" -IB dft.pyz trace-x --case pattern/cross.json --netlist pattern/chip.sv \
  --sdf pattern/scan.sdf --wave pattern/unknown.vcd --backend wellen
```

recheck.status 为 POINT_MATCHES 时，该时刻重跑输出与冻结期望一致，重跑日志报告 0 次误比较，且同名 .exit 为 0。REFERENCE_ONLY 表示重复使用参考文件，STILL_FAILING 表示输出仍错或日志仍失败，INCOMPLETE 表示缺少复验证据，NOT_RUN 表示未提供重跑记录。仍需人工确认重跑的图样、测试台、使能、网表、窗口、版本和完整回归。仅凭波形文件摘要无法证明运行独立性。退出码 0 表示诊断完成，2 表示证据不足或参数错误。所有结论保持 OPEN，禁止直接据此豁免、屏蔽比较或改约束。

## 接入项目

1. 从一次隔离的仿真尝试取出原始日志或 `format cycle` 的 .fail，使用 `debug 文件`。按记录顺序保留前 64 个引脚明细和总数。first_bound 为假时取回完整报告。只识别此类串行测试台的响应对、引脚错配行和紧随其后的同时间链行。对照向量按低位在右核对。被屏蔽的位可能在向量间不同，不能据此新增错配。首个报告位置不保证等于被裁剪前的首错。
2. 复制 unknown.json。设置 origin 为 simulation。锁定 project_id、design、dut、mode、pattern_set、assembly。普通设计、2.5D 或 3D 都可按实例建立清单。对多裸片项目还需人工确认活动裸片、透传或旁路、重定向图样、链方向和返回延时。工具不会从 SSN/EDT 通道号推断内部单元。
3. compare 给出日志中的 pattern、cycle、point、expected、chain、shift_cycle，以及 enabled、time_ps、target。无链信息时这两个链字段填 null。仅使用确实启用的比较。启用状态需工程师依据测试台或掩码确认。.fail 的 simulation_time 没有单位，须在清单根部提供正整数 fail_time_unit_ps。比较时间必须和日志及波形一致。若明确是串行直连链，unload_cells 从输出端开始按零基编号列出，程序检查 SI 路径。未提供时 scan_cell 留空。遇到压缩器则按可验证的逻辑锥回溯。
4. 寄存器实例用 registers 映射到实际模块类型。models 填写逐个端口、有效沿、极性和复位值。普通 D 触发器省略 si、se、se_active，无异步复位则省略 reset 和对应字段。扩展模型由工程师声明。工具检查层次、端口方向、单比特宽度、采样值和 Q 的实际跳变，无法证明任意库的内部行为。未建模存储器和黑盒可用 boundaries 显式标为边界。
5. 用 `sha256sum` 绑定日志、网表、库、波形、参考、SDF 和可选重跑输入，按清单顺序重复 `--library`。没有参考时删除 reference_sha256，仅允许未知或高阻错误。已知错误需要正常参考在同一比较点匹配，并核对共同的时钟锚点。start_ps 和 end_ps 选用整数皮秒，包含足够的捕获前历史、延时、保持窗口及复位波形。导出所有已声明单元的控制端口、D、SI、Q、可达组合信号及层次端口。至少一条读取信号的事件要覆盖窗口尾部。
6. 时序证据可选。没有 SDF 时从清单删除 sdf_sha256 和 corner，明确提供每个模型的非负整数 cq_ps 和适用的 reset_ps。SDF 仅接受匹配声明单元的独立切片，必须明确 min、typ 或 max。切片应包含所选路径的所有相关注释，需核对原始仿真器反标报告。缺失的顶层时钟树或内部库逻辑不能靠清单补齐。

## 时序证据边界

- 以引脚转储为依据，沿前 1 ps 读取稳定输入。输入或控制和有效沿同 tick 变化、Q 与模型不符、历史不足、多驱动、组合环、未知时钟以及读取不一致时停止。时窗起点是采样值，不能当成跳变。范围限制为 128 个标量信号、32 次寄存器回溯、256 个搜索状态及每路 256 条记录。仅支持简单标量名称与自包含 HDL。总线位选或转义名需先制作经核对的标量切片。
- SDF 支持明确实例的 ABSOLUTE、时钟或复位到 Q 的 IOPATH、单个 SE 或复位条件的 COND、寄存器 Q 到 D/SI 的顶层 INTERCONNECT、单值及上升/下降双值。支持选定角可精确换算到整数 ps 的非负延时。时序间隔检查含 SETUP、HOLD、SETUPHOLD、RECOVERY、REMOVAL、RECREM 和 WIDTH 的受支持形式。语法与检查顺序参照 [IEEE 1497 的 SDF 定义](https://picture.iczhiku.com/resource/eetop/SHidrtZqOypfRmVv.pdf#page=50)。
- timing.measurements 反映所访问时序事件的局部间隔，violations 中 also_in_reference 表明对照是否也违例。两个运行都有的同一项违例不会被列作差异根因。时序差异只生成复核建议。复杂条件、组合单元的 SDF 反标、INCREMENT、负检查值、模拟效应、仿真器内部调度、违例通知器传播、完整 STA 和签核都不在验证范围。常规组合门仍按网表中的简单声明延时。两种读取器也无法恢复原始转储已经丢失的事件。

## 只读 MCP 与内网模型

在获批的策略副本中填写项目名和未来 UTC 秒数 expires_at。pattern/disclosure.example.json 默认过期。站点与项目字段取交集。服务启动时先解析并冻结结果，模型只可无参数调用 dft_diagnose_mismatch。该工具提前剔除信号名、文件摘要、路径与原始波形。其他工具另行授权。完整本地输出含工程信息，不直接传给模型。

```sh
"$py" -IB dft.pyz mcp -p examples/flat.json --disclosure disclosure.json \
  --log pattern/unknown.log --pattern-case pattern/unknown.json \
  --netlist pattern/chip.sv --wave pattern/unknown.vcd \
  --reference pattern/good.vcd --sdf pattern/scan.sdf --backend wellen
```

将 mcp 改为 query 并在命令末尾加 dft_diagnose_mismatch 即可预览同一授权视图。此流程不调用模型 API。建议模型先列引用的 H/C/G 编号，再给出反证和复验步骤。未获授权的字段保持未知。

## 重做合成仿真

在解压副本的 pattern/ 下运行。这里用 Icarus Verilog 10.2 的 specify 路径反标生成波形。时序检查由分析器量取，未用 Icarus 的通知器作根因判定。重跑后文件头、摘要和示例输出可能变化。

```sh
set -e
cd pattern
for corner in min max; do
  iverilog -g2012 -gspecify -T"$corner" -s tb -o sample.vvp chip.sv tb.sv
  vvp sample.vvp +mode=unknown
  mv unknown.vcd "$corner.vcd"
done
iverilog -g2012 -gspecify -Ttyp -s tb -o sample.vvp chip.sv tb.sv
for mode in good unknown wrong enable clock reset timing multi se_x mainclock replay; do
  vvp sample.vvp +mode="$mode" > "$mode.log" 2>&1
  echo "$?" > "$mode.exit"
done
python3.11 -IB prepare.py
```
