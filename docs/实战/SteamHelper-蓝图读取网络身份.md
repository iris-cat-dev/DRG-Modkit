# SteamHelper：用纯蓝图读取指定玩家的网络身份

[文档索引](../README.md) · [Enemy Wave Timer 的读取方式](EnemyWaveTimer-蓝图内存读取.md) · [双端验证](../reference/自动化测试.md#双端复制验证)

**让引擎把 `PlayerState.UniqueId` 导出为文本，不要把它当成一个 64 位整数读取。** `SteamIdStudy` 在 UE 4.27.2 Win64 的两个 SDK 游戏进程中验证了这条路径。使用 Cook 后的资产，房主和客机共 33 次读取均与引擎序列化的身份一致。双端使用 Null 子系统；原生 Steam 类型另做了离线对照。**尚未验证 DRG 零售版真实 Steam 联机。**

## 怎样调用

`/Game/SteamIdStudy/BP_NetIdText` 定义函数，`/Game/SteamIdStudy/DA_NetIdText.DA_NetIdText` 是调用它的数据资产实例。读取包不会自行启动、显示 HUD 或保存玩家清单，也不直接替换原版 `SteamHelper_C:GetSteamId`。

```text
目标 PlayerCharacter → GetPlayerState() → TargetState
DA_NetIdText.ReadPlayerId(TargetState: APlayerState) → IdText: FString
```

已持有 `APlayerState` 时直接传入。上面第一行是 DRG 的[角色接口](../../Source/FSD/Public/PlayerCharacter.h#L1191)；SDK 双端实验从玩家状态开始，不包含零售角色到状态的映射。

- 目标无效、标签缺失或引擎返回 `INVALID` 时，函数返回空串。玩家尚未完成初始化时，等状态可用后再读，不沿用上一位玩家的结果。
- `IdText` 是平台身份文本，不保证是裸 SteamID64。UE 对默认子系统直接输出值，对非默认子系统输出 `类型:值`。保留字符串，先确认平台，不能凭 17 位数字认定是 Steam，也不要经过浮点数转换。
- 如果只想[打开玩家资料](../../Source/FSD/Public/FSDOnlineSystemUtils.h#L45)，直接用 `OpenProfile(Requestor, Requestee)`。本机的 [GetPlayerSteamID()](../../Source/FSD/Public/FSDSteamUtils.h#L67) 和房主的 [GetHostUniqueId()](../../Source/FSD/Public/SessionHandling.h#L90) 都不是任意队友查询接口。

## 为什么不用偏移或发送缓存

[原版 DLL，提交 be2158d](https://github.com/iris-cat-dev/DRGMod.SteamHelper/blob/be2158d3680624988d1290201cfd7b0b063fb8fc/Cpp/dllmain.cpp#L30-L79) 按 `ViewTarget == Player` 找到连接，读取 `UNetConnection.PlayerId`，再调用 `ExportTextItem`。新路径直接使用指定的玩家状态，不按镜头目标匹配连接。两条路径复用的是**文本导出机制**，不是同一字段。

| 字段 | 类型 | 用途 |
|---|---|---|
| `UNetConnection.PlayerId` | `FUniqueNetIdRepl` | 原 DLL 读取的远端连接身份 |
| `APlayerState.PlayerId` | `int32` | 会话编号，仅用于对照同局样本，不是 SteamID |
| `APlayerState.UniqueId` | `FUniqueNetIdRepl` | 本方案读取的网络身份，UE 按 `COND_InitialOnly` 初始复制 |

`FUniqueNetIdRepl` 持有平台对象的共享引用。实际的 `uint64` 在 Steam 实现 `FUniqueNetIdSteam` 中，由它的 `ToString()` 格式化。读取外层包装的前八个字节不能得到等价结果。

另一个试过的来源是 `FUniqueNetIdRepl.ReplicationBytes`。UE 发送时按需生成缓存，接收时从数据重建身份，不保证保留发送缓存。客机拿到身份后，这个数组仍可为空。下表中的 54 字节只是本次 Null 样本的长度，不是 Steam 格式，也不是读取器的前置条件。

## 用资产标签触发 `ExportTextItem`

`CreateAssetData` 从**当前资产实例**构造一份新的 `FAssetData`。引擎收集标记为 `CPF_AssetRegistrySearchable` 的属性时，会调用属性自身的 `ExportTextItem`。`GetTagValue` 只是从刚生成的结果中取出文本。这里不查询磁盘上的旧标签，不把玩家身份注册到全局资产目录，也不需要存档中转。

1. 制作一个继承 `UPrimaryDataAsset` 的蓝图和一个独立资产实例。`CreateAssetData` 要求输入通过 `IsAsset()`，不要传类默认对象或临时构造的普通对象。
2. 蓝图中定义两个 `FUniqueNetIdRepl` 字段。给 `NetworkKey` 设置 `CPF_AssetRegistrySearchable | CPF_Transient`；`NoKey` 保持默认空值，专用于复位。
3. 同步执行下列逻辑。先把输出保存到**函数局部变量**，再清空共享实例上的字段。不要把纯节点的求值拖到清空之后，也不要在写入和复位之间插入 `Delay`、异步回调或其他读取。

```text
若 TargetState 无效，返回空串
NetworkKey = TargetState.UniqueId
Info = CreateAssetData(Self, false)
Found, Text = GetTagValue(Info, MakeLiteralName("NetworkKey"))
LocalText = Found ? Text : ""
NetworkKey = NoKey
返回 LocalText == "INVALID" ? "" : LocalText
```

**制作期与运行期不同。** `UniqueId` 有反射声明，但默认不向蓝图公开。隔离工程的 `UncookedOnly` 模块在生成、重载源图和 Cook 时提供只读引脚，生成器给自有属性设置标记。仅手工添加一次引脚，重新加载蓝图时可能丢失。`ReplicationBytes` 引脚只用于研究对照。读取器运行时不需要自定义 DLL、UE4SS、DRGLib、固定内存偏移或向房主发起额外 RPC。

复查 UE 4.27 源码时，从 `AssetRegistryHelpers.cpp` 的 `CreateAssetData`、`AssetData.cpp` 的 `FAssetData(const UObject*, bool)` 跟到 `Obj.cpp` 的 `GetAssetRegistryTagFromProperty`，再看 `OnlineReplStructs.cpp` 的 `FUniqueNetIdRepl::ExportTextItem` 和 `NetSerialize`。

## 双端与离线对照

从已核验的 V11 诊断包解出 Cook 资产，两个 UE 游戏进程以 `-game -nosteam -DisablePlugins=DRGModkit` 在本机回环连接，客机迟加入。两端都运行探针，未加载研究编辑器模块。探针独立保存同一目标的 `UniqueId` 供核对；读取器本身不读写这个存档。

| 读取方 → 目标 | 发送缓存 | 蓝图文本与原生存档一致 |
|---|---|---:|
| 房主 → 自己 | 加入前 13 次为空，加入后 5 次为 54 字节 | 18/18 |
| 房主 → 客机 | 54 字节 | 5/5 |
| 客机 → 房主 | 始终为空 | 5/5 |
| 客机 → 自己 | 始终为空 | 5/5 |

两位玩家的身份不同，房主读到的队友与客机读到的自己一致，反向也一致。报告中的 `tagEqualsSerializedId`、`tagMatches` 对应这条路径；`match` 是旧缓存解码的比较结果，不能用来判定标签读取失败。另一次源蓝图实验的 29 个样本不计入上表。

**Steam 离线对照：** 使用同一组 Cook 资产，以合成数值构造引擎原生 `FUniqueNetIdSteam`，不登录 Steam。发送缓存为空时，蓝图结果与原生 `ExportTextItem` 一致，读取后 `NetworkKey` 已清空。默认后端为 Null，因此 Steam 样本带 `STEAM:` 前缀，共 23 个字符；同一数字作为 Null 身份时只有 17 个字符。无效身份和空目标均返回空串。

## 本地复核

独立工程：`D:\Project\DRG-Projects\SteamIdStudy`。生成逻辑在该工程 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/Identity/DRGIdStudyCommandlet.cpp` 的 `MakeReader`，离线对照在 `Verify`。以下命令在**独立工程根目录**运行，不在公共模板执行：

```powershell
./modkit.cmd verify SteamIdStudy
./modkit.cmd analyze /Game/SteamIdStudy/BP_NetIdText --pak ./dist/SteamIdStudy.pak --kms
./modkit.cmd run DRGIdStudy -nullrhi -Verify -nosteam
```

前两条用于核包并检查 `ReadPlayerId` 是否先取值再清空。第三条需要研究工程内的探针源资产，只复核离线类型与空值处理，不会重跑双端实验。

- **精简读取包**：`dist/SteamIdStudy.pak`，SHA-256 `8e87cb5a7a78d98ed47f8aacac965a595bc1dc76ef3acb7dc8350be5e4ca70e9`。只有 `BP_NetIdText` 和 `DA_NetIdText` 的 `.uasset`、`.uexp`，四个文件与双端实测所用版本逐文件相同。
- **脱敏证据**：`Saved/Modkit/SteamIdStudy/CookedLoopback-20261227-184317/Results.json`。同目录 `Diagnostics/` 留存包含 `InitSpacerig` 和 `SG_Identity` 的诊断包，不能作为精简版分发。不要公开原始存档或含账号的日志。

**零售待验：** 在隔离 Steam 测试账号和私有房间中，分别核对房主、客机及第三位玩家的真实身份；再测仅客机安装、迟加入、切换观战对象、离队重连和中止回站后同进程重进。确认结果始终对应指定玩家，失效时不返回旧值。SDK 双端结果不能证明这些场景已通过，也不能把客户端提供的文本当作权限凭据。
