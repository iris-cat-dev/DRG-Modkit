# DRG Modkit · 深岩银河蓝图 Mod 开发工具包

在 **Windows x64 + UE 4.27.2** 上，用可编辑的 `FSD.uproject` 生成蓝图、分析资产、Cook 并制作玩家用的 PAK。可以自己操作，也可以让 AI 协作。构建示例和核包可离线完成，不需要其他作者的工程、API Key、pip、游戏或 MintCat。

[快速开始与排错](docs/getting-started/快速开始.md) · [文档导航与命令速查](docs/README.md) · [玩法实战](docs/tutorials/index.md)

## 三步跑通 HelloMiner

**GitHub 开发版**（克隆或下载 ZIP）带预编译模块、工具和示例配方，不带 `dist/` 成品。**交接包**（`handoff` 生成的 `DRG-Modkit.zip`）另含两个示例 PAK 和核包记录，只试玩可直接做第 3 步。交接包不是个人 Mod 备份。

1. **准备工程。** 解压到短路径，例如 `C:\DRGKit`。通过 Epic Games Launcher 安装 UE 4.27.2，保留 Win64 和内置 Python，不要用 UE5 转换。预编译模块匹配时无需 Visual Studio。
2. **构建并核包。** 关闭该工程的 UE，双击 `Start.cmd`。看到 `Ready` 后取 `dist/HelloMiner.pak`。若中途停止，在工程根目录用 PowerShell 运行 `./modkit.cmd doctor`，按[常见问题](docs/getting-started/快速开始.md#常见问题)检查 `DRG_UE`、模块与日志。
3. **进游戏验收。** 备份测试存档，用另装的 MintCat 导入并启用 PAK，**执行集成安装并重启游戏**。进空间站应看到中英问候，约 4 秒后消失，不挡操作；进洞不触发。卸载时停用、重新集成并重启。示例无需 UE4SS，工具不会自动安装。

## 与 AI 协作

用 AI 编程工具打开**工程根目录**。支持项目技能的客户端可直接读取 `.agents/skills`；Claude Code 用 `/drg-modkit`，其他客户端从 [AGENTS.md](AGENTS.md) 开始。可以这样说：

> 先读 AGENTS.md，先问我，等我确认后再做。新建一个独立的 SupplyNote，进洞显示「补给前先问队友」。不要改示例、存档或游戏目录。确认后请执行 build、verify，给我 PAK、SHA-256 和实机验收步骤。

AI 必须先按[需求评估](.agents/skills/drg-requirements/SKILL.md)提问并等待，每轮 1–3 问。外号或截图也可以，先认准对象，再确认目标、边界、风险、交付物和验收标准。**你明确同意当前完整方案后才开工**；变更需求要重新确认。双击示例、手动执行命令和自动回归不触发访谈。

## 示例与能力边界

| 输入 | 在工程根目录用 PowerShell 运行 | 结果 |
|---|---|---|
| [Mods/HelloMiner.json](Mods/HelloMiner.json) | `./modkit.cmd build HelloMiner` | 普通空间站问候，见[蓝图生成](docs/guides/蓝图生成.md) |
| [Mods/HubMiner.json](Mods/HubMiner.json) | `./modkit.cmd build HubMiner` | 带可选[社区 Mod Hub 设置页](docs/guides/ModHub.md)的问候。宿主另装，无宿主按默认值运行；试玩前先停用 HelloMiner |
| [Examples/Virtual.json](Examples/Virtual.json) | `./modkit.cmd virtual Examples/Virtual.json` | 本地[虚拟声明](docs/guides/虚拟资产.md)，不是可构建的 Mod，不随 PAK 发布 |

`Mods/` 放可运行的构建配方。要做自己的 Mod，见[新建进洞提醒](docs/getting-started/快速开始.md#换成自己的进洞提醒)；手改蓝图前先按[打包手册](docs/guides/打包.md)切到 `manual`。

工程提供 FSD 反射声明与编辑器插件，不是游戏源码，也不能独立运行 DRG。武器、怪物、联机等玩法需另行实现；[自动回归](docs/reference/自动化测试.md)和 `verify` 不能替代游戏实测。项目按 [MIT](LICENSE) 许可提供，[随附工具](docs/reference/资产分析.md#3-工具来源)受各自授权约束。MintCat 搜索、下载、封包和部署须[分别授权](docs/reference/MintCat-CLI.md)。
