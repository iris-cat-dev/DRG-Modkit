---
name: drg-mintcat
description: 用 MintCat 1.0 CLI 搜索 ModCat 或 mod.io 上的 DRG Mod、下载及导出缓存原件、解包与再封装 PAK、预检冲突或对 Profile 执行 mods pack 时使用。区分制作单包、整合与安装。
---

# 搜索、下载和打包是不同的授权范围

新委托先按 [drg-requirements](../drg-requirements/SKILL.md) 提问并等待确认。若用户把「模组」当作装备超频，先用 [drg-wiki](../drg-wiki/SKILL.md) 辨认。说「打包」要问清是给玩家的单个 Mod、把启用的 Mod 合起来测试，还是把可编辑模板交给另一个开发者。不能默认要安装到游戏。

按 [MintCat CLI 手册](../../../docs/reference/MintCat-CLI.md) 的第 0 节准备工具。使用配套 `mintcat.exe`、`mintcatd.exe` 和 DRG 模块，显式选择独立 `--data-dir`。不要沿用常用 Profile、猜远程 ID、读取或索要明文 token。命令参数以该版本 `--help` 为准。

如果在找 mod.io 社区 Mod Hub，核对 DRG 和作者 GoldBl4d3。拿到获准使用的 PAK 后，按 [drg-modhub](../drg-modhub/SKILL.md) 运行 `./modkit.cmd hub-check --pak $pak` 检查宿主和接口；不要把宿主塞进自制单包。

1. **搜索**：第 1 节查 `modules list` 的本体来源，`sources search` 先列名、作者、页面与 `reference.remoteModId`。同名、汉化和附加包先让用户选定。只搜就停，不能修改配置。`SOURCE_UNAUTHORIZED` 不是没有结果。
2. **下载原件**：确认目标与依赖范围后，按第 2–3 节在隔离 Profile 用完整 `reference` 和最新 `contentRevision` 执行 `mods add`。检查父任务和 `downloadJobId` 子任务，`mods get` 核实已绑定版本。用 `mods export-artifact` 导出到新文件，比对 `artifactDigest`、文件 SHA-256 和 `detectedFormat`。不执行未知文件，不把第三方缓存放入交接包。
3. **单包**：本工程源资产走 [drg-pack](../drg-pack/SKILL.md)。已经 Cook 的许可文件按第 4 节用 `drg pak unpack`、`drg pak pack`，输入根下直接是 `FSD/Content`。这些同步命令不加 `--wait`。复核挂载点、版本、文件名、成对文件和散列。
4. **Profile 整合**：按第 5 节检查启用清单、冲突、缓存和游戏设置，以当前 revision 提交 `mods pack`，等 `jobs wait` 返回 `snapshot.state=succeeded`，记录 `outputs` 里 `mod-pak` 的 digest、size、verified。`targetRelativePath` 不是已部署文件。
5. **停止条件**：出现未授权、待审批、缺依赖、版本冲突或缓存未验证时说明原因，不代用户批准。超时按原 job ID 续查，丢失回包仅可用原键重放原请求。不调用 `install apply`，不启动游戏。给出来源、版本、真实导出路径或托管摘要、实测范围和未执行项。
