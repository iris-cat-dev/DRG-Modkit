# DRG Modkit · AI 开发入口

默认中文。在含 `FSD.uproject` 的根目录执行 PowerShell。

## 第 0 阶段：先问用户，确认后才开工（必做）

每项新委托、修复、范围变更都先读 [drg-requirements](.agents/skills/drg-requirements/SKILL.md)，即使用户直接点了其他技能。**首次回复必须提出具体问题，等用户回答，不能问完就做。** 每轮 1–3 问，没说清就继续问。信息已全也要复述目标、边界、风险、交付和可观察的验收标准，问「按这版开工吗？」。必须收到用户对当前完整版本的明确同意；「你看着办」、部分回答或带修改的同意不能跳过确认。

昵称、错别字、简称和外观描述不等于唯一对象。先用 [drg-wiki](.agents/skills/drg-wiki/SKILL.md) 辅助辨认，再用玩家熟悉的职业、装备位置、动作或截图让用户确认。不要问用户要类名或包路径，不能按搜索首条拍板。

确认前只允许阅读已有资料、查公开 Wiki 和提问，不得写入、生成、启动 UE 或打包。确认后才进入下列流程；同一范围内不因切换技能重复问。只解释已有事实或用法不算开发委托。

## 按任务读取技能

按需读 `.agents/skills/<名称>/SKILL.md`；无需插件也可 `./modkit.cmd skills` 列目录，`./modkit.cmd skills drg-requirements` 输出全文。需求确认后，先查已有 `Mods/*.json`，再取证、实现、核包与复测。不要把示例问候当成玩法实现。

| 请求 | 技能 |
|---|---|
| 任何新委托或改需求，先提问、评估、确认 | `drg-requirements` |
| 玩家别名、黑话、译名、机制与中英文 Wiki 搜索 | `drg-wiki` |
| 新接手、配置环境、首包、交接 | `drg-start` |
| 游戏资产、PAK、蓝图字节码、CDO 和调用链 | `drg-analyze` |
| 虚拟资产、原生对象声明、父蓝图和硬引用 | `drg-virtual` |
| UE C++ Commandlet、Flow、制作或修改蓝图 | `drg-blueprint` |
| 网格、骨骼、LOD、动画或槽位 | `drg-mesh` |
| 材质、实例、贴图与着色 | `drg-material` |
| Cascade、Niagara、特效生命周期 | `drg-fx` |
| 武器、装备、超频、配装 | `drg-weapon` |
| 怪物、Boss、命中、刷怪 | `drg-enemy` |
| 地图、地形、生态区、任务终端 | `drg-biome` |
| 技能、输入、伤害和联机同步 | `drg-net` |
| HUD、结算、语言切换 | `drg-ui` |
| 社区 Mod Hub、H 菜单、玩家设置页、按键与本地存档 | [drg-modhub](.agents/skills/drg-modhub/SKILL.md) |
| 声音与并发 | `drg-audio` |
| 本工程的发布清单、依赖、Cook、PAK 验证 | `drg-pack` |
| MintCat CLI、ModCat / mod.io 搜索、下载导出、单包与配置整合 | `drg-mintcat` |
| 自动化、故障回归与实机验证 | `drg-test` |

## 开发约束

- 唯一工程名 `FSD`，Windows UE 4.27.2。`Source/FSD`、`FSDEngine` 用于反射，不等于零售实现。`Plugins/DRGModkit` 只在编辑器执行。零售玩法要落在蓝图、数据及真实游戏已有类型上。
- 确认后开发先 `doctor`。CLI 输出和日志判断失败；不并行写同一工程。改 C++ 要 `compile`，随后重生成再 Cook。手改用 `manual`，禁止为通过检查删除未知资产或 `.lock`。默认不修改游戏目录、存档或自动安装。
- 搜索、下载、封包与部署分开授权。只搜不能自动下载，下载或打包不能自动安装。使用 [MintCat CLI](docs/MintCat-CLI.md) 时明确数据目录、游戏、Profile 和来源；不把第三方缓存混入交接包。
- 零售 `analyze` 与编辑器 `inspect` 分开。`Saved` 中的零售报告、虚拟声明、私有素材和本机 `.env` 均不得发布。游戏同路径覆盖不会合并，列明每个覆盖和版本风险。
- 每次发布给出改动入口、命令、成品、SHA-256、实测和未测范围。`test` 测模板；业务功能另做定向验收。仅 SDK 成功不能声称实机、多人、画面或音效通过。
