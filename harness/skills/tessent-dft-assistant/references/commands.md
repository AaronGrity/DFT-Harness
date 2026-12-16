## set_context
先选工作上下文，再明确 RTL 或 gate 设计标识。变更上下文后重新检查当前模式。 Tessent Shell Reference Manual 2026.1，物理页 2763–2770。
## set_current_design
读取库和设计后选择当前设计。与 set_current_mode 的测试模式分开核对。 Tessent Shell Reference Manual 2026.1，物理页 2788–2797。
## check_design_rules
执行 DRC。保留时钟、DFT 要求、当前系统模式、首次失败和规则处理设置。 Tessent Shell Reference Manual 2026.1，物理页 542–544。
## report_drc_rules
在相同的设计、模式和约束下完成 DRC 后再查看规则详情。对 C27，可用 report_drc_rules C27 -verbose 找到潜在毛刺节点与受影响的置位或复位端。多个模式的告警次数不能直接当作故障点数。Tessent Shell Reference Manual 2026.1，物理页 2050–2059。
## create_dft_specification
创建设计测试结构配置对象，先检查参数和控制路径，尚未完成硬件插入。 Tessent Shell Reference Manual 2026.1，物理页 614–632。
## process_dft_specification
处理配置并生成 DFT 逻辑。随后检查生成日志、模型和下游交付物。 Tessent Shell Reference Manual 2026.1，物理页 1680–1685。
## extract_icl
提取 IJTAG 描述，确认交付的 ICL 对应当前视图，按需要生成 IJTAG graybox。 Tessent Shell Reference Manual 2026.1，物理页 963–968。
## read_design
在消费者阶段核对 design_id 和 view，避免混用 interface、full 和不同 graybox。 Tessent Shell Reference Manual 2026.1，物理页 1730–1737。
## open_tsdb
载入上游 TSDB 供当前设计使用，核对目录与产物版本。输出路径由 set_tsdb_output_directory 控制。 Tessent Shell Reference Manual 2026.1，物理页 1665–1667。
## run_testbench_simulations
启动 testbench 仿真。核对启动数、结束队列、pass 与 fail，避免只检查进程状态。 Tessent Shell Reference Manual 2026.1，物理页 2605–2628。
## check_testbench_simulations
复核 pattern 级仿真状态，检查 unexpected 与 missing miscompares。 Tessent Shell Reference Manual 2026.1，物理页 548–554。
## set_current_mode
选择测试模式，对照生产者的模式和内部或外部测试边界。 Tessent Shell Reference Manual 2026.1，物理页 2803–2804。
## set_fault_type
声明故障模型。stuck 和 transition 的覆盖率要分开解释。 Tessent Shell Reference Manual 2026.1，物理页 2950–2958。
## create_patterns
生成 ATPG 图样。区分生成约束与写出供仿真的子集限制。 Tessent Shell Reference Manual 2026.1，物理页 681–688。
## write_patterns
写出图样或 testbench，确认格式、pattern set 和串并行方式。 Tessent Shell Reference Manual 2026.1，物理页 3629–3671。
## set_design_level
区分 physical block 与 chip，核对 wrapper 和顶层引脚约束。 Tessent Shell Reference Manual 2026.1，物理页 2828–2833。
## add_clocks
声明时钟，确认对象、周期、派生关系和测试阶段。 Tessent Shell Reference Manual 2026.1，物理页 131–142。
## read_cell_library
读取 Tessent 工艺库，区分综合数据库与仿真模型。 Tessent Shell Reference Manual 2026.1，物理页 1717–1718。
## read_verilog
读取 Verilog 源。核对 file list、工作目录和库模型。 Tessent Shell Reference Manual 2026.1，物理页 1821–1828。
## set_tsdb_output_directory
指定当前阶段写入位置，避免不同 block 的结果互相覆盖。 Tessent Shell Reference Manual 2026.1，物理页 3441–3442。
## report_config_data
查看配置对象，确认当前 wrapper 及其有效参数。 Tessent Shell Reference Manual 2026.1，物理页 1991–1996。
## add_core_instances
将实例和测试模式对应起来，核实装配边界及重复实例。 Tessent Shell Reference Manual 2026.1，物理页 154–163。
## read_patterns
读入源模式图样，核对来源、层次路径和读入约束。 Tessent Shell Reference Manual 2026.1，物理页 1787–1803。
## write_tsdb_data
持久化当前测试数据，核对下游阶段需要的模式和数据库。 Tessent Shell Reference Manual 2026.1，物理页 3699–3704。
