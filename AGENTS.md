# DRG Modkit · AI 开发入口

默认中文。在含 `FSD.uproject` 的根目录执行 PowerShell。

## 第 0 阶段：先问用户，确认后才开工（必做）

每项新委托、修复、范围变更都先读 [drg-requirements](.agents/skills/drg-requirements/SKILL.md)，即使用户直接点了其他技能。**首次回复必须提出具体问题，等用户回答，不能问完就做。** 每轮 1–3 问，没说清就继续问。信息已全也要复述目标、边界、风险、交付和可观察的验收标准，问「按这版开工吗？」。必须收到用户对当前完整版本的明确同意；「你看着办」、部分回答或带修改的同意不能跳过确认。

昵称、错别字、简称和外观描述不等于唯一对象。先用 [drg-wiki](.agents/skills/drg-wiki/SKILL.md) 辅助辨认，再用玩家熟悉的职业、装备位置、动作或截图让用户确认。不要问用户要类名或包路径，不能按搜索首条拍板。

确认前只允许阅读已有资料、查公开 Wiki 和提问，不得写入、生成、启动 UE 或打包。确认后才进入下列流程；同一范围内不因切换技能重复问。只解释已有事实或用法不算开发委托。

## 按任务读取技能

按需读 `.agents/skills/<名称>/SKILL.md`；无需插件也可 `./modkit.cmd skills` 列目录，`./modkit.cmd skills drg-requirements` 输出全文。需求确认后，先查已有 `Mods/*.json`，再取证、实现、核包与复测。不要把示例问候当成玩法实现。命令用法和示例见[开发手册](docs/README.md)。

| 阶段 | 任务与技能 |
|---|---|
| 确认 | [需求评估与确认](.agents/skills/drg-requirements/SKILL.md) · [外号、译名和 Wiki](.agents/skills/drg-wiki/SKILL.md) |
| 环境 | [接手工程、首包与交接](.agents/skills/drg-start/SKILL.md) |
| 取证 | [资产、字节码和依赖](.agents/skills/drg-analyze/SKILL.md) · [网格与动画](.agents/skills/drg-mesh/SKILL.md) · [材质](.agents/skills/drg-material/SKILL.md) |
| 实现 | [UE C++、Commandlet 与蓝图](.agents/skills/drg-blueprint/SKILL.md) · [虚拟资产与硬引用](.agents/skills/drg-virtual/SKILL.md) |
| 玩法 | [武器与配装](.agents/skills/drg-weapon/SKILL.md) · [敌人与刷怪](.agents/skills/drg-enemy/SKILL.md) · [地图与生态区](.agents/skills/drg-biome/SKILL.md) · [技能、输入、伤害和联机](.agents/skills/drg-net/SKILL.md) |
| 表现 | [HUD、结算和语言](.agents/skills/drg-ui/SKILL.md) · [Mod Hub、H 菜单与偏好存档](.agents/skills/drg-modhub/SKILL.md) · [特效](.agents/skills/drg-fx/SKILL.md) · [音效](.agents/skills/drg-audio/SKILL.md) |
| 交付 | [清单、Cook 与核包](.agents/skills/drg-pack/SKILL.md) · [MintCat 搜索、导出与集成](.agents/skills/drg-mintcat/SKILL.md) · [回归与实机验收](.agents/skills/drg-test/SKILL.md) |

## 维护入口

- `Tools/modkit.py` 负责命令解析与调度。`Tools/commands/` 放检索、Wiki 和编辑器操作，`Tools/core/` 管工程路径、UE、清单和 PAK 约定，`Tools/analysis/` 管资产与接口分析，`Tools/packaging/` 管构建、验包和交接。
- 编辑器实现位于 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/`。共用建图工具放 `Common/`，普通入口放 `Blueprint/`，社区设置页放 `ModHub/`，检查与虚拟声明分别放 `Inspect/`、`Virtual/`。
- 变更工具布局时，同步维护 `Tools/packaging/handoff.py` 的交接清单和 `Tools/tests/` 中的隔离回归。`Mods/` 放可构建的清单，`Examples/` 放独立练习输入。

## 开发约束

- 唯一工程名 `FSD`，Windows UE 4.27.2。`Source/FSD`、`FSDEngine` 用于反射，不等于零售实现。`Plugins/DRGModkit` 只在编辑器执行。零售玩法要落在蓝图、数据及真实游戏已有类型上。
- 确认后开发先 `doctor`。CLI 输出和日志判断失败；不并行写同一工程。改 C++ 要 `compile`，随后重生成再 Cook。手改用 `manual`，禁止为通过检查删除未知资产或 `.lock`。默认不修改游戏目录、存档或自动安装。
- 搜索、下载、封包与部署分开授权。只搜不能自动下载，下载或打包不能自动安装。使用 [MintCat CLI](docs/reference/MintCat-CLI.md) 时明确数据目录、游戏、Profile 和来源；不把第三方缓存混入交接包。
- 零售 `analyze` 与编辑器 `inspect` 分开。`Saved` 中的零售报告、虚拟声明、私有素材和本机 `.env` 均不得发布。游戏同路径覆盖不会合并，列明每个覆盖和版本风险。
- 每次发布给出改动入口、命令、成品、SHA-256、实测和未测范围。`test` 测模板；业务功能另做定向验收。仅 SDK 成功不能声称实机、多人、画面或音效通过。
