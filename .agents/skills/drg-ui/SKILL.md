---
name: drg-ui
description: DRG UMG、HUD、结算统计、提示、输入遮挡、FText、Polyglot 多语言与切换语言不刷新时使用。
---

# 本地显示，不把 UI 当作权威状态

从打开方式、屏幕位置和显示对象定位控件，可结合截图，不要求玩家提供控件名。

需求是社区 Mod Hub 的内嵌设置页时，转 [drg-modhub](../drg-modhub/SKILL.md)。页面由 Hub 挂载，不要像 HUD 一样自行 AddToViewport 或抢输入。

先读 [HUD 与结算](../../../docs/tutorials/HUD与结算.md)或[多语言](../../../docs/tutorials/多语言.md)。`./modkit.cmd inspect /Game/HelloMiner/WBP_Greeting` 用于核对本机控件层级和文本；原版控件要用 `analyze`，不能假定有编辑器源码。

显示原生可见读数时先看 `new-hud ID --style native`；需要独立层才用 `overlay`。`build` 后 `hud-check`、`hud-preview`，核实有效零值和无数据、亮暗背景、长标题、缩放及原生目标栏显隐。预览不代表零售挂接成功。翻译表用 `locale-import`、`locale-export` 和 `locale-check --strict`，用户已保存的自定义文字不作为译文覆盖。

结算统计先看 [drg-stats](../drg-stats/SKILL.md) 与 [drg-events](../drg-events/SKILL.md)。使用 `new-report ID --style overlay`（独立可收起报表）或 `native`（按 PlayerId 给原卡增行），不替换结算蓝图。`build` 后 `report-check ID`、`report-preview ID`，再测原版公告期、继续按钮、覆盖层与原卡回收。`Total*` 是累计读数，不含击杀分类、救援目标或死因。自定义控件看 `Private/UI/DRGWidgetBuilder.h`，SDK 场景与安全渲染看 `Private/Common/DRGChecks.h`。

1. 计数用权威事件，真实伤害以实际扣除的敌方生命为准。过杀、护盾、友伤、无归属分别测。每局用 PlayerId 关联，不按昵称或卡片顺序；明确跨图保留和下一局重置点。防止重复刷新重复插入。
2. 等有效本地控制器，跳过专服，创建一次，在退出、拥有者变化或超时时清理。检查锚点、长文本缩放、DPI、HitTestInvisible 和焦点。用不同分辨率实际观察，不能从字节码断言布局。
3. starter 的 `AsCultureInvariant` 是固定问候，不是多语言实现。需本地化时自建 FText，固定命名空间、键和源文，同字段名按外层对象区分。UTF-8 表逐列检查空值、重复键与数组重排。空间站和直接进洞都要注册；消费 `PolyglotDataToText` 纯节点返回值，不能转成 FString 再写回。别覆盖全局 locres。
4. 验收同名矿工、排序变化、零值、下一局；保持界面打开切语言并切回，测无译文回退、房主/客机不同语言和直接进洞，保留截图及对应包指纹。
