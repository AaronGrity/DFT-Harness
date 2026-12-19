---
id: handoff.block.delivery
title: Block DFT delivery contract
domain: handoff
topic: block-delivery
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Delivery fields

交付应包含设计版本、工具版本、输入 manifest、top 和 context、测试模式、链或访问图摘要、报告索引、未解决风险和 owner。

## Review points

分别检查插入结果、DRC、链连通性、ATPG 或 MBIST 结果、pattern 输出和仿真证据。任何只在局部视图验证的内容都要标明范围。

## Stop condition

缺少可追溯输入、版本或失败分类时，交付状态只能是待补证据。
