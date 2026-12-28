# 社区 Mod Hub · 游戏内设置

这里的 **Mod Hub** 是 mod.io 上 GoldBl4d3 的 DRG 蓝图框架，不是游戏大厅、MintCat、UE4SS 或 ModSettingsHub。分清开发侧的接口声明与玩家安装的宿主，见 [DRG 蓝图手册的 Framework mods](https://drg-modding.github.io/docs/guides/blueprint-modding-guide.html)。交接包没有宿主、第三方 UI 或游戏包。以下四个方法与发现机制依据本机社区宿主 `GetModInfo` 自报的 **1.2** 核对，不代表所有版本。

## 从零跑通

1. 使用[交接包](../getting-started/快速开始.md)只试成品时，可直接取 `dist/HubMiner.pak`。从 GitHub 取得的开发版不带成品。要构建 PAK 或生成编辑器蓝图，关闭此工程的 UE，在根目录 PowerShell 执行：

```powershell
./modkit.cmd doctor
./modkit.cmd build HubMiner
./modkit.cmd verify HubMiner
```

有可用 GPU 时，`./modkit.cmd hub-preview HubMiner` 可在构建后单独渲染设置页，输出 `Saved/Modkit/HubMiner/HubPreview.png`。这是 UE 的 600 × 440 控件预览，不是游戏截图，不含宿主、真实分辨率或其他 Mod。常规 `build` 和 `test` 仍使用无窗口验证，不需要执行此步。

2. 在独立测试配置里只启用 HubMiner，先停用 HelloMiner（同为进站问候）。集成并重启，在空间站应有 4 秒默认问候。再从 [mod.io DRG](https://mod.io/g/drg) 搜 **Mod Hub**，核对作者和游戏，单独启用宿主，重新集成、重启。使用 [MintCat CLI](../reference/MintCat-CLI.md) 时先确认来源已授权；只下载不等于安装。用 H 或玩家改过的 Hub 键打开，找到「矿工问候 → 问候设置」。示例默认只在空间站，进洞没有该页。
3. 修改开关、不透明度（25–100%）、琥珀/薄荷/珊瑚色或重播键，按「应用并保存」。未绑定时不会触发快捷键。只选单键，避开 H、聊天和游戏操作键；不修改全局输入映射。这里用本页的 `InputKeySelector`，不向 Hub 的全局键位页注册。恢复默认会立即写回。本页控制本机问候，不是联机权威配置。

新建自己的副本，不改示例：

```powershell
./modkit.cmd new RigNote --modhub --entry InitSpacerig --title "出发提示" --author "Miner" --version "1.0.0" --message "出发前检查配装"
./modkit.cmd build RigNote
./modkit.cmd verify RigNote
./modkit.cmd refs RigNote
```

`--entry` 省略时是 `InitCave`（洞穴）。`--modhub` 才接受 `--title`、`--author`、`--version`；省略时分别是 ID、Local、1.0.0。已有**未手改** starter 不要重跑 new，在原 JSON 顶层增加 `"hub": {"title": "出发提示", "author": "Miner", "version": "1.0.0"}` 后 `build`；删掉此字段再构建可切回普通模式。来源未知、手改、有同名冲突时会拒绝覆盖。

## 核实本机社区版本，不凭名字猜接口

只读已有独立 Mod Hub PAK 或含宿主的整合 PAK，不传 ZIP、官方主包或 HubMiner 自身：

```powershell
$pak = Read-Host '含社区 Mod Hub 的本地 PAK 完整路径，不加引号'
./modkit.cmd hub-check --pak $pak
if ($LASTEXITCODE) { throw '请先核对来源、版本和接口' }
./modkit.cmd analyze /Game/ModHub/Mod_ModHub --pak $pak --kms
./modkit.cmd analyze /Game/_ModHub/IHubMod --pak $pak
./modkit.cmd analyze /Game/_ModHub/IHubPageWidget --pak $pak
```

`hub-check` 验证宿主类、实际发现调用、参数方向/类型/顺序及接口数组元素所属包，不运行对方代码。版本来自蓝图字面量，未知不能当作最新版。它只确认这里需要的契约，不证明安装生效。构建模板本身无需联网或提供游戏包。若包合并工具改变了路径或宿主协议，先查报告再改声明，不能直接塞入对方的 cooked 文件。

| 实现者 | 蓝图函数 | 纯输出（按序） |
|---|---|---|
| `BP_HubBridge` 实现 `IHubMod` | `GetModInfo` | `ModName`、`ModAuthor`、`ModVersion`，均为 Text |
| 同上 | `GetModPages` | `HubPages`：`IHubPageWidget` **接口实例**数组，非 Class、路径或 Widget 数组 |
| `WBP_HubSettings` 实现 `IHubPageWidget` | `GetPageInfo` | `PageName`：Text |
| 同上 | `GetContainerMode` | `bStretchToContainer`：Bool，示例为 true |

宿主 `Mod_ModHub.SearchForMods` 对 `IHubMod` 执行 `GetAllActorsWithInterface`。初始化与再次打开 Hub 都可能搜索；`RegisterMod` 先判重，再调用 `AddModToUI`，之后才通知 `ModRegistered`。所以不要只在回调里创建页面，也不要由模组直接调用宿主的 RegisterMod。接口是 `/Game/_ModHub/` 下的蓝图生成类，宿主逻辑则在 `/Game/ModHub/` 下。工具只生成所实现的四个签名，不是整套第三方开发包。

## 把模板接到自己的逻辑

生成后在 UE 打开 `Content/<ID>`。源码在 `Plugins/DRGModkit/Source/DRGModkitEditor/Private/ModHub/`：

- `DRGHub.cpp`：生成两个共享虚拟接口，复用时核对标记与签名；创建 `BP_HubBridge`。宿主要求的是 Actor，不是孤立控件。按需 `CreateWidget` 并缓存 `SettingsPage`，返回同一实例，页面由 Hub 挂载。
- `DRGHubEntry.cpp`：`InitSpacerig` 或 `InitCave` 只硬引用 `SG_Preferences` 和 `WBP_Greeting`。跳过专服，等本地玩家，先构造默认数据。`AttachHub` 查询已加载的 `/Game/ModHub/Mod_ModHub.Mod_ModHub_C`，无宿主不会尝试加载不存在的第三方包。每 0.25 秒再查一次，最多 20 次；超时仍能使用基础问候。宿主就绪后按字符串加载自有桥，查重、读档、生成。入口不要硬引用桥/设置页/接口，否则没装 Hub 也可能因加载失败丢失基础功能。
- `DRGHubPage.cpp`：`OnInitialized` 查本地入口，读当前值并绑定一次。选项先留在 UI，应用或重置时写新对象，保存成功才替换 `Preferences` 并调用 `ApplyPreferences`；失败保留原值并显示原因。设置页本身不 `AddToViewport`。示例的问候横幅是另一个不挡输入的控件。
- `SG_Preferences` 保存 `ShowGreeting`、`Alpha`、`Palette` 和 `ReplayChord`。使用 `DRGModkit_<ID>_v1` 本地 SaveGame 槽，UserIndex 0，不写入矿工进度。禁用宿主时忽略旧偏好、不删除它。相容升级保留 ID、存档类路径和字段；不兼容变更用新槽，确认旧类型再转换，先验证新档再考虑清理旧档。`--version` 是展示版本，不触发自动迁移。

新增业务字段时，给出默认值和约束，修改 SaveGame、读取控件、提交处理和实际消费点，再补保存/重载/边界验证。**自有业务不是问候本身**：例如提示距离在触发判断处读取设置；伤害或刷怪等改为房主校验和复制，不能让客机 SaveGame 决定全队数值。改 C++ 后 `compile` 再 `build`。手改蓝图前，先把已生成的 `Examples/Mods/RigNote.json`（轻量工程为 `Mod.json`）换成如下 manual 清单；保留自己真实 ID 和入口，不要把 `hub` 字段复制给 manual：

```json
{
  "generator": "manual",
  "assets": ["InitSpacerig", "WBP_Greeting", "SG_Preferences", "BP_HubBridge", "WBP_HubSettings"],
  "declarations": ["_ModHub/IHubMod", "_ModHub/IHubPageWidget"],
  "imports": {
    "RigNote/InitSpacerig": ["RigNote/SG_Preferences", "RigNote/WBP_Greeting"],
    "RigNote/BP_HubBridge": ["_ModHub/IHubMod", "_ModHub/IHubPageWidget", "RigNote/WBP_HubSettings"],
    "RigNote/WBP_HubSettings": ["_ModHub/IHubPageWidget", "RigNote/InitSpacerig"]
  }
}
```

已有 manual 项目先在**独立 ID** 生成参考，保留原业务入口、包名与存档。移植设置对象、页面、桥和 `AttachHub` 时重新选择自己的入口类、槽名以及动态加载字符串；若支持两个场景，两个入口共用同一业务 Actor，避免控件只查到其中一类。不要用本示例替换已有清单或改名复制二进制。`refs` 看不到所有动态路径，桥必须显式列入 assets。`pack`、`verify` 后 `analyze /Game/RigNote/InitSpacerig --pak ./dist/RigNote.pak` 查实际硬依赖。禁止打包 `_ModHub`、`ModHub` 或其他模组的素材。改 manual 不再自动执行示例里的业务断言，须另做定向验收。

## 验收与撤销

- `build` / `generate` 的第二个 UE 进程在 `DRGHubCheck.cpp` 中执行重载后的真实蓝图。隔离世界先无玩家、再无宿主，然后用已加载类模拟宿主晚到，实际调用枚举、元数据、重复取页、按钮委托及存档读写，结束清理临时槽。查看 `Saved/Modkit/<ID>/Verify.log` 的 `DRG_HUB_OK`；`test` 另验跨模组复用声明、Cook 导入和切换模式。`verify` 只核对成品与记录。
- **实机另验**：未装宿主有默认问候；装后 H 菜单只有一项；应用后立即变化，关菜单后可用单键重播，连续开关无重复；重启和进出场景能读回；禁用后重装宿主能恢复原偏好；恢复默认后重启仍为默认；房主、客机设置互不影响。检查不同分辨率、中文字体与焦点。若页面刚启动未出现，等本地玩家就绪后重新打开菜单，查集成后的入口和宿主是否都存在。
- 回滚只停用自制包、重新集成并重启；不要顺手卸载其他模组依赖的 Hub，也不要删除整份存档。SDK 检查、宿主契约核验与真实游戏联调分别报告。

## 从字段清单生成自己的设置页

`starter` 的 `hub.settings` 可直接写入清单，也可在新建时传 `--modhub --settings <路径>`。后者**复制数组进清单**，不是构建时反复读外部文件。省略 `settings` 保留原四项问候示例；提供数组会替换这四项，不绑定示例重播键。仍生成同一组五个包，使用原社区 Hub 接口，不依赖 DRGLib。独立问候只在入口启动时显示，改参数不会重播。

在根目录将下面内容保存为 UTF-8 `MinerFields.json`：

```json
[
  {"key":"Enabled", "label":"启用提示", "type":"bool", "default":false},
  {"key":"Offset", "label":"偏移", "type":"number", "min":-1.5, "max":20, "default":0.25},
  {"key":"Notice", "label":"提示内容", "type":"text", "default":"矿工，准备好了吗？"},
  {"key":"Anchor", "label":"位置", "type":"choice", "options":["顶部","底部"], "default":"底部"}
]
```

```powershell
./modkit.cmd new MinerFields --entry InitSpacerig --modhub --title "个人提示" --settings .\MinerFields.json
./modkit.cmd build MinerFields
./modkit.cmd verify MinerFields
./modkit.cmd hub-preview MinerFields  # 需 GPU，输出 Saved/Modkit/MinerFields/HubPreview.png
```

数组按顺序生成 1–16 项，长页面可以滚动，预览图只含可见部分。`key` 以英文字母开头，后接英文字母、数字或下划线，最多 40 位，不区分大小写判重。`label` 为非空单行文字。每项只接受示例中该类型列出的键：

| type | UMG 控件与约束 | 存档字段类型 |
|---|---|---|
| `bool` | CheckBox 开关，默认值只能用 `true` 或 `false` | Bool |
| `number` | Slider 连续滑块，`min < max`，默认值在闭区间内。使用有限单精度数，边界转成 Float 后仍须有间距；显示最多六位小数 | Float |
| `text` | EditableTextBox，默认值为单行字符串，可用空串 | String |
| `choice` | ComboBoxString，2–16 个互不重复的非空单行选项，默认值必须是其中之一 | String，存值而非序号 |

**接入业务蓝图**：以 manual 接管方法保留生成资产与原硬依赖，或从自有蓝图取得本机 `InitSpacerig`（洞穴用 `InitCave`），只绑定一次该对象的 `OnSettingsChanged` 事件分派器。绑定后若 `Preferences` 已有效先读一次；每次收到无参通知都重新从入口取 `Preferences` → `Setting_Enabled`、`Setting_Offset`、`Setting_Notice`、`Setting_Anchor`，不要缓存旧 SaveGame 实例。通知来自初始默认值就绪、成功载入、应用或重置。设置页自身就是消费者：`RefreshSettings` 接通知后调用 `ReadPreferences` 刷新 `Input_<key>`。若手动调用 `LoadPreferences`，成功时也会覆盖未提交的 UI 草稿。示例字段名不带玩法语义，需由业务蓝图决定如何显示提示，不能当作服务器权威参数。

开关、滑块即时更新行内读数，按钮才提交。使用独立的 `DRGModkit_<ID>_settings1` 槽，UserIndex 0；写盘失败不会替换当前对象。读档时数值裁到当前范围，已移除的选项回到当前默认值。没有社区宿主只初始化默认值，不主动读旧档。不要把旧 `key` 复用于不同类型，改名不会自动迁移。

`build` 的独立 UE 重载阶段用随机临时槽，依次检查真实控件与字段、修改与提交、把 UI 改回后仅靠读档通知恢复、旧范围及失效选项、重置再重载。查看 `Saved/Modkit/MinerFields/Verify.log` 中的 `DRG_SETTINGS_OK 4 fields` 和 `DRG_HUB_OK`。`./modkit.cmd test` 还在临时工程检查非法数组、重复键、错误默认值、Cook 后入口依赖和槽清理。没有运行第三方宿主；实际 H 菜单、文本输入焦点、重启读档及自有业务响应仍需单独实测。
