# Contributing to DFT Harness

[中文指南](#参与改进) · [Getting started](README.md) · [Knowledge cards](#author-a-knowledge-card) · [Architecture](ARCHITECTURE.md) · [License](LICENSE)

Please follow our [code of conduct](CODE_OF_CONDUCT.md). Report suspected vulnerabilities [privately](SECURITY.md).

## Review a pull request

Anyone with a GitHub account can join a [public review](https://github.com/AaronGrity/DFT-Harness/pulls). You can help without submitting code, joining a team or running a commercial EDA tool.

1. Open a PR and read the author's review question. Choose one claim to check. If the queue is empty, try the [C4 regression](harness/tests/console/test_light_facts.py#L40-L51) and [report a counterexample](https://github.com/AaronGrity/DFT-Harness/issues/new?template=01-dft-case.yml) if you find one.
2. In **Files changed**, compare the code with a test or a small counterexample. If you run a contributor's code, use an isolated environment without credentials or design data.
3. Comment on the relevant line. State what you checked, what you observed and what remains untested. If the comment is pending, submit your review using **Comment** so the author can see it.

> I checked the C4 count. The two largest groups share an endpoint, so together they reach three of four endpoints (75%). Could we also test two disjoint groups? I only read the diff.

| Area | A useful review question |
| --- | --- |
| [ATPG](harness/tests/console/test_light_prompt.py#L643-L652) | Can a transition query return a stuck-at percentage? |
| [Waveforms](harness/tests/console/test_console_wave.py) | Can the viewer show a pulse between two sampling edges? |
| [Flow planning](harness/tests/flow/test_flow_spec.py) | Does an explicit exclusion survive when another feature depends on it? |
| [Agent integration](harness/tests/advice/test_host_setup.py) | Can an answer include evidence outside the selected project? |

**Want to review regularly?** [Volunteer by topic](https://github.com/AaronGrity/DFT-Harness/issues/new?template=03-reviewer.yml) in a public Issue. Keep `[Reviewer]` in the title. While it is open, maintainers can [find volunteers](https://github.com/AaronGrity/DFT-Harness/issues?q=is%3Aissue+is%3Aopen+in%3Atitle+%22%5BReviewer%5D%22) and mention a matching reviewer on a PR with a specific question. Close your Issue to opt out. You can skip any request.

Maintainers handle merges. Volunteering grants no write access. A code review does not certify a chip design for tapeout.

## Share a case

A single synthetic log line can expose a parser bug. On GitHub, choose **Issues → New issue**. English and Chinese are welcome.

| What you have | Where to start |
| --- | --- |
| A result you can reproduce | **DFT case / 复现问题**. Include the smallest input, the command and the difference between expected and actual results. |
| A missing check, a workflow idea or an unclear instruction | **Workflow idea / 改进建议**. Describe the decision an engineer needs to make and what a useful result would show. |
| A fix or test | Fork the repository, commit your changes on a branch and open a PR against `main`. Link a related Issue if one exists. |

If an Issue already describes your problem, add a **counterexample** to that thread. For instance, keep the clock fixed and change just one input edge. When a fix is available, rerun both cases and comment with the commit and the two outcomes. A 👍 on a matching Issue also helps us see which checks matter to you.

## Turn a report into a regression

The [fault model tests](harness/tests/console/test_light_prompt.py#L643-L659) use two synthetic logs. With only a stuck-at report, asking for transition coverage must withhold `94.25%`. Asking for stuck-at coverage must then show it. The second test reverses the queries with a transition-only report of `88.50%`.

Run both tests from the repository root. Replace `python3.9` with your Python 3.9+ interpreter if needed.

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

## Author a knowledge card

Knowledge cards are short, reviewable engineering notes. Do not package complete Tessent manuals, customer cases, raw logs, credentials or site paths. Use a Markdown file under `harness/skills/tessent-dft-assistant/references/` and add it to the explicit allowlist in `harness/build.py`.

Every card uses the frontmatter fields `id`, `title`, `domain`, `topic`, `versions`, `design_types`, `evidence` and `status`. Use `status: draft` while writing and `status: reviewed` only after an independent review. `deprecated` and `conflict` remain visible to validation but are excluded from default lookup. Evidence must be `authored-engineering-note`, `vendor-locator`, `site-reviewed`, `synthetic-example` or `user-local-document`. A vendor locator must identify a concrete manual or release section.

Debug playbooks must include non-empty sections named `Candidate causes`, `First checks`, `How to falsify each candidate`, `Evidence that remains insufficient` and `Recheck and stop conditions`. Keep commands version-qualified or describe how to verify them in the installed tool. Never turn a symptom, a model inference or a synthetic example into project evidence.

Run these checks before opening a PR.

```sh
cd harness
python3.9 -EsB -m unittest discover -s tests/advice -p 'test_knowledge.py' -v
python3.9 -B agent.py knowledge check
cd ..
make test-smoke
```

The release build rejects any Markdown reference that is not in the explicit allowlist. Reviewers should check the card source class, version scope, safety scan, required sections and whether the proposed check can falsify its candidate causes.

## 参与改进

[中文首页](README.zh-CN.md) · [按改动找代码](ARCHITECTURE.md#按改动找代码) · [构建与验证](docs/development.md)

请遵守[社区行为准则](CODE_OF_CONDUCT.md)。发现潜在安全漏洞时，请按[安全报告指南](SECURITY.md)私下提交。

一行合成日志也能帮我们找出解析错误。在 GitHub 选择 **Issues → New issue**，中文和英文都欢迎。

| 你手上有什么 | 从哪里开始 |
| --- | --- |
| 可以复现的误判或漏检 | 选 **DFT case / 复现问题**。给出最小输入、命令、预期结果和实际差异。 |
| 想补充的检查、缺少的流程或看不懂的文档 | 选 **Workflow idea / 改进建议**。说明你需要做什么判断，希望看到什么结果。 |
| 已写好的修复或测试 | Fork 仓库，在新分支上提交改动，向 `main` 发起 PR。如果有相关 Issue，请附上链接。 |

已有相同 Issue 时，可以在原帖里补一个**反例**。比如保持时钟不变，只移动一个输入信号的跳变沿。修复后再跑两组案例，回复提交号和两组结果。没有新案例时，也可以在相关 Issue 下点 👍，让维护者了解大家最需要哪些检查。

### 参与代码评审

有 GitHub 账号就可以参与[公开 PR 的评审](https://github.com/AaronGrity/DFT-Harness/pulls)。无需先提交代码、加入团队或安装商业 EDA 工具。

1. 看看作者最想请人核对什么，挑一个熟悉的问题即可。暂时没有 PR 时，可以先读 [C4 回归测试](harness/tests/console/test_light_facts.py#L40-L51)，发现漏掉的情况就[提交一个合成反例](https://github.com/AaronGrity/DFT-Harness/issues/new?template=01-dft-case.yml)。
2. 打开 **Files changed**，对照测试或自己构造的反例检查改动。如果要运行贡献者的代码，请使用没有凭据和设计资料的隔离环境。
3. 在相关行留言，写清核对了什么、观察到什么、还有哪些情况没验证。如果评论处于待提交状态，请选 **Comment** 并提交评审，作者才能看到。

> 我看了 C4 的计数。最大的两组共享一个端点，去重后覆盖 4 个端点中的 3 个，75% 算对了。能否再补一组完全不重叠的输入？这次只读了代码。

| 你熟悉的方向 | 可以先看一个问题 |
| --- | --- |
| [ATPG](harness/tests/console/test_light_prompt.py#L643-L652) | 查询 transition 时，会不会误报 stuck-at 的覆盖率？ |
| [波形](harness/tests/console/test_console_wave.py) | 两个采样沿之间的短脉冲能否显示？ |
| [流程规划](harness/tests/flow/test_flow_spec.py) | 如果另一项功能依赖已明确排除的步骤，规划器会怎样处理？ |
| [Agent 接入](harness/tests/advice/test_host_setup.py) | 回答会不会混入当前工程范围之外的证据？ |

**愿意长期参与？** 可以[按方向报名](https://github.com/AaronGrity/DFT-Harness/issues/new?template=03-reviewer.yml)。报名 Issue 公开可见，请在标题中保留 `[Reviewer]`。维护者可以[查找仍在报名的志愿者](https://github.com/AaronGrity/DFT-Harness/issues?q=is%3Aissue+is%3Aopen+in%3Atitle+%22%5BReviewer%5D%22)，在相关 PR 里提及一位合适的人，并说明想请对方核对什么。忙时可以跳过，关闭自己的报名 Issue 即可停止接收新的点名邀请。

代码合并由维护者负责。报名不授予仓库写权限，代码评审也不代表工程流片签核。

### 把一次反馈变成回归测试

[故障模型测试](harness/tests/console/test_light_prompt.py#L643-L659)用了两份合成日志。只有 stuck-at 报告时，问 transition 覆盖率应当隐去 `94.25%`，再问 stuck-at 才显示这个数字。第二个测试只提供 transition 报告，先问 stuck-at，再问 transition，验证 `88.50%` 只出现在后一次回答中。从仓库根目录运行[上面的命令](#turn-a-report-into-a-regression)即可复现。按需将 `python3.9` 换成本机的 Python 3.9+ 解释器。

也可以从 [C4 分组](harness/tests/console/test_light_facts.py)、[波形对照](harness/tests/console/test_console_wave.py)或[流程需求](harness/tests/flow/test_flow_spec.py)入手。找一个接近的测试，修改一个输入，写清哪些结果应该变、哪些应该保持不变。

### 提交前

1. **复现问题。** 写清命令、相关工具版本、预期结果和实际结果。只提交从零构造的合成日志、波形或工程描述。请勿改名使用或摘录真实项目、摘要和厂商示例。[查看复验步骤](docs/development.md#示例来源与复验)。可以参考[首页的 C27 案例](README.zh-CN.md)，分别给出有复位脉冲和无脉冲的结果。
2. **保护工程资料。** 只提交有权公开的内容。请勿在 Issue、截图或提交记录中包含客户网表、真实波形、商业工具手册、现场路径、凭据或作业归档。
3. **验证改动。** 修复缺陷时，补一个能在修复前复现问题的测试。在 Linux 和 Python 3.9+ 环境下，从仓库根目录运行 `make test-smoke`。修改文档时，说明检查过的命令或链接即可。
4. **提交 PR。** 先 Fork 仓库，把改动推送到自己 Fork 的分支，再向本仓库的 `main` 提交 PR。说明改动、测试结果和未验证的范围。请区分合成测试和实际调用商业 EDA 工具得到的结果。

GitHub Actions 会为每个 PR 运行 `make test-smoke`。首次贡献可能需要等待维护者批准运行。合并社区贡献前，维护者会审核最新改动，确认 **DFT smoke tests** 通过并处理完审核意见。如需修改，继续推送到原分支即可更新 PR。

提交前，请确认有权按 [Apache License 2.0](LICENSE) 提供相关内容，并保留适用的第三方许可和署名声明。

### 编写知识卡片

知识卡片应是短小、可审阅的工程笔记。不要打包完整 Tessent 手册、客户案例、原始日志、凭据或现场路径。文件放在 `harness/skills/tessent-dft-assistant/references/`，并加入 `harness/build.py` 的显式白名单。

每张卡片的头部包含 `id`、`title`、`domain`、`topic`、`versions`、`design_types`、`evidence` 和 `status`。编写时使用 `status: draft`，独立评审通过后才使用 `status: reviewed`。`deprecated` 和 `conflict` 会参加校验，但默认检索不会把它们当作权威卡片。`evidence` 必须是 `authored-engineering-note`、`vendor-locator`、`site-reviewed`、`synthetic-example` 或 `user-local-document`，其中 vendor locator 必须给出具体手册或版本章节。

Debug playbook 必须包含以下五个非空 section：`Candidate causes`、`First checks`、`How to falsify each candidate`、`Evidence that remains insufficient` 和 `Recheck and stop conditions`。命令若与版本相关，应写清验证方式。不要把症状、模型推断或合成案例写成项目证据。

提交 PR 前运行：

```sh
cd harness
python3.9 -EsB -m unittest discover -s tests/advice -p 'test_knowledge.py' -v
python3.9 -B agent.py knowledge check
cd ..
make test-smoke
```

发行构建会拒绝没有加入显式白名单的 Markdown。评审时检查来源分类、版本范围、安全扫描、必需 section，以及每项检查是否能够证伪对应候选根因。
