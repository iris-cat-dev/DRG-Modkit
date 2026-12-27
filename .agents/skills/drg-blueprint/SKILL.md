---
name: drg-blueprint
description: 用 UE4 编辑器 C++、Commandlet、K2 Flow 生成 DRG 蓝图，查询 FSD 反射声明、挂接事件或从 starter 接管手改资产时使用。
---

# 把逻辑留在零售可执行的蓝图里

从玩家动作、可见结果和不应触发的情况定位蓝图入口，技术接口自行查证。

先读[蓝图生成手册](../../../docs/guides/蓝图生成.md)，再读 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/` 下的 `Common/DRGGraph.h` 和 `Blueprint/DRGStarterCommandlet.cpp`。只查需要的接口，不读完整 SDK。

本机数值或委托次数优先用[运行时观测](../../../docs/guides/蓝图生成.md#运行时观测)。例如 `./modkit.cmd new-watch MyHealth /Script/FSD.HealthComponentBase GetHealth --event OnHealthChanged` 后 `build MyHealth`、`watch-preview MyHealth`。需要瞬时读数和参数时加 `--capture`，用 `event-read MyHealth 存档路径` 读取[逐事件记录](../../../docs/guides/蓝图生成.md#逐事件采集)。SDK 夹具不能证明零售对象存在或数值正确。未支持的参数、多对象关联或写入行为再用自定义图。

1. `./modkit.cmd sdk GetLocalCameraLocation`，换成目标符号。回头核实 `Source/FSD/Public` 或 `Source/FSDEngine/Public` 中的参数、返回值、Blueprint 标记、委托和父类。`/Script/FSD.X` 是类，`/Game/A/B.B` 是对象，`/Game/A/B.B_C` 是生成类。不要给 `Private` 的空桩补逻辑企图改变玩家游戏。
2. 手工：在 UE 中打开已有资产前将该清单切换为 `manual`，显式写出 `assets`，删除 `entry` 和 `message`，如需确认依赖设置 `imports`。程序化：为自己的 ID 创建独立 Commandlet，保留示例；在隔离副本或仅含所需输入的空包根生成。不得删除手改文件来通过 `CanCreatePackage`。
3. 预热 `FFindInBlueprintSearchManager::Get()`；建字段、事件、签名，需自调用时先编译。`Branch` 返回假线，当前游标是真线。纯节点按使用求值，随机值/命中结果先存一次；Delay 后重新校验对象。读写 CDO 放在编译后、Save 前。每个返回值都要检查。
4. 关闭工程编辑器后 `./modkit.cmd compile`；示例走 `generate <ID>`，自定义用 `./modkit.cmd run 名称 -nullrhi`。只编译 C++ 不会改旧蓝图。新进程重载，核对执行线确实连通、关键 UFunction 字节码非空、CDO 引用与数值正确。按 `drg-pack` 核对依赖。

缺引脚时按日志里的节点和真实引脚名修复；原生函数不在 SDK 时先核版本和反射可见性，而不是造同名插件函数。若 UE 里正常、进游戏继承了父值，对比父声明和零售 CDO；同值可能未序列化差异。报告生成源、清单、资产路径和重载日志，不能以截图代替逻辑验证。
