---
id: methodology.mbist.memory-contract
title: MBIST memory contract
domain: methodology
topic: mbist
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

为每个 memory instance 固定端口、算法、地址范围、repair 或 redundancy 策略、时钟和测试模式。缩减地址仿真不能代表全地址制造测试。

## Review points

核对 controller、memory wrapper、初始化、读写时序、算法阶段和结果汇总。对未覆盖的地址或模式明确标为证据缺口。
