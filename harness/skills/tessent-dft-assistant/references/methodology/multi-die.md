---
id: methodology.multi-die.assembly
title: Multi-die DFT assembly
domain: methodology
topic: multi-die
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

先定义 die、interposer 或 package 级对象、装配构型、访问入口和方向。2.5D、3D 与普通单 die flow 使用同一事实模型，差异必须写在拓扑和访问约束中。

## Review points

核对 die identity、接口宽度、方向、延迟、reset、power intent 和每个构型的 pattern 选择。不要把单 die 通过推断为装配级通过。
