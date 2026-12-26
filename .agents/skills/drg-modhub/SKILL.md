---
name: drg-modhub
description: mod.io 社区 Mod Hub、H 菜单、嵌入式蓝图设置页、IHubMod、IHubPageWidget、本地偏好 SaveGame、快捷键、未装 Hub 的兼容和发布验证。不是 UE4SS ModSettingsHub。
---

# 从游戏内设置到独立发布包

先执行 [drg-requirements](../drg-requirements/SKILL.md)，逐轮提问并等待确认。玩家说「加个菜单」先确认从哪里打开、哪些场景可调、没人装菜单时要怎样。列出设置名、默认值、范围、触发、是否保存/重置、谁有权改。要调伤害、刷怪等先读 [drg-net](../drg-net/SKILL.md)，本地存档不能代替房主判定。

确认后读 [Mod Hub 手册](../../../docs/guides/ModHub.md)与 [HubMiner 清单](../../../Mods/HubMiner.json)。接口检查在 `Tools/analysis/hub.py`，蓝图生成与验证在编辑器模块的 `Private/ModHub/`。

1. `./modkit.cmd doctor`。有社区宿主或整合包时 `./modkit.cmd hub-check --pak $pak` 核验作者、版本、发现调用与四个方法。不是用自制示例当宿主。缺包能离线开发，但不能宣称本机版本兼容。取包经过授权才用 [drg-mintcat](../drg-mintcat/SKILL.md)，不能擅自安装。
2. 新项目用独立 ID，`./modkit.cmd new MyNotice --modhub --entry InitSpacerig --title "空间站提示"`，然后 `./modkit.cmd build MyNotice`。已有 starter 在清单里加 `hub`，已有 manual 先按手册拆分引用。不要在已有内容上重跑 new；示例只是可运行的问候设置，业务改动要实际连接目标变量、事件和存档。
3. 接入机制：Hub 主动通过 `GetAllActorsWithInterface` 查找 **Actor**，不要自己重复登记。`GetModPages` 可能早于 `ModRegistered`；返回同一设置页实例的接口数组。不要自行把设置页加到视口。绑定用 `OnInitialized`，不在反复 Construct 时重复绑定。重建页面要重新读当前数据。
4. 保留 `Init* → 本地逻辑` 与可选桥的隔离；动态加载桥，避免入口、数据、基础 UI 硬引用 Hub。`_ModHub` 是声明，`ModHub` 是宿主，均不归本模组发布。切换为 manual 前保留动态加载目标、接口声明及硬依赖清单。改 C++ 用 `compile`、重生成、Cook，再验证实际包。
5. 本机支持渲染时，对刚生成的 starter 运行 `./modkit.cmd hub-preview MyNotice`，看 `Saved/Modkit/MyNotice/HubPreview.png`。确认文字可读、状态明确、没有截断；不能将此图当作游戏实机截图。
6. `./modkit.cmd verify MyNotice`；starter 检查 `Verify.log` 中的 `DRG_HUB_OK`。核对入口 Cook 导入、无宿主默认行为、重复打开、保存后应用、重新进图、重启读档、重置、专服与客户端边界。模板改动运行 `test`。交付分别注明本机宿主契约、SDK 运行、PAK 检查、实机测试各自的证据，未测不能写通过。
