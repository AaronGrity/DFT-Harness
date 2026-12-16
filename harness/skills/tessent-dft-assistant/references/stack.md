## 3D IC Stack 架构评审 IEEE 1838 PTAP STAP
针对 wire-only stack，在 die 内完成 DFT 插入。按封装入口、下层 STAP、上层 PTAP 逐层检查串行访问、TDO 返回、复位和时钟，另查 SSN/FPP 两方向数据和 pipeline。核对 interface、ICL 与 BSDL 交接。依据为 Tessent Multi-die User’s Manual 2026.1，物理页 160–176。
## D2D die-to-die 互连 ATPG 与 internal retarget 重定向
互连测试需要在 stack 层按实际装配组合 die external 与适用的 parent external 模式，检查 graybox 变体、时钟和 SSN 路径并重新生成 ATPG。已隔离的 internal patterns 才进入对应重定向流程。中层与完整堆叠要各自选择正确的顶层边界。依据为 Tessent Multi-die User’s Manual 2026.1，物理页 172–184。
## Coverage 覆盖率分析
比较同一 fault model、mode、design_id 下的 test_coverage 和 fault_coverage。对 total 与 total relevant 分列，记录排除故障和 AU 分类。先核实故障总体、约束和屏蔽是否变化，再分析覆盖率差异。缺少项目门槛时只报告数值。
## DRC 规则与失败恢复
记录首个错误的行号、规则、对象和当前上下文，对照同版本手册。区分 Error、Warning 和 set_drc_handling ignore。工具退出非零时保留原始日志与退出码，在副本验证修改，严禁用其他重试的退出码补齐。切换门级视图时检查 TSDB 生产阶段及其交付物。
## 重试、仿真通过与退出码证据
日志、命令、输入散列和原生退出码必须属于同一次尝试。缺少退出码时保留仿真观测值，并将严格验收标记为证据不完整。独立复验记录不能替换原始状态。
## Library Compiler 综合崩溃 exit 139
先区分生成 cells.db 的 lc_shell 和读取数据库的 dc_shell。生成进程出现段错误时，不以文件存在判成功。隔离输出，独立读回并与 Liberty 比对库名、单元清单和目标工艺，保留编译失败证据。只核对单元名无法证明时序模型一致。
