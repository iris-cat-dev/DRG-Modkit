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

## 7. 用 `lab-*` 编排单包实验

这些命令只管理 **本工程新建的副本**。从项目根目录运行；`ID` 是现有配方，实验 ID 用 1–40 位英数、下划线或非首位短横线，不复用旧 ID。一个实验对应一个独立目录、一个 MintCat 数据目录、一次零售进程。无游戏也可以跑下面第一段，不启动 MintCat/DRG：

```powershell
$R = 'Offline-' + [guid]::NewGuid().ToString('N')
./modkit.cmd lab-create HelloMiner $R
./modkit.cmd lab-report HelloMiner $R
./modkit.cmd lab-clean HelloMiner $R            # 只预览
./modkit.cmd lab-clean HelloMiner $R --apply    # 可逆移出
./modkit.cmd lab-restore HelloMiner $R --apply
# 反例：分别拒绝越界、空实验启动、释放未清理的副本
./modkit.cmd lab-create HelloMiner ../outside
./modkit.cmd lab-launch HelloMiner $R
./modkit.cmd lab-purge HelloMiner $R --apply
```

`lab-create` 固定配方副本；已有成品时先按 `verify` 核包，再固定输入 PAK 和发布记录。不指定 `--source` 时可只用配方，`deployed`、`launched` 均为假。要实机测试，先确认授权和环境隔离，再创建**另一个**实验：

```powershell
$MC = (Resolve-Path -LiteralPath (Read-Host '发行目录下的 mintcat.exe')).Path
$SourceRoot = Read-Host '干净 Steam DRG 安装根（不是 Paks）'
$Version = Read-Host '已核实的游戏版本'
$R = 'Solo-' + [guid]::NewGuid().ToString('N')
$Dir = Join-Path $PWD "Saved/Modkit/Lab/HelloMiner/$R"
$Data = Join-Path $Dir 'MintCat'
./modkit.cmd verify HelloMiner
./modkit.cmd lab-create HelloMiner $R --source $SourceRoot --game-version $Version
./modkit.cmd lab-deploy HelloMiner $R --mintcat $MC --variant steam
```

只支持 Windows Steam Win64 的标准布局。只读源里的 `FSD`、`Engine` 和存在的 `FSD.exe`，不复制 `Saved`，不创建链接，不复用玩家安装；拒绝额外 PAK、已知加载器、重解析点或共享硬链接。需要足够空间和配套的 MintCat 1.0.0 发行目录。不要让其他软件在实验目录写入或同步。版本是操作者核对的值，另记实际程序 SHA-256。只测本地一个已核验的 PAK；不自动添加依赖，不提交在线下载，不接管原来的部署。

### 仅由人执行的两道交互

`lab-deploy` 把原请求、幂等键、任务 ID 和已返回的计划记在本机 `Saved/Modkit/LabIndex/HelloMiner/<实验 ID>.json`。遇到工具要求选择或批准会**非零退出**，不是部署完成。按终端输出的 `data-dir`、`jobId`、`actionId` 核对，超时后用同样命令续查原任务，不重复添加。下面是本机 1.0.0 的人工操作示例，不能交给代理自动确认。先读原动作：

```powershell
$ActionId = Read-Host '本次终端显示的 actionId'
$Action = (& $MC --data-dir $Data --json actions get --action-id $ActionId | ConvertFrom-Json).result
$Action | Format-List *
```

1. `select-file`：核对原 `mods.importLocal` 任务，只选择 `$Dir/Input/HelloMiner.pak`，核对其 SHA-256 等于本次 `Report.json` 的 `pak_sha256`。不要选择 `dist` 下可能被下一次构建替换的包。`mods importLocal` 本身不接收路径；在对应 UI 选择，或人工使用下面的 `selectedPath` 响应。完成后原样重跑 `lab-deploy`。
2. `install-approval`：用新返回的 `actionId` **重新读取** `$Action`。逐项核对本次副本、计划 ID、计划哈希、配置、文件目标、原生代码风险与权限，拒绝不需要的内容。仅当人已决定批准，才在对应 UI 或下方明确回应；已在 UI 完成的动作不要再提交。

```powershell
if ($Action.state -ne 'pending' -or $Action.actionId -cne $ActionId) { throw '动作不可用' }
switch ($Action.kind) {
    'select-file' { $Response = @{selectedPath=(Resolve-Path "$Dir/Input/HelloMiner.pak").Path} }
    'install-approval' { $Response = @{approved=$true} }
    default { throw '不是本流程的动作' }
}
$Response
if ((Read-Host '核对无误且本人同意后，手工输入完整 actionId') -cne $ActionId) { throw '未批准' }
$Key = [guid]::NewGuid().ToString('N')
@{actionId=$ActionId;expectedRevision=$Action.revision;response=$Response} |
    ConvertTo-Json -Compress | & $MC --data-dir $Data --json actions approve --params-file - --idempotency-key $Key --yes
```

仅在第二道审批通过后运行：

```powershell
./modkit.cmd lab-deploy HelloMiner $R --mintcat $MC --approval-ref $ActionId
./modkit.cmd lab-report HelloMiner $R
```

程序只对 `actions get` 已显示 `approved`、绑定本次计划且显式传入的引用调用 `install apply`，不调用 `actions approve`。按 `games list`、Profile 身份与内容版本、启用项、冲突、输入 SHA、设置和计划核对；计划仅允许在副本 Paks 或 Win64 下新增文件。核对 apply 成功、活动回执、安装目标、Profile、计划全部文件的实际 SHA-256 后才记为部署成功。CLI 版本不匹配、授权过期或安装处于恢复状态时，先查看原任务，不手工改登记或数据库。

### 启动与记录

确认测试账号、存档与云同步已和玩家环境隔离。前台命令直接启动该副本的 `FSD-Win64-Shipping.exe`，检查程序路径和创建时间，使用私有 `-UserDir`、`-abslog`、窗口模式；默认单机 `-nosteam`。这些参数不是系统级沙箱；如该版本强制跳转 Steam、另开进程或忽略存档重定向，停止该实测，不去接管其他 PID。联机仅在独立测试账号、云同步隔离且用户要求时，用不同实验 ID 分别追加 `--role host --session Team01 --isolated-account` 和 `--role client --session Team01 --isolated-account`，实际私有组队、场景和网络角色仍须取证。

```powershell
./modkit.cmd lab-launch HelloMiner $R
# 另开终端，设同一个 $R，执行后切到本次游戏窗口，可重复采集
./modkit.cmd lab-capture HelloMiner $R --delay 5
./modkit.cmd lab-capture HelloMiner $R --logs-only
# 从游戏内退出，等待原终端记录退出码，再生成报告
./modkit.cmd lab-report HelloMiner $R
```

窗口截图仅用 `PrintWindow` 取匹配前台进程的客户区，不截桌面；独占全屏、黑屏或硬件加速不兼容时改窗口模式，人工复核画面。日志、转储和存档只读本次新建 `User` 与 `Game/FSD/Saved` 下新写的 `.log`、`Crashes`、`.dmp/.mdmp/.wer` 和 `SaveGames` 的 `.sav`。退出自动收集，可用 `--logs-only` 补采迟到的崩溃文件。不要强关等候退出的终端；缺失进程退出记录不会被当作正常退出。默认启动和截图不发送输入；仅显式指定的场景可向绑定的游戏窗口投递按键。实验不会接管其他实例。

`Saved/Modkit/Lab/<ID>/<实验 ID>/Report.json` 包含 `pak_sha256`、版本、部署回执、`deployed_files`、角色和场次、进程身份、开始和退出时间、退出码、`evidence`（类型、原位置、相对取证路径、SHA-256、源修改纳秒与 UTC 采集时间）。`lab-report` 复查本地原始记录与文件；`commands.lab.verified_report(ID, run_id)` 还要求已生成报告与登记相符。`deployed`/`launched` 表示历史事实，不是当前在运行或业务通过；空现场、无截图或无日志均不能据此判定通过。记录是本地校验，不是防恶意篡改的签名。目录可能含隐私、存档和第三方内容，不纳入发布包。

### 场景录像与视觉回归

**正式路径**沿用上面的 `lab-create` 和 MintCat 部署、人工授权与审计。任何 Mod 都可在窗口模式用 JSON 配置步骤。把下面的内容保存到自有工程 `Scene.json`。视频需要 PATH 内支持 libx264 的 ffmpeg，也可显式加 `--ffmpeg 路径`，不录时设 `"video":false`。只录游戏图像，不采集桌面或系统音频。

```json
{
  "video": {"fps": 15, "crf": 20},
  "steps": [
    {"equip": 3}, {"wait": 1}, {"shot": "Idle"},
    {"key": "R", "hold": 0.15}, {"wait": 0.6}, {"shot": "Inspect"},
    {"equip": 1}, {"wait": 1}, {"shot": "Restored"}
  ]
}
```

```powershell
./modkit.cmd lab-scene-check Scene.json
# 已经 lab-launch，且玩家已在目标场景：另开终端执行
./modkit.cmd lab-play MyLook Run01 --scenario Scene.json --delay 5
# 或在一次全新、已部署的场次启动时直接执行，二选一
./modkit.cmd lab-launch MyLook Run02 --scenario Scene.json --delay 15 --focus
```

`--delay` 是开场前的秒数；`--focus` 仅在开场尝试激活一次已核实的本次游戏。窗口身份以进程映像、PID、创建时间及 HWND 共同绑定；失焦中止，已按下的键只向原窗口释放。支持 `down`/`up` 配对、`key`、`equip`（1–9 默认数字键）、`fire`（左键按住秒数）、`click`（客户区归一化 `[x,y]`，每轴在 `[0,1)`）、`wait` 秒和命名 `shot`。窗口消息不保证被所有原生输入模式接受，须用截图、状态或业务读数确认动作。

第一次保留截图，人工确认后将基线复制到场景文件旁。把截图步骤改成 `{"shot":"Inspect","baseline":"Approved.png","roi":[450,100,370,100],"tolerance":8,"max_ratio":0.01}`。只接收与截图同尺寸的非交错 RGB/RGBA 8 位 PNG；不缩放。`roi` 是客户区像素 `[左,上,宽,高]`，省略时比全图。任一 RGB 通道绝对误差大于 `tolerance` 即算超差，超差比例大于 `max_ratio` 判失败，默认均为 0。闪烁灯、计时和粒子要分区判断。离线复查用 `./modkit.cmd lab-compare Approved.png Actual.png --out NewDiff --roi 450 100 370 100`，输出新目录下的 `Comparison.json` 和 `Diff.png`。

**单机诊断**是从全新 `lab-create` 副本分出的另一条路径，不在玩家安装或正式部署上加 UE4SS。用可信本地发行目录（含 `dwmapi.dll`、`ue4ss/UE4SS.dll`），只安装本工具的观察器，实验根路径需 ASCII。诊断不申请或替代 MintCat 授权，不支持联机，也不计作 L4–L6。

```powershell
# 在刚建好且尚未部署的副本执行，示例场景路径相对公共 SDK
./modkit.cmd lab-diagnostic MyLook Motion01 --ue4ss D:/Tools/UE4SS
./modkit.cmd lab-launch MyLook Motion01 --scenario Examples/MotionScene.json --delay 15
./modkit.cmd lab-report MyLook Motion01
```

- [WindowScene](../../Examples/WindowScene.json)：等启动地图，录窗口、取两帧并正常退场。用于检验采集管线，不判 Mod 功能。窗口模式可用 `--focus`。
- [MotionScene](../../Examples/MotionScene.json)：在零售启动地图把本包 `A_Motion` 播到当版侦察兵网格，记录 640×640 离屏画面、播放位置和手腕坐标。不发按键、不切图，只支持 `wait`、`shot`、末尾 `probe: quit`；不代表游戏内按键、槽位、装备或联网已验证。
- [PresentationScene](../../Examples/PresentationScene.json)：用于已能正常进入任务的诊断实例。`await` 等 `state` 包含指定文本，`assert` 单次判断，`probe` 支持 `state`、`init`（在对应地图加载当前入口）、`first_person`、`third_person`、`front_camera` 和末步 `quit`。示例要求侦察兵和 3 号位钩枪，别的装备要改槽位和断言。若 `-nosteam` 停在 Steam 等待页，不要强制跳图、修改登录或接管常用实例。

每次写入 `Evidence/Scene-<ID>/`：场景快照、`Scene.json`、截图、实际采样时间与可选 `Video.mp4`、基线和差异图。`fps` 是采集目标，实际帧率以报告为准。运行中是 `pending_exit`；退出后用 `lab-report` 看 `scenes`：无基线为 `recorded`，所有基线合格为 `matched`，未完成、差异越界、异常退出或检测到崩溃为 `failed`。场景结果不写成业务验收结论。失败后若游戏仍在运行，从本次窗口退出，保留报告。

### `preview`：启动地图离屏预览

用于检查单个 SkeletalMesh 与 AnimSequence 在**本机零售引擎**中的画面、曲线权重与骨骼位置。它不进任务，不测正式挂载、输入或玩法。先构建并 `verify` 待测 ID，确认测试账号、存档、云同步隔离。`$Clean` 是干净的 Steam 安装根，`$Version` 是核实过的实际版本，`$Loader` 是可信 UE4SS 目录，`$FF` 是本机 ffmpeg 可执行文件。示例路径相对 SDK；轻量工程可把 JSON 复制到业务目录后修改。

```powershell
$Scene = 'Examples/PreviewScene.json'
./modkit.cmd lab-scene-check $Scene --ffmpeg $FF
./modkit.cmd preview MyLook --scene $Scene --run-id Lens01 --source $Clean --game-version $Version --ue4ss $Loader --ffmpeg $FF
```

第一条只预检配置与编码器，不证明资源存在。第二条用新场次依次执行副本创建、单包诊断部署、单机启动、录制、正常退出与报告审计，不接管正在运行的游戏。沿用 `lab-*` 的独立 User、进程身份和证据指纹检查，配置绑定本次观察器，不能把正式场次改成预览或中途换脚本。`--delay` 默认 18 秒，仅留给游戏初始化，非首帧等待。失败后若游戏仍在运行，只从本次窗口退出；按下节用相同 ID 清理。

诊断观察器与采集命令必须同版。每次只交给观察器一条 `SceneProbe.request`，回复及渲染帧按该请求的 UUID 单独生成，不共享会被覆盖的回复文件。Windows 遇到删除冲突时只对仍属于该请求的文件、在原截止时间内短暂重试；若文件已换、链接检查失败或超过期限，保留失败记录，不能删锁或关闭归属检查。更新 SDK 后请新建场次，不替换已登记的脚本。

以 [PreviewScene.json](../../Examples/PreviewScene.json) 为起点。示例读原版资源；要核对自有 PAK，**改成自己实际 Cook 的包长名**，同路径覆盖时另做不带覆盖的对照。只接受可信的 `/Game/`、`/Engine/` 包长名，段名限英数字、下划线和短横线；不填 `.对象`、`_C`、文件扩展、脚本、类名或协议路径。观察器在 `LVL_StartingScreen` 核对对象、类型、同一骨架、槽号和实际替换结果。

- `mesh`、`animation` 必填。`rotation` 为网格绕 Z 旋转（默认 −90°）。`materials` 形如 `[{"slot":0,"material":"/Game/MyLook/MI_Paint"}]`，槽从 0 开始，省略则保留原材质。`curves` 填要观测的实际动画曲线名，如 `["Blink"]`；`bones` 填骨名，不填默认不取。读数为 AnimInstance 曲线和骨骼世界坐标（厘米，舞台原点 Z=10000），不是顶点蒙皮权重。不存在、非活动或无法查询的曲线不能当作 0。
- `views` 每项一个唯一 `name` 与 `mode`。`yaw` 0/90/180 分别为正、侧、背面，`pitch:-90` 从下向上拍；正面取决于网格朝向。`distance` 为相机距离（默认 200 cm），`height` 为相对舞台的瞄准高度（30 cm），`fov` 默认 32°。`intensity` 调整五盏固定比例点光源的主灯强度（10500）。可选顶级 `background:[45,60,80]` 只为拼图和视频后期换底：逐帧从左上角按精确 RGB 四连通填充（视频用 [FFmpeg floodfill](https://ffmpeg.org/ffmpeg-filters.html#floodfill)），非抠像；主体勿贴角，原始 PNG 不变。
- `mode:"sample"` 按 `times:[0,0.125,0.25]` 的**序列秒数**递增定点，暂停并等待下一次引擎更新后取图，核对实际位置；不设 `rate`。`mode:"once"` 原速播至尾帧，慢放可给 `rate:0.5`，不等回绕。`mode:"loop"` 从首帧实录到观察到末端返回开头；按 `GetPosition` 和 `SequenceLength` 判圈，不按墙钟或固定几秒裁切。实时默认 `rate:1`，另乘资产 `RateScale`，限正向、每圈不超过 600 秒。位置停滞、跳跃超过单圈 1/4 或超出采样容差均失败；过短动作可改用定点检查。
- `video:{"fps":15,"crf":18}` 目标帧率与编码质量；`false` 跳过录像和 ffmpeg，仍取 PNG 和拼图。`Evidence/Scene-*/Scenario.json` 保存配置，`Scene.json` 的 `views[].frames` 逐帧列实际秒数、权重、骨骼、采集时间和图片名，`weights` 列采样数、最小/最大/均值、首次峰值位置、非零帧数、`active_intervals`（绝对值大于 0.0001 的连续区间数）。`neutral_ratio` 是该视角全部观测曲线同时不超过该阈值的**帧占比**，未观测为 `null`，不是持续时长占比。`anomalies` 提示全零或超出 0–1 的曲线，需按资产设计复核。
- `Frame-*.png` 为原始 640×640 帧，`Sheet.png` 按视角逐行均匀选至多 8 帧，`sheet` 对应来源。`Frames.txt` 给出 `Video.mp4` 拼接顺序与时长（实录据位置差和实际倍率，定点按目标 fps 展示），不录声音。缺图、序号错配、读数缺失、编码帧数不符或异常退出不能算完成。即使 `recorded` 也只代表取证，不是视觉合格，更不是 L4–L6。

### 退出后的回滚与释放空间

```powershell
./modkit.cmd lab-clean HelloMiner $R
./modkit.cmd lab-clean HelloMiner $R --apply
./modkit.cmd lab-restore HelloMiner $R         # 预览；需要还原时加 --apply，不要再 purge
./modkit.cmd lab-purge HelloMiner $R           # 另一选择：只预览永久释放的文件、字节数
# 仅确认完全不再需要这个游戏副本时：
./modkit.cmd lab-purge HelloMiner $R --apply
```

`clean` 把已登记的输入、原版副本文件与本次安装文件移至同一实验 `Retired/`，保留未知文件、目录、用户数据、证据和 MintCat 数据，不递归删目录或更改原安装；不是对玩家安装执行卸载，也不直接释放空间。`restore` 只移回同一实验，目标已占用则拒绝；不能在旧实验重开第二场。`purge --apply` 仅在已 `clean` 后，永久删除移出区中创建时登记且仍未变更的原版文件；保留启动程序、输入、部署文件、回执和取证，**开始释放后不可 restore**。均先全量检查归属、路径、链接、文件标识和 SHA，执行前逐项再检查；中断后以同一子命令 `--apply` 续做。状态损坏、文件变化、进程退出未记录或安装未决时不要强删目录，保留原始资料核对。
