---
name: drg-analyze
description: 定位本地 DRG 游戏资产、分析 PAK、uasset、蓝图父类、Kismet 字节码、事件链、CDO、依赖和版本差异时使用。
---

# 从包名追到可证明的行为

按请求定位输入和待证实的行为。结合上下文和本机证据辨认俗称，必要时用 `drg-wiki` 查候选，不能凭译名选包。

先读[资产分析](../../../docs/reference/资产分析.md)，编辑器工程则看[编辑器分析](../../../docs/reference/编辑器分析.md)。区分零售包、集成包、自己的发布包和编辑器资产。只分析有权访问的本机材料；不改游戏文件，不要把原版导出物发给玩家。

查游戏事件先用 `./modkit.cmd events 关键词`，看 [drg-events](../drg-events/SKILL.md) 与[事件索引](../../../docs/reference/游戏事件索引.md)的所属类、参数及已知证据。比对同版字节码时分开记录绑定点、广播点、读数点；结算卡读取某个字段不证明对应回调的触发规则。统计口径转 [drg-stats](../drg-stats/SKILL.md)。

1. `./modkit.cmd catalog AssaultRifle/WPN_AssaultRifle` 查包名。省略 `--pak` 时查本机零售包，分析 Mod 务必显式传该 PAK 路径。记录来源版本、完整包名和文件指纹，不能只匹配短名。
2. `./modkit.cmd analyze /Game/WeaponsNTools/AssaultRifle/WPN_AssaultRifle --kms`。先看输出目录 `summary.json` 的 exports、parent、functions.calls、decoded 和 dependencies，再按需要看 `asset.json`、`blueprint.kms`。散文件需同名伴随数据。KMS 是解释结果，不能由导入表猜执行顺序。
3. 找 `*_C` 和 `Default__*_C`，按 Outer 区分同名组件。索引 0 为空，负 n 查 Imports[-n-1]，正 n 查 Exports[n-1]。从事件或函数进 `ExecuteUbergraph`，核入口偏移、分支、委托和 RPC 权限；区分原生调用、未解析表达式、确有字节码的函数。`./modkit.cmd sdk 函数名` 核签名，不用 SDK 桩推断游戏行为。
4. 编辑器资产改用 `./modkit.cmd inspect /Game/HelloMiner/InitSpacerig`，核节点与 pins.links 的执行线和数据线；`refs` 查引用者。Cook 会移除编辑器图，禁止将零售文件直接复制进 Content。要引用原版对象转 `drg-virtual`。

旧业务升级以**独立旧版 Mod PAK** 为基线，不选零售或合集。用 [legacy-import](../../../docs/getting-started/快速开始.md#导入非-modkit-旧业务) 清点与作者 `Content` 同路径的编辑器包。`Inputs/<ID>/Legacy/Inventory.json` 的 `baseline` 是旧包和各条目指纹；`editors`、`media` 是源文件指纹，不能相互代替。重打后先核对旧包 SHA-256，再 `pak-diff 旧业务.pak dist/ID.pak --details --out 对照.json`，查增删、依赖、CDO 和入口变化；同名不证明源码版本一致，Cook 差异也不等于玩法变化。

报告分四项：证据位置、真实读取的类型和关系、尚不能确定的行为、最小验证方法。模型/材质/特效分别加载 `drg-mesh`、`drg-material`、`drg-fx`。
