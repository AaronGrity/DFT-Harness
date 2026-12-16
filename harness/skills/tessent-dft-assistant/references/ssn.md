## SSN 块级插入 SSH EDT OCC 时钟设计
先确认当前 physical block 的 shift 时钟注入和 shift_only_mode。检查同一 DftSpecification 内的 ScanHost、Edt 和 Occ 是否连通。SSN 总线宽度与 EDT 通道数分别规划，不能仅因数值不同就判失败。依据为 Tessent Shell User’s Manual 2026.1，物理页 505–528。
## ICLNetwork 与 SSN Continuity 连通性仿真
ICLNetwork 通过只能证明已测 IJTAG 控制访问。再核查每条实际使用的 SSN 数据路径，在同一个 PDL mux 配置下验证 continuity 并进行重定向。先确认 pattern 名称和 miscompare，再比较网表、ICL、pipeline 延迟和时钟。依据为 Tessent Shell User’s Manual 2026.1，物理页 505–551。
## 层次化 retargeting SSN 重定向
核内 ATPG 产物与使用它的 gate 设计版本必须对应。确认 open_tsdb 指向正确子块，核对 read_design 的 view、add_core_instances 的实例和模式、read_patterns 的来源。对重复实例核查 OCComp 配置。OCComp 是片上比较，OCC 是片上时钟控制。依据为 Tessent Shell User’s Manual 2026.1，物理页 529–551。
## scan signoff 仿真 debug
按 parallel、loopback、serial_chain、serial_scan 分开定位。先确认数据通路，再查链的顺序、极性、长度及 capture 约束。记录第一处错配的周期、实例、测试模式、工具版本。向量数量、ATPG 覆盖率和仿真结论分开报告。
## MBIST MemoryBIST reduced_address_count 地址范围仿真
区分生成、ICLNetwork、算法仿真和制造测试。缩减地址的 signoff 仿真不能证明全地址制造测试，也不能验证未访问地址上的故障注入。检查算法、控制器和实际地址范围。依据为 Tessent MemoryBIST User’s Manual 2026.1，物理页 97–106。
## BIRA BISR repair 修复方案
BIRA 给出冗余分配方案。另验 BISR 传递到存储器、修复后重测和所选持久化机制。软修复检查上电后方案重载，硬修复检查读回与重载。依据为 Tessent MemoryBIST User’s Manual 2026.1，物理页 115–118、192–221。
## ATPG AU UD abort limit 与覆盖率
AU 表示当前约束或测试方法下无法生成测试，先查引脚、时钟和时序深度。仅增大 abort limit 不能解决 AU。UD 中的 UC 和 UO 则可能因搜索提前终止。ATPG effectiveness 不能替代 test_coverage。依据为 Tessent Scan and ATPG User’s Manual 2026.1，物理页 66–83。
