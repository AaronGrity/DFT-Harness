---
id: tessent.shell.common-errors
title: Common Tessent failure classes
domain: tessent
topic: failure-triage
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Triage

先区分输入事实错误、context 或模式错误、工具版本差异、约束冲突和资源问题。错误文本只说明现象，不能单独证明根因。

## First checks

核对 top、库、时钟、复位、层级、当前 design context、模式和输入文件摘要。再确认失败阶段是否真的使用了预期输入。

## Evidence

保留最小复现、阶段输入清单、工具版本和第一处可重复的异常。修复后必须重新执行受影响阶段以及依赖它的下游检查。
