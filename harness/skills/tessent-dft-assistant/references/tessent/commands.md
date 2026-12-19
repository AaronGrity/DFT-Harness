---
id: tessent.shell.command-locator
title: Tessent command locator
domain: tessent
topic: command-reference
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Use

先根据任务确定对象、当前 design context、访问层级和 release，再从对应版本的 Shell Reference Manual 查找命令。检索结果需要记录手册版本、章节标题和适用对象。

## Review points

确认命令是查询、修改还是生成动作。确认它是否要求先加载 design、建立 context 或切换模式。将命令输出与设计事实和 flow manifest 交叉核对。

## Safe practice

卡片不承诺跨版本命令参数。运行前先在隔离的工作目录做 dry run 或查询等价物，并保存工具版本和输入清单。
