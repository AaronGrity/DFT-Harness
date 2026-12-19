---
id: debug.first-miscompare.playbook
title: First miscompare investigation playbook
domain: debug
topic: first-miscompare-playbook
versions: 2025.4,2026.1
design_types: flat,2.5d,3d
evidence: authored-engineering-note
status: reviewed
---
## Candidate causes

候选包括 pattern 与网表版本不一致、链移位错位、capture clock 或 reset 差异、mask 错误、X 传播和 serializer 或接口方向错误。

## First checks

固定 pattern identity、fault model、设计版本和第一个错配时间。比较 expected、observed、scan channel、cycle、模式控制和相关波形。

## How to falsify each candidate

从第一个错配向前回溯一个 shift 或 capture 区间。先重放不带修改的输入，再逐一切换版本、mask 或控制约束。

## Evidence that remains insufficient

最后一个错配、总体 fail 数和人工猜测不足以证明链位移或时钟问题。

## Recheck and stop conditions

根因修复后必须确认第一个错配位置、后续错配数量和相关控制波形都一致。无法重放同一 pattern 时不输出确定性结论。
