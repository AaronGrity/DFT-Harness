---
id: methodology.occ.clock-control
title: OCC clock control review
domain: methodology
topic: occ
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

明确 capture clock 的来源、选择条件、脉冲数量、test mode、clock domain crossing 和 reset 行为。区分功能时钟、scan shift 时钟与 capture 时钟。

## Review points

检查 clock mux 的互斥性、脉冲宽度、同步释放和 gate-level 延迟。任何 OCC 结论都要有波形或仿真事实支持。
