# DRG Modkit 文档

[项目首页](../README.md) · [快速开始](getting-started/快速开始.md) · [AI 协作规则](../AGENTS.md)

第一次使用？按[快速开始](getting-started/快速开始.md)准备 UE、构建 HelloMiner 并验收，或从交接包直接试用成品。该页也列出了 `DRG_UE`、编译工具链、常见错误和模板交接步骤。

## 按任务找手册

用 PowerShell 在公共 SDK 根目录或轻量工程 `Project.json` 所在目录执行。短命令前加 `./modkit.cmd`；在业务目录可以省略本工程 ID，用 `editor` 打开 UE。`./modkit.cmd --help` 看完整列表。MintCat 是独立工具，按它自己的手册运行。

| 任务 | 命令示例 | 手册 |
|---|---|---|
| 创建、迁移或交接独立工程 | `project-new ID --empty`、`project-list`、`project-migrate ID --root 新目录`、`project-upgrade ID`、`project-doctor ID --frozen`、`export [ID] [--standalone]` | [轻量工程与作者源码](getting-started/快速开始.md#按-mod-建独立工程) |
| 清点非 Modkit 的旧工程与原始素材 | `legacy-import ID --content 旧Content --pak 旧.pak --raw 素材目录` | [迁移到新目录](getting-started/快速开始.md)，默认不落盘 |
| 外观 Mod 的制作和发布风险 | `art-check 模型.blend --texture 普通.png --texture 变体.png` → `expressions ID --config 配置.json` → `build ID` → `cosmetic-check ID --previous 旧.pak` | [美术体检](reference/资产分析.md) · [表情曲线](reference/编辑器分析.md) · [成品风险](guides/打包.md) |
| 研究 mod.io 历史版本和资产变化 | `mod-history files.json --search 关键词`、`pak-diff old.pak new.pak --details` | [版本对照](reference/资产分析.md) |
| 检查换图退场及业务证据 | `lifecycle-check ID --strict`、`acceptance-plan`、`acceptance-collect`、`acceptance-report` | [退场静态检查](reference/编辑器分析.md)与[业务验收](reference/自动化测试.md) |
| 查事件、统计口径与任务报表 | `events 救援`、`new-report MyReport`、`build MissionStats`、`report-check MissionStats`、`report-preview MissionStats` | [游戏事件索引](reference/游戏事件索引.md) · [结算模板](tutorials/HUD与结算.md#6-生成逐人结算报表) |
| 编排隔离实机与清理 | `lab-create` → `lab-deploy` → `lab-launch` → `lab-capture` → `lab-report` → `lab-clean` | [实验副本、授权和回收](reference/MintCat-CLI.md) |
| 录制与对照场景 | `preview ID --help`、`lab-scene-check`、`lab-launch ID Run --scenario 场景.json`、`lab-play`、`lab-compare` | [观察器、动作预览与视觉回归](reference/MintCat-CLI.md#场景录像与视觉回归) · [预览场景示例](../Examples/PreviewScene.json) |
| 生成原生面板、参数设置和语言包 | `new-hud`、`new ID --modhub --settings fields.json`、`locale-import` / `locale-export` / `locale-check` | [HUD](tutorials/HUD与结算.md) · [设置](guides/ModHub.md) · [语言](tutorials/多语言.md) |
| 同场多个委托的发生顺序与间隔 | `new-trace`、`trace-read`、`trace-report`、`trace-compare` | [采集和关联](tutorials/技能与多人.md) |
| 版本准备、mod.io 更新与回下载核验 | `release-prepare`、`release-check`、`release-archive`、`release-receipt`、`release-rollback` | [本地发布流程](guides/打包.md) · [原条目、授权与公开回读](../.agents/skills/drg-publish/SKILL.md) |
| 生成问候、编写自己的蓝图逻辑 | `generate HelloMiner`、`compile`、`run 自有命令名 -nullrhi` | [蓝图生成、Flow 与 Commandlet](guides/蓝图生成.md) |
| 做可选的社区 H 菜单设置页 | `build HubMiner`、`hub-preview HubMiner`、`hub-check --pak "本地整合包路径"` | [Mod Hub 接入、版本与存档](guides/ModHub.md) |
| 从生成切换到手改，检查依赖、Cook、核包 | `refs HelloMiner`、`pack HelloMiner`、`verify HelloMiner` | [打包清单与排错](guides/打包.md) |
| 从已 Cook 的包修改数值而不改原件 | `patch-fields /Game/WeaponsNTools/SupplyPod/ITM_SupplyDrop`、`new-patch`、`build`、`verify` | [基线与整包回读](guides/打包.md#修改已-cook-的数值) |
| 按行名批改一张或多张 DataTable | `table-export`、`new-table`、`build` | [表格导出与回读](guides/打包.md#datatable-批量编辑) |
| 导入本地 WAV 与 FBX / OBJ，替换现有资产引用 | `new-media`、`new-patch --replace`、`build --target-pak` | [导入](guides/打包.md#导入音效与静态模型)与[硬引用替换](guides/打包.md#替换原版资产硬引用) |
| 重定向动作、换装与美术表现 | `anim-inspect`、`anim-retarget`、`new-presentation ID --config Examples/Presentation.json` | [单一表现配方](guides/打包.md#表现配方)，本地素材不在模板内 |
| 在游戏内看数值和委托次数 | `new-watch`、`build HealthWatch`、`watch-preview HealthWatch` | [运行时观测](guides/蓝图生成.md#运行时观测) |
| 记录委托参数、时间和来源对象 | `new-watch --event … --capture`、`build DamageTrace`、`event-read` | [逐事件采集](guides/蓝图生成.md#逐事件采集) |
| 检查复制、迟加入和两端一致性 | `new-peer`、`build PeerProbe`、`peer-test PeerProbe`、`peer-check` | [双端复制验证](reference/自动化测试.md#双端复制验证) |
| 补齐 SDK 缺少的原版引用 | `virtual /Game/WeaponsNTools/AssaultRifle/WPN_AssaultRifle` | [虚拟资产的类型与边界](guides/虚拟资产.md) |
| 查本地游戏包、蓝图字节码、骨架、材质和特效 | `catalog AssaultRifle/WPN_AssaultRifle`、`analyze /Game/WeaponsNTools/AssaultRifle/WPN_AssaultRifle --kms` | [游戏资产分析](reference/资产分析.md) |
| 查看编辑器中的节点、控件、网格 LOD、材质与粒子 | `inspect /Engine/BasicShapes/Cube`、`inspect /Game/HelloMiner/InitSpacerig` | [编辑器分析](reference/编辑器分析.md) |
| 回归控制器晚到、蓝图重载和防误发 | `test` | [自动化测试与实机分界](reference/自动化测试.md) |
| 搜索、下载、导出第三方 Mod，封包、整合或隔离部署实测 | `skills drg-mintcat` 只显示指引 | [MintCat CLI 分步操作与 PowerShell 示例](reference/MintCat-CLI.md) |
| 把基础模板交给另一位开发者 | `build HelloMiner`、`build HubMiner`、`handoff` → `dist/DRG-Modkit.zip` | [交接给下一位开发者](getting-started/快速开始.md#交接给下一位开发者) |

`Examples/Mods/` 放可构建的示例配方，例如 [HelloMiner](../Examples/Mods/HelloMiner.json) 和 [HubMiner](../Examples/Mods/HubMiner.json)。[Examples/Virtual.json](../Examples/Virtual.json) 是**虚拟声明输入**，不是 Mod 配方。无游戏文件时可用 `virtual Examples/Virtual.json` 练习，再用 `virtual Examples/Virtual.json --verify` 重载检查；不要把声明发给玩家。

## 查名称与需求

- `skills` 列出项目技能；`skills drg-events`、`skills drg-stats`、`skills drg-modhub` 或 `skills drg-test` 读取单篇。按任务选择，不用按顺序执行。目标明确时直接做，有关键歧义时再参考 [drg-requirements](../.agents/skills/drg-requirements/SKILL.md)。
- `skills drg-wiki` 说明如何辨认玩家外号。`wiki 喷子`、`wiki 喷子 --lang en`、`wiki "Grappling Hook"` 是可选联网查询，使用 Python 标准库。含中文默认查[中文 BWIKI](https://wiki.biligame.com/drg/)，其他默认查[英文 DRG Wiki](https://deeprockgalactic.wiki.gg/)。`--lang zh` 或 `--lang en` 指定站点；少数外号会展开为搜索词，不是通用翻译。只提交公开关键词，离线时用外观、动作和场景辨认。
- `sdk OnDeathDetailed` 只读 `Source/FSD`、`Source/FSDEngine` 中的类、字段和函数签名。Wiki 不能证明本机版本的资产路径和实际数值，SDK 也不是游戏实现；需要零售证据时用有权读取的匹配版本做[资产分析](reference/资产分析.md)。

## 实战教程

[实战索引](tutorials/index.md) 按玩法列出第一步、碰到的原版资产和验收边界。下列文章是实现路线，不是一键生成器：

- 新内容：[武器、改装与超频](tutorials/武器.md) · [怪物与刷怪](tutorials/怪物.md) · [地图、生态区与任务](tutorials/地图.md)
- 玩家交互：[技能与多人](tutorials/技能与多人.md) · [HUD 与结算](tutorials/HUD与结算.md) · [音效](tutorials/音效.md) · [多语言](tutorials/多语言.md)

## 给维护者：新增功能改哪里

保留 `Start.cmd` 作为首包入口，`modkit.cmd` 调用 `Tools/modkit.py`。新增子命令在 Python 入口注册参数并分派，实现放到对应模块，不另加一套启动脚本。

| 变更 | 维护位置（相对工程根目录） |
|---|---|
| SDK 版本、业务根、UE 缓存、编译增量、进程锁、配方与 PAK 格式 | `Tools/core/` 下的 `context.py`、`workspace.py`、`native.py`、`engine.py`、`mod.py`、`pak.py` |
| 技能与 SDK 查询、Wiki、编辑器命令 | `Tools/commands/` 下的 `discovery.py`、`wiki.py`、`editor.py` |
| Cooked 分析、版本差异、Hub 核对、编辑器引用、双端比对和事件解码 | `Tools/analysis/` 下的 `assets.py`、`diff.py`、`hub.py`、`ue_refs.py`、`peer.py`、`events.py` |
| Cook、PAK、字段补丁、表格、引用替换与交接 | `Tools/packaging/` 下的 `pack.py`、`patch.py`、`tables.py`、`redirect.py`、`handoff.py` 与 `release.py`。更新公共清单 `Template.json`，重编公共编辑器时用 `compile --template`，再用解压副本验证 |
| 工程、取证、生成器及发布命令 | 入口 `Tools/modkit.py` 调用 `Tools/commands/` 各模块的 `register`；工程管理和输入收集在 `project.py`、`transfer.py`。UE 操作用 `exclusive(ue=True)`；纯业务文件互斥用 `exclusive()`。不要整树打包工作区 |
| 隔离工程和回归编排；分场景用例 | `Tools/tests/regression.py`；同目录按场景注册，见[验收范围](reference/自动化测试.md)。`ue_data.py` 由 UE 内部执行 |
| 随附可执行文件与许可 | `Tools/bin/repak/`、`Tools/bin/UAssetStudio/`。更新时核对[工具来源、版本、SHA-256 与授权](reference/资产分析.md#3-工具来源) |

编辑器 C++ 在 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/`：`Blueprint/DRGStarterCommandlet.*` 负责普通入口生成与验证，`Common/DRGGraph.*` 提供共用建图工具（`#include "Common/DRGGraph.h"`）。Hub 设置放 `ModHub/`，原生面板放 `Hud/`，语言切换放 `Locale/`，观测与事件采集放 `Watch/`，退场演练放 `Lifecycle/`，双端探针放 `Peer/`，音效与静态网格导入放 `Media/`，编辑器分析放 `Inspect/`，虚拟声明放 `Virtual/`。修改 C++ 后先 `compile`，再重新生成相关资产；为新行为补上[回归与实机验收](reference/自动化测试.md)。

报表由 `Tools/commands/report.py` 与 `Private/Report/` 生成。`Private/UI/` 提供控件和主题，`Common/DRGSessionData.h`、`DRGChecks.h`、`DRGVerification.h` 分别用于跨图值快照、运行夹具和自定义 `manual` 验证。`events` 查证据，`event-read` 解观测存档，两者不混用。

文档按读者任务维护：首次操作放 `getting-started/`，制作流程放 `guides/`，命令细节、证据与排错放 `reference/`，玩法路线放 `tutorials/`。新增文章在本页登记；若影响 AI 协作，同时更新 [AGENTS.md](../AGENTS.md) 和相应项目技能。

<!-- modkit:local -->
## 本地实战记录

- [Enemy Wave Timer：蓝图读取虫潮剩余时间](实战/EnemyWaveTimer-蓝图内存读取.md) · 两路秒数的来源、蓝图内存读取、房主同步和退场复核。
- [SteamHelper：蓝图读取指定玩家的网络身份](实战/SteamHelper-蓝图读取网络身份.md) · 资产标签导出、客机发送缓存为空的原因、Cook 后双端验证与 Steam 离线对照。
- [蓝图 HTTP：AI 对话、翻译与在线查询](实战/蓝图HTTP与AI接入.md) · 零售版 POST 能力边界、DX11 / DX12 图片回读对照、网页输入与第三方 API 接入方案。
