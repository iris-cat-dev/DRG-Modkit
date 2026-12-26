---
name: drg-mintcat
description: 用 MintCat 搜索和下载 DRG Mod、导入本地 PAK、导出缓存、封包、整合 Profile、部署到隔离游戏副本并启动实机测试时使用。
---

# 按目标选择操作

只搜索就列候选，只要 PAK 就核包交付。用户要求实机验证时，直接完成必要的导入、整合、部署、启动与复验，不为每一步另问。术语有歧义时先看上下文，例如「模组」也可能指装备超频。

按 [MintCat CLI 手册](../../../docs/reference/MintCat-CLI.md) 的第 0 节准备工具。使用配套 `mintcat.exe`、`mintcatd.exe` 和 DRG 模块，显式选择独立 `--data-dir`。不要沿用常用 Profile、猜远程 ID、读取或索要明文 token。命令参数以该版本 `--help` 为准。

如果在找 mod.io 社区 Mod Hub，核对 DRG 和作者 GoldBl4d3。拿到获准使用的 PAK 后，按 [drg-modhub](../drg-modhub/SKILL.md) 运行 `./modkit.cmd hub-check --pak $pak` 检查宿主和接口；不要把宿主塞进自制单包。

1. **搜索**：第 1 节查 `modules list` 的本体来源，`sources search` 核对名称、作者、页面与 `reference.remoteModId`。同名、汉化和附加包仍无法区分时再问。`SOURCE_UNAUTHORIZED` 不是没有结果。
2. **下载原件**：目标和依赖明确时，按第 2–3 节在隔离 Profile 用完整 `reference` 和最新 `contentRevision` 执行 `mods add`。检查父任务和 `downloadJobId` 子任务，`mods get` 核实已绑定版本。用 `mods export-artifact` 导出到新文件，比对 `artifactDigest`、文件 SHA-256 和 `detectedFormat`。不执行未知文件，不把第三方缓存放入交接包。
3. **单包**：本工程源资产走 [drg-pack](../drg-pack/SKILL.md)。已经 Cook 的许可文件按第 4 节用 `drg pak unpack`、`drg pak pack`，输入根下直接是 `FSD/Content`。这些同步命令不加 `--wait`。复核挂载点、版本、文件名、成对文件和散列。
4. **Profile 整合**：按第 5 节检查启用清单、冲突、缓存和游戏设置，以当前 revision 提交 `mods pack`，等 `jobs wait` 返回 `snapshot.state=succeeded`，记录 `outputs` 里 `mod-pak` 的 digest、size、verified。`targetRelativePath` 不是已部署文件。
5. **隔离实测**：按第 6 节核对测试副本的 `rootPath`、`installationId`、Profile、存档和启用项。本地 PAK 用 `mods importLocal`，不必走在线搜索。用 `install plan` 核实变更，满足工具审批要求后可执行 `install apply`。核实安装回执和实际文件，再启动或重启本次 DRG 测试实例，按 [drg-test](../drg-test/SKILL.md) 进入目标场景取证并回滚。

若工具要求人工选文件或批准计划，给出原任务 ID、目标和所需的具体操作，完成后续接，不重复提交。遇到占用只暂停冲突步骤，继续其他工作，不关闭无关进程。超时按原 job ID 续查，丢失回包仅用原键重放原请求。
