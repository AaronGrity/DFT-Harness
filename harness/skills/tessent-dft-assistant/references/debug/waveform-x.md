---
id: debug.waveform.x-playbook
title: Waveform X investigation playbook
domain: debug
topic: waveform-x-playbook
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Candidate causes

候选包括未初始化寄存器、三态或冲突驱动、clock/reset 未生效、X masking 配置、门级延迟和不匹配的仿真模型。

## First checks

定位第一个 X 的时间、层级、信号方向和上游驱动。对齐 Questa 波形中的 test mode、scan enable、clock、reset、capture window 和相关控制信号。

## How to falsify each candidate

沿驱动树向上追踪，在同一时间窗比较 RTL、门级或模型波形。改变一个候选控制条件后重新记录波形，若第一个 X 不移动才支持该候选。

## Evidence that remains insufficient

单个截图、末端 X 或没有时间基准的文本不足以定位根因。必须知道采样窗口、仿真层级和信号来源。

## Recheck and stop conditions

修复后从相同 reset 和 pattern 起点重放，并检查第一个 X 是否消失以及下游观察点是否恢复。若缺少可读波形或模型版本，停止推断。
