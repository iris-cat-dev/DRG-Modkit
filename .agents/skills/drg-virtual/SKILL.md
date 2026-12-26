---
name: drg-virtual
description: 为 SDK 生成游戏原版资产的虚拟声明、原生父蓝图、数据对象或音效占位，解决编辑器硬引用缺失、Cook 引用被置空时使用。
---

# 声明是编译依赖，不是游戏内容

新任务先按 [drg-requirements](../drg-requirements/SKILL.md) 提问并等待用户确认。先区分需要可引用的声明还是真实素材；俗称用 `drg-wiki` 辨认，不能拿词条当资产路径。

读[虚拟资产手册](../../../docs/guides/虚拟资产.md)、[声明示例](../../../Examples/Virtual.json)。新 Mod 先确认缺的是原生类、资产、还是该资产的实际行为。`Source/FSD` 给的是 `/Script/FSD` 声明；`virtual` 负责 `/Game` 资产身份，不能凭空恢复骨架、着色器、逻辑和原版默认值。

1. 用 `drg-analyze` 查零售包的完整包路径、对象名、类路径和父类。保存来源版本以及证据。不要拿同名贴图或文件前缀猜类。父类不存在先解依赖。对已存在真实资产只读核实，不删除或覆盖。
2. 单个已核实的零售包可 `./modkit.cmd virtual /Game/WeaponsNTools/AssaultRifle/WPN_AssaultRifle` 自动推导，查看 `Saved/Modkit/Declarations/` 中的 spec。多项或已知类型则写 JSON：每条 `path`（完整 `/Game/.../Name`）和 `class`（普通对象）或 `parent`（要生成蓝图的父类），二者互斥。不要在 `path` 末尾写 `.Name_C`。关闭编辑器后运行 `./modkit.cmd virtual Examples/Virtual.json`，替换为本次 spec；复核用 `--verify`。查 `Saved/Modkit/Virtual*.log`。
3. 生成业务蓝图，再 `refs` 查引用。`manual` 清单把虚拟包放进 `declarations`（相对 Content、无扩展名），`imports` 要求该引用在业务包中保留。禁止把虚拟资产放进 `assets` 或 `overrides`；不要剥离标记绕过保护。
4. `pack`、`verify`，查包内无声明；`analyze` 业务包检查引用没变成空。需序列化与父默认不同的值时对比业务子类导出和当版 CDO；发现确需父默认值，单做受控声明生成器，不扩大发布范围。最终报告用的是哪个虚拟类型、游戏由谁提供实际对象。
