---
name: drg-stats
description: DRG 任务报表、结算统计、队员归属、原版累计字段、击杀伤害救援死亡与矿量口径、跨图保留或重复计数时使用。
---

# 先确定计量单位，再选数据源

先看 `./modkit.cmd events PlayerStatsComponent` 和 [HUD 与结算](../../../docs/tutorials/HUD与结算.md)。按每个指标写清「谁、哪一局、什么单位、何时入账、哪些情况排除、用什么对照」。要和原版卡片一致就读原字段，不从自定义明细倒推原生算法。逐事件证据查 [drg-events](../drg-events/SKILL.md)。

1. 原版逐人快照：`GameState.PlayerArray[] → FSDPlayerState.PlayerStatsComponent`。击杀、救援、死亡取 `TotalKills`、`TotalRevived`、`TotalDeaths`；`TotalMineralsMined` 保留浮点，最后才格式化。核对每端是否能读、最后更新点、何时冻结；不要再发 RPC 加一次。无有效样本不等于 0。
2. 明细另算。敌人死亡不必然是我的击杀；救援开始、取消、完成分开；倒地只记进入沿，死因候选失效记未知；入包量、搬运种类、交矿量分列。实际对敌伤害只计可归属的敌方 HP 损失，80 血受 1000 至多算 80，另测护盾、友伤、无主伤害和重入。按[索引](../../../docs/reference/游戏事件索引.md)核对反例。
3. 本局以 PlayerId 关联快照、明细、原生卡片。名称只展示，不能靠昵称或卡位匹配。按同一个键覆盖行、由当前行重算总和；新 Pawn 只重绑，断线重连另核身份。明确是否保留离队者、排除旁观者；换图只留值与场次，不留旧 World、Actor 和 Widget，下一局先重置。
4. 自定义全队统计在服务器裁决，按局和权威序号去重，迟加入补快照；客户端仅显示，不把本端回调之和当全队事实。走 [drg-net](../drg-net/SKILL.md)。结算结果就绪不等于窗口可见；本地宿主和控件生命周期看 [drg-ui](../drg-ui/SKILL.md)。
5. 用 [drg-test](../drg-test/SKILL.md) 建 `acceptance-plan`，固定一名可追踪的目标、真实事件和数值。测同名、换序、有效零、对象晚到、中止重进、迟加入；把 `lab-report` 场次、同包 SHA-256、目标、前后值和 `acceptance-report` 采集编号对应起来。零值和不应计数的用例另核，不能拿固定值冒充变化指标。SDK 人工广播、图像和核包都不能证明零售数据或联机一致性。
