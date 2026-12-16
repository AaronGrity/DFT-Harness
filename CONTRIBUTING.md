# Contributing to DFT Harness

[中文指南](#参与改进) · [Getting started](README.md) · [Architecture](ARCHITECTURE.md) · [License](LICENSE)

Please follow our [code of conduct](CODE_OF_CONDUCT.md). Report suspected vulnerabilities [privately](SECURITY.md).

## Share a case

A single synthetic log line can expose a parser bug. On GitHub, choose **Issues → New issue**. English and Chinese are welcome.

| What you have | Where to start |
| --- | --- |
| A result you can reproduce | **DFT case / 复现问题**. Include the smallest input, the command and the difference between expected and actual results. |
| A missing check, a workflow idea or an unclear instruction | **Workflow idea / 改进建议**. Describe the decision an engineer needs to make and what a useful result would show. |
| A fix or test | Open a pull request and link a related Issue if one exists. |

If an Issue already describes your problem, add a **counterexample** to that thread. For instance, keep the clock fixed and change just one input edge. When a fix is available, rerun both cases and comment with the commit and the two outcomes. A 👍 on a matching Issue also helps us see which checks matter to you.

## Turn a report into a regression

Suppose a log contains only a stuck-at report with `97.94%` test coverage. Ask for transition coverage first, then stuck-at coverage. Only the second answer should contain `97.94%`. [The existing test](harness/tests/console/test_light_prompt.py#L643-L652) checks both directions.

Run this test from the repository root. Replace `python3.9` with your Python 3.9+ interpreter if needed.

```sh
(
  cd harness
  python3.9 -EsB -m unittest -v \
    -k wrong_fault_model \
    tests.console.test_light_prompt
)
```

Other places to contribute include [C4 grouping](harness/tests/console/test_light_facts.py), [waveform comparison](harness/tests/console/test_console_wave.py) and [flow requirements](harness/tests/flow/test_flow_spec.py). Pick a test close to your case, change one input and assert what must change or stay the same.

## Before submitting

1. **Reproduce the behavior.** Include the command, tool version if relevant, expected result and actual result. Only use synthetic inputs written from scratch. Do not rename or excerpt real designs, reports, hashes or vendor examples. For example, the [C27 case](README.md) compares a reset pulse with a control trace.
2. **Protect design data.** Use only material you have permission to publish. Keep customer netlists, real waveforms, tool manuals, site paths, credentials and job archives out of issues, screenshots and commits.
3. **Verify the change.** For a bug fix, add a regression that fails before the fix. Run `make test-smoke` from the repository root on Linux with Python 3.9+. See the [build guide](docs/development.md) for Rust and optional integrations. Documentation fixes can include the command or link you checked.
4. **Open a pull request.** Fork the repository, push your changes to a branch in your fork and open a PR against `main`. Explain what changed, what you tested and any checks you could not run. Distinguish a synthetic test from a result obtained with a licensed EDA tool.

GitHub Actions runs `make test-smoke` on each PR. First-time contributors may need to wait for a maintainer to approve the run. Before merging a community contribution, the maintainer reviews the latest changes, checks that **DFT smoke tests** passed and resolves outstanding review threads. Push follow-up commits to the same branch to update your PR.

Only submit contributions you are authorized to offer under the [Apache License 2.0](LICENSE). Retain applicable third-party license and attribution notices.

## 参与改进

[中文首页](README.zh-CN.md) · [按改动找代码](ARCHITECTURE.md#按改动找代码) · [构建与验证](docs/development.md)

请遵守[社区行为准则](CODE_OF_CONDUCT.md)。发现潜在安全漏洞时，请按[安全报告指南](SECURITY.md)私下提交。

一行合成日志也能帮我们找出解析错误。在 GitHub 选择 **Issues → New issue**，中文和英文都欢迎。

| 你手上有什么 | 从哪里开始 |
| --- | --- |
| 可以复现的误判或漏检 | 选 **DFT case / 复现问题**。给出最小输入、命令、预期结果和实际差异。 |
| 想补充的检查、缺少的流程或看不懂的文档 | 选 **Workflow idea / 改进建议**。说明你需要做什么判断，希望看到什么结果。 |
| 已写好的修复或测试 | 可以直接提交 PR。如果有相关 Issue，请附上链接。 |

已有相同 Issue 时，可以在原帖里补一个**反例**。比如保持时钟不变，只移动一个输入信号的跳变沿。修复后再跑两组案例，回复提交号和两组结果。没有新案例时，也可以在相关 Issue 下点 👍，让维护者了解大家最需要哪些检查。

### 把一次反馈变成回归测试

假设日志中只有 stuck-at 报告，测试覆盖率为 `97.94%`。先问 transition，再问 stuck-at。只有第二次回答应该出现 `97.94%`。[现有测试](harness/tests/console/test_light_prompt.py#L643-L652)会核对这两次回答。从仓库根目录运行[上面的命令](#turn-a-report-into-a-regression)即可复现。按需将 `python3.9` 换成本机的 Python 3.9+ 解释器。

也可以从 [C4 分组](harness/tests/console/test_light_facts.py)、[波形对照](harness/tests/console/test_console_wave.py)或[流程需求](harness/tests/flow/test_flow_spec.py)入手。找一个接近的测试，修改一个输入，写清哪些结果应该变、哪些应该保持不变。

### 提交前

1. **复现问题。** 写清命令、相关工具版本、预期结果和实际结果。只提交从零构造的合成日志、波形或工程描述。请勿改名使用或摘录真实项目、摘要和厂商示例。[查看复验步骤](docs/development.md#示例来源与复验)。可以参考[首页的 C27 案例](README.zh-CN.md)，分别给出有复位脉冲和无脉冲的结果。
2. **保护工程资料。** 只提交有权公开的内容。请勿在 Issue、截图或提交记录中包含客户网表、真实波形、商业工具手册、现场路径、凭据或作业归档。
3. **验证改动。** 修复缺陷时，补一个能在修复前复现问题的测试。在 Linux 和 Python 3.9+ 环境下，从仓库根目录运行 `make test-smoke`。修改文档时，说明检查过的命令或链接即可。
4. **提交 PR。** 先 Fork 仓库，把改动推送到自己 Fork 的分支，再向本仓库的 `main` 提交 PR。说明改动、测试结果和未验证的范围。请区分合成测试和实际调用商业 EDA 工具得到的结果。

GitHub Actions 会为每个 PR 运行 `make test-smoke`。首次贡献可能需要等待维护者批准运行。合并社区贡献前，维护者会审核最新改动，确认 **DFT smoke tests** 通过并处理完审核意见。如需修改，继续推送到原分支即可更新 PR。

提交前，请确认有权按 [Apache License 2.0](LICENSE) 提供相关内容，并保留适用的第三方许可和署名声明。
