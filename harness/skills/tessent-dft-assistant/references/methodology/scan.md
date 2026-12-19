---
id: methodology.scan.architecture
title: Scan architecture planning
domain: methodology
topic: scan
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

从测试目标、压缩预算、链长、时钟域、功耗和物理限制反推 scan partition。2.5D 和 3D 设计还要显式区分 die 内链、die 间访问和封装级入口。

## Review points

核对 scan enable、test mode、clock mux、reset、隔离和链端口的可观测性。检查链平衡、pattern 数量趋势和 shift/capture 时序假设。
