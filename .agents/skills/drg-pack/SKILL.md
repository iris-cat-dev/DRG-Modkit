---
name: drg-pack
description: 编写 manual 清单、查资产依赖、Cook、制作或复核 V11 PAK、诊断漏包、错误挂载、材质回退和 MintCat 不加载时使用。
---

# 从白名单出包，不从 Cook 目录猜包

按交付目标区分给玩家的 PAK、给作者的可编辑工程和干净模板 ZIP。

读[打包手册](../../../docs/guides/打包.md)，清单规则查 `Tools/core/mod.py`，Cook 和验包查 `Tools/packaging/pack.py`，交接范围查 `Tools/packaging/handoff.py`。以下用 HelloMiner 举例，替换成实际 ID。输入只有已 Cook 的成品时不要伪装成可编辑源资产。

升级后执行 `pak-diff 旧.pak 新.pak --details --allow /Game/预期改动包`，逐个列允许项。发版用 `release-prepare ID --version X.Y.Z`、`release-check ID --preflight` 和 `release-archive ID`。`--modio` 对照公开 JSON，不自动发布。`release-rollback` 只恢复本地新副本。作者输入需另用 `project-export`。

获明确授权更新原条目时转 [drg-publish](../drg-publish/SKILL.md)，核对活动文件、扫描、标签与回下载，留存脱敏回执。

外观替换先评估网格、材质、Morph + 现有动画序列曲线能否满足，不因习惯创建蓝图入口。`verify` 后运行 `./modkit.cmd cosmetic-check ID --previous 旧版.pak --strict`，首包省略 `--previous`。读 `Saved/Modkit/<ID>/Cosmetic.json`，按实际顶层导出和导入找入口、蓝图、玩法引用与 PhysicsAsset；区分同路径已有类型、内容改写及新路径。未知不能判为无风险，历史已有也不能免查碰撞。见[外观包风险复核](../../../docs/guides/打包.md#外观包风险复核)；不推断自动分级或承诺 Verified。

只改已 Cook 的标量时走[指纹覆盖](../../../docs/guides/打包.md#修改已-cook-的数值)：`patch-fields /Game/...` 核对导出、类型、旧值及嵌套路径，`new-patch ID /Game/... --set '导出:属性=值'` 固定基线，再 `build ID`、`verify ID`。非原版源每一步读取基线都显式传同一个 `--pak`。不要把反序列化输出放进 Content，不得绕过源指纹或整包回读失败。

批改 DataTable 先 `table-export /Game/... --out 本地.csv`，只填需要改的 `after`，再 `new-table ID 本地.csv`。换已序列化的对象硬引用用 `new-patch ID /Game/... --replace '导出:字段=/Game/.../A.A'`，核对原生类和同一导入的其他消费者。引用独立资源包时，建清单、构建均指定 `--target-pak`，两份 PAK 配套交付。详见[表格与替换](../../../docs/guides/打包.md#datatable-批量编辑)。

1. 先列三栏：自己的资产 `assets`，包根外有意写入 `overrides`，仅供解析不发的 `declarations`。前者相对 `Content/<ID>`，另两者相对 `Content`；不用扩展名。关键跨包关系写到 `imports`，两端都相对 `Content`。同一包不能既发布又声明。逐项说明覆盖原因和冲突。
2. 保存编辑器资产，关闭编辑器；`./modkit.cmd refs HelloMiner` 读 `Saved/Modkit/HelloMiner/References.json`。对每条未分类 `/Game/` 引用判断自制还是原生；查动态字符串和软类路径。无引用不等于能删。修正清单后再 Cook。自制依赖还要检查其依赖。
3. 需要更新 starter 运行 `./modkit.cmd build HelloMiner`；保留已有资产用 `./modkit.cmd pack HelloMiner`。任一步失败停下，读 `Generate.log`、`Verify.log` 或 `Cook.log` 首条根因，不把 dist 的旧包当作本次产物。`-SkipHardReferences` 不追齐资产，不额外加 `-SkipSoftReferences`。不能全局移除 NeverCook、打包整个 Content 或改用编辑器文件补洞。
4. `./modkit.cmd verify HelloMiner` 校验配方、SHA-256、条目内容、V11、`../../../`。单独分析成品：`./Tools/bin/repak/repak.exe info ./dist/HelloMiner.pak` 和 `./Tools/bin/repak/repak.exe list ./dist/HelloMiner.pak`。查 `FSD/Content/` 下入口、成对 `.uasset/.uexp`、实际生成的 bulk 和越界路径；拒绝 SDK 占位、编辑器依赖、试验资产和非预期原版覆盖。
5. 不加载先确认旧包/合集已停用，MintCat 重新集成并重启；查入口精确名称、集成后的 `MI_SpawnMods`、再查 `BeginPlay`。显示灰材质看 `Failed to compile Material`；缺对象比对对象路径、类型和 cooked Imports。声明存在不保证引用没被置空。联机比对完整 PAK SHA，不只文件名。

交付时给成品、指纹、覆盖表、实测范围、已知冲突与回滚方式。`verify` 不运行游戏，也不证明所有动态依赖存在。

使用 MintCat CLI 搜索、下载、导出、手工封装已 Cook 的文件或验证配置整合时，转 [drg-mintcat](../drg-mintcat/SKILL.md)。`mods pack` 不等于安装，不能代替本工程 `build`。
