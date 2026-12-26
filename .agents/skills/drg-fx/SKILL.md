---
name: drg-fx
description: 分析 DRG 粒子、Cascade、Niagara、贴花、弹道拖尾、预警与命中特效、残留或多人重复播放时使用。
---

# 从发射器查到触发和回收

新任务先按 [drg-requirements](../drg-requirements/SKILL.md) 提问并等待用户确认。用颜色、位置、出现时机或截图辨认效果；问清只改表现还是连伤害判定也改。

先读[资产分析](../../../docs/reference/资产分析.md)。确认对象是 `ParticleSystem`、`NiagaraSystem`、材质驱动的贴花还是 UMG；不能在 `UParticleSystem` 字段填 Niagara 路径。

1. 游戏样本 `./modkit.cmd analyze /Game/Art/Enemies/Barnacle/P_Barnacle_Slobber1`。从 `effects` 的系统→Emitter→LOD→Required/Spawn/TypeData/Modules 追到材质、分布和 GPU 类型。另查模块引用的材质及贴图。对 Niagara 只记录实际解析出的发射器和参数，不能从运行时缓存臆造源图。
2. 编辑器用 `inspect` 看发射器和模块、`refs` 看引用；结合触发蓝图确认 Socket、局部/世界坐标、持续、循环、自动销毁与复用方式。迁入授权自制特效时连父材质、网格、曲线、子发射器一起迁，修重定向后重开复查。
3. 按预警→离手→飞行→首次接触→持续→退出列状态表。每端用阶段和施法序号去重。命中停尾迹；地面环沿法线放置；持续伤害由房主按时重查范围与遮挡，不由粒子存活时间决定。
4. 在暗洞、近镜、侧面、斜坡、墙后验证；连续激活、打断、死亡和迟加入后统计活动组件数。记录峰值、退出后残留和两端播放次数，不能只用单张截图验证生命周期。
