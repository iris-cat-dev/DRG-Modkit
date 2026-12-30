---
name: drg-publish
description: 发布或更新 DRG mod.io 原条目、准备双语更新说明、预检归档、核对活动文件与扫描结果、回下载和回滚时使用。
---

# 更新一个已有的 mod.io 条目

AI 根据本次已验证的改动自动起草英文和中文两段玩家更新日志，保存为业务目录的 UTF-8 文本并传给 `release-prepare --changelog`。命令另按清单生成双语依赖、覆盖数量和文件差异，不靠文件名猜玩法变化。

先分清用户要**出包**、**准备发布**还是**实际发布**。前两种只做本地步骤；用户明确要求发布才可提交。给出原条目时只更新该条目，不新建同名页。平台要求的登录、二次认证、验证码、版权或法律声明、协议勾选由权利人亲自完成。无权限时保留归档，说明阻塞位置，不改用其他账号。

## 1. 锁定条目和版本

- 在用户授权的浏览器打开公开页和管理页。核对游戏 DRG、页面 URL、数字 `mod_id`、管理权限、原活动文件 ID 和版本；记下公开标签、依赖、语言、平台、可见性以及封面和图库顺序。页面 slug 不是数字 ID。私有页或工作草稿不能当作公开结果。
- 比较已发布 PAK 和本次 `dist`：`pak-diff 旧.pak 新.pak --details`；外观包再做 `cosmetic-check ID --previous 旧.pak`。确认新增覆盖与冲突、作者授权、运行时依赖、验收场次和遗漏场景。`Verified` 是观察时的标签，不是平台对下一版的保证。详见 [drg-pack](../drg-pack/SKILL.md) 和 [drg-test](../drg-test/SKILL.md)。
- 用平台已有版本和本地归档共同定下一个没有占用的 `X.Y.Z`，不要把 PAK 格式 V11 当版本号。`verify ID` 后按[打包手册](../../../docs/guides/打包.md#带页面资料的上传前检查)生成 `release-prepare ID --version X.Y.Z --modio-id 数字 …`，双语正文、图片和直接依赖都用核实过的输入；无依赖显式 `--no-dependencies`。
- 更新说明写给玩家：每种语言用对应的「变了什么 / 影响哪些状态与变体 / 需要什么、会和谁冲突」。例如 `Idle animation: occasional blinks. No extra dependency. Conflicts with replacements of the same clip.` / `待机时偶尔眨眼。无需额外依赖；与替换同一段动画的模组冲突。` 定时动画不宣称随机；诊断用 UE4SS 不是玩家前置。不要把本地目录、自动差异或内部测试记录粘贴到页面。

## 2. 固定上传物，只提交一次

```powershell
$pin = Read-Host '输入准备时另存的 Release.json SHA-256'
./modkit.cmd release-check MyMod --version 1.1.0 --sha256 $pin --preflight
./modkit.cmd release-archive MyMod --version 1.1.0 --sha256 $pin
./modkit.cmd release-check MyMod --version 1.1.0 --sha256 $pin --archived --preflight
```

任何一步失败即停。已归档同版本直接复核，不覆盖。只上传 `ReleaseBackups/MyMod/1.1.0/MyMod-1.1.0.zip`（内部仅根目录同名 PAK），不能上传归档目录、源码、测试插件、证据、含声明的工程或素材。把 ZIP 和 PAK 的 SHA-256 分开记。

在原页管理区选择添加文件，提交前再核页面 ID、原活动 ID、版本、文件名、平台、双语日志和是否设为活动。若原文件已变或账号不匹配，停止防止覆盖他人更新。更新文件不默认修改标题、标签、图片、可见性、依赖或删除历史。提交后超时、断线、待扫描、待审均先回读文件列表和活动 ID；**不要自动重复提交**。若只存草稿或待审核，按实际状态交付。

## 3. 从公开侧回读，不以成功提示为准

1. 刷新文件管理区，确认新文件归属、版本、活动标识和扫描状态。再从公开页确认**同一** ID、活动文件、双语更新说明、公开标签和依赖。页面、依赖、原图的完整导出另走 `release-check --archived --modio …`；不能拿本地摘要代替线上观察。
2. 从该活动文件的公开下载入口取完整响应，不用浏览器旧缓存、预览图或本地待上传文件充数。要求 HTTP 200，检查实际 ZIP 头、文件大小及 SHA-256；平台改文件名不等于改内容。可用 `Get-FileHash <实际下载的文件> -Algorithm SHA256`。字节不一致即停止宣称一致，另检查 ZIP 成员和包内指纹，不能只凭体积或版本号放行。
3. 仅把已观察的字段保存为本机 `Saved/Modkit/<ID>/Modio/<版本>/Published.json`。不导出会话、完整响应头、Cookie、Token、签名下载 URL 或账号信息。以下是字段格式示意，数值、布尔值和散列必须来自真实观察；扫描未完成不能填通过。

```json
{
  "url": "https://mod.io/g/drg/m/my-mod", "game_id": 2475, "mod_id": 123456,
  "version": "1.1.0", "previous_file_id": 410, "active_file_id": 415, "file_live": true,
  "public_tags": ["Cosmetic"], "public_release_notes_match": true,
  "scan": "No virus detected", "observed_at": "2026-01-02T03:04:05.000Z",
  "download": {"status": 200, "size": 97531, "sha256": "实际完整 ZIP 的小写 SHA-256"}
}
```

```powershell
$d = 'Saved/Modkit/MyMod/Modio/1.1.0'
./modkit.cmd release-receipt MyMod --version 1.1.0 --sha256 $pin `
  --previous-file-id 410 --observed "$d/Published.json" --expect-tag Cosmetic `
  --download "$d/Downloaded.zip" --out "$d/Checked.json"
```

首次发布且此前无活动文件时用 `--first-file` 和 `previous_file_id: null`；准备时没有页面 ID 另补 `--modio-id`。`--expect-tag` 可重复，缺少原标签单独报告，不擅改回。`--lab 场次名` 可复核结束场次部署的 PAK 与归档同源，不背书场景验收。未保留回下载文件可省略 `--download`，此时只核采集的指纹。`--out` 只写新摘要，不写回归档。此命令离线，仅复验历史记录，不能证明记录真实性或当前线上状态。

交付公开链接、版本、原/新活动文件 ID、实际下载与归档的 ZIP/PAK 指纹、扫描与标签观察时间、证据和缺口。失败恢复：`release-rollback` 只恢复本地副本；要在线切回上一文件须有明确回滚授权，按原 ID 核旧文件归属、版本与指纹，激活后重新回读和下载；不要删除历史文件。
