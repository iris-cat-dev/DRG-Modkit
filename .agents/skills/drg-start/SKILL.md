---
name: drg-start
description: 接手 DRG 工程、第一次做 Mod、创建独立模组、配置 UE 4.27.2、换电脑或交接给下一位作者时使用。
---

# 从需求到第一个可验证的包

**先执行 [drg-requirements](../drg-requirements/SKILL.md)**。新任务先提问并等待，俗称用 `drg-wiki` 辨认；逐轮问清并取得用户对本版验收标准的明确确认，才能执行下面的流程。

在含 `FSD.uproject` 的目录用 PowerShell。读[快速开始](../../../docs/getting-started/快速开始.md)和 [HelloMiner 清单](../../../Mods/HelloMiner.json)。不要改项目名 FSD，不把配置问题转交给用户猜。

1. 列出 `Mods/*.json`，先区分新增、升级、纯资产覆盖。升级保留包根、入口与存档 GUID；新增选独立英文 ID，别复用示例 ID。确认玩家动作、预期变化、必须保持的原版行为和房主/客机范围。
2. `./modkit.cmd doctor`。找不到引擎先确认 `DRG_UE` 指向含 `Engine` 的安装目录。BuildId 不匹配则用匹配版本的交接包或运行 `./modkit.cmd compile`；不能改 `.modules` 伪装兼容。`doctor` 不检验玩法。
3. 若只是入口提示，直接执行 `./modkit.cmd new RescueNote --entry InitCave --message "撤离时记得集合"`，换成实际 ID 和内容。空间站选 `InitSpacerig`。`new` 只写配方。若目标是玩法，改走 `drg-blueprint` 和对应专题；不可把问候 UI 作为玩法完成证明。
4. `./modkit.cmd build RescueNote`，成功后 `./modkit.cmd verify RescueNote`。每步查 `$LASTEXITCODE`。`dist/RescueNote.pak` 给玩家，配套 `.manifest.json` 给复核者。不要自动写游戏目录。
5. 备份测试档，在 MintCat 导入、启用、执行集成安装并重启。核对指定场景进场触发一次、文字准确、输入未被遮挡、约 4 秒后移除；另一场景不应触发。多人功能另按 `drg-net` 验收。未实测必须明说。

## 交接前

`./modkit.cmd handoff` 只导出基础模板及已验证的 HelloMiner 和 [HubMiner](../drg-modhub/SKILL.md)，**不是业务 Mod 备份**。先分别 `build` 两个示例。交接业务另附其清单、手改源资产、生成器、合法原始输入、外部依赖版本与复验记录。不要只交 Cook 文件。新目录解压，运行 doctor、verify，再从清单 build；确认不访问旧电脑目录。不要带 `.env`、平台令牌、游戏包、存档、直播日志和 DDC。
