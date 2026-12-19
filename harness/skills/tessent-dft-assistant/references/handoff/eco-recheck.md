---
id: handoff.eco.recheck
title: ECO recheck contract
domain: handoff
topic: eco-recheck
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

ECO 后先识别受影响的逻辑、时钟、复位、链、访问路径和 pattern。把变更范围映射到 DFT 依赖图。

## Review points

重跑直接受影响的 DRC、链检查、pattern 仿真和 coverage 观察点，再确认未受影响区域的回归证据仍引用同一版本。

## Stop condition

无法证明 ECO 前后输入或输出关系时，不沿用旧 signoff，建立新的证据链。
