# Enemy Wave Timer 2.0.0：蓝图怎样读取虫潮剩余时间

**结论：单人游戏或房主读取 `EnemyWaveManager` 中的两个浮点秒数，客机显示房主同步的结果。** 倒计时来自游戏的波次调度数据，不是根据任务时长、陷阱颚虫出现时间或接敌播报推算的。

本文记录 UE 4.27.2、DRG Steam Build `27475788`、Win64 上的实现。这里的「纯蓝图」指玩家端由游戏自带的 Kismet 虚拟机执行，不需要自定义计时 DLL、UE4SS、DRGLib 或 Python。制作阶段有 Cook 后处理，不能只靠编辑器节点还原；H 菜单仍使用社区 Mod Hub。

## 三行时间从哪里来

| HUD 项目 | 数据来源 | 缺失时的行为 |
|---|---|---|
| 任务时间 | `FSDGameState.GetMissionTime()` | 独立于虫潮读数，不拿它推算下一波 |
| 自然潮 | `GetWaveTimes` 的 `NormalWave` 输出 | 管理器无效或自然潮未启用时隐藏 |
| 播报潮 | `GetWaveTimes` 的 `ScriptedWave` 输出 | 还要确认当前任务存在播报潮且已启用，否则隐藏 |

[管理器的 SDK 声明](../../Source/FSD/Public/EnemyWaveManager.h)里有 `StartDelay`、`ActiveScriptedWaves` 和两路启用开关。它们分别描述初始延迟、已活跃的波次和开关状态，不是下一波还剩多少秒。按函数名查询动态计时器也只能找到确实以对应委托登记的计时器。

## 读取原理：借用字段位置，只带走数值

`WaveTimer.GetCurrentWaveManager` 通过 `GetFSDGameMode → GetWaveManager` 取得当前任务的管理器。接下来要区分两个概念：**管理器里存放 `GameMode` 字段的位置**，以及**该字段指向的 GameMode 对象**。这里用前者定位，绝不沿指针进入后者。

UE 的 `UFunction` 继承自 `UStruct`，其参数和局部属性具有类型、大小与相对位置。`GetWaveTimes` 借用这套属性描述，为管理器的一小段现有数据定义只读视图。所谓「视图」只是解释字节的方式，不是新建一个管理器，也不是给游戏原生类新增两个反射字段。

```text
管理器中的 GameMode 字段位置  ← 视图起点
    │
    ├─ 函数参数布局占用的区段（不从这里取计时值）
    ├─ ClockReserved           仅占位，不解释内容
    ├─ SecondsToScriptedWave   float → 播报潮
    └─ SecondsToNormalWave     float → 自然潮
```

1. `IsValid` 检查管理器是否仍有效。`EX_Context` 和 `EX_InstanceVariable` 在管理器上定位已知字段。
2. `EX_StructMemberContext` 以该字段的存储位置为基准，按视图中的成员描述分别读出两个 `float`。这些名字属于函数视图，不是原版 C++ 成员名。
3. `EX_CallMath` 调用 `FTrunc`，去掉小数部分。通过 `EX_LocalOutVariable` 写回整数输出，调用结束后不保留借来的地址。

**布局顺序和返回顺序相反。** 视图里先播报潮、后自然潮；函数接口先 `NormalWave`、后 `ScriptedWave`。例如读到播报潮 `437.9`、自然潮 `75.8`，输出是 `(75, 437)`，HUD 分别显示自然潮 `01:15`、播报潮 `07:17`。这是换算示例，不是实测记录。

## 为什么编辑器图里看不到这段逻辑

轻量工程的 `Tools/post_cook.py` 处理的是 **Cook 后、封包前** 的 `WaveTimer` 资产，不会在玩家电脑上运行。它由[手改工程的 Cook 后处理](../guides/打包.md#手改工程的-cook-后处理)加载，不需要修改公共 SDK 的业务分支。

```text
编辑器中的 GetWaveTimes 接口 → UE Cook → 生成并回读 Kismet 函数体 → 计算哈希、封装 PAK
```

`install_clock` 先检查输入类型、两个输出的顺序与大小、原函数体是否仍按预期写零。通过后才添加视图属性和读取分支。`post_cook` 写回后重新解析资产，比对 `LoadedProperties`、`ScriptBytecode` 和 `ScriptBytecodeSize`。若跳过后处理，只复制编辑器资产或直接 Cook，得不到正式包的读数逻辑。

## 为什么没有读数和零秒要分开

`GetWaveTimes` 内部的失效分支把两个输出清零，避免沿用上一次调用的结果。外层 `OnGetWaveTimer` 会尝试重新获取管理器；仍然无效时传递 `-1`。每一路还要单独检查任务条件及开关。

`EWT_Replication` 用 `-1` 表示缺失。HUD 隐藏对应行，某一路出现过正读数后才允许显示该路的 `00:00`。因此中途取不到数据不等于虫潮马上到达。

房主同步的是 `NormalWaveTime` 和 `ScriptedWaveTime` 两个整数，客机通过对应的 `OnRep` 更新 HUD，不读取房主的内存。仅客机安装且没有收到波次数据时，仍可独立显示任务时间。这里说明的是代码路径，不代表已经完成双端及迟加入验收。

## 对照案例：为什么能读到时间，却可能在退场时崩溃

[Sandbox Utilities](https://mod.io/g/drg/m/sandbox-utilities) 历史文件 `4200967` 通过 `HookyLib.ToFloats` 复制数组头。数据依然属于管理器，但蓝图持久事件帧中的 `HookyArrayFloat` 带有会析构的 `TArray<float>`。隐藏 HUD 不会清空该帧，换图时才可能触发错误释放。

| 单人采矿远征对照 | 观察到的结果 |
|---|---|
| 原历史包，从未开启计时 | 能中止回站 |
| 原历史包，开启并读取计时 | 两局回站时均崩溃，其中一局读后已隐藏 HUD |
| 把三个输出槽改为不拥有数组的同布局描述 | 开启显示、读后隐藏均可回站；同进程重进仍能读数 |

**内存所有权不匹配是最符合对照结果的解释，尚未定位到首次错误释放指令。** 这组结果只针对上述历史包。Enemy Wave Timer 2.0.0 自身不经过数组中转，只复制两个标量，避开了这条析构路径，不能据此保证所有退场场景都不崩溃。

## 更新游戏后怎样复核

`IsValid` 只能说明对象有效，不能证明字段布局没变。游戏类布局、平台、参数顺序、字段大小或对齐改变后，都要重新核实两路数据的含义。能读出一个看似合理的数字，不代表它仍然是倒计时。

在轻量工程 `D:\Project\DRG-Projects\EnemyWaveTimer` 根目录运行 PowerShell。迁移前的 `Saved/EWT` 已移到 SDK 外单独备份，不参与构建。重建用 `./modkit.cmd pack`；复核已有 PAK 不需要重新打包：

```powershell
./modkit.cmd verify
./modkit.cmd analyze /Game/EnemyWaveTimer/WaveTimer --pak ./dist/EnemyWaveTimer.pak --kms
```

- **核包**：2.0.0 发布 PAK 的 SHA-256 为 `1eec265f4a4f4f336cdd4d0a326c8c336c610e66a10fa7a4d8f6abfbd4a08514`。在 `GetWaveTimes` 的有效分支核对 `IsValid`、两次 `FTrunc` 及两个输出的对应关系，不要把反编译器推断的 `GameMode` 类型当作原生声明。
- **单人实机**：选择有两路计时的任务，分别观察倒计时、过零、波次事件和重置。再带着已读数的 HUD 中止回站，同进程重新进洞，核对无旧值、无重复面板。
- **联机实机**：分别验证房主和客机都安装、仅客机安装、中途加入。对齐同一波次的两端记录；不能用单人读数代替联机结论。

工程中的布局、设置和发布细节见[蓝图生成手册的本地案例](../guides/蓝图生成.md#enemywavetimer直接读两路秒数)。
