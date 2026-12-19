---
id: debug.drc.playbook
title: DRC investigation playbook
domain: debug
topic: drc-playbook
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Candidate causes

常见候选包括约束缺失、时钟或复位识别错误、层级 context 错误、插入顺序不一致、库或版本差异。

## First checks

先固定失败阶段和第一条可重复的 DRC 标识，核对 top、当前 context、时钟、复位、模式、输入摘要和工具版本。再确认违规对象是否来自预期层级。

## How to falsify each candidate

用受控的单变量重跑区分约束、context 和版本因素。若清洁输入仍在同一对象复现，降低“偶发资源问题”的优先级。

## Evidence that remains insufficient

仅有汇总计数、截图或一句错误描述不足以决定根因。没有输入 manifest、违规对象和复现阶段时不能关闭 DRC。

## Recheck and stop conditions

修复后重跑原阶段及其直接下游检查。若工具版本或设计事实未闭合，停止 signoff 建议并列出缺失证据。
