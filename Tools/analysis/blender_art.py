"""Blender entry point. No save, render, mode switch, modifier application or user add-on."""
from array import array
from collections import defaultdict
import json
import math
from pathlib import Path
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis.art import Findings, Image, Triangle, distance, status, sub, surface


def decode(image, name):
    if image.source not in ('FILE', 'GENERATED'):
        raise ValueError('只检查静态图片：' + name)
    width, height = image.size
    pixels = array('f', [0]) * len(image.pixels)
    image.pixels.foreach_get(pixels)
    return Image(name, width, height, pixels)


def linked_node(node, socket):
    if node and socket in node.inputs and len(node.inputs[socket].links) == 1:
        link = node.inputs[socket].links[0]
        if not link.is_muted and not link.from_node.mute:
            return link.from_node
    return None


def base_image(obj, slot, layer):
    if slot >= len(obj.material_slots):
        return None
    material = obj.material_slots[slot].material
    if not material or not material.node_tree:
        return None
    output = next((n for n in material.node_tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
    shader = linked_node(output, 'Surface')
    if not shader or shader.type != 'BSDF_PRINCIPLED':
        return None
    texture = linked_node(shader, 'Base Color')
    if (not texture or texture.type != 'TEX_IMAGE' or texture.projection != 'FLAT'
            or shader.inputs['Base Color'].links[0].from_socket.name != 'Color'):
        return None
    vector = texture.inputs['Vector']
    if not vector.is_linked:
        return texture.image if layer.active_render else None
    source = linked_node(texture, 'Vector')
    if source and source.type == 'UVMAP' and (source.uv_map == layer.name or not source.uv_map and layer.active_render):
        return texture.image
    if source and source.type == 'TEX_COORD' and vector.links[0].from_socket.name == 'UV' and layer.active_render:
        return texture.image
    return None


def slot_images(obj, layer, supplied, cache, log):
    slots = defaultdict(list)
    for face in obj.data.polygons:
        slots[face.material_index].append(face.index)
    result = {}
    for slot, faces in slots.items():
        if supplied:
            result[slot] = supplied
            continue
        image = base_image(obj, slot, layer)
        if image:
            try:
                if image not in cache:
                    cache[image] = decode(image, image.name_full)
                result[slot] = [cache[image]]
                continue
            except (RuntimeError, ValueError) as error:
                log.add('unreadableImage', 'untested', faces, slot=slot, reason=str(error))
        else:
            log.add('unresolvedBaseColor', 'untested', faces, slot=slot)
        result[slot] = []
    return result


def skin(obj, faces, limbs, log):
    modifiers = [m for m in obj.modifiers if m.type == 'ARMATURE']
    if any(not m.object for m in modifiers):
        log.add('missingArmature', 'error')
    if len(modifiers) > 1 or any(m.use_bone_envelopes or not m.use_vertex_groups for m in modifiers):
        log.add('complexSkinning', 'untested')
    rig = obj.find_armature()
    bones = {}
    if rig:
        for bone in rig.data.bones:
            bones[bone.name] = (bone.parent.name if bone.parent else None, bone.use_deform,
                                tuple(v for row in bone.matrix_local for v in row))
    deform = {name for name, (_, active, _) in bones.items() if active}
    groups = {g.index: g.name for g in obj.vertex_groups}
    weights = []
    regions = {name: set() for name in limbs if name in groups.values()}
    for vertex in obj.data.vertices:
        values = {}
        for group in vertex.groups:
            name = groups.get(group.group)
            if name is None or not 0 <= group.weight <= 1:
                log.add('invalidWeight', 'error', faces[vertex.index], vertex=vertex.index, group=group.group)
            elif group.weight > 0:
                if name in regions:
                    regions[name].add(vertex.index)
                if not rig or name in deform:
                    values[name] = group.weight
        weights.append(values)
        if rig and modifiers and modifiers[0].use_vertex_groups:
            total = sum(values.values())
            if not total:
                log.add('unweighted', faces=faces[vertex.index], vertex=vertex.index)
            elif abs(total - 1) > .001:
                log.add('weightSum', faces=faces[vertex.index], vertex=vertex.index, total=total)
            if len(values) > 8:
                log.add('influences', faces=faces[vertex.index], vertex=vertex.index, count=len(values))
    summary = dict(armature=rig.name_full if rig else None, groups=list(groups.values()),
                   deformBones=sorted(deform), weightedVertices=sum(bool(w) for w in weights))
    return summary, regions, bones, weights


def morphs(obj, faces, log):
    data = obj.data.shape_keys
    result = {}
    if data is None:
        return result
    for key in data.key_blocks:
        parent = key.relative_key if data.use_relative else data.reference_key
        if not parent or len(key.data) != len(obj.data.vertices) or len(parent.data) != len(key.data):
            log.add('invalidShape', 'error', key=key.name)
            continue
        if key.vertex_group and key.vertex_group not in obj.vertex_groups:
            log.add('shapeMaskMissing', 'error', key=key.name, group=key.vertex_group)
        deltas = []
        for i, (point, basis) in enumerate(zip(key.data, parent.data)):
            delta = sub(point.co, basis.co)
            if not all(math.isfinite(v) for v in delta):
                log.add('invalidShapePoint', 'error', faces[i], key=key.name, vertex=i)
            deltas.append(delta)
        if key != data.reference_key and not any(any(d) for d in deltas):
            log.add('emptyShape', key=key.name)
        result[key.name] = ((data.use_relative, parent.name, key.vertex_group), deltas)
    return result


def compare(base, current, faces, log):
    if base['topology'] != current['topology']:
        log.add('topologyMismatch', 'error', [i for i, pair in enumerate(zip(base['topology'], current['topology']))
                                              if pair[0] != pair[1]])
    if len(base['weights']) != len(current['weights']):
        log.add('vertexCountMismatch', 'error')
    if base['bones'] != current['bones']:
        log.add('skeletonMismatch', 'error')
    for i, (a, b) in enumerate(zip(base['weights'], current['weights'])):
        if a.keys() != b.keys() or any(abs(a[k] - b[k]) > 1e-5 for k in a):
            log.add('weightMismatch', 'error', faces[i], vertex=i)
    for i, (a, b) in enumerate(zip(base['uv'], current['uv'])):
        if distance(a, b) > 1e-6:
            log.add('uvMismatch', 'error', [current['loopFaces'][i]], loop=i)
    old, new = base['keys'], current['keys']
    if old.keys() != new.keys():
        log.add('shapeNamesMismatch', 'error', missing=sorted(old.keys() - new.keys()), extra=sorted(new.keys() - old.keys()))
    for name in sorted(old.keys() & new.keys()):
        if old[name][0] != new[name][0]:
            log.add('shapeBasisMismatch', 'error', key=name)
        for i, (a, b) in enumerate(zip(old[name][1], new[name][1])):
            if distance(a, b) > 1e-5:
                log.add('shapeDeltaMismatch', 'error', faces[i], key=name, vertex=i)


def inspect(obj, request, supplied, cache, baseline):
    mesh = obj.data
    log = Findings()
    faces, topology, loop_faces = defaultdict(list), [], []
    for face in mesh.polygons:
        topology.append((face.material_index, tuple(face.vertices)))
        loop_faces.extend([face.index] * face.loop_total)
        for vertex in face.vertices:
            faces[vertex].append(face.index)
    summary, regions, bones, weights = skin(obj, faces, request['limbs'], log)
    keys = morphs(obj, faces, log)
    report = dict(mesh=obj.name_full, vertices=len(mesh.vertices), faces=len(topology), skin=summary,
                  shapeKeys=list(keys), modifiers=[m.type for m in obj.modifiers])
    layers = mesh.uv_layers
    layer = layers.get(request['uv']) if request['uv'] else next((l for l in layers if l.active_render), layers.active)
    points = [tuple(obj.matrix_world @ vertex.co) for vertex in mesh.vertices]
    uv = []
    if not topology:
        log.add('emptyMesh', 'error')
    elif not layer:
        log.add('missingUV', 'error', requested=request['uv'])
    elif not all(math.isfinite(v) for p in points for v in p):
        log.add('invalidGeometry', 'error')
    else:
        if hasattr(layer, 'uv'):
            uv = [tuple(p.vector) for p in layer.uv]
        else:
            uv = [tuple(p.uv) for p in layer.data]
        textures = slot_images(obj, layer, supplied, cache, log)
        report['uv'] = layer.name
        report['textures'] = {str(k): [dict(name=i.name, size=[i.width, i.height]) for i in images]
                              for k, images in textures.items()}
        for image in supplied[1:]:
            if (image.width, image.height) != (supplied[0].width, supplied[0].height):
                log.add('variantSize', image=image.name)
        mesh.calc_loop_triangles()
        if len(mesh.loop_triangles) != len(mesh.loops) - 2 * len(topology):
            missing = set(range(len(topology))) - {t.polygon_index for t in mesh.loop_triangles}
            log.add('incompleteTriangulation', 'untested', sorted(missing))
        triangles = (Triangle(t.polygon_index, tuple(t.vertices), tuple(uv[i] for i in t.loops), t.material_index)
                     for t in mesh.loop_triangles)
        handedness = -1 if obj.matrix_world.to_3x3().determinant() < 0 else 1
        report['surface'] = surface(points, triangles, textures, regions, handedness, log)
        for image, changed in report['surface']['changedFaces'].items():
            if not changed:
                log.add('variantNoChange', image=image)
    snapshot = dict(topology=topology, loopFaces=loop_faces, bones=bones, weights=weights, uv=uv, keys=keys)
    if baseline is not None:
        compare(baseline, snapshot, faces, log)
    report['findings'] = log.report()
    return report, snapshot, {name for name, ids in regions.items() if ids}


def audit(request):
    path = Path(request['blend'])
    opened = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    if 'FINISHED' not in opened or not path.samefile(bpy.data.filepath):
        raise ValueError('未能读取指定 .blend')
    meshes = {obj.name_full: obj for obj in bpy.context.scene.objects if obj.type == 'MESH'}
    selected = request['meshes'] or sorted(meshes)
    if not selected or set(selected) - meshes.keys():
        raise ValueError('当前场景没有所需网格；可用：' + ', '.join(sorted(meshes)))
    if request['compare'] and len(selected) < 2:
        raise ValueError('--compare 至少需要两个网格')
    supplied, cache, results, found = [], {}, [], set()
    for i, source in enumerate(request['textures']):
        image = bpy.data.images.load(source, check_existing=False)
        supplied.append(decode(image, '{}:{}'.format(i, Path(source).name)))
    baseline = None
    for name in selected:
        report, snapshot, regions = inspect(meshes[name], request, supplied, cache, baseline)
        results.append(report)
        found.update(regions)
        if request['compare'] and baseline is None:
            baseline = snapshot
    missing = set(request['limbs']) - found
    if missing:
        raise ValueError('未找到带正权重的肢体组：' + ', '.join(sorted(missing)))
    return dict(status=status(results), blender=bpy.app.version_string, blend=path.name, scene=bpy.context.scene.name,
                scope='source mesh, not evaluated modifiers or UE rendering', meshes=results,
                compareTo=selected[0] if baseline else None, variants=max(0, len(supplied) - 1))


if __name__ == '__main__':
    config = Path(sys.argv[sys.argv.index('--') + 1])
    try:
        result = audit(json.loads(config.read_text(encoding='utf-8')))
    except (ValueError, RuntimeError, OSError) as error:
        print('Art check:', error, flush=True)
        raise SystemExit(1)
    config.with_name('Result.json').write_text(json.dumps(result, allow_nan=False), encoding='utf-8')
