# 经验来源与复用边界

以下是从已有资料归纳的决策方法。示例成绩不代表当前工程结果。无需运行原工具或复制其工程文件。

|证据线索|可以迁移的经验|不能直接套用的部分|
|---|---|---|
|lceda-layout-skill 的 rules/LCEDA-RULES.md 第 4、5、10、12、13 节及 references 专项文档|枚举旋转、公共焊盘相对、先分配通道、先查手册图、用反例识别碎线和局部绕行|统一距离、特定电流对应的线宽、固定层数、所有主控居中、对所有长斜线一律判错|
|同包 cases/case4_foc_board2|先保留板框与锁定接口，再局部处理电源、时钟和回流。前后用同一板比较，复核安装孔、实际钻孔和禁铜|仅凭线段数、评分或一张顶层图推断工艺与电气正确|
|easyeda-agent 的 references/pcb-layout-conventions.md、pcb-layout.md 和 pcb-design-rules.md|核实真实插拔面与装配包络，按脚绑定外围，保留刚性子组，按层叠评估去耦，移动后重读|将不同封装的锚点、底层角度或示例默认间距搬到新板|
|同包 references/examples/260919-at32f415 中的布局与关键布线实例|CAN 支路即使外观对称，仍可能因终端阻值器件的方向产生飞线交叉。检查实际端点。晶振已连通也需核对周边净空。USB 重复焊盘要逐脚验证|考试指定的顶层限制、固定尺寸、旧晶振布局、场景专用保护环|
|同包 references/pcb-routing.md 与 examples/pcb-group-move|先试关键路径，别让全局网络打散外围。按失败网络追踪阻挡者，保留已验证铜，重载后再对账|假定另一套 CLI 子命令、连接状态或求解器在本机可用|
|dPianov2 改版记录|同工程多块板要核对 ID。确认立贴或卧贴、配套插头、针序和线束走向。保存成功后重开核图。询问双地桥效果不等于授权变更|把项目特定的尺寸、器件和单点接地方案当成所有板卡的默认值|

## 常见分歧

- **去耦与过孔**　同样的中心距可能对应完全不同的电感和回流。看实际电源脚、去耦焊盘与参考面连接，优先采用厂家布局图并预留可制造的过孔位置。
- **先布哪一组**　若供电通道只有一条，先保护它。若晶振出口会被挡住，先完成振荡子组。对竞争同一狭口的网络同时试走，不能只算第一条。
- **统一地或分地**　默认保持参考面连续，靠摆位控制回流。已有分网或明确单点要求时以该拓扑为约束，逐一排查旁路。禁止自动合并地网。
- **评分与真实结果**　工具对通孔的 TH、THT 命名、嵌入式槽、弧线、内电层和填充区域可能覆盖不全。记录对象计数和无法映射的类型，查错从原生回读开始。

## 新经验如何加入

把用户纠正、设计偏好、来自手册的约束、技术故障、可复现反例分别写入[项目记录](../assets/record.md)。附触发条件、修改前后数据、适用边界与复查步骤。外部分享前去除私有工程、坐标、截图和凭据，遵循授权。只有能说明适用场景和反例的经验才提议升级为通用规则。

## v3.0　外部方法与工程取舍

以下公开资料用于提取思路。脚本在本仓独立编写，不要求安装这些 Skill。其他项目的执行方式、经验阈值和示例硬件均不作为现场证据。

|参考|本版采用的做法|
|---|---|
|[v0id-byte · place_route](https://github.com/v0id-byte/lceda-pcb-automation/blob/main/tools/place_route.py)|候选位置与实际局部试布共同判断。将定位孔、禁区和线宽纳入寻路。|
|[zsy-smu · 联合试布](https://github.com/zsy-smu/easyeda-pcb-design/blob/main/references/competitive-workflows.md)|失败时回退整个分支、改变顺序、限制搜索量，分开统计通道总量与连续容量。|
|[zsy-smu · 实铜检查](https://github.com/zsy-smu/easyeda-pcb-design/blob/main/references/copper-tool.md)|从制造包逐层构造铜连接，与独立焊盘表比较。本实现增加显式四层顺序与孔壁接触检查。|
|[LuweiLiao · 模块修改](https://github.com/LuweiLiao/jlceda-skill/blob/main/skills/jlceda-pcb/references/module-workflow.md)|保留边界接点和模块外远端铜，改线后对照实际几何。|
|[mccartyp · pcb-place](https://github.com/mccartyp/pcb-place)|区分功能分类与唯一坐标归属。|
|[EasyEDA · eprj3](https://github.com/easyeda/easyeda-eprj3-skill/blob/main/SKILL.md)|区分同网焊盘重叠、三维包络干涉与实际装配。主入口仍为官方 CLI。|
|[KiCadRoutingTools](https://github.com/drandyhaas/KiCadRoutingTools/blob/main/.claude/skills/plan-pcb-routing/SKILL.md) 与 [Diode663](https://github.com/Diode663/kicad-claude-skills/blob/main/skills/kicad-pcb-placement/SKILL.md)|按真实封装和出口深度评估扇出，保护手动摆件，贴片坐标修正须记录封装、板面和依据。|

复现两种误判。其一，短飞线被全层障碍切断，较长方案可直达。其二，平移一段直线后线长与数量不变，但几何摘要改变，铜连接断开。两者均有自动回归，保留旧命令兼容性。

## v4.0　双 H 桥改版复盘

- 原图分流器显示毫欧值，库型号却指向千欧器件。替换符号时又出现引脚互换。采购属性和引脚映射必须分别验收。
- 先接公共地支路曾堵住密脚驱动器的栅极与 PWM 出口。比较不同布线顺序时同时保留低阻回流和散热孔空间。详见[电机驱动专项](motor-drive.md)。
- 走线终点落入焊盘外接矩形，实际没有接触椭圆铜面。用真实铜形复核，双面检查过孔与另一面焊盘，按原有规则修复。
- 器件重叠检查通过后，整页图仍显示新增电容覆盖图签。另一次移动导线时网名丢失。按[宪法第二章](constitution.md)分别检查图面和电气连接。
- CLI 超时后仍观察到对象继续移动。等实际落地后再核对网表与保存状态。只把经过验证的决策方法复用，不发布工程文件、机器路径、会话标识或项目坐标。
