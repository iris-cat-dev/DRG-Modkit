# MintCat CLI：搜索、下载、封包与隔离实测

适用于 Windows **MintCat 1.0.0 产品 CLI**（`mintcat.exe`，不是 `mintcat-code`）。以下命令在同一个 PowerShell 窗口、Modkit 工程根目录执行。先做第 0 节，再按目标选路线。

| 想做什么 | 顺序 | 结果 |
|---|---|---|
| 查别人做过什么 | 0 → 1 | 候选名、作者、来源、链接和远程 ID，不添加 |
| 下载某个 Mod 用于核对 | 0 → 1 → 2 → 3 | 独立 Profile 的缓存 + 导出的原件，不安装 |
| 把自己的 Cook 文件做成单 Mod | 0 → 4 | 可在指定目录找到的独立 `.pak`，不需要先搜 Mod |
| 看一组启用的 Mod 能否整合 | 0 → 1 → 2 → 3 → 5 | MintCat 托管的整合产物及摘要，不部署到游戏 |
| 在 DRG 实测本地 PAK | 0 → 6 | 隔离安装回执、实际进程和指定场景的观测结果 |

**UE 源资产走 [Modkit 的 build / pack](../guides/打包.md)**。MintCat 的 `drg pak pack` 只封装已 Cook 的文件，不会编译蓝图；`mods pack` 是按配置整合，不是给单个 Mod 制作发行包。`./modkit.cmd handoff` 则只交接开发模板。

按最终目标选择步骤，不用每一步都向用户索要许可。下文 `Read-Host` 为交互示例，已知的路径、ID 等直接赋值。工具要求的文件选择和安装审批以实际返回为准。

## 0. 选择工具和独立目录

用 [MintCat 发布页](https://github.com/iris-cat-dev/mintcat/releases) 中提供上述命令的完整 Windows 包，或已有的 1.0 CLI 发行目录。保留同目录的 `mintcatd.exe`、`mintcat-module.exe`、运行时配置及游戏模块等配套文件。不要只复制一个 exe。此工具不随 Modkit ZIP 分发。若版本无 `drg pak`、`sources search` 或 `mods pack`，不要照搬参数；[桌面版操作说明](https://www.mintcat.work/docs/tutorial/mod-management) 是另一条路线。

```powershell
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new($false)
$MC = (Resolve-Path -LiteralPath (Read-Host '粘贴 mintcat.exe 的完整路径，不带引号')).Path
& $MC --version
& $MC --help
function New-MintKey { [guid]::NewGuid().ToString('N') }
$Lab = Join-Path $PWD ('Saved/MintCatLab/' + (New-MintKey))
$Data = Join-Path $Lab 'data'
$Work = (New-Item -ItemType Directory -Path (Join-Path $Lab 'work') -Force).FullName
$Game = 'game:drg'
function Invoke-Mint {
    $raw = $input | & $MC --data-dir $Data --json @args
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "MintCat $code : $raw" }
    ($raw -join "`n") | ConvertFrom-Json
}
$Lab
(Invoke-Mint environment).result.dataDir
(Invoke-Mint modules list).result.modules.game.descriptor | Select-Object gameId,sourceBindings
(Invoke-Mint sources list).result.sources
```

`Invoke-Mint` 是上面刚定义的本地函数，等价于 `& $MC --data-dir $Data --json ...`，非零退出会停下。首次调用服务命令会连接或启动配套守护进程，无需打开桌面。每次重新执行本节都是新数据目录，不会继承常用配置和登录状态。续做时保留同一 `$Data` 和任务 ID，不要重新创建。`$Work` 是独立输入输出目录；`$Lab` 在 `Saved` 下，不进模板 ZIP，需留存的下载或成品请另行备份。

只运行一次第 0 节，后续步骤复用该窗口。关闭 PowerShell 不代表 `mintcatd.exe` 已经退出；不要在任务执行或后台服务仍使用目录时删除 `$Lab`。切勿为清理试验环境而终止其他 MintCat 实例。

## 1. 搜索与辨认

```powershell
$Source = 'modcat'
$Query = 'Damage Meter'
$Found = (Invoke-Mint sources search --game-id $Game --source-id $Source --query $Query --page-size 10).result
$Found.items | Select-Object displayName,author,profileUrl,@{n='remoteModId';e={$_.reference.remoteModId}} | Format-List
```

- 实测本体是 `game:drg`，不是 `game:rogue-core`；`reference.remoteGameKey` 是 `drg`，不要混用。以 `modules list` 的 `sourceBindings` 为准。换 mod.io 时用 `$Source = 'modio'` 并重新搜索。`SOURCE_UNAUTHORIZED` 是来源未授权或凭据失效，不是没搜到。用该数据目录对应的官方授权流程，参考 `& $MC sources credentials set --help`，不要把 token 发到聊天或写入工程。
- 有 `nextCursor` 时保持来源、游戏和查询条件不变，加 `--cursor $Found.nextCursor` 翻页。已知网页链接可用 `Invoke-Mint sources resolve-url --game-id $Game --url $Url`。已有 Profile 内查找用 `Invoke-Mint mods list --profile-id $ProfileId --query $Query --page-size 100`。
- 昵称可能指原版机制，也可能指玩家作品。前者走 [drg-wiki](../../.agents/skills/drg-wiki/SKILL.md)，后者核对作者、同名汉化版、依赖和页面链接。**只要搜索，到此为止。** 不能自动添加第一项。

## 2. 准备下载配置（写入独立 MintCat 数据库）

下面演示下载指定 Mod 到独立配置。先核对搜索结果的 `remoteModId`。发现多个安装目录时按 `rootPath` 筛到唯一一条。没有自动发现时用 `& $MC games register --help` 核对安装根目录和 `variantId`，不是 Paks 目录。**实测副本用第 6 节指定目标，不要把下例发现的 Steam 常用目录当作隔离副本。**

```powershell
$RemoteId = Read-Host '粘贴已核准结果的 remoteModId'
$Hit = @($Found.items | Where-Object { $_.reference.remoteModId -ceq $RemoteId })
if ($Hit.Count -ne 1) { throw '请先确定唯一搜索结果' }
$Candidates = @((Invoke-Mint games discover --game-id $Game --include-steam true).result.items)
$Candidates | Format-List variantId,rootPath
if ($Candidates.Count -ne 1) { throw '请先核对实际游戏安装位置' }
$Install = $Candidates[0]
$RegisterKey = New-MintKey
$Registered = (Invoke-Mint games register --game-id $Game --root-path $Install.rootPath --variant-id $Install.variantId --idempotency-key $RegisterKey).result
$InstallId = $Registered.installation.installationId
$ProfileKey = New-MintKey
$Profile = (Invoke-Mint profiles create --game-id $Game --name 'ModkitLab' --active false --idempotency-key $ProfileKey).result
$ProfileId = $Profile.profileId
$Profile | Format-List profileId,active,revision,contentRevision
```

注册只记录安装位置，并非安装 Mod。已有专用配置不要重复注册/创建：`(Invoke-Mint games list --page-size 100).result.items` 查看游戏与 `installations`；`(Invoke-Mint profiles list --game-id $Game --page-size 100).result.items` 找配置，明确选择对应 `$InstallId`、`$Install.variantId`、`$ProfileId`。不能把显示名、远程 Mod ID 或其他数据目录的 ID 当作 Profile ID。

## 3. 添加、等待实际下载、导出原件

`mods add` 会往指定配置写入条目，通常还会启动单独的下载任务。此例不自动加入依赖；任务需要且来源、依赖关系明确时可把 `includeDependencies` 改为 `$true`。JSON 用 `--params-file -` 从标准输入传入，避免 Windows PowerShell 吞掉引号。

```powershell
$State = (Invoke-Mint profiles content-state --profile-id $ProfileId).result
if (!$State.writable -or $State.recoveryRequired) { throw '配置忙或需要恢复' }
$Add = @{
    profileId = $ProfileId
    expectedContentRevision = $State.contentRevision
    reference = $Hit[0].reference
    includeDependencies = $false
}
$AddKey = New-MintKey
$AddId = ($Add | ConvertTo-Json -Depth 12 -Compress | Invoke-Mint mods add --params-file - --idempotency-key $AddKey).result.jobId
$AddId
$Added = (Invoke-Mint jobs wait --job-id $AddId --wait-timeout 180).snapshot
if ($Added.state -ne 'succeeded' -or $Added.result.downloadErrorCode) { throw '添加或下载排队失败，请查看任务详情' }
$ModId = $Added.result.profileModId
$DownloadId = $Added.result.downloadJobId
if ($DownloadId) {
    $DownloadId
    $Download = (Invoke-Mint jobs wait --job-id $DownloadId --wait-timeout 600).snapshot
    if ($Download.state -ne 'succeeded') { throw '下载尚未成功' }
}
$Mod = (Invoke-Mint mods get --profile-id $ProfileId --profile-mod-id $ModId).result.summary
$Mod | Format-List displayName,enabled,appliedDisplayVersion,appliedArtifactDigest
if (!$Mod.appliedArtifactDigest) { throw '尚无可导出的已应用缓存' }
```

普通读取在 `.result`，`jobs wait` 最终状态在 `.snapshot`。父任务成功只代表已添加；子任务可能失败或要求授权。没有 `downloadJobId` 也可能是已有缓存，必须看实际绑定。下载不是订阅、启动游戏或部署文件。要得到独立文件，再执行：

```powershell
$ExportKey = New-MintKey
$Target = Join-Path $Work ($ExportKey + '.download')
$File = (Invoke-Mint mods export-artifact --profile-id $ProfileId --profile-mod-id $ModId --destination-path $Target --idempotency-key $ExportKey).result
$Hash = 'sha256:' + (Get-FileHash -LiteralPath $Target -Algorithm SHA256).Hash.ToLowerInvariant()
if ($Hash -ne $File.artifactDigest -or $Hash -ne $Mod.appliedArtifactDigest) { throw '导出文件或版本与预期不符' }
if ($File.detectedFormat -notin @('pak','zip')) { throw '保留原件，先核实实际格式' }
$Final = [IO.Path]::ChangeExtension($Target,$File.detectedFormat)
Move-Item -LiteralPath $Target -Destination $Final
$Final
$Hash
```

按 `detectedFormat` 保留 `.zip` 或 `.pak`，不能把 ZIP 直接改成 PAK。先检查 ZIP 目录和来源；只对有权处理的文件做只读分析，不运行未知程序，不把第三方原件放进 `Content`、发布包或模板。实际 PAK 可用 `./modkit.cmd catalog Init --pak $Final` 查入口，再按[资产分析](资产分析.md)核实。

## 4. 制作单个 PAK：`drg pak pack`

只需第 0 节和本模板 `dist/HelloMiner.pak`。示例在新目录对自有成品往返，不改原文件。`--workspace` 是已存在的绝对目录；`--input` 和 `--output` 必须是其中的相对路径，使用 `/`。输出不能已存在。这些是同步命令，不加 `--wait`。

```powershell
./modkit.cmd verify HelloMiner
if ($LASTEXITCODE) { throw '示例包未通过验证' }
$Round = (New-Item -ItemType Directory -Path (Join-Path $Work (New-MintKey))).FullName
Copy-Item -LiteralPath ./dist/HelloMiner.pak -Destination $Round
(Invoke-Mint drg pak info --workspace $Round --input HelloMiner.pak).result
(Invoke-Mint drg pak unpack --workspace $Round --input HelloMiner.pak --output stage).result
$Built = (Invoke-Mint drg pak pack --workspace $Round --input stage --output HelloAgain.pak --compression none).result
$Info = (Invoke-Mint drg pak info --workspace $Round --input HelloAgain.pak).result
$List = (Invoke-Mint drg pak list --workspace $Round --input HelloAgain.pak --hashes true).result
$Info
$List.items | Format-Table path,size,digest
$Expected = (Get-Content ./dist/HelloMiner.manifest.json -Raw -Encoding UTF8 | ConvertFrom-Json).files
if ($Info.version -ne 'V11' -or $Info.mountPoint -ne '../../../' -or $List.nextCursor -or $List.items.Count -ne 4) { throw '示例挂载、版本或文件数不符' }
foreach ($Entry in $List.items) {
    if ($Entry.digest -ne ('sha256:' + $Expected.($Entry.path))) { throw "条目不符：$($Entry.path)" }
}
Get-FileHash -LiteralPath (Join-Path $Round $Built.output) -Algorithm SHA256
```

自己的输入应是 `stage/FSD/Content/<ID>/...`，从 **stage** 打包，不从它上层或 `Content` 打。保留同名 `.uasset`、`.uexp` 及存在的 bulk 文件。只放发布白名单，不能放原版声明、日志和临时文件。四条是 HelloMiner 的预期值，不是通用规则；其他包按自己的清单逐页核对 `nextCursor`。**MintCat 直接封包不替你执行 Modkit 的手改保护、虚拟声明检查或生成 manifest**，日常开发优先 `./modkit.cmd build <ID>`。

## 5. 整合已启用的 Mod：`mods pack`（不安装）

使用第 2–3 节的专用配置。先核对启用列表和冲突，确认参与整合的 Mod 符合目标。需要加别的 Mod 时用同一 Profile、重新读取内容版本，逐个完成第 3 节。下面按普通 PAK/ZIP 输入演示；先处理特殊目录包、冲突、未验证缓存或缺失依赖。

```powershell
$Profiles = (Invoke-Mint profiles list --game-id $Game --page-size 100).result
$P = $Profiles.items | Where-Object { $_.profileId -eq $ProfileId }
if (!$P) { throw '找不到此 Profile，请检查分页和数据目录' }
$Enabled = (Invoke-Mint mods list --profile-id $ProfileId --enabled true --page-size 100).result
$Enabled.items | Format-Table displayName,appliedDisplayVersion,profileModId
if ($Enabled.nextCursor) { throw '先用 --cursor 核对剩余启用项' }
$Check = (Invoke-Mint mods check-conflicts --profile-id $ProfileId).result
if ($Check.conflicts.Count -or $Check.skippedProfileModIds.Count) { $Check; throw '存在冲突或未检查项' }
$Inputs = (Invoke-Mint install detect-inputs --profile-id $ProfileId).result.items
$Meta = @(foreach ($Item in $Inputs) {
    if (!$Item.verified -or $Item.format -notin @('pak','zip')) { throw '需补齐缓存或核对输入类型' }
    @{profileModId=$Item.profileModId; format=$Item.format; audioOnlyHint=$Item.audioOnlyHint}
})
if (!$Meta.Count -or $Meta.Count -ne $Enabled.items.Count) { throw '核对启用项与整合输入' }
$Scope = @{scope=@{kind='game';gameId=$Game};section='game'}
$Settings = ($Scope | ConvertTo-Json -Compress | Invoke-Mint settings get --params-file -).result
$State = (Invoke-Mint profiles content-state --profile-id $ProfileId).result
if (!$State.writable -or $State.contentRevision -ne $P.contentRevision) { throw '配置已变化，重新审阅' }
$Request = @{
    gameId=$Game; installationId=$InstallId; profileId=$ProfileId
    revision=$P.revision; contentRevision=$P.contentRevision
    options=@{variantId=$Install.variantId; settingsRevision=$Settings.revision; settings=$Settings.values; inputMetadata=$Meta}
}
```

核对输入后提交：

```powershell
$PackKey = New-MintKey
$PackId = ($Request | ConvertTo-Json -Depth 16 -Compress | Invoke-Mint mods pack --params-file - --idempotency-key $PackKey).result.jobId
$PackId
$Pack = (Invoke-Mint jobs wait --job-id $PackId --wait-timeout 600).snapshot
if ($Pack.state -ne 'succeeded') { throw '整合任务未成功' }
$Pack.result.outputs | Where-Object role -eq 'mod-pak' | Format-List role,targetRelativePath,artifact
```

`artifact.digest`、`size`、`verified` 是托管成品证据。`targetRelativePath` 是**计划部署的相对位置**，不是已在游戏目录生成文件。`mods export-artifact` 导出的是单个已缓存 Mod，不导出整合任务。只要整合产物就到这里；不给他人分发包含第三方内容的整合包。

## 6. 部署并启动隔离实例

用户要求进游戏实测时，直接执行与目标有关的步骤。已有隔离任务时沿用原 `$Data`、Profile 和任务 ID。以下命令名按 MintCat 1.0.0；参数和审批以本机 `--help` 和实际返回为准。

1. **核对副本。** `--data-dir` 只隔离 MintCat 数据，不能隔离游戏安装或存档。核实测试副本的真实根目录、可写文件与常用安装不共享、存档位置和云同步影响。用 `games list` 查已登记的 `rootPath`；未登记时按第 2 节的 `games register` 指定副本路径和匹配的 `variantId`，用专用 Profile。不要默认选第一个 Steam 目录。
2. **核对输入。** 自制包先 `./modkit.cmd verify <ID>`。未导入时用 `mods importLocal`，参数为 `--profile-id`、`--remote-game-key drg`、`--input-kind file`、`--expected-content-revision` 和本次写入的 `--idempotency-key`。此版本没有直接传文件路径的参数。如需人工选文件，提供原任务和确切的 PAK 路径。按第 5 节核对启用项、冲突、输入与版本；不要求先单独运行 `mods pack`。
3. **计划与执行。** 用 `install plan` 指定测试 `installationId`、`gameId`、`profileId`、当前 `revision`、`contentRevision` 和 `options`。核对写入目标和变更范围，满足工具审批条件后，用对应的 `--plan-id`、`--plan-hash`、`--approval-ref` 及新的幂等键执行 `install apply`。核实任务成功、`install receipts --installation-id $InstallId` 和落盘文件，不能仅凭计划判断部署成功。
4. **运行与回滚。** 通过能明确指向测试副本的启动方式启动或重启 DRG，核对实际进程路径和存档归属。若启动器重定向到常用安装，不在该实例继续测试。默认单机，按 [drg-test](../../.agents/skills/drg-test/SKILL.md) 进入指定场景，记录实测结果和日志。只操作本次实例，按安装回执回滚本次部署，保留原整合包和常用档。

## 出错时

- 记录请求参数、`--idempotency-key` 和 job ID。只有同一请求丢失回包才原样复用同一键；参数或版本变更应重新审阅并换新键。超时不代表取消，用 `Invoke-Mint jobs get --job-id $PackId` 或再次 `jobs wait` 跟踪原任务，按实际阶段换成 `$AddId` 或 `$DownloadId`。
- `awaiting-approval` / `ACTION_REQUIRED`：用原 `jobId` 查 `jobs watch`，据 `actionId` 查 `actions get`。只请用户处理工具要求的具体动作，说明目标、文件和风险；`--yes` 不能替代审批。完成后续查原任务。失败后先查 `mods get` 和 `profiles content-state`，不要反复添加。
- 游戏占用：核实进程路径及归属。工具拒绝登记或部署时只暂停受影响的操作，不强退其他会话。并行继续不冲突的分析、核包和日志排查；说明实际错误与恢复条件，不要求重新确认整项测试。
- 版本过期、配置繁忙、恢复中：停止写入，重新读取 Profile 的 `revision`、`contentRevision` 和设置的 `revision`，不要混用或手改数据库。守护进程连接异常先检查 `Invoke-Mint environment` 和 `Invoke-Mint doctor`。
