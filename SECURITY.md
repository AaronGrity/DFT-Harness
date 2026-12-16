# Reporting a vulnerability in DFT Harness

[中文指南](#私下报告安全漏洞) · [Contributing](CONTRIBUTING.md)

If DFT Harness exposes restricted design data or runs a job without approval, [submit a private report on GitHub](https://github.com/AaronGrity/DFT-Harness/security/advisories/new). Use the same form for other suspected vulnerabilities. Keep the details and any proposed fix out of public Issues and pull requests while you coordinate disclosure with the maintainer.

Include as much of the following as you can safely share.

- The affected commit or version and the component you used, such as the CLI, MCP server or supervisor.
- The shortest steps that reproduce the behavior with synthetic data. If a safe reproduction is impractical, describe what you observed.
- The expected access or approval check, what actually happened and who could be affected.

Even in a private report, omit credentials, site paths, customer netlists, real logs and waveforms, vendor materials and job archives. Write sample inputs from scratch. For ordinary parser errors or workflow suggestions, [open an Issue](https://github.com/AaronGrity/DFT-Harness/issues/new/choose).

## 私下报告安全漏洞

如果发现 DFT Harness 泄露受限设计数据、未经批准就执行作业，或有其他疑似安全漏洞，请[在 GitHub 私下提交报告](https://github.com/AaronGrity/DFT-Harness/security/advisories/new)。请先和维护者协调披露时间，在此之前请勿在公开的 Issue 或 PR 中发布漏洞细节或修复方案。

请在安全的前提下尽量提供以下信息。

- 受影响的提交号或版本，以及使用的组件，例如命令行工具、MCP 服务或 supervisor。
- 用合成数据复现问题的最少步骤。如果难以安全复现，描述观察到的现象即可。
- 预期的访问限制或审批步骤、实际发生的情况，以及可能受影响的人。

即使是私下报告，也请勿附上凭据、现场路径、客户网表、真实日志和波形、厂商资料或作业归档。示例输入请从零构造。普通的解析错误或流程建议可以[提交 Issue](https://github.com/AaronGrity/DFT-Harness/issues/new/choose)。
