# 固定布局的多端自动布线

用于双层或四层板上已确认的普通单端网络。先读[增量布线](routing.md)，确定扇出、关键回路、保留铜和参考面，再选择待布网络。仍需联合比较位置和旋转时用 [plan](trials.md)。本命令离线运行，不调用编辑器、不拆原板走线、不生成生产放行结论。

## 快速试用

在技能根目录使用[几何环境](trials.md)，另需 PATH 中的 g++ 或 clang++，支持 C++17。NumPy 随 Shapely 安装。每次命令在临时目录编译自带的 [router.cpp](../scripts/router.cpp)，结束后自动清除。临时目录需允许执行程序。编译失败时查工具链，不能把编译失败解释为布线失败。

```sh
PY="$HOME/.local/share/lceda-engineer/v3/bin/python"
"$PY" -B scripts/pcb.py autoroute assets/autoroute.json
"$PY" -B -m unittest discover -s tests -p test_autoroute.py -v
```

[示例](../assets/autoroute.json)包括一个受参考面约束的两端网和一个跨层三端网。后者生成两条分支，第二条可以从第一条的中间点起步。没有编译器时原有 plan 仍可用于符合其输入限制的点对连接，不能悄悄删减端点。

## 从快照构造输入

沿用[试布输入](trials.md)和[身份字段](evaluation.md)。保存源快照与转换文件，确认各类对象计数、单位、原点、旋转及底面镜像。命令接受规范化 JSON 或其成功信封。厂商原始导出必须先按版本转换。一个请求集使用单一已冻结布局，不传 placement。

|字段|含义和限制|
|---|---|
|project_id、board_id、pcb_id、revision、frame、scope、units|身份、版次和坐标系，长度使用 mm。输出 snapshot.sha256 是本次输入文件摘要。|
|stack|按物理顺序列出 2 或 4 个铜层，以字符串 id 标识。plane 保留，只有 signal 可选作走线层。不得根据网名、层号或过孔自动推断平面连接。|
|window、outline|window 为必填矩形 [左,下,右,上]。非矩形区域另用 outline.polygon 与 holes 给出板框和内孔，取两者交集。仅给矩形时必须确认整个矩形可用或把缺口列为障碍。|
|blockers、protected_nets|障碍按实际铜形、禁区、槽和孔列出 layers，可取 box、circle、polygon、带宽 path 或旋转焊盘。禁布网名不自动产生几何。非目标网络、未建模的接插件通孔、锁定件和原有走线均需建障碍。不会将既有同网铜自动合入新树。|
|ports|用唯一物理 ID 作键，每项给 net、单个信号层 layer、中心 at 和真实半径 radius，或 size、kind、angle。kind 支持 rect、oval、circle，角度以度计，逆时针为正。不得以外接圆代替真实椭圆铜面。目标端口勿重复列入 blockers。|
|requests|每网一项，含 net、width、layers 和 a/b 或 terminals 数组。列全 ports 中该网的物理端点。每网 2–64 端，每批 1–128 网。先列最受限的网，首个端点作为第一次尝试的树根。|
|clearance、edge_clearance|全局最小净距，板边可取更大值。每个请求可另设不低于全局的 clearance，两网间取更严格者。没有独立孔距、反焊盘或安规规则模型时，需用保守障碍和净距覆盖。不能为打通网络降低制造规则。|
|via|省略时不换层。通孔需提供 hole、diameter、正代价 cost 和核定 windows。所有层的障碍及所有焊盘都会限制过孔。请求设 allow_vias=false 可以禁用。只支持贯穿孔，拒绝自动盘中孔。|
|references|请求设 reference=true 时，各允许层需有相邻 plane 的有效覆盖区，扣掉开窗和断口。此类网不自动换层。再次检查其它电路新增通孔的避空和回流。|
|grid、bend_cost|必填正步长，转向代价默认一个步长，非负。转向和换层代价均按等效毫米计。每网最多 100 万个层网格点。过大时按物理通道分区，保留完整边界障碍。|
|pad_access|默认 center，插入精确中心坐标。可选 interior，仅当完整线端圆帽落在实际焊盘内才改用最近网格点，否则保留中心。输出 access 供检查。不会移动焊盘。|

## 搜索与复核

1. [Python 适配器](../scripts/autoroute.py)按线宽、净距和板界构造可走区。C++ 多源 A* 从树上各栅格点出发，按端点间直线距离逐个接入。保留进入方向，允许水平、垂直和 45°，单步转向不超过 45°。分支接点、换层入口和长焊盘出口仍需检查。
2. 逐段验证连续几何，防止网格跨过细槽。发现非法边时禁用该边再搜。同网过孔过近时重新选择孔位。后续网避开已布铜和贯穿孔。任何一网失败都放弃该次整组候选，尝试倒序、轮换网序或反向生长。不会返回可误用的半成品。
3. 由输出路径、孔环、钻孔与请求焊盘重建局部铜模型，检查断路、短路、孔壁接触和孤岛。trial_copper 只覆盖这些模拟对象，不含实际铺铜、已有导体或未提交端点。候选路径的相邻同层坐标代表直线，同位置换层代表 vias 中的一只通孔，不能重复建孔。分支起点可以在旧分支线段内部。
4. attempts 默认 4、上限 24。单分支 max_nodes 默认 20 万、上限 900 万。整批 budget 默认 200 万、上限 2000 万。单分支 max_refinements 默认 32、上限 256。先查 history 和受阻端点，比较局部扇出、网络顺序与适当网格，再评估预算。网格越细未必越好，不保证最短或一定找到解。
5. 退出码 0 对应 CANDIDATE，1 对应 BLOCKED 或 INCOMPLETE，2 为输入、运行环境或执行错误。BLOCKED 仅表示已尝试方案未通。INCOMPLETE 表示搜索或细化预算不足。查看 expanded、refinements、length_mm、cost 和孔数，不能用单一代价代替工程判断。

仅在原任务允许写入时，通过主 CLI 在副本应用已审查的差量。核对快照身份与保留项，验证线宽、回流、通孔、真实焊盘接触和沿途所有层，重铺铜、原生 DRC、保存重开和[独立复核](verification.md)。差分、时序匹配、阻抗、射频、高压隔离、功率桥和精密采样链仍须专项设计。不得因外层拥堵直接把内电层改为信号层。
