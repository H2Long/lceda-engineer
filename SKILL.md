---
name: lceda-engineer
description: 嘉立创 EDA 专业版硬件设计宪法。用于新建硬件、复用改板、原理图与 PCB 优化、器件替换、打样前检查及生产文件交付，包括用户只说“设计一张 NFC 卡片”的情况。以 easyeda-cli（用户简称 lcedacli）驱动 lceda-pro。纯固件、纯命令查询或插件开发不启动完整设计流程。
---

# 执行入口

1. 先读 [设计宪法](references/constitution.md)，识别本次授权范围和已有答案。新设计或需求变化时读 [访谈与实例](references/interview.md)。用户只要想法或先提问时，停在讨论阶段。
2. 实际操作以同级安装目录的 `easyeda-cli/SKILL.md` 为主。读其说明和[官方 CLI 指南](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md)，按指南顺序执行，用本机帮助核对语法。缺主技能时搜索实际安装位置，仍缺则说明依赖，继续无关的需求工作。禁止臆造名为 lcedacli 的可执行文件。
3. 按需参考 lceda-sch-rules 原理图规范、lceda-layout-skill 布局指标、easyeda-api 接口资料。默认只借用适用规则。easyeda-agent 仅作可选离线辅助，切换连接方式需用户同意。显式指定其他技能时读其说明，预先说明会影响协作的必要停点。
4. 已授权建立设计记录时，从本技能目录执行 `python3 scripts/project.py init <新记录目录>`，在工程旁按版本保存，禁止覆盖旧记录。也可直接复制 [记录模板](assets/record.md)。只读审查不写入被审工程。
5. 发布候选包整理完后，在包外执行 `python3 scripts/project.py manifest <候选包目录> <新清单路径>`，再执行 `python3 scripts/project.py verify <候选包目录> <清单路径>`。清单仅校验文件集合和字节，必须另做第 7 至 9 阶段的设计及内容检查。
6. 使用记录末尾的交付格式。没有执行的检查写明原因，禁止用模板或示例代替证据。

跨项目安装时把整个 lceda-engineer 目录放入 Codex 的 skills 目录，保留独立的 easyeda-cli 依赖。升级时核对版本和项目覆盖项。
