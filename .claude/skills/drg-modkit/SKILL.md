---
name: drg-modkit
description: 在本工程接收 DRG Mod 需求、辨认玩家俗称、检索中英文 Wiki、创建、分析、调试、实机验证或交接 UE 4.27 蓝图 Mod 时使用。
---

按 [AGENTS.md](../../../AGENTS.md) 直接推进用户目标，沿用已有决定。确有歧义时参考 [drg-requirements](../../../.agents/skills/drg-requirements/SKILL.md)，必要时用 `drg-wiki` 辨认俗称。

按任务读取 `.agents/skills/<名称>/SKILL.md`。可执行 `./modkit.cmd skills` 查看主题，`./modkit.cmd skills drg-test` 读取单篇。不要复制或安装到用户目录，不依赖其他工程的全局技能。

使用 MintCat 时参考 [drg-mintcat](../../../.agents/skills/drg-mintcat/SKILL.md) 与 [MintCat CLI 手册](../../../docs/reference/MintCat-CLI.md)。用户要求实机验证时，按 [drg-test](../../../.agents/skills/drg-test/SKILL.md) 执行隔离部署、启动和取证。

发布、更新原条目、回下载核验与回滚按 [drg-publish](../../../.agents/skills/drg-publish/SKILL.md)。离线核验不等于发布；不要代用户同意平台条款。

涉及 mod.io 社区 Mod Hub、H 菜单、游戏内参数和偏好保存时，读 [drg-modhub](../../../.agents/skills/drg-modhub/SKILL.md) 与 [Mod Hub 手册](../../../docs/guides/ModHub.md)。不混用 ModSettingsHub，宿主和接口声明不能放入自制包。
