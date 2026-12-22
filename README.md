# lceda-engineer · 嘉立创 EDA 硬件设计宪法

**v4.1** · [快速上手](#快速上手) · [自动布线](references/autoroute.md) · [电机驱动](references/motor-drive.md) · [设计宪法](references/constitution.md)

面向嘉立创 EDA 专业版的 Codex 技能，提供从原理图审查、器件选型、PCB 布局布线到制造前复核的工程流程。你可以在 Codex 中用 `$lceda-engineer` 处理实际工程，也可以独立运行仓库中的离线工具。

v4.1 新增 C++17 多源 A* 布线内核。它可以在双层或四层板上连接多端网络，检查过孔穿越的各个铜层，并在网络互相阻塞时更换顺序重试。**离线工具只输出候选方案，不会写入 EDA 工程。**

## 快速上手

以下命令适用于 Bash。已有仓库时直接进入目录，已有可用的 Python 环境时可跳过环境创建和依赖安装。

### 1. 安装技能

```bash
git clone https://github.com/H2Long/lceda-engineer.git "$HOME/.codex/skills/lceda-engineer"
cd "$HOME/.codex/skills/lceda-engineer"
```

在 Codex 中可以这样使用：

> 使用 $lceda-engineer 只读审查当前电机驱动板。检查分流电阻的实际料号、ADC 量程和母线电容耐压，按位号列出证据与风险。

> 使用 $lceda-engineer 在工程副本中优化 PCB1。保留板框、安装孔、编码器轴心和接口，比较两种布局，完成试布后重铺铜并运行原生 DRC。

操作真实工程还需安装 [easyeda-cli 技能](https://github.com/easyeda/easyeda-cli-skill) 及带内置 CLI 的嘉立创 EDA 专业版桌面客户端。离线示例无需启动客户端。

### 2. 配置离线环境

几何计算及完整测试使用 Python 3.12+。自动布线另需 PATH 中可用的 `g++` 或 `clang++`，支持 C++17。程序运行时在临时目录编译内核，无需手动构建。

```bash
python3 -m venv "$HOME/.local/share/lceda-engineer/v3"
PY="$HOME/.local/share/lceda-engineer/v3/bin/python"
"$PY" -m pip install --only-binary=:all: -r requirements.txt
```

`v3` 是沿用的虚拟环境目录名。新开终端后需重新设置 `PY`，并在仓库根目录运行以下命令。

### 3. 跑通第一个布线示例

```bash
"$PY" -B scripts/pcb.py autoroute assets/autoroute.json
```

[示例板](assets/autoroute.json)有四个铜层、一个板内开槽和两组网络。两端网 `sense` 需要连续参考面，三端网 `enable` 需要连接顶层和底层。当前示例生成 **3 条分支、2 个通孔**。

| 输出字段 | 如何判断 |
|---|---|
| `status` | `CANDIDATE` 表示已找到整组候选，可进入复核 |
| `paths`、`vias` | 检查各分支的坐标、层、线宽及过孔位置。分支可从已有线段中间接出 |
| `history` | 查找失败网名、尝试顺序及阻塞原因 |
| `trial_copper` | 检查由候选路径、孔环和焊盘重建的局部铜模型是否出现开路、短路或孤岛 |
| `snapshot.sha256` | 核对生成候选时使用的输入版本 |

退出码 `0` 表示生成候选，`1` 表示所试方案受阻或预算不足，`2` 表示输入或运行错误。若出现 `INCOMPLETE`，先检查端点出口和允许层，再调整网格或搜索预算。

## 按任务选择工具

| 任务 | 命令或指南 |
|---|---|
| 比较器件位置、旋转与飞线 | `"$PY" -B scripts/pcb.py place assets/placement.json` |
| 同时比较摆位与可布线性 | `"$PY" -B scripts/pcb.py plan assets/trial4.json` |
| 评估出线通道、固定布局后自动布线 | [联合试布](references/trials.md) · [自动布线参数](references/autoroute.md) |
| 对比改版前后的走线几何 | [快照与差异检查](references/evaluation.md) |
| 检查铜面与钻孔连通 | `"$PY" -B scripts/pcb.py copper assets/copper4.json` |
| 检查压降、装配干涉与制造文件 | [制造前验证](references/verification.md) |
| 核算 FOC 分流采样、母线储能及换流回路 | [电机驱动专项](references/motor-drive.md) |

例如，核算正弦相电流有效值 1.3 A、分流电阻 10 mΩ、放大倍数 50 时的输出范围：

```bash
python3 -B scripts/sense.py --sine-rms 1.3 --milliohm 10 --gain 50 --ref 1.65 --low 0.1 --high 3.2
```

理想输出约为 0.731–2.569 V。若 1.3 A 已是峰值，改用 `--peak 1.3`。示例电压窗口仅用于演示，实际应取放大器线性输出范围和 ADC 可用输入范围的交集。

## 应用到实际工程

1. **确认工程身份。** 按 [CLI 指南](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md) 定位客户端。运行 `python3 -B scripts/preflight.py --cli lceda-pro` 检查连接、版本和会话数量。另行核对工程路径、板卡、PCB 和图页 ID，修改前备份。
2. **建立几何快照。** 离线工具读取规范化的毫米制 JSON。先转换编辑器导出数据，核对板框、焊盘、层序、已有铜、保护网和禁区。不要把 `.eprj2` 直接传给脚本。
3. **确定试布范围。** 先规划功率回路、差分、阻抗、等长及敏感采样通道，再批量处理普通单端网。保护网名和实际铜形障碍都要提供。分组试布时必须保留前一组的铜线和过孔占位。
4. **复验候选。** 在授权范围内通过官方 CLI 写入副本，核对网表和几何变化，重铺铜、检查回流路径、运行原生 DRC，保存重开后复查。模拟铜连通通过不能替代整板验收。

当前自动布线支持单层表贴端口和贯穿过孔。每批最多 128 个网络，每网 2–64 个端点。暂不支持盲埋孔、差分对自动匹配或阻抗求解。详细规则见 [SKILL.md](SKILL.md)，工程变更可使用[记录模板](assets/record.md)。

## 回归测试

```bash
"$PY" -B -m unittest discover -s tests -v
```

检查输出中的 `skipped`。缺少 C++17 编译器时，原生布线测试会跳过。修改布线算法后，建议同时复跑合成板示例并检查候选路径、孔数和失败记录。
