---
name: drg-blueprint
description: 用 UE4 编辑器 C++、Commandlet、K2 Flow 生成 DRG 蓝图，查询 FSD 反射声明、挂接事件或从 starter 接管手改资产时使用。
---

# 把逻辑留在零售可执行的蓝图里

从玩家动作、可见结果和不应触发的情况定位蓝图入口，技术接口自行查证。

先读[蓝图生成手册](../../../docs/guides/蓝图生成.md)，再读 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/` 下的 `Common/DRGGraph.h` 和 `Blueprint/DRGStarterCommandlet.cpp`。只查需要的接口，不读完整 SDK。

外观需求**先决定要不要运行时图**。只换轮廓、颜色或表面效果先查现有 Mesh 和材质槽；表情随固定动作变化，先核原组件实际播放的 AnimSequence，尝试同名 Morph Target + 序列浮点曲线，验证骨架、LOD、动作混合及循环复位。不要为播放既有动作默认新建 `InitCave`、`InitSpacerig`、Tick 或 AnimBP。只有需读取动态状态、处理输入或跨对象协调且既有资产驱动不能满足时，说明原因和新增依赖，再选择入口。按[外观包风险复核](../../../docs/guides/打包.md#外观包风险复核)检查最终 PAK；视觉意图不代表平台分级。

本机数值或委托次数优先用[运行时观测](../../../docs/guides/蓝图生成.md#运行时观测)。例如 `./modkit.cmd new-watch MyHealth /Script/FSD.HealthComponentBase GetHealth --event OnHealthChanged` 后 `build MyHealth`、`watch-preview MyHealth`。需要瞬时读数和参数时加 `--capture`，用 `event-read MyHealth 存档路径` 读取[逐事件记录](../../../docs/guides/蓝图生成.md#逐事件采集)。SDK 夹具不能证明零售对象存在或数值正确。未支持的参数、多对象关联或写入行为再用自定义图。

1. `./modkit.cmd sdk GetLocalCameraLocation`，换成目标符号。回头核实 `Source/FSD/Public` 或 `Source/FSDEngine/Public` 中的参数、返回值、Blueprint 标记、委托和父类。`/Script/FSD.X` 是类，`/Game/A/B.B` 是对象，`/Game/A/B.B_C` 是生成类。不要给 `Private` 的空桩补逻辑企图改变玩家游戏。
2. 手工：在 UE 中打开已有资产前将该清单切换为 `manual`，显式写出 `assets`，删除 `entry` 和 `message`，如需确认依赖设置 `imports`。程序化：为自己的 ID 创建独立 Commandlet，保留示例；在隔离副本或仅含所需输入的空包根生成。不得删除手改文件来通过 `CanCreatePackage`。
3. 预热 `FFindInBlueprintSearchManager::Get()`；建字段、事件、签名，需自调用时先编译。`Branch` 返回假线，当前游标是真线。纯节点按使用求值，随机值/命中结果先存一次；Delay 后重新校验对象。读写 CDO 放在编译后、Save 前。每个返回值都要检查。
4. 关闭工程编辑器后 `./modkit.cmd compile`；示例走 `generate <ID>`，自定义用 `./modkit.cmd run 名称 -nullrhi`。只编译 C++ 不会改旧蓝图。新进程重载，核对执行线确实连通、关键 UFunction 字节码非空、CDO 引用与数值正确。按 `drg-pack` 核对依赖。

缺引脚时按日志里的节点和真实引脚名修复；原生函数不在 SDK 时先核版本和反射可见性，而不是造同名插件函数。若 UE 里正常、进游戏继承了父值，对比父声明和零售 CDO；同值可能未序列化差异。报告生成源、清单、资产路径和重载日志，不能以截图代替逻辑验证。

## 公共 Flow 原语

- 跨对象用 `Read`、`Write`；结构体用 `Port(G.BreakStruct(Data), 成员名, EGPD_Output)`；`EnumEqual` 比较反射枚举值。整数、浮点或文本用 `ToString`，`Concat` 拼接后 `ToText` 转不随语言变化的文本。不要为这些操作引用 ModHub 或复制手工节点代码。
- [事件参数与容器](../../../docs/guides/蓝图生成.md#事件参数与容器)：`CustomEvent` 传形参表，取输出接事件体，`Compile()` 成功再用 `Invoke` 按引脚名传参。`ArrayField`、`MapField` 声明容器；增改清空接变量引脚。`MapAdd` 可覆盖，`MapFind` 用 `&Found` 区分未命中和零值，修改前要保留的结果先写字段。
- [按注册记录解绑](../../../docs/guides/蓝图生成.md#按注册记录解绑)：目标存入字段并判活，再 `Listen`；回调体退出后游标回到绑定线。在同一 `Flow` 的所有 `Listen` 之后生成 `UnlistenAll`，让重绑和退场都在改写旧引用前执行它。`Bind` 不纳入自动配对。`StartTimer`、`StopTimer` 共用 `FTimerHandle` 字段。SDK 中用 `DRGChecks::InWorld`、`Signal` 触发真实图；参照 `Common/DRGGraphCheck.cpp` 保留旧源再次触发，检查无残留且不影响旁路监听。

## 生命周期：先核清理线，再测退场

```powershell
./modkit.cmd build HealthWatch
./modkit.cmd lifecycle-check HealthWatch
./modkit.cmd lifecycle-check HealthWatch --pak ./dist/HealthWatch.pak --strict
```

默认读取清单中每个发布包的**已保存编辑器图**，沿 `exec` 连线核对事件、局部调用和清理；`inspect` 的委托节点用 `delegateProperty` 标识委托属性。`--pak` 只读指定包，按清单精确取包名，从 UE 4.27 Win64 解码表达式、事件入口偏移和直接跳转查找清理，不读编辑器图或按导入表猜测。结果写入 `Saved/Modkit/<ID>/Lifecycle.json`（下一次覆盖）。`operations[].at` 是节点 GUID 或 `函数:VM偏移`，`target` 是可辨认的句柄字段、目标/委托/回调或控件，`fromExit` 是可到达该操作的退场入口。

Actor 优先核 `ReceiveEndPlay`，Widget 核 `Destruct`。仅有 `ReceiveDestroyed`、结算候选（如 `OnMatchEnded`）或正常流程 `Delay → RemoveFromParent`，都不能替代直接切图或中止时的清理。逐项检查定时器、动态多播委托、加入视口的 Widget 和延迟回调。只创建而未挂到视口的控件会记录创建，不要求调用移除。计时器应保留句柄，退场时清除并置失效；在旧目标仍有效时解除同一回调，再清引用。延迟动作需复核所属对象、取消和回调再次判活，不能仅靠等待结束。

`--strict` 对 `risk`（缺少对应退场清理）或 `unknown`（缺包、解码/检查不完整或无可分析执行线）返回非零。`no-findings` 只表示静态规则未发现风险；不证明分支必经、目标别名正确、引擎自动清理、跨蓝图/原生逻辑或动态回调一定安全。宏、复杂跳转、按名称间接调用及自定义异步节点需人工复核。结算按事件/委托名筛选，不等于引擎生命周期回调。

`./modkit.cmd test` 在隔离 SDK 的真实 `QAWatch` 蓝图上运行 `DRGLifecycle -nullrhi`：首轮刷新前中止；本地玩家已到、触发一次委托后分别走 `LevelTransition`、`RemovedFromWorld` 和销毁；保留同一信号源，重建入口并推进计时，查旧监听、重复计数、定时器及面板引用。另用仅在延迟后移除控件的 starter 作静态反例。此处显式派发 UE 退场原因，不是实际地图加载或业务换图验收；仍须在目标环境验证成功结算、主动中止和直接转图后重入，核对首次取值、无旧回调、无重复 UI 及崩溃日志。
