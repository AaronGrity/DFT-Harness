---
id: debug.playbooks.evidence
title: DFT debug playbook evidence policy
domain: debug
topic: debug-playbook-policy
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Candidate causes

调试流程常见误区包括把症状当根因、混用不同 run 的波形、跳过第一个异常、忽略版本和把工具报告当作设计事实。

## First checks

先建立 run identity、设计版本、工具版本、输入摘要、模式、时间窗口和问题分类。每个候选根因都要有一项能使它失败的检查。

## How to falsify each candidate

优先使用最小复现和单变量实验。记录预期变化和实际变化，避免同时修改脚本、约束和网表。

## Evidence that remains insufficient

没有可重放输入、波形或报告来源时，只能给出候选列表，不能写成已确认根因。

## Recheck and stop conditions

修复后重跑原始观察点和直接依赖，更新证据索引。超过证据范围时停止并升级给对应工具、设计或验证 owner。
