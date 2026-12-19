---
id: debug.coverage.playbook
title: Coverage anomaly investigation playbook
domain: debug
topic: coverage-playbook
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Candidate causes

候选包括 fault model 不同、约束过强、黑盒或 X 处理、不可控或不可观测点、pattern 未执行、版本差异和报告聚合错误。

## First checks

固定 fault list、模式、约束、工具版本、pattern 数量和 coverage 报告来源。分开查看未检测、不可测试、被约束和被 mask 的分类。

## How to falsify each candidate

对单一 fault 类别放宽一个约束或改变一个模型选项并重算，观察分类是否移动。若 coverage 变化与输入变更无关，检查报告聚合和对象映射。

## Evidence that remains insufficient

单个百分比不能解释缺口。没有 fault 分类、约束摘要和可复现的 run identity 时不应归因于设计本身。

## Recheck and stop conditions

修复后重新生成 fault list、pattern 和仿真证据，并比较分类变化。对仍未闭合的类别保留风险项。
