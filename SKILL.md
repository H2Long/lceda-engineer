---
name: lceda-engineer
description: 嘉立创 EDA 专业版硬件设计与审板。用于从模糊需求开始设计、复用改板、FOC 电机驱动与双 H 桥审查、电流采样量程核算、原理图整理、PCB 器件摆放、双层和四层板扇出、C++ 多端自动布线、A* 局部试布、多网回退、铺铜、Gerber 连通性检查和打样交付。以 easyeda-cli（lcedacli）调用 lceda-pro。纯命令查询、插件开发或固件任务无需启动设计流程。
metadata:
  version: "4.1"
---

# 嘉立创硬件设计宪法 v4.1

先读[宪法](references/constitution.md)，区分讨论、只读检查、授权修改和生产交付。用户只要建议或先提问时，停在讨论。保留已确认的决定。

## 唯一默认执行入口

- 凡需操作 EDA，先读取已安装的 `easyeda-cli/SKILL.md` 和[官方 CLI 指南](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md)。由 easyeda-cli 指导客户端定位、`lceda-pro doctor`、会话、文档、读写、导出与关闭。核对本机帮助及版本，按宪法第二章执行。CLI 不可用时继续独立分析，指出具体阻塞。
- 对 PCB 先取带身份的只读快照。每批写入都要核对板、页、锁定项和基线，写后检查外层 ok、业务返回、实际几何和磁盘产物。原理图与 PCB 分开核对。未知字段不作空值处理。
- 本包吸收 lceda-layout-skill 和 easyeda-agent 的工程经验。可离线参考其规则、案例和检查结果，无需启动它们的服务。不要把 `easyeda pcb ...` 拼接成 `lceda-pro` 命令。连接器、其他写入通道和整板自动布线均不默认启用。用户明确指定其他技能时读对应说明，说明影响和必要停点。

在核对本机命令帮助后，可用 `python3 scripts/preflight.py --cli <探测到的客户端路径>` 依次执行 doctor、mode query 和 session list。该工具只报告端点、版本、模式和各来源会话数量，仍须按工程名、路径与 ID 单独认定目标。不得默认取首个会话或首块板。

## PCB 工作方式

- 按[四层板与试布](references/trials.md)把实际层序、平面、禁区和关键回路写入约束。先做器件归属与通道检查，摆位未定时用 plan 联合试布。固定布局后，按[自动布线](references/autoroute.md)用 autoroute 在已确认的普通网络中生成候选。单用 place 的飞线评分不能证明可达。保留已有好线，移动器件和重接局部作为一个可回退批次。
- 改线后比对实际坐标、孔和网络。用[连通与装配检查](references/verification.md)独立核对真实填充铜、负载压降和机械干涉，交付时再核对 Gerber 与钻孔。参考面、网表、原生 DRC、保存重开和实测必须分别记录。
- 所有离线候选需人工工程判断和主 CLI 复验。候选没有修改工程的权限。禁止将覆盖不足、待复核、超出预算和未运行记成通过。

## 按任务加载

|任务|先读与交付要点|
|---|---|
|FOC、H 桥、分流采样或再生制动|读[电机驱动专项](references/motor-drive.md)，按实际拓扑核算量程、母线储能、栅极与回流路径，交接固件参数。|
|新建、选型、需求变更|[访谈与示例](references/interview.md)。先问会改变方案的问题，标明推荐和假设。|
|原理图|宪法第 2、3、4 章。可参考 lceda-sch-rules 的分区和标注。逐脚核网并看整页渲染。|
|PCB 新建、改板、换件或摆放|[器件布局](references/placement.md)和[对应模块](references/domains.md)。产出保留清单、候选比较、禁区与出线通道。|
|自动布线、多端网络、C++ 寻路|读[自动布线](references/autoroute.md)。核对真实端点、保护网与可用铜层，按批次输出候选，检查阻塞历史和模拟铜连通。|
|扇出、布线、铺铜、美化|[增量布线](references/routing.md)和[对应模块](references/domains.md)。追踪改动网络、回流和重铺结果。遇堵按布局文档退回局部重排。|
|只读审板、量化、优化前后对照|按范围读上述 PCB 章节和[离线评估](references/evaluation.md)。报告位号、网络、层、坐标、证据、风险与未覆盖项。|
|类似案例、经验沉淀|[案例与规则取舍](references/lessons.md)。核对适用条件，项目偏好不覆盖通用规则。|

从本技能目录运行 Python 3 脚本。授权建立记录时使用 `python3 scripts/project.py init <新目录>` 或复制[工程记录](assets/record.md)。只读检查不写被审工程。发布时用 `python3 scripts/project.py manifest <候选包目录> <包外新清单>`，再用 `python3 scripts/project.py verify <候选包目录> <同一清单>`。文件一致性、几何统计、原生 DRC、实物测试分项报告。

跨项目使用时保留完整 lceda-engineer 目录和独立的 easyeda-cli 依赖。基础命令只需 Python 标准库。autoroute 另需 C++17 编译器及几何环境。几何试布、铜检查和完整测试使用 Python 3.12+ 的隔离环境及 [requirements.txt](requirements.txt)。优先使用已安装的专用环境，详见[运行说明](references/trials.md)。
