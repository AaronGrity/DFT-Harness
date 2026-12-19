---
id: tessent.shell.session-basics
title: Tessent Shell session basics
domain: tessent
topic: shell-session
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Session contract

开始前确认当前工作目录、输入网表、库、top、design context、模式和工具版本。让脚本显式检查前置对象是否存在，避免把上一次 session 的状态当作本次输入。

## Review points

将 setup、load、insert、analyze、export 等阶段分开记录。每一步只写入声明过的输出，输出文件名和 manifest 必须能追溯到输入。

## Recovery

发生异常时保留退出状态、工具版本、阶段标识和受控摘要。先重开干净 session 复现，再修改一个变量。
