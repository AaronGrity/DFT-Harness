---
id: tessent.release.version-matrix
title: Tessent release version matrix
domain: tessent
topic: version-control
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Use

把 Tessent release、补丁级别、目标库版本和脚本版本作为一组事实管理。命令行为、报告字段、数据库格式和 EDT 或 MBIST 选项都可能随 release 改变。

## Review points

在每个 run receipt 中记录实际工具版本。对版本敏感的步骤同时保存手册章节或经审阅的迁移说明。禁止用相邻 release 的成功结果替代当前 release 的验证。

## Stop condition

如果版本、库或脚本来源无法闭合，停止生成 signoff 结论，只输出待补事实和最小复现步骤。
