---
id: methodology.ijtag.access-contract
title: IJTAG access contract
domain: methodology
topic: ijtag
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Scope

从 ICL 网络、TAP 或上游入口、instrument instance、PDL 操作和 reset 行为定义访问契约。确认层级和装配配置与当前 die 视图一致。

## Review points

区分 ICL 可解析、网络可连通、instrument 可选择和 PDL 可执行四个层次。任何一个层次缺证据都不能宣称 IJTAG 完整通过。
