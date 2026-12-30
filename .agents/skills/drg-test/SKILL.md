---
name: drg-test
description: 编写、运行与排查 DRG 自动化测试、验证 UE 蓝图运行、回归 Cook/PAK、执行隔离实机和双端验收或提供发布证据时使用。
---

# 用最小可观察结果判定通过

按用户指定的场景和指标验证，优先跑能决定结果的最短路径。要求实机就实际进入目标场景，不停在交付测试包和操作步骤。只有对定位问题有用时才扩展对照组。

区分生成器、真实蓝图执行、Cook 后的包和零售游戏。模板回归参考[自动化测试手册](../../../docs/reference/自动化测试.md)与 `Tools/tests/regression.py`，按场景查 `entry.py`、`assets.py`、`virtual.py`、`hub.py`。业务实测无需先跑整套模板回归。

先 `acceptance-plan ID --scenario 场景 --metric 指标 --event 业务事件`，再构建和取证。需要检查退场时运行 `lifecycle-check ID` 和 `lifecycle-check ID --pak dist/ID.pak`，静态无发现不等于换图正常。`lab-create` 建本次隔离环境，`lab-deploy`、`lab-launch`、`lab-capture` 和 `lab-report` 记录同一场次；通过 `acceptance-collect ID --solo 场次`、`acceptance-report ID 采集编号` 复验。区分 L1–L3 的静态、SDK、成品与 L4–L6 的单机、重进、联机，报出未通过的具体级别。清理先预览，不删除未登记文件。

1. 模板变更先 `./modkit.cmd doctor`，若改 C++ 先 `./modkit.cmd compile`。关编辑器后 `./modkit.cmd test`。在终端指向的 `Results.json` 核对 passed、每步退出码及预期拒绝，失败查同目录第一条相关 UE 错误。不要改断言去迎合回归。
2. 业务 Mod 在隔离副本中生成、单独进程加载、触发真实事件、复查对象状态、退出清理，记录输入与种子。`./modkit.cmd run 名称 -nullrhi` 调用自有验证 Commandlet，`-Verify` 是业务参数，不是所有命令通用。用明确非零退出码报告错误。需要像素或 GPU 的检查不得带 `-nullrhi`。
3. 给相关边界配反例。例：立即加入/控制器晚到；剩余 80 血受 1000 伤害只记 80；冷却时二次按键；手改资产不被生成器覆盖；虚拟声明不能发包。自动回归在临时工程执行，保留已有成品和常用存档。

**manual 的 L2**：审阅业务代码，给自有 Commandlet 标记 `UCLASS(meta=(DRGVerification="true"))`，仅在 `-Verify` 重载执行、用 `DRGVerification::Write` 记录具体断言；清单声明 `verification`，先 `acceptance-verify ID --commandlet 名称`，再 `acceptance-collect ID`。采集不执行清单命令，`--sdk` 只跑内置验证器。检查当前源包、清单、验证器指纹与本次正常退出记录；旧日志、裸 `run` 或单独一份 JSON 不能证明通过。见[手改工程 SDK 验证](../../../docs/reference/自动化测试.md#manual-接入-sdk-验证)。

**GPU 预览与退场**：另跑 `-AllowCommandletRendering`，去掉 `-nullrhi`。优先用 `DRGChecks::Render`；用 `FWidgetRenderer` 时读回像素和销毁资源前执行 `FlushRenderingCommands()`，完成渲染器清理再拆世界。截图落盘或日志已打印 OK 后也可能在退场崩溃；等进程结束，看最终退出码和错误日志，非零不算通过。

联机基础验证用 `./modkit.cmd build PeerProbe`、`./modkit.cmd peer-test PeerProbe`。用两个 UE 游戏进程跑本机回环和迟加入，证据在 `Saved/Modkit/PeerProbe/PeerTests/`，不代表零售或业务 RPC 通过。实机同局双方有新探针槽时，用 `./modkit.cmd peer-check PeerProbe 房主文件 客机文件` 对照网络角色、场次和三个匹配样本。不要用两份彼此匹配的旧记录代替本局。见[双端复制验证](../../../docs/reference/自动化测试.md#双端复制验证)和 `Tools/tests/peer.py`、`probes.py`。

## 启动地图动画诊断（非 L4）

复制 [PreviewScene.json](../../../Examples/PreviewScene.json)，改成目标 SkeletalMesh、AnimSequence、材质槽、曲线与骨骼。`lab-scene-check 场景.json` 只预检输入；`preview ID --scene 场景.json --run-id 新场次 --source 干净游戏根 --game-version 实际版本 --ue4ss 可信发行目录 --ffmpeg 编码器` 用已验证成品新建隔离副本并离屏采集，不进任务、不改登录或常用安装。用法与回滚见 [MintCat 手册](../../../docs/reference/MintCat-CLI.md#preview启动地图离屏预览)。

先以 `rate:1` 看原速。`loop` 必须实测播放位置走到尾部再回绕，不能按视频时长猜圈数；短动作选 `once`，慢放另给 `rate:0.5`，定点用 `sample` 和 `times`。正、侧、背、底看 `Sheet.png`，异常复查原帧和 `Scene.json` 中的实际位置、曲线活跃区间、中性帧占比、骨坐标和异常项；合成背景不作原图证据。缺帧、缺读数、崩溃或未完成的场次不得判通过，`recorded` 也不说明正式部署和业务事件成立。

## 零售实测

- 用户要求实机测试即包含必要的隔离部署、启动和重启。已有可用环境就复用。用 [drg-mintcat](../drg-mintcat/SKILL.md) 核对安装目标、包指纹、存档及进程归属；默认单机，只操作本次测试实例。需要联机时再按范围做私有房主/客机、迟加入等对照。
- 记录游戏版本、安装组合、实际触发事件和前后数据。界面看截图，声音看录音或计数，伤害看权威 HP。测换图崩溃时关联同一局的操作、日志、崩溃转储及下一局状态；没有目标读数就不能判定取数后的稳定性。
- 测完按约定回滚。无法进目标场景时，说明卡在哪一步、还缺什么、哪项未测；继续独立排查，不把 SDK 或模拟值当作实测。
