# 逐层连通、制造包与装配复核

使用[运行说明](trials.md)中的 Python 环境和[统一快照标识](evaluation.md)。新命令的 JSON 返回 ok 与退出码同时检查。0 为 CHECKED 或 CANDIDATE，1 表示 REVIEW、BLOCKED 或 INCOMPLETE，2 表示输入、依赖、格式或执行错误。每一个状态只适用于报告中列明的范围。

```sh
"$PY" -B scripts/pcb.py copper assets/copper4.json
"$PY" -B scripts/pcb.py power assets/checks.json
"$PY" -B scripts/pcb.py assembly assets/checks.json
"$PY" -B scripts/pcb.py cam manifest.json exported.zip
```

## 一　真实铜连接

按[四层合成板](../assets/copper4.json)准备 stack、pad_count、pads、copper 与 drills。示例内一段信号走在第二内层，第一内层地平面需要避开两个信号通孔。合成内层观测点用于标识参考铜，实板要用真实的地焊盘和回流孔验证。

- 独立预期来自原理图网表、实际封装、放置位姿和明确的 NC 表。每块物理焊盘独立 id，不能按引脚号去重。net=null 只代表该焊盘明确 NC。未知网名停止评估。pad_count 来自独立清单。通孔焊盘列出实际要求有铜的层并设 pth=true。
- copper 为实际填充后的铜几何，不可用铺铜区域外框代替。每条记录明确 layers 和[几何](trials.md)。drills 列出完整孔或直槽，用 plated 布尔值区分镀通孔与非镀孔。只支持贯穿整板。每一层实际减去孔形，仅将孔壁接触的铜接入相同镀孔，不用相邻位置推断跨层连接。
- 逐层求并集，判断焊盘剩余环铜的覆盖、同网是否分裂、异网或 NC 意外接触、重复焊盘、可疑孔和无归属铜岛。min_coverage 默认 0.99，只是几何比对容差，不能当作制造允许缺铜比例。检查原图和近似误差，禁止为通过而放宽。
- 列出 opens 的网络、shorts 的焊盘、pad_issues、pad_overlaps、weak_barrels 和 unassigned_copper。不同器件即便同网也检查重叠。同一封装内共用铜、封装脚号重复或坐标舍入可能造成提示，依据厂家图纸和实际铜复核。孤岛先查切断平面的线、封闭的焊盘出口与未接实的端点。补孔必须能接到真实参考铜。
- 0 Ω 电阻、保险丝和连接器不自动模型化为铜连接。单点接地在裸板上先核对两个域没有铜短接，再以装配网络分析桥接数量和外部旁路。铜形判断不覆盖交流回流、焊后器件行为或连接器机械触点。

## 二　Gerber ZIP 复查

使用上面的身份字段、stack 和独立焊盘表，改为提供 cam 对象代替 copper 与 drills。以下仅示意文件映射，按本次归档的实际成员名、层序和 SHA-256 填写。

```json
{
  "files": {"T":"Gerber_TopLayer.GTL","I1":"Gerber_InnerLayer1.G1",
            "I2":"Gerber_InnerLayer2.G2","B":"Gerber_BottomLayer.GBL"},
  "pth":["Drill_PTH_Through.DRL","Drill_PTH_Through_Via.DRL"],
  "npth":["Drill_NPTH_Through.DRL"],
  "sha256":"填写原 ZIP 的 SHA-256"
}
```

1. 用已核对的板名、版本、原点、方向及至少三个不共线的已知焊盘完成坐标转换。将网络、实体铜、钻孔分开建立证据。四层不可漏掉两内层，层 ID 不按导出名猜测。常见铜/钻孔后缀漏映射会被拦截，其他命名由操作者核对全部成员。
2. 正图按 Gerber 明暗绘制顺序处理，包括局部清除区域。圆弧和圆形会多边形近似。整幅负片、盲埋孔、复杂铣槽或未识别语法须换适配工具并核验板框和层极性，不能当成正图或普通通孔。每组钻孔文件逐项复核孔径与镀孔属性。相同镀层属性和完全相同孔形的重复记录只计一次。冲突孔与身份不符拒绝分析。
3. 需要诊断嘉立创导出时，可在 cam 中另设 `"probe":"FlyingProbeTesting.json"`，移除外部 pads，仍提供独立核实的 pad_count。要求已知字段、明确单位、轴对齐圆形/矩形/长圆焊盘、顶底视角和原点一致。除行号外完全相同的 DIP 重复行合并。此模式只检查同包内部一致性，固定返回 REVIEW，不能冒充原理图、实物或独立生产验收。
4. 复核 parser_notes 所有警告，包括单位、坐标模式、区域修复和孔槽解释。有警告时保留 REVIEW。报告同时绑定输入 JSON 与 ZIP 的哈希。换源文件后重新跑。CAM 连通通过也要另验板框、阻焊、孔表、丝印、钻孔属性、BOM 和 CPL。未获许可不上传制造包。

## 三　供电与机械

使用[虚构样例](../assets/checks.json)。power 逐条处理路径，每条包含供电 outbound 和回流 return，写明段电流 amps、额定值 rated_a、依据 basis。分支干线用总电流，具体支路用支路电流。额定值无依据、超载或超过路径 limit_mv 均需复核。

- trace 使用长度、最小宽度（mm）、最小铜厚 copper_um。铜电阻率在 20 °C 取 0.01724 mΩ·mm，温度系数取 0.00393/°C，以输入铜温估算。宽度变化分段处理。
- via 按成品孔径 finished_hole、镀铜厚度 plating_um、孔长 length、总数 count 与有效并联数 effective 计算孔壁截面积。part 使用手册或测量的 resistance_mohm。输出各段压降和损耗。额定、过流、浪涌和温升须独立核对。
- assembly 读取同一三维坐标系下的六值包络 [xmin,ymin,zmin,xmax,ymax,zmax] 与最小间距 min_gap。包含底侧、外壳、插头、工具和线缆扫掠空间。使用包含公差的保守包络。结果是轴对齐长方体初筛，候选碰撞仍须用实际三维模型和配套件确认。

## 四　回归和交付

运行全部测试，至少包含阻断短飞线、回退顺序、多层孔避空、参考层断开、等长平移断路、未声明内层、非镀孔断路与同网重叠。用明确的坏板验证工具能报错。只读测试不要改变被审板。报告区分脚本检查、客户工程实测范围、原生 DRC、重开复核、样机验证和未覆盖项。
