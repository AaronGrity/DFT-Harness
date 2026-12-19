---
id: methodology.atpg.contract
title: ATPG contract and coverage
domain: methodology
topic: atpg
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

先固定 fault model、测试模式、时钟和 X 策略，再比较 coverage、未检测故障分类和 pattern 数量。coverage 只有在输入事实、约束和仿真状态一致时才有意义。

## Review points

分别核对 fault list、约束、黑盒、未初始化状态、链访问和 pattern export。对每个 coverage 缺口记录候选根因和可证伪检查。
