---
name: drg-material
description: 分析 UE 材质、实例、贴图通道、法线、粗糙度、自发光、透明、Cook 灰材质，或对 Blender 源模型做 UV、接缝、变体与蒙皮体检时使用。
---

# 从实际槽位追到参数来源

用画面部位和光照场景辨认「发亮」指底色、反光还是自发光。

读[资产分析](../../../docs/reference/资产分析.md)、[编辑器分析](../../../docs/reference/编辑器分析.md)。先确认哪个网格、哪一个 Section/槽和哪个运行时组件在使用目标材质。不要从贴图文件名直接猜通道。

1. 游戏示例 `./modkit.cmd analyze /Game/Art/Environments/SpaceRig/Materials/MI_EmmisiveGreener_01`。看 `materials[].fields` 的 Parent、Scalar/Vector/Texture 参数和 BasePropertyOverrides；递归到父级，以参数名、Association、层索引比对，区分覆盖、继承和运行时 MID 写入。
2. 编辑器示例 `./modkit.cmd inspect /Engine/BasicShapes/BasicShapeMaterial`。追采样器、UV、通道、混合模式、着色模型和纹理；对输入贴图另跑 inspect。Cook 后不保证还原表达式图，缺失的连线和像素内容标明未知。
3. 分开核颜色 sRGB、数据遮罩线性、法线压缩和绿通道方向；确认是光滑度才反转粗糙度。一次只改一个量；透明材质、贴花和实体外壳分开做。保留实例覆盖前后表，别改全局母材质。
4. 检查 `Cook.log` 的材质编译/默认回退和缺失引用。用固定曝光、机位、暗洞与强光各一组观察；核移动、换装、冻结/解冻是否逐槽恢复。SDK 空声明无真实 Shader，不能作为渲染证据。

## 有自有 Blender 源文件时

先跑 `./modkit.cmd art-check ./Model.blend --mesh Body --texture ./Base.png --texture ./Alternate.png --limb Foot --out ./QC.json`，对象名、顶点组和两张底色图换成实际值。单一版本可省略图片，自动追各槽直连的底色。按[源资产体检](../../../docs/reference/资产分析.md#6-blender-源资产体检)分清独立部件和同拓扑变体；只有后者用 `--compare` 对照权重与形态键。不需要 OMP 或改动源文件。未安装 Blender、图片没读到、坐标变换不明时不报通过。

按 `mesh → findings → faces` 在原网格定位，分开报 `error`、`untested` 与 `review`。镜像、叠岛、双色分界可能有意；不要自动重排 UV 或合并原顶点。底面、肢体内侧、接缝两侧逐版看，取形态键极值和关节弯曲帧复核。图鉴卡片、结算图标与实物分别追素材和运行时绑定，检查裁边、透明度和切版后旧图残留，不能以模型通过替代 UI 验收。
