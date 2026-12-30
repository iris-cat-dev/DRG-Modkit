---
name: drg-mesh
description: 分析 DRG StaticMesh、SkeletalMesh、骨架、LOD、材质槽、挂点、动画兼容、比例或命中体偏移时使用。
---

# 分清渲染网格、骨架与查询体

通过视角、动作和部位区分手持、队友视角、终端预览和碰撞范围。

读[资产分析](../../../docs/reference/资产分析.md)和[编辑器分析](../../../docs/reference/编辑器分析.md)。模型归属武器或敌人时再查对应专题。不要从资产名前缀猜类型。

自有静态 FBX / OBJ 可用 `./modkit.cmd new-media MyModel --model 路径.fbx`、`build MyModel` 和 `inspect /Game/MyModel/SM_Model`。导入器合并静态网格，不导入材质、贴图、骨架或动画。替换原版同类字段见[导入与硬引用替换](../../../docs/guides/打包.md#导入音效与静态模型)，第一/第三人称和动画用的同名部件分别核实。

1. 游戏样本 `./modkit.cmd analyze /Game/WeaponsNTools/AssaultRifle/SK_AssaultRifle_B`。从 `models` 提取 Skeleton、LODInfo、PhysicsAsset、材质依赖，沿路径分析骨架和材质。导入顺序不是材质槽顺序，LODInfo 不一定代表实际驻留 LOD。Cooked Extras 中未解码的顶点/绑定矩阵不报假数。
2. 编辑器样本 `./modkit.cmd inspect /Engine/BasicShapes/Cube`；换实际资产，从 `mesh` 读取包围盒、LOD 顶点和三角面、槽名到材质路径、插槽、骨名及父级。extent 是半尺寸，厘米换算一次。记录同一视角与变换的数值对照。
3. 动画兼容逐项比根骨、层级、参考姿势、权重、缩放轨和 Socket，不只看骨名。检查握持、离手、换弹、移动和死亡极值帧；区分本人和队友使用的组件。武器注意继承的弹匣/显示屏，敌人检查隐藏网格是否仍截弹。
4. 输出有证据的槽位表、骨架/动画依赖、几何数据及缺失项。需要真实几何、LOD 或动作时要求可编辑源数据；虚拟声明不能充当美术素材。用 `refs` 和 `drg-pack` 核对所有私有依赖。

## 给自有动画添加表情

先核对可编辑 AnimSequence、SkeletalMesh 共用同一 Skeleton；每个目标 Morph 在 LOD0 有实际顶点变化，参与的母材质已启用 `Used with Morph Targets`。按[表情配方](../../../docs/reference/编辑器分析.md#给已有动作添加-morph-表情)使用 `expressions ID --config 路径.json`，目标必须是新包，时间按序列本地秒数，不按 `RateScale` 换算。只有确认可修改该自有骨架才加 `--update-skeleton`；保留原件备份，不改通用母材质或原动作。

重复检查用 `--verify-only`。看本次 `Report.json` 的 `compressed` 和 `meshWeight` 是否一起起落、首尾是否归零、`neutral` 是否符合本动作的要求（仅统计配置的 Morph）。不要用 `GetMorphTarget()` 的组件覆盖值代替最终参与变形的权重。SDK 重载不是像素、Cook、切换 LOD 或实机验收。
