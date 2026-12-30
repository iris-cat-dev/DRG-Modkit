# DRG Modkit · AI 开发入口

默认中文。在公共 SDK 的 `FSD.uproject` 或业务工程 `Project.json` 所在目录执行 PowerShell。

## 默认直接做

目标明确就执行，沿用对话中已有的决定和限制。用户说「开工」「你定」或补充条件时，按最新要求继续，不重发方案索要同意。用户明确要求先讨论、只分析或不启动时，按其边界做。

先查对话、清单、代码和本机环境。能推定的低风险细节选可逆默认值；只在缺失信息会改变目标、验收结果或带来未授权的实际影响时，集中问必要的问题，继续做不受影响的部分。对象不明时参考 [需求判断](.agents/skills/drg-requirements/SKILL.md) 和 [Wiki](.agents/skills/drg-wiki/SKILL.md)，不用玩家提供类名或路径。

先验证决定成败的核心行为，再扩展对照。实机问题要在指定场景取证；模拟值、诊断包和编辑器结果不能替代目标。汇报先说拿到了什么、缺什么，避免用过程清单淹没结论。

## 按任务读取技能

直接选与当前任务相关的技能，不逐项走表。`./modkit.cmd skills` 列目录，`./modkit.cmd skills drg-test` 输出单篇。开发 Mod 时先查 `project-list`，区分轻量工程 `Mod.json`、独立完整工程 `Mods/<ID>.json` 和公共 SDK 示例 `Examples/Mods/<ID>.json`；命令用法见[开发手册](docs/README.md)。

| 阶段 | 任务与技能 |
|---|---|
| 需要澄清时 | [需求与验收](.agents/skills/drg-requirements/SKILL.md) · [外号、译名和 Wiki](.agents/skills/drg-wiki/SKILL.md) |
| 环境 | [接手工程、首包与交接](.agents/skills/drg-start/SKILL.md) |
| 取证 | [资产、字节码和依赖](.agents/skills/drg-analyze/SKILL.md) · [网格与动画](.agents/skills/drg-mesh/SKILL.md) · [材质](.agents/skills/drg-material/SKILL.md) |
| 统计 | [游戏事件与证据](.agents/skills/drg-events/SKILL.md) · [统计口径与结算](.agents/skills/drg-stats/SKILL.md) |
| 实现 | [UE C++、Commandlet 与蓝图](.agents/skills/drg-blueprint/SKILL.md) · [虚拟资产与硬引用](.agents/skills/drg-virtual/SKILL.md) |
| 玩法 | [武器与配装](.agents/skills/drg-weapon/SKILL.md) · [敌人与刷怪](.agents/skills/drg-enemy/SKILL.md) · [地图与生态区](.agents/skills/drg-biome/SKILL.md) · [技能、输入、伤害和联机](.agents/skills/drg-net/SKILL.md) |
| 表现 | [HUD、结算和语言](.agents/skills/drg-ui/SKILL.md) · [Mod Hub、H 菜单与偏好存档](.agents/skills/drg-modhub/SKILL.md) · [特效](.agents/skills/drg-fx/SKILL.md) · [音效](.agents/skills/drg-audio/SKILL.md) |
| 交付 | [清单、Cook 与核包](.agents/skills/drg-pack/SKILL.md) · [MintCat 整合与部署](.agents/skills/drg-mintcat/SKILL.md) · [回归与实机验收](.agents/skills/drg-test/SKILL.md) · [mod.io 发布与回读](.agents/skills/drg-publish/SKILL.md) |

## 维护入口

- `Tools/modkit.py` 负责命令解析与调度。`Tools/commands/` 放检索、Wiki 和编辑器操作，`Tools/core/` 管工程路径、UE、清单和 PAK 约定，`Tools/analysis/` 管资产与接口分析，`Tools/packaging/` 管构建、验包和交接。
- 长期业务开发用 `project-new ID --empty` 或 `--from-current`，默认轻量工程。在业务目录用 `build`、`verify`、`editor`，业务 C++ 放 `Source/DRGModkitEditor`，不手改共享工作区。旧工程迁移用 `project-migrate ID --root 新工程集`，保留原件。`export` 交接业务源码，`--standalone` 携带 SDK，`handoff` 只交接公共模板。历史版本与变更用 `mod-history`、`pak-diff`。发布先做 `release-check --preflight`，不把本地归档或公开 JSON 比对当作线上发布。
- 非 Modkit 的旧作者工程用 `legacy-import` 对照旧 PAK 清点后迁入新目录。外观替换先评估纯资源路线；`art-check` 查源模型，`expressions` 为动画写入表情，`preview` 在隔离零售引擎观察，`cosmetic-check --previous 旧.pak` 查相对旧版的风险。离屏预览不等于任务实测，检查不能代官方审核。实际发布须用户明确要求，平台声明由本人确认，`release-receipt` 只核验已采集的回执。
- 编辑器实现位于 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/`。共用建图工具放 `Common/`，普通入口放 `Blueprint/`，社区设置页放 `ModHub/`，只读观测与事件采集放 `Watch/`，双端探针放 `Peer/`，自有音效和静态模型导入放 `Media/`，检查与虚拟声明分别放 `Inspect/`、`Virtual/`。
- 先用 `events 关键词` 查取数边界。原版统计可直接走 `new-report`、`report-check` 和 `report-preview`。公共会话、场景和验证接口在 `Private/Common`，可复用控件在 `Private/UI`，结算配方、采集与挂接在 `Private/Report`；业务归因规则不写入公共模板。
- 原生面板、本地化、退场验证分别在 `Private/Hud`、`Private/Locale`、`Private/Lifecycle`。新增公共源码、文档或脚本同步维护 `Tools/packaging/Template.json` 与 `Tools/tests/` 中的隔离回归；确认公共编辑器不含业务代码后执行 `compile --template` 登记指纹。`Examples/Mods/` 放可构建的示例配方，`Examples/Virtual.json` 是声明练习输入，`Tools/tests/fixtures/` 放测试数据。

## 开发约束

- 唯一工程名 `FSD`，Windows UE 4.27.2。`Source/FSD`、`FSDEngine` 用于反射，不等于零售实现。`Plugins/DRGModkit` 只在编辑器执行。零售玩法要落在蓝图、数据及真实游戏已有类型上。
- 首次用 UE 构建或环境变化时运行 `doctor`，改 C++ 后 `compile`、重生成再 Cook。手改用 `manual`。只读调查和互不影响的工作可并行；同一工程或同一 SDK 工作区的 UE 操作串行，不删锁、联接目标或未知资产绕过检查。
- 业务验收以 `acceptance-plan` 的场景和必过层为准；`lifecycle-check` 是静态排查，`lab-*` 用专有场次取证，`acceptance-collect` 与 `acceptance-report` 核对实际记录。实机读数、同进程重进、双端迟加入分别取证。实验清理先预览，仅操作已登记且未变化的文件。
- 按请求的最终目标执行必要步骤，不逐步索要授权。只搜不下载，只出包不部署。**用户要求实机测试时，可直接准备隔离环境、部署测试包、启动或重启本次测试实例、进任务取证并回滚**。按 [MintCat 手册](docs/reference/MintCat-CLI.md) 核对实际安装目录、Profile 和存档隔离；默认单机，不动常用档、现有整合包或其他实例。工具要求人工操作时只交接该步，不替用户审批。
- 零售 `analyze` 与编辑器 `inspect` 分开。`Saved` 中的零售报告、虚拟声明、私有素材和本机 `.env` 均不得发布。游戏同路径覆盖不会合并，列明每个覆盖和版本风险。
- 发布时给出成品、SHA-256、必要的复验命令和未测范围。`test` 测模板；业务功能另做定向验收。仅 SDK 成功不能声称实机、多人、画面或音效通过。
