# 双层与四层板的局部试布

选择工具时先区分布局和走线。需要同时比较摆位用 plan，布局冻结后需要多端树或更多普通网络用 [autoroute](autoroute.md)。两者共享身份与几何约定，切换前重新核对端口和障碍。

## 使用入口

先按 easyeda-cli 和[宪法](constitution.md)操作。只读检查与仿真时不改变工程。所有脚本从技能根目录运行。本机已配置时使用 `$HOME/.local/share/lceda-engineer/v3/bin/python`。在新机器上使用 Python 3.12+ 独立虚拟环境，按项目授权安装依赖，不改系统 Python。

```sh
python3 -m venv ~/.local/share/lceda-engineer/v3
PY="$HOME/.local/share/lceda-engineer/v3/bin/python"
"$PY" -m pip install --only-binary=:all: -r requirements.txt
"$PY" -B -m unittest discover -s tests -v
"$PY" -B scripts/pcb.py plan assets/trial4.json
"$PY" -B scripts/pcb.py channels assets/trial4.json
```

只在缺少专用环境时执行前两项环境创建与安装。已有环境直接设置 PY 再测试。channels 示例故意包含瓶颈，预期 REVIEW，返回 1。place、routes、power、assembly、preflight 和 project 不依赖几何包。几何计算依赖 Shapely，Gerber 与 Excellon 读取另用 Gerbonara。升级依赖需回归相同的好板与坏板。

## 输入与顺序

沿用[评估文档](evaluation.md)的六个身份字段及 units=mm。接受独立 JSON 或 CLI 成功信封中的同一对象。用 `lceda-pro invoke --session <已验证会话> --code-file <本版只读采集脚本>` 获取目标数据前先查本机帮助和 API。字段需要按实际版本映射，不能直接将编辑器文件交给脚本。

1. 新鲜快照保留全部物理脚，包括重复脚号。以至少三个不共线的已知焊盘校准旋转、平移、比例和镜像，特别检查底面。原始 CLI 返回和转换结果分别保留。按板框及源对象计数验证转换完整性。
2. `stack` 按从顶到底的实际物理顺序列出 2 或 4 个铜层，每个 id 用唯一字符串，role 为 signal 或 plane。使用实际 ID 映射，禁止按数值大小排序。电源层、地层都声明为 plane。混合信号与电源区的层明确可走部分并为固定铜建立障碍。
3. `window` 为板内局部矩形。不得超出真实板框。把凹角、槽孔、结构边界、内层既有铜、禁布区、固定网络和保护对象写入 `blockers`，逐项列 layers。保留的铜必须按实际宽度和轮廓提供。孔和定位柱覆盖其真实贯穿层。参考平面本身不作为外层普通走线障碍。
4. `protected_nets` 禁止进入试布请求。它只拦网名，仍须将对应占位写入 blockers。脚本只处理已知几何，遗漏的障碍无法自动恢复。
5. 每个 port 提供物理 ID、at、net、layer 和保守外接半径 radius。端点引出位置仍须按实际焊盘复核。单一局部请求集最多 12 条不同网的普通单端连接。每条给出 a、b、net、width、允许的 layers。敏感线设 reference=true，并在 references 中以信号层为键声明相邻平面 layer 和已核实连续参考区几何，缺口必须扣掉。此类试线不自动换层。差分、阻抗、等长、晶振、射频和安规隔离拓扑另行规划。
6. `via` 省略时禁止换层。允许时指定 hole、diameter、代价 cost，以及全层核定的通孔可用区 windows。按每层反焊盘与孔到孔规则保守收缩窗口和扩大障碍。通孔即使只在顶层和内层间传信号，也会占据所有层。不得把穿过参考面的孔误认为接地孔。布线后检查避空、参考面连续性和伴随回流孔。
7. `placement` 可省略，省略时只针对现状试布。提供时沿用 place 结构，补充 owners 映射和每个成员的 free_smd=true。仅在实证为未锁定、无固定铜与通孔、同面的完整可动组时设置。原始锚点、焊盘与 ports 必须来自同一版本。组内每个管脚都要纳入试布。不能随意遗漏电源脚来规避限制。摆件障碍和铜障碍分别声明。

### 几何对象通用字段

每个对象只选一种形状。box 为 [xmin,ymin,xmax,ymax]，circle 为 [x,y,半径]，polygon 为外圈顶点列表，可附 holes 内圈列表。path 为多点折线，width 是实际线宽，按圆头处理。也可用 at、size=[宽,高]、kind=rect/oval/circle、angle 逆时针度数描述焊盘。走线层、平面层、过孔许可区和三维包络的约束不可混用。

## 试布与回退

- 在[合成示例](../assets/trial4.json)中，1.8 mm 飞线被全层障碍截断。移动后 2.7 mm 的方案可以直达。先进行机械筛选，再逐候选尝试全部网络。只把同一姿态、同一尝试内全部成功的路径作为候选。
- 使用 8 方向 A*，对每一段检查连续几何。grid 控制基础步长，额外插入真实端点的 X/Y 轴。代价为线长、每次转向一个 grid 的附加值和每次换层 cost。保留横、竖及 45° 方向，避免直接直角与锐角回折，输出合并共线段后的 [x,y,层]。同位置不同层表示通孔。路径代价不代表信号质量。
- clearance 取所涉规则中足够保守的上界。每条成功线路的铜和孔成为下一条的障碍。失败时丢弃本次整组候选，按倒序、轮换或反向搜索重试。不会拆除已有铜。通过历史字段定位阻塞，先调出口、平移或旋转，再考虑增加授权通道。
- attempts 限制每个姿态的试布轮次，max_nodes 限制单次搜索，budget 约束所有候选总展开节点。先给受限网络排位，再比较其他顺序。CANDIDATE 仅为可复查候选。BLOCKED 表示所尝试分支未通，INCOMPLETE 表示预算不足。可用候选也可能尚未穷尽其他姿态，逐项查 status。设计规则不随预算改变。
- channels 按 sections 的 a、b 截面、信号层、线宽 width、线间距 gap、边缘及障碍净距 margin、需要的线数 required 输出分段容量。离散空间的合计不等于连续总线通道。几何临界相切时按保守容量处理。用多个截面识别最窄处，再试走转角、换层和合法出口。

## 应用前后

结果不自动写板。核对快照哈希、版本、保留对象、完整焊盘和层映射。核对实际规则中的线到孔、孔到孔、阻焊、铜区、孔径、压降与目标路径。获准后通过主 CLI 在副本局部验证。重铺、回读原始端点、核对网络、逐层检查实际铜，执行原生 DRC 与未布线检查，再按[发布复核](verification.md)处理。
