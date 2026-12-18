# Tessent C27 波形复核

这个本地 CLI 读取 `dft debug` 输出，通过 stdio 调用 [腾讯 Wave MCP 1.1.1](https://pypi.org/project/wave-mcp/1.1.1/)，也可用 [Wellen 的 Python 绑定](https://pypi.org/project/pywellen/0.25.7/)直接读同一份波形。两者都不需要调用模型。`c27.py` 可以独立运行，无需启动 DFT Harness 的 MCP 服务或作业监督器。

## 先看例子

[合成的 DRC 日志](example/synthetic.log)和[手写 VCD](example/edges.vcd)仅用于回归测试，没有运行 Tessent 或门级仿真。[输出](example/result.json)里有两种观察结果。

| 查询对象 | 观察结果 |
|---|---|
| 时钟上升沿 | 500 ps 和 1500 ps 均读到 1 |
| 目标信号的跳变 | 1030 ps 降为 0，1150 ps 恢复为 1，低脉冲宽 120 ps |

两个读取器都看到了这一段脉冲。仅在时钟沿读取该信号会错过它。判断复位是否实际受影响，还要看目标寄存器的复位端、Q、复位有效极性和仿真延时模型。

## 在独立环境回放

在源码的 `harness/integrations/wave-mcp/` 目录下执行。验证环境为 Linux x86_64、glibc 2.28、Python 3.10 或 3.11。依赖文件锁定了两种读取器及所用依赖。Python 3.10 使用 `requirements-py310.txt`，Python 3.11 使用 `requirements.txt`。使用 VCD 的 Wave MCP 路径与完整测试需要 GTKWave 的 `vcd2fst` 位于 PATH 中，或将 VCD2FST_BIN 设置为可信程序的绝对路径。使用单文件 FST 时无需转换。隔离网可先在同平台准备 wheel，再通过 pip 的 `--no-index --find-links` 选项从本地安装。

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
.venv/bin/python -IB c27.py --case example/case.json --debug example/debug.json --wave example/edges.vcd --backend both
.venv/bin/python -IB test_c27.py -v
```

在同一目录用仓库自带的启动器核对示例。`cmp` 成功时没有输出。合成的 `.exit` 只给日志解析器提供测试用退出码。

```sh
../../../dft debug example/synthetic.log | cmp - example/debug.json
```

## 输入与判断规则

- 按 [case.json](example/case.json) 指定来源、设计、模式、C27 详细行号、引脚、波形完整信号名、时钟和窗口。时间以整数 ps 表示。debug_sha256 与 wave_sha256 是两个输入文件原始字节的 SHA-256。修改示例时将新的清单另存。
- **先由工程师确认映射。** 同一条 DRC 的 pin 和波形中的信号名可能不同。摘要只能标识输入，不能证明来自同一版网表、同一模式、同一份图样或同一延时配置。仿真数据的 origin 填 simulation。不要把合成波形配到工程日志。
- 默认 `--backend wave-mcp`。选 `wellen` 可直接读取 VCD 或 FST。选 `both` 时，比较两者在窗口中的目标信号、时钟跳变和时钟沿读数。若不一致，返回 INCONCLUSIVE。输出中 levels_ps 第一项表示窗口起点电平。
- Wave MCP 只收到临时副本的路径和选定的查询参数。原型限用 prepare_session、signal_values、sample_at_clock。测试指定版本中，窗口起点在低电平中间时，采样表可能缺第一个上升沿。若仅此一项缺失，额外查询该时刻的时钟及信号，校验成功后在 mcp_first_edge_point_read_ps 记录时间。
- PULSE_CANDIDATE 表示在该窗口读到了完整的电平往返。程序没有判断该脉冲是否违反时序要求。NO_COMPLETE_PULSE_IN_WINDOW 只描述本窗口。单边跳变、X/Z、缺信号或查询降采样等情况返回 INCONCLUSIVE。退出码 0 表示读数比对完成，仍需查看 observation。退出码 2 表示输入、读取或一致性检查失败。所有情况都保留 OPEN。
- 适用于小型、可信的波形切片。每次查一个标量及一个标量时钟，最多 256 条记录，遇到降采样请缩小窗口。需要整数 ps 可表示的跳变。Wellen 路径保守要求所选信号或时钟的最后记录覆盖窗口终点。无法还原转储中丢失的事件、同一时间戳的 delta cycle 或模拟电气效应。

## 部署边界

这是一项本地实验。不要把 CLI 或通用 Wave MCP 的任意文件访问直接暴露给模型。输入目录和临时卷应由操作者控制。临时副本会占用额外空间，子进程拥有当前用户的文件权限，未提供操作系统级隔离。输出包含信号名和时间等项目信息。接入现有 Harness 时应由站点绑定只读证据、在受限账号内运行并通过站点和项目披露策略筛选结果。这个原型没有增加正式 MCP 工具，也没有发送数据给 Qwen。

如果使用 Questa，优先导出相关信号和时间窗的 VCD。已有 WLF 需要单独导出。本原型没有实现 WLF、FSDB 直读或单独 .hier 文件的搬运。腾讯上游的 [格式说明](https://github.com/Tencent/wave-mcp/blob/main/docs/SIMULATOR_COMPATIBILITY.md) 和 [FSDB 转换说明](https://github.com/Tencent/wave-mcp/blob/main/docs/FSDB_GUIDE.md) 可供站点适配参考。FSDB 转换需本地 FsdbReader 依赖。RTL 反向追踪、门级网表映射和大波形资源开销需另行验证。
