---
name: drg-start
description: 接手 DRG 工程、第一次做 Mod、创建独立模组、配置 UE 4.27.2、换电脑或交接给下一位作者时使用。
---

# 从需求到第一个可验证的包

在公共 SDK 或业务 `Project.json` 所在目录用 PowerShell。读公共 SDK 的[快速开始](../../../docs/getting-started/快速开始.md)和 [HelloMiner 清单](../../../Examples/Mods/HelloMiner.json)。不要改项目名 FSD，不把配置问题转交给用户猜。

1. 查 `project-list`、轻量工程 `Mod.json`、独立完整工程 `Mods/<ID>.json` 或 SDK 示例 `Examples/Mods/<ID>.json`，区分新增、升级、纯资产覆盖。升级保留包根、入口与存档 GUID；新增选独立英文 ID，别复用示例 ID。根据请求确定玩家动作、预期变化、必须保持的原版行为和房主/客机范围。
   长期开发用 [轻量工程](../../../docs/getting-started/快速开始.md#按-mod-建独立工程) `project-new ID --empty`，进入业务目录创建配方，后续可省略 ID。已有 SDK 配方用 `project-new ID --from-current`；旧完整工程用 `project-migrate ID --root 新工程集`，保留原件。检查 `project-doctor ID --frozen`。用 `editor` 打开，不直接编辑共享缓存。自定义编辑器代码放在业务 `Source/DRGModkitEditor`，不改公共插件。
   **非 Modkit 作者工程**有旧发布包和编辑器源时，走[旧业务导入](../../../docs/getting-started/快速开始.md#导入非-modkit-旧业务)。从公共 SDK 先 `legacy-import ID --content 旧Content --pak 旧业务.pak --raw 原始素材` 只读清点。按原包根和大小写核对，逐项确认 `pendingOverrides`，用 `--rename` 解决素材副本冲突。只在新目录 `--apply`，核对 `project-doctor --frozen`、`refs`，再按 manual 打包。不要移动 UE 资产、改入口或自动重导素材。
2. 首次构建或环境变化时运行 `./modkit.cmd doctor`。找不到 SDK 时查 `DRG_MODKIT` 和 `Project.json` 的版本，升级需显式 `project-upgrade`。找不到引擎先检查 `DRG_UE` 是否指向含 `Engine` 的安装目录。BuildId 不匹配则用匹配版本的交接包或在对应完整工程运行 `./modkit.cmd compile`；不能改 `.modules` 伪装兼容。`doctor` 不检验玩法。
3. 若只是入口提示，直接执行 `./modkit.cmd new RescueNote --entry InitCave --message "撤离时记得集合"`，换成实际 ID 和内容。空间站选 `InitSpacerig`。`new` 只写配方。若目标是玩法，改走 `drg-blueprint` 和对应专题；不可把问候 UI 作为玩法完成证明。
4. `./modkit.cmd build RescueNote`，成功后 `./modkit.cmd verify RescueNote`。每步查 `$LASTEXITCODE`。`dist/RescueNote.pak` 给玩家，配套 `.manifest.json` 给复核者。只要安装包就交付到这里。
5. 要求实机测试时直接按 [drg-mintcat](../drg-mintcat/SKILL.md) 和 [drg-test](../drg-test/SKILL.md) 隔离部署并启动。核对指定场景进场触发一次、文字准确、输入未被遮挡、约 4 秒后移除；另一场景不应触发。多人功能另按 `drg-net` 验收。未实测必须明说。

## 交接前

`./modkit.cmd handoff` 只导出基础模板及已验证的 HelloMiner 和 [HubMiner](../drg-modhub/SKILL.md)，先分别 `build`。业务工程用 `export`，接收方没有匹配 SDK 时用 `export --standalone`。确认手改资产、生成器、授权输入及额外 `--include`，声明用 `--virtual` 提供重建输入。新目录解压，运行 `project-doctor --frozen`，按提示编译，再从配方构建及验包，确认不访问旧电脑目录。不要带 `.env`、平台令牌、游戏包、存档、直播日志和 DDC。
