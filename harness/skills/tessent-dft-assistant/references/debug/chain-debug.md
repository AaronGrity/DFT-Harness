---
id: debug.chain.playbook
title: Scan chain debug playbook
domain: debug
topic: chain-debug-playbook
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Candidate causes

候选包括链端点顺序、链长、wrapper bypass、压缩通道、串并转换方向、时钟和 reset。3D 设计还包括 die 间入口和装配拓扑。

## First checks

从 chain inventory 和设计版本开始，核对每条链的端点、长度、模式、shift clock 和观察点。再用最小 pattern 确认 shift 方向。

## How to falsify each candidate

用单链、短 pattern 或已知序列隔离问题。比较预期移位位置和第一个偏移位置，逐一排除 wrapper、压缩和 die 间路径。

## Evidence that remains insufficient

只有总链数或最终 fail 不足以确定哪条链错位。没有链清单、模式和时钟窗口时不能修改网表。

## Recheck and stop conditions

修复后重跑 inventory、shift、capture 和必要的压缩路径检查。若拓扑或库事实缺失，停止更改并请求设计 owner 补充。
