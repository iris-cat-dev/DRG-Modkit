# 从本地 HUD 到跨地图结算卡

[实战索引](index.md) · [技能与多人](技能与多人.md) · [文本切换](多语言.md)

个人提示只需本地 UMG。给每位矿工的结算卡加“本局对敌实际伤害”，则必须分开做**权威统计、逐人同步、跨图留存、原生卡片挂接**。运行时可以用蓝图；原卡字段和树形结构需从同版零售包核对，SDK 可能只有基类。没有确认结构时先用自己的 HUD 显示数据，不替换整张原生卡。

## 1. 个人提示先走最短路径

非专服且 `PlayerCharacter.IsLocallyControlled` → 取所属 `PlayerController` → 若控件不存在则 `CreateWidget(OwningPlayer)` → 未在视口才 `AddToViewport`。覆盖层设 `HitTestInvisible`，准星中心留空；全屏电效四角锚到整个视口，图标独立等比缩放。使用贴图画刷和图集能避免额外 UI 材质未带齐零售着色器的问题。

按状态变化更新，别每帧创建或重写文本。例：冷却 `T>0`，共 `N` 格，恢复格为 `clamp(floor((1-剩余秒数/T)*N), 0, N-1)`；就绪另设一格。改冷却时同步检查采样、图集列数和就绪过渡。卸下武器、换角色和 `EndPlay` 时 `RemoveFromParent`，清定时器。验收连切两次武器、切分辨率、开关菜单、倒地复活；本人只一层，客机不能看到房主的私人提示。

## 2. 统计的不是面板伤害

**定义**：服务器只记游戏能归到某玩家、敌对目标真正失去的 HP。剩 80 血被打 1000 只记 80；纯护盾/护甲吸收、友伤、环境伤害不记。不要把原生击杀数或伤害飘字当依据。

- `InitCave` 在 `IsServer` 分支等 `FSDGameState` 就绪，订阅 `OnPlayerJoined`、`OnMatchEnded`，枚举已有 `PlayerArray`。排除 `IsOnlyASpectator`，按 `PlayerState` 对象去重；零伤害矿工也有行。订阅完成就停登记 Tick。
- 房主创建单个追踪器。启动和 `FSDGameMode.OnMatchStarted` 各扫一次已有 `FSDPawn`，用 `EnemySpawnManager.OnEnemySpawned` 接后续生成。每个目标只挂一个探针，优先 `GetHealthComponent()`，必要时按 `HealthComponentBase` 找组件并确认 Owner。绕过这些通知的第三方生成器需另验。
- 探针保存 `PreviousHP = GetHealth()`，监听 `OnHealthChanged` 和 `OnHit`。**先配对实际损失，再判断归属**。可用以下伪代码处理同帧嵌套补伤：

```text
采样(新值):
    HP = max(0, 新值)
    loss = max(0, PreviousHP - HP)
    PreviousHP = HP                         # 治疗、缩放也更新基线
    若 loss > 0：仅保留同帧的栈项，压入 loss
OnHealthChanged(Health): 采样(Health)
OnHit:
    若 !anyHealthLost：返回
    采样(GetHealth())                       # 写入先于通知时补采，重复值损失为 0
    若无同帧损失：返回
    loss = 弹出栈顶                         # 内层命中先结算；无主命中也消费自己的项
    若 Damage <= 0 或当前非 Hostile 或 DamageData.IsFriendlyFire：返回
    DamageData.Instigator → PlayerController → PlayerState 有效才累计 loss
```

每个探针有自己的栈，不把上帧未匹配的扣血算给下一枪。用实际事件顺序校验这个假设；其他来源同帧直接设血却不发命中时，要另查配对，不能承诺所有第三方伤害都有归属。

## 3. 复制数值，过图不复制对象

- 按矿工生成一行复制 Actor，`bReplicates=true`、`bAlwaysRelevant=true`、`bOnlyRelevantToOwner=false`，复制 `Member`（玩家状态）、`MinerId=PlayerState.PlayerId` 和 `Total`。这些是自定义字段。入场第一枪可能早于建行，可先在该 `PlayerState` 上用非复制组件暂存累计，建行时补入。以当前 `GameState` 区分本局；无缝切图时旧 `PlayerState` 可能仍在。
- `OnMatchEnded` 封账、停止新增、`ForceNetUpdate`。这不是送达回执。每个非专服端用低频定时器保留最新完整的 `PlayerId → 总值` 快照；`EndPlay` 时部分行可能已销毁，不用残缺结果覆盖完整快照。
- 过图方案之一：做本包 `PrimaryDataAsset`，用 `Transient` Map 存纯数据，按本地 `GameInstance` 路径分桶。通过 `GameInstanceSubsystem` 中 `AsyncManager.AsyncLoadSoftObject` 的 `persistence=Permanent` 持有资产，避免过图 GC。洞穴退出存快照，`InitSpacerig` 读到展示对象后删除缓存项，下局洞穴入口清旧值。不要保持旧世界的 Actor、Widget 或控制器引用，也不必写玩家存档。深潜若按阶段计数，逐阶段重置并测试。

## 4. 在原卡上包一行，不覆盖原生 UI

核对目录拼写 `/Game/UI/Menu_MIssionCompleteMK2/`。`GameFunctionLibrary.GetTopWindow()` 可见且类为 `WND_MissionComplete_Manager`、`SCREEN_MissionComplete_Regular` 或 `SCREEN_MissionComplete_DeepDive` 时才找卡片。用生成类完整路径比对，例如：

```text
/Game/UI/Menu_MIssionCompleteMK2/UI_MissionComplete_CharacterBox.UI_MissionComplete_CharacterBox_C
```

1. 如需编辑器声明，按该路径声明 Widget 类与 `PlayerState:FSDPlayerState`、`Data_Kills:TextBlock`、`Border_1:Border`、`WindowSizeBox:SizeBox`。这只是编译接口，不能随包发布。`GetAllWidgetsOfClass(TopLevelOnly=false)`，只处理可见且仍有父节点的卡，用卡片 `PlayerState.PlayerId` 查快照，绝不用昵称或排列顺序。
2. `Border_1.GetContent()` 已是本包行就只刷新；否则检查 `Data_Kills.GetParent().GetParent()` 正是当前内容。结构不匹配就不写，防止和新版或其他 UI Mod 互相覆盖。新控件上方做 `NativeStats` 插槽接收原内容，下方画图标和数字；再把新控件放回 `Border_1`。
3. 字体、阴影和颜色取 `Data_Kills`，图标软引用 `/Game/UI/Art/Icons/Icons_Upgrades/Updated_Icons/Icon_Upgrade_Damage.Icon_Upgrade_Damage`，跟随击杀图标着色。可从 22×22 Slate 单位、图文间隔 5、行距 2 起调。保留原高度，`ForceLayoutPrepass` 后取新行 `GetDesiredSize().Y`，用原高度加行距和行高，不能反复累加；首次为 0 时下一次刷新重测。卡片回收或无对应矿工时恢复原内容和高度，不能把“未找到”画成 0。

**验收**：先用 SDK 模拟三张换序卡（两人同名，数值 1240、80、0），连续刷新、回收再绑定，检查原四项不变、图标和数字对齐。零售两端再做护盾吸收、过量击杀、嵌套补伤、迟加入，核对服务器累计 → 客机行 → 回站卡片 → 下一局归零。若洞内正确回站空白，先查快照完整性、资产存活和两个入口；值在但不显示，再查路径大小写、顶层窗口、原卡字段和槽位。SDK 模拟页不能代替零售联机结算。

## 5. 可构建的只读 HUD 模板

```powershell
./modkit.cmd new-hud CaveVitals --style native --title "矿工读数" --anchor right --avoid 0.32 --scale 1.1 --row "生命值" /Script/FSD.HealthComponentBase GetHealth --row "服务器时间 (秒)" /Script/Engine.GameStateBase GetServerWorldTimeSeconds
./modkit.cmd build CaveVitals
./modkit.cmd hud-check CaveVitals
./modkit.cmd hud-preview CaveVitals --width 1920 --height 1080
./modkit.cmd verify CaveVitals
./modkit.cmd new-hud RigVitals --style overlay --entry InitSpacerig --anchor left
./modkit.cmd build RigVitals
./modkit.cmd hud-preview RigVitals --width 1280 --height 720
```

`new-hud` 只写配方（公共 SDK 的 `Examples/Mods/<ID>.json` 或轻量工程的 `Mod.json`）。可改 `title` 和 `rows` 后 `generate <ID>` 或 `build <ID>`。省略 `--row` 时默认本地血量和服务器世界时间（不是任务倒计时）。每个 `--row` 对应 `{"label":"生命值","target":"/Script/FSD.HealthComponentBase","member":"GetHealth"}`，顺序即显示顺序，1–8 行。数据源限本机 0 号控制器、其 Pawn、该 Pawn 的首个匹配组件或 GameState 的原生类，成员须为蓝图可读字段或无参纯 getter，支持 bool、普通 byte、int、int64、float；不查任意其他玩家或改写游戏状态。每 0.25 秒重取对象，缺对象折叠整行，合法 `0` 和 `false` 仍显示，全空时隐藏面板。标题、行名是固定文本，不代替多语言表。

- `native`（默认进洞）：由 `PlayerController.GetHUD → FSDHUD.GetHUDWidget → HUD_Main.AllCameraModes` 取得当前原生画布，**只向该画布添加自己的 `WBP_HudPanel`**，并读取 `GetHUDVisible()` 和 `HG_Objectives.IsGroupVisible()` 共同决定显示。无匹配宿主就等待，不降级到视口；不替换父级、不改原生显隐组、也不向组注册常驻对象。仅在编辑器按需创建 `/Game/UI/MainOnscreenHUD/HUD_Main`（`FSDMainHUDWidget` 子类，`AllCameraModes:CanvasPanel`）和 `/Game/UI/HUDVisibility/HG_Objectives`（`HUDVisibilityGroup`）两份虚拟声明；冲突时拒绝覆盖。自有包只有 `InitCave` 或 `InitSpacerig` 和 `WBP_HudPanel`。升级游戏后请重核下面两个原版资产：`BP_HUD.GetHUDWidget` 返回 `HudWidget`，`HUD_Main_C` 的字段类型、父类和显隐组导入须匹配；声明不保证新版本仍兼容。
- `overlay`：本机 `AddToViewport`，无原生声明，不依赖洞穴 HUD，不跟随目标组显隐。两种模式均不接收焦点或点击；所有者失效、原生宿主更换或退出时移除自有控件，退出时清定时器。
- `anchor` 为 `left` 或 `right`。`avoid` 是从顶部留出的高度比例（0.18–0.55），面板限制在对应侧边 31.5% 宽、屏高 73% 以上的区域，留出准星与下方快捷栏；这是可调的固定避让区域，不检测任意第三方窗口。`scale` 取 0.5–2，在 UMG 单位中缩放尺寸、字号和间距；长标签和过高的面板再等比缩小。背景随有效行的实际布局收缩。

```powershell
./modkit.cmd analyze /Game/UI/MainOnscreenHUD/BP_HUD --kms
./modkit.cmd analyze /Game/UI/MainOnscreenHUD/HUD_Main --kms
./modkit.cmd analyze /Game/CaveVitals/InitCave --pak ./dist/CaveVitals.pak --kms
```

`hud-check` 对**已生成**资产重载并检查清单指纹、控件树、关键调用、字节码、本地控制器晚到、重复刷新、行显隐、实测布局高度和退出清理。`hud-preview` 用本机 GPU、工程 DPI 和同一蓝图渲染 `Saved/Modkit/<ID>/HudPreview.png`（宽 640–4096、高 360–2160，覆盖上次预览）。这两条命令是在隔离 SDK 世界执行；原生宿主使用空画布声明及显隐输入，预览中 `0、125、250…` 是**布局样例值**，没有零售 HUD 背景。不能据此判定游戏实际取值、原生菜单避让、联机或玩家 HUD 缩放通过。实机另测不同分辨率、开关任务目标和整套 HUD、死亡重生与换图，核对本人一层、数字变化和原有控件、输入均正常。
