---
name: drg-material
description: 分析 UE 材质、材质实例、父级、贴图通道、法线、粗糙度、自发光、透明或 Cook 灰材质时使用。
---

# 从实际槽位追到参数来源

新任务先按 [drg-requirements](../drg-requirements/SKILL.md) 提问并等待用户确认。用画面部位和光照场景辨认「发亮」指底色、反光还是自发光。

读[资产分析](../../../docs/reference/资产分析.md)、[编辑器分析](../../../docs/reference/编辑器分析.md)。先确认哪个网格、哪一个 Section/槽和哪个运行时组件在使用目标材质。不要从贴图文件名直接猜通道。

1. 游戏示例 `./modkit.cmd analyze /Game/Art/Environments/SpaceRig/Materials/MI_EmmisiveGreener_01`。看 `materials[].fields` 的 Parent、Scalar/Vector/Texture 参数和 BasePropertyOverrides；递归到父级，以参数名、Association、层索引比对，区分覆盖、继承和运行时 MID 写入。
2. 编辑器示例 `./modkit.cmd inspect /Engine/BasicShapes/BasicShapeMaterial`。追采样器、UV、通道、混合模式、着色模型和纹理；对输入贴图另跑 inspect。Cook 后不保证还原表达式图，缺失的连线和像素内容标明未知。
3. 分开核颜色 sRGB、数据遮罩线性、法线压缩和绿通道方向；确认是光滑度才反转粗糙度。一次只改一个量；透明材质、贴花和实体外壳分开做。保留实例覆盖前后表，别改全局母材质。
4. 检查 `Cook.log` 的材质编译/默认回退和缺失引用。用固定曝光、机位、暗洞与强光各一组观察；核移动、换装、冻结/解冻是否逐槽恢复。SDK 空声明无真实 Shader，不能作为渲染证据。
