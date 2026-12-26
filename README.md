# DRG Modkit · 用 AI 开发深岩银河蓝图 Mod

这是可直接打开的 `FSD.uproject`（Windows x64、UE **4.27.2**）。它提供 FSD 反射声明和编辑器工具，不是游戏源码，也不是可独立运行的 DRG。玩家只安装生成的 PAK。**不用原作者的工程、不用配 API Key、不用 pip。**

## 第 0 步：先让 AI 帮你说清需求

不必知道英文名、资产路径或技术术语。直接描述玩家看到的东西、想改变的效果；叫外号或发截图也可以。AI 必须先按 [需求评估](.agents/skills/drg-requirements/SKILL.md) 提问并等你回答，每轮只问 1–3 个关键问题。即使描述已经很具体，也要先给你一份简短的目标、边界、风险和验收清单，**你明确同意这一版后才开始做**。中途改需求，要重新确认受影响的内容。

例如你说「把喷子弄猛点」，AI 应先用 [Wiki 检索](.agents/skills/drg-wiki/SKILL.md) 找候选，问「是工程师的主手，还是侦察兵的双管副手，或其他武器？」认准后再问「是想提高伤害、提高射速，还是只让声音和画面更有冲击感？」不会把搜索首条当成你的选择。

这是 AI 接单流程。自己双击示例、手动执行本地命令和自动回归不会弹出访谈，也不依赖联网。

## 第一次打开

从 GitHub 克隆或下载 ZIP 的开发版包含预编译模块、[分析和打包工具](docs/资产分析.md#3-工具来源)及两个示例的生成清单，不包含 `dist/` 成品。按下方步骤构建 HelloMiner，或按 [Mod Hub 指南](docs/ModHub.md)构建 HubMiner。

1. 解压到本机短路径（例如 `C:\DRGKit`），不要在压缩包内运行。仅试用成品可直接用交接包里的 `dist/HelloMiner.pak`，跳到第 3 步。要自己开发，先用 Epic Games Launcher 安装 UE 4.27.2，保留 Win64 支持和内置 Python。**不要用 UE5 转换工程。**
2. 关闭正在编辑该工程的 UE，双击 **`Start.cmd`**。它检查环境、生成并重载验证示例蓝图、Cook、核包。出现 `Ready` 后取 `dist/HelloMiner.pak`。首次需要建立缓存。交接包带匹配预编译模块，只改 JSON 或用现有工具不需要安装 VS。
3. 备份测试存档；在 MintCat 导入 PAK、启用、**执行集成安装并重启游戏**。预期：进空间站后出现一条中英问候，约 4 秒自动消失，不拦截操作。卸载：停用、重新集成、重启。裸放进 Paks 不等于加载入口。该示例不需要 UE4SS。若只想开发和验包，不必安装游戏或 MintCat。

## 把这段话交给 AI

在 AI 编程工具里**打开解压后的工程根目录**，不是只发 PAK 或 README。支持项目技能的客户端可以直接发现 `.agents/skills`；Claude Code 用 `/drg-modkit`；其他客户端先读 [AGENTS.md](AGENTS.md)。例：

> 先读 AGENTS.md，从 drg-requirements 开始，先问我，等我确认后再做。我想新建一个叫 SupplyNote 的独立 Mod，进洞显示「补给前先问队友」。不要改示例、存档或游戏目录。确认后请实际 build、verify，给我 PAK、SHA-256 和还需要进游戏验证的步骤。

或自己在这个目录打开 PowerShell，逐行执行，遇错先停：

```powershell
./modkit.cmd doctor
./modkit.cmd new SupplyNote --entry InitCave --message "补给前先问队友"
./modkit.cmd build SupplyNote
./modkit.cmd verify SupplyNote
```

修改 `Mods/SupplyNote.json` 的 `message` 或 `entry`，重新 `build`。`InitCave` 是洞穴，`InitSpacerig` 是空间站。双击 `FSD.uproject` 可在内容浏览器看 `SupplyNote` 文件夹的入口及 `WBP_Greeting`。准备手改时**先按[打包手册](docs/打包.md)切为 manual**；starter 只重建它自己生成且未改动的资产。不要重命名 FSD 工程。

## 想让玩家在游戏里改设置？

交接包另含 [HubMiner 示例](Mods/HubMiner.json) 和 `dist/HubMiner.pak`。只试这个示例时先停用 HelloMiner，避免两条问候重叠。在空间站通过社区 **Mod Hub** 打开「矿工问候 → 问候设置」，可调整开关、不透明度、颜色和重播键。Hub 本体须另装；不装仍可按默认值运行。不是 UE4SS 的 ModSettingsHub。

```powershell
./modkit.cmd new MyNotice --modhub --entry InitSpacerig --title "空间站提示" --author "Miner" --message "出发前记得喝一杯"
./modkit.cmd build MyNotice
./modkit.cmd verify MyNotice
```

从现有 Mod 接入、宿主版本核对、按键和存档验收见 [Mod Hub 手册](docs/ModHub.md)。这是可编辑的问候设置范例，不自动猜测现有玩法的配置字段。

## 从需求找命令

表中的短命令前加 `./modkit.cmd`。`--help` 看完整参数；`skills` 列出 19 个技能，首项是 `drg-requirements`，`skills drg-test` 阅读一篇。MintCat 是独立工具，命令按专门手册运行。

| 任务 | 命令或资料 |
|---|---|
| 开始访谈或确认变更 | `skills drg-requirements`，只展示指引，问题由 AI 在对话中提出 |
| 查别名、译名和游戏机制 | `skills drg-wiki`、`wiki 喷子`、`wiki 喷子 --lang en`、`wiki "Grappling Hook"` |
| 查原生类、字段、函数签名 | `sdk OnDeathDetailed`，只读 `Source/FSD`、`FSDEngine` 声明 |
| 找游戏资产、读蓝图和调用、模型骨架、材质参数、特效模块 | `catalog AssaultRifle/WPN_AssaultRifle`，`analyze /Game/WeaponsNTools/AssaultRifle/WPN_AssaultRifle --kms`；[游戏资产分析](docs/资产分析.md) |
| 看工程内图节点、控件、网格 LOD、材质、粒子 | `inspect /Engine/BasicShapes/Cube`，`inspect /Game/HelloMiner/InitSpacerig`；[编辑器分析](docs/编辑器分析.md) |
| 给原版引用生成 SDK 虚拟声明 | 自动推导：`virtual /Game/WeaponsNTools/AssaultRifle/WPN_AssaultRifle`；无游戏练习：`virtual Examples/Virtual.json`，`virtual Examples/Virtual.json --verify`；[类型和边界](docs/虚拟资产.md) |
| 自己写逻辑、生成蓝图 | `generate HelloMiner`，`compile`，`run 自有命令名 -nullrhi`；[Flow 与 Commandlet](docs/蓝图生成.md) |
| 手改资产、检查依赖与发行包 | `refs HelloMiner`，`pack HelloMiner`，`verify HelloMiner`；[清单与排错](docs/打包.md) |
| 社区 Mod Hub 设置页、宿主与接口版本 | `skills drg-modhub`、`build HubMiner`、`hub-preview HubMiner`、`hub-check --pak "本地整合包路径"`；[Mod Hub 手册](docs/ModHub.md) |
| 用 MintCat 搜索、下载、导出 Mod，封装单个 PAK 或整合多个 Mod | `skills drg-mintcat`；[MintCat CLI 分步操作与 PowerShell 示例](docs/MintCat-CLI.md) |
| 武器、怪物、地图、技能联机、HUD、音效、多语言 | [按目标选实战路线](docs/实战/index.md)。这些是接入方法和踩坑记录，不是一键生成完整玩法 |
| 自动回归、验证晚到控制器与防误发 | `test`；[自动化测试和证据边界](docs/自动化测试.md) |
| 交给下一位开发者 | `build HelloMiner`、`build HubMiner` 后 `handoff` → `dist/DRG-Modkit.zip` |

## 环境与失败处理

- `wiki` 是可选联网查询，使用 Python 标准库。含中文默认查[中文 BWIKI](https://wiki.biligame.com/drg/)，其他默认查[英文 DRG Wiki](https://deeprockgalactic.wiki.gg/)。`--lang zh` 或 `--lang en` 指定站点；少数外号会展开为搜索词，不是通用翻译。只提交公开关键词，不传私人信息。离线时可用外观、动作和场景继续确认；Wiki 不能证明本机版本的资产路径和实际数值。
- 工具优先使用当前会话的 `DRG_UE`，再找 Epic 安装注册表和默认目录。非标准安装：`$env:DRG_UE = 'E:\Epic Games\UE_4.27'`，然后在同一窗口 `./modkit.cmd doctor`。指向含 `Engine` 的目录。无引擎时，桌面 Python 3.7+ 也可调用离线的 `skills`、`sdk`、`new`、`catalog`、`analyze`、`verify`。`unreal` 模块只在 UE 进程内可用。
- 缺少模块先检查是否完整解压 `Binaries` 和 `Plugins/**/Binaries`。C++ 修改或确实需要重建：VS 2022 的 C++ 游戏开发、MSVC v143 **14.38.33130**（单个组件选 14.38）、Windows 10/11 SDK；关编辑器运行 `./modkit.cmd compile`。构建目标 `FSDEditor Win64 Development`，默认最多四个并发动作。不要篡改 BuildId。改过生成器还要重建资产。
- 首条错误看终端指向的 `Saved/Modkit` 日志。遇到路径过长换短路径。`Editor.lock` 阻止并发构建，不能识别手动开的 UE；退出编辑器后再操作。项目不修改游戏或自动安装。打包成功只证明该层检查通过。

