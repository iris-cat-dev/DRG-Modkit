---
name: drg-modkit
description: 在本工程接收 DRG Mod 需求、辨认玩家俗称、检索中英文 Wiki、创建、分析、调试或交接 UE 4.27 蓝图 Mod 时使用。先追问并确认需求，再开发。
---

先读 `AGENTS.md` 和 `.agents/skills/drg-requirements/SKILL.md`。新委托首次回复必须提问后等待；玩家俗称先用 `drg-wiki` 查候选，请用户辨认。逐轮问清，复述本版目标、边界、交付和验收标准，用户明确确认前不得实施。

确认后按 `AGENTS.md` 的任务表，在 `.agents/skills/<名称>/SKILL.md` 里读取对应技能正文。可执行 `./modkit.cmd skills` 查看主题，`./modkit.cmd skills drg-requirements` 读取单篇。复合任务按资产证据、实现、验证三个阶段加载相应技能。不要复制或安装到用户目录，不依赖其他工程的全局技能。

涉及 MintCat CLI、在线 Mod 搜索、下载、导出和按配置整合时，读 [drg-mintcat](../../../.agents/skills/drg-mintcat/SKILL.md) 与 [MintCat CLI 手册](../../../docs/reference/MintCat-CLI.md)。搜索与下载分开，打包不自动安装。

涉及 mod.io 社区 Mod Hub、H 菜单、游戏内参数和偏好保存时，读 [drg-modhub](../../../.agents/skills/drg-modhub/SKILL.md) 与 [Mod Hub 手册](../../../docs/guides/ModHub.md)。不混用 ModSettingsHub，宿主和接口声明不能放入自制包。
