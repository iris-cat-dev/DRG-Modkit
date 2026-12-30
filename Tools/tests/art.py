"""Pure checks on every SDK; additionally exercise Blender with generated local data when available."""
from pathlib import Path
import subprocess
import sys
import tempfile


def fixture(folder):
    import bpy
    if not bpy.app.background or any(folder.iterdir()):
        raise ValueError('仅允许后台 Blender 写入空白测试目录')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for name, color in [('Base', (.7, .2, .1, 1)), ('Alternate', (.1, .4, .7, 1))]:
        image = bpy.data.images.new(name, width=32, height=32, alpha=True)
        image.pixels.foreach_set(color * 1024)
        image.filepath_raw = str(folder / (name + '.png'))
        image.file_format = 'PNG'
        image.save()
    bpy.ops.object.armature_add()
    rig = bpy.context.object
    rig.data.bones[0].name = 'Joint'
    points = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    for name in ('Clean', 'Broken'):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(points, [], [(0, 1, 2), (0, 2, 3)])
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        layer = mesh.uv_layers.new(name='Atlas')
        for loop in mesh.loops:
            x, y, _ = points[loop.vertex_index]
            uv = (.1 + x * .8, .1 + y * .8)
            if name == 'Broken':
                uv = uv[::-1] if loop.index < 3 else (0, 0)
            if hasattr(layer, 'uv'):
                layer.uv[loop.index].vector = uv
            else:
                layer.data[loop.index].uv = uv
        obj.modifiers.new('Skin', 'ARMATURE').object = rig
        group = obj.vertex_groups.new(name='Joint')
        group.add([0, 1, 2, 3] if name == 'Clean' else [0, 1, 2], 1 if name == 'Clean' else .25, 'REPLACE')
        obj.shape_key_add(name='Basis')
        obj.shape_key_add(name='Bend', from_mix=False).data[1].co.z += .05 if name == 'Clean' else .25
        if name == 'Clean':
            material = bpy.data.materials.new('Direct')
            if not material.node_tree:
                material.use_nodes = True
            nodes = material.node_tree.nodes
            shader = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
            texture = nodes.new('ShaderNodeTexImage')
            texture.image = bpy.data.images.load(str(folder / 'Base.png'), check_existing=False)
            material.node_tree.links.new(texture.outputs['Color'], shader.inputs['Base Color'])
            mesh.materials.append(material)
    # If the inspector enables automatic text execution it will no longer find the expected object.
    script = bpy.data.texts.new('Guard.py')
    script.write("import bpy\nbpy.data.objects['Clean'].name = 'AutoRan'\n")
    script.use_module = True
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'Probe.blend'))


def geometry():
    from analysis.art import Findings, Image, Triangle, check_overlap, overlaps, status, surface
    from tests import require
    a = ((0, 0), (1, 0), (0, 1))
    b = ((1, 1), (0, 1), (1, 0))
    c = ((.1, .1), (.3, .1), (.1, .3))
    require(not overlaps(a, b) and overlaps(a, c) and overlaps(a, a[::-1]), '共享边、包含或镜像堆叠判定错误')
    require(overlaps(((0, .4), (1, .4), (.5, .55)), ((.4, 0), (.4, 1), (.55, .5))), '仅边交叉的重叠漏检')
    log = Findings()
    check_overlap([Triangle(i, (0, 1, 2), uv, 0) for i, uv in enumerate([a, a[::-1], c])], log)
    require(log.report()['uvMirrorStack']['faces'] == [0, 1] and log.report()['uvOverlap']['faces'] == [0, 2]
            and status([dict(findings=log.report())]) == 'review', '镜像与局部重叠不可当作确定错误或通过')
    points = [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)]
    triangles = [Triangle(2, (0, 1, 2), ((.1, .1), (.4, .1), (.4, .4)), 0),
                 Triangle(3, (0, 2, 3), ((.6, .6), (.9, .9), (.6, .9)), 0)]
    base = Image('Base', 32, 32, ([.8, .2, .1, 1] * 16 + [.1, .2, .8, 1] * 16) * 32)
    alt = Image('Alt', 32, 32, [0, 0, 0, 0] * 1024)
    log = Findings()
    stats = surface(points, triangles, {0: [base, alt]}, {'Tip': {3}}, 1, log)
    rows = log.report()
    require(stats['islands'] == 2 and stats['seams'] == 1 and stats['sampledSeamPairs'] == 2
            and rows['seamColor']['examples'][0]['edge'] == (0, 2) and rows['seamColor']['count'] == 1,
            '接缝两侧采样或替代图检查错误')
    require(stats['regions']['bottom'] == [2, 3] and stats['regions']['group:Tip'] == [3]
            and rows['variantAlpha']['faces'] == [2, 3] and rows['blindSolid']['faces'] == [2, 3], '盲区或透明度漏查')
    log = Findings()
    uv = [((0, 0), (.5, 0), (.5, .01)), ((0, 0), (0, 0), (0, 0)), a[::-1]]
    surface(points, [Triangle(i, (0, 1, 2), t, 0) for i, t in enumerate(uv)], {0: [base]}, {}, 1, log)
    rows = log.report()
    require(rows['stretch']['faces'] == [0] and rows['microIsland']['faces'] == [0]
            and rows['degenerateUV']['faces'] == [1] and rows['flippedUV']['faces'] == [2]
            and status([dict(findings=rows)]) == 'error', '微岛、拉伸、退化或翻转漏查')


def regression(sdk, run):
    from commands.art import blender_path
    from core.engine import read_json
    from core.mod import sha256
    from tests import require
    geometry()
    run('art-check', 'Probe.blend', '--blender', 'Absent/Blender.exe', reject=True)
    blender = blender_path()
    if not blender:
        print('未找到 Blender：仅测几何算法和缺失拒绝；真实 .blend 未测。', flush=True)
        return
    with tempfile.TemporaryDirectory(dir=str(sdk)) as tmp:
        folder = Path(tmp)
        subprocess.run([str(blender), '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code',
                        '1', '--python', str(sdk / 'Tools/tests/art.py'), '--', tmp], check=True, cwd=str(sdk))
        files = {p: sha256(p) for p in folder.iterdir()}
        cmd = ('art-check', str(folder / 'Probe.blend'), '--blender', str(blender))
        images = ('--texture', str(folder / 'Base.png'), '--texture', str(folder / 'Alternate.png'))
        auto, clean, diff = (folder / (name + '.json') for name in ('Auto', 'Clean', 'Diff'))
        run(*cmd, '--mesh', 'Clean', '--out', str(auto))
        require(read_json(auto)['meshes'][0]['textures']['0'][0]['size'] == [32, 32], '未从材质读取底色贴图')
        run(*cmd, '--mesh', 'Clean', '--limb', 'Joint', *images, '--out', str(clean))
        result = read_json(clean)
        require(result['status'] == 'clear' and result['variants'] == 1 and
                result['meshes'][0]['surface']['changedFaces']['1:Alternate.png'] == [0, 1], '正常变体检查失败')
        run(*cmd, '--mesh', 'Clean', '--mesh', 'Broken', '--compare', *images, '--out', str(diff), reject=True)
        result = read_json(diff)
        issues = result['meshes'][1]['findings']
        require(result['status'] == 'error' and issues['degenerateUV']['faces'] == [1]
                and issues['flippedUV']['severity'] == 'review' and issues['unweighted']['faces'] == [1]
                and {'weightSum', 'uvMismatch', 'weightMismatch', 'shapeDeltaMismatch'} <= issues.keys(),
                '多网格 UV、权重或形态键不兼容未定位到源面')
        run(*cmd, '--mesh', 'Broken', '--out', str(clean), reject=True)
        require(read_json(clean)['status'] == 'clear' and all(sha256(p) == digest for p, digest in files.items())
                and not (folder / 'Probe.blend1').exists(), '体检覆盖了已有文件或回写了源场景')


if __name__ == '__main__':
    fixture(Path(sys.argv[sys.argv.index('--') + 1]))
