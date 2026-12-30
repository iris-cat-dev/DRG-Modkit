# DRG Modkit · 深岩银河蓝图 Mod 开发工具包

在 **Windows x64 + UE 4.27.2** 上，用可编辑的 `FSD.uproject` 生成蓝图、分析资产、Cook 并制作玩家用的 PAK。可以自己操作，也可以让 AI 协作。构建示例和核包可离线完成。

[快速开始与排错](docs/getting-started/快速开始.md) · [文档导航与命令速查](docs/README.md) · [玩法实战](docs/tutorials/index.md)

## 三步跑通 HelloMiner

**GitHub 开发版**（克隆或下载源码 ZIP）带预编译模块、工具和示例配方，不含 `dist/` 成品。**`handoff` 生成的 `DRG-Modkit.zip`** 另含两个示例 PAK 和核包记录，只试玩可直接做第 3 步。交接包不是个人 Mod 备份。

1. **准备工程。** 解压到短路径，例如 `C:\DRGKit`。通过 Epic Games Launcher 安装 UE 4.27.2，保留 Win64 和内置 Python，不要用 UE5 转换。预编译模块匹配时无需 Visual Studio。
2. **构建并核包。** 关闭该工程的 UE，双击 `Start.cmd`。看到 `Ready` 后取 `dist/HelloMiner.pak`。若中途停止，在工程根目录用 PowerShell 运行 `./modkit.cmd doctor`，按[常见问题](docs/getting-started/快速开始.md#常见问题)检查 `DRG_UE`、模块与日志。
3. **进游戏验收。** 备份测试存档，用另装的 MintCat 导入并启用 PAK，**执行集成安装并重启游戏**。进空间站应看到中英问候，约 4 秒后消失，不挡操作；进洞不触发。卸载时停用、重新集成并重启。示例无需 UE4SS，工具不会自动安装。

## 开发自己的 Mod

公共 SDK 装一次。`project-new` 默认只写 `Project.json`、`Mod.json` 和启动脚本，无需 UE。多个 Mod 复用 SDK 和构建缓存，各自保存资产、日志、成品。

```powershell
./modkit.cmd project-new RescueNote --message "撤离时记得集合"
Set-Location ../DRG-Projects/RescueNote
./modkit.cmd build
./modkit.cmd verify
```

手改前切换到 `manual`，用 `./modkit.cmd editor` 打开本项目。旧工程用 `project-migrate` 无损复制到新目录；需要整套 SDK 才加 `--standalone`。见[工程、版本与交接](docs/getting-started/快速开始.md#按-mod-建独立工程)。

## 与 AI 协作

用 AI 编程工具打开**工程根目录**。支持项目技能的客户端可直接读取 `.agents/skills`；Claude Code 用 `/drg-modkit`，其他客户端从 [AGENTS.md](AGENTS.md) 开始。可以这样说：

> 新建独立的 SupplyNote，进洞时给本人显示「补给前先问队友」。不要改示例、存档或游戏目录。执行 build、verify，给我 PAK、SHA-256 和实机验收步骤。

目标明确就直接做，补充条件后接着做。外号、截图也可以，AI 先查已有资料，只有影响结果的歧义才[集中询问](.agents/skills/drg-requirements/SKILL.md)。想先看方案可以直接说。要实际运行，可说「帮我在隔离副本进任务实测」，AI 可部署、启动、取证和回滚；外部工具要求人工审批时只交接该步。

## 示例与能力边界

| 输入 | 在工程根目录用 PowerShell 运行 | 结果 |
|---|---|---|
| 长期维护独立 Mod | `./modkit.cmd project-new MyMod --empty` | 新建轻量空工程。业务源码用 `export`，含 SDK 的独立包用 `export --standalone`，公共模板用 `handoff` |
| 旧 UE 工程和原始素材 | `legacy-import ID --content 旧Content --pak 旧.pak --raw 原始素材` | [按旧包清点和去重](docs/getting-started/快速开始.md)，默认预览，不从 Cook 文件反造源码 |
| 外观替换与表情 | `art-check 模型.blend`、`expressions ID --config 配置.json`、`cosmetic-check ID --previous 旧.pak` | [Blender 体检](docs/reference/资产分析.md)、[写入表情曲线](docs/reference/编辑器分析.md)和[成品风险对照](docs/guides/打包.md)，不预测官方评级 |
| 用户界面 | `./modkit.cmd new-hud MyPanel --style native` | [原生 HUD 或独立层](docs/tutorials/HUD与结算.md)，`hud-check` 与 `hud-preview` 检查重载和布局 |
| 结算与统计 | `./modkit.cmd events 救援`、`./modkit.cmd build MissionStats`、`./modkit.cmd report-preview MissionStats` | [事件索引](docs/reference/游戏事件索引.md)与[逐人结算报表](docs/tutorials/HUD与结算.md#6-生成逐人结算报表)，可创建浮层或原生卡增行 |
| 自定义设置及译文 | `new ID --modhub --settings fields.json`、`locale-import Texts strings.csv` | [设置页和偏好](docs/guides/ModHub.md)与[多语言配方](docs/tutorials/多语言.md) |
| 多事件与换图 | `new-trace`、`trace-report`、`lifecycle-check` | [多来源时间线](docs/tutorials/技能与多人.md)与[退场检查](docs/reference/编辑器分析.md)，不是实机结论 |
| 动作、装备与特效 | `anim-inspect`、`anim-retarget`、`new-presentation ID --config Examples/Presentation.json` | [一份配方](docs/guides/打包.md#表现配方)生成双视角外观、第三人称动作、终端、剪影、材质、声音和粒子。示例只给配置，自备有权使用的素材 |
| 场景录像与视觉回归 | `preview ID --help`、`lab-scene-check`、`lab-launch --scenario`、`lab-play`、`lab-compare` | [隔离录像、骨骼和曲线预览、像素对照](docs/reference/MintCat-CLI.md#场景录像与视觉回归)，诊断模式不计入业务验收 |
| 业务验证 | `acceptance-plan`、`acceptance-verify`、`lab-create`、`acceptance-collect` | [分层验收与自定义验证器](docs/reference/自动化测试.md)和 [MintCat 隔离场次](docs/reference/MintCat-CLI.md) |
| 版本维护 | `mod-history`、`pak-diff`、`release-prepare`、`release-check`、`release-receipt` | [历史对照](docs/reference/资产分析.md)、[本地发布与恢复](docs/guides/打包.md)及 [mod.io 原条目更新与回读](.agents/skills/drg-publish/SKILL.md)，命令不自动上传 |
| [Examples/Mods/HelloMiner.json](Examples/Mods/HelloMiner.json) | `./modkit.cmd build HelloMiner` | 普通空间站问候，见[蓝图生成](docs/guides/蓝图生成.md) |
| [Examples/Mods/HubMiner.json](Examples/Mods/HubMiner.json) | `./modkit.cmd build HubMiner` | 带可选[社区 Mod Hub 设置页](docs/guides/ModHub.md)的问候。宿主另装，无宿主按默认值运行；试玩前先停用 HelloMiner |
| 已 Cook 的本地资产 | `./modkit.cmd patch-fields /Game/WeaponsNTools/SupplyPod/ITM_SupplyDrop` | [改数值](docs/guides/打包.md#修改已-cook-的数值)或[换硬引用](docs/guides/打包.md#替换原版资产硬引用)，固定源指纹，重打并回读 |
| DataTable | `./modkit.cmd table-export /Game/GameElements/Schematics/DT_SchematicPricingTable --out prices.csv` | [按行名和列路径批改](docs/guides/打包.md#datatable-批量编辑)，填 `after` 后 `new-table` |
| 自有 WAV、静态 FBX / OBJ | `./modkit.cmd new-media MyAssets --audio shot.wav --model mag.obj` | [导入音效与静态模型](docs/guides/打包.md#导入音效与静态模型)，可单独导入，`build MyAssets` 生成资源包 |
| [Examples/Mods/HealthWatch.json](Examples/Mods/HealthWatch.json) | `./modkit.cmd build HealthWatch` | [只读 HUD](docs/guides/蓝图生成.md#运行时观测) 观察本地生命和事件次数；`watch-preview HealthWatch` 只渲染 SDK 预览 |
| [Examples/Mods/DamageTrace.json](Examples/Mods/DamageTrace.json) | `./modkit.cmd build DamageTrace` | [逐事件采集](docs/guides/蓝图生成.md#逐事件采集)目标、瞬时读数和参数，用 `event-read` 读出 JSON |
| [Examples/Mods/PeerProbe.json](Examples/Mods/PeerProbe.json) | `./modkit.cmd build PeerProbe` 后 `./modkit.cmd peer-test PeerProbe` | [双端验证](docs/reference/自动化测试.md#双端复制验证)：两个隔离 UE 进程测试迟加入，`peer-check` 另核两端记录 |
| [Examples/Virtual.json](Examples/Virtual.json) | `./modkit.cmd virtual Examples/Virtual.json` | 本地[虚拟声明](docs/guides/虚拟资产.md)，不是可构建的 Mod，不随 PAK 发布 |

`Examples/Mods/` 放公共 SDK 的示例配方。自己的 Mod 用[独立轻量工程](docs/getting-started/快速开始.md#按-mod-建独立工程)，编辑工程内的 `Mod.json`；手改蓝图前先按[打包手册](docs/guides/打包.md)切到 `manual`。

工程提供 FSD 反射声明与编辑器插件，不是游戏源码，也不能独立运行 DRG。武器、怪物、联机等玩法需另行实现；[自动回归](docs/reference/自动化测试.md)和 `verify` 不能替代游戏实测。项目按 [MIT](LICENSE) 许可提供，[随附工具](docs/reference/资产分析.md#3-工具来源)受各自授权约束。搜索、下载、封包和隔离部署见 [MintCat 手册](docs/reference/MintCat-CLI.md)。
