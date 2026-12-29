"""Sampled local transforms (cm, XYZW); cross-rig transfer in component space."""
import math

from analysis import anim_asset


IDENTITY = (0, 0, 0, 1)
ZERO = (0, 0, 0)
ONE = (1, 1, 1)
FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')


def _mul(a, b):
    x, y, z, w = a
    i, j, k, r = b
    return (w*i + x*r + y*k - z*j, w*j - x*k + y*r + z*i,
            w*k + x*j - y*i + z*r, w*r - x*i - y*j - z*k)


def _inv(q):
    x, y, z, w = q
    return -x, -y, -z, w


def _rotate(q, v):
    return _mul(_mul(q, (*v, 0)), _inv(q))[:3]


def _length(v):
    return math.sqrt(sum(x*x for x in v))


def _unit(q):
    norm = _length(q)
    if abs(norm - 1) > 0.01:
        raise ValueError('骨旋转需要单位四元数 XYZW')
    return tuple(x/norm for x in q)


def _number(x):
    return type(x) in (float, int) and -3.4e38 < x < 3.4e38


def _track(values, frames, field, name):
    width = 4 if field == 'q' else 3
    if (not isinstance(values, list) or len(values) not in (width, width * frames) or
            not all(_number(x) for x in values) or (field == 's' and min(values) <= 0)):
        raise ValueError('{} 的 {} 应为单组或 {} 组有效采样，缩放必须为正'.format(name, field, frames))
    if field == 'q':
        for i in range(0, len(values), 4):
            values[i:i+4] = _unit(values[i:i+4])
    if field == 's' and all(abs(x - 1) < 1e-4 for x in values):
        return list(ONE)
    return values


def validate_rig(rig, frames=1):
    if not isinstance(rig, list) or not 1 <= len(rig) <= 65535:
        raise ValueError('rig 需要一个非空骨骼数组')
    names = set()
    for i, bone in enumerate(rig):
        if not isinstance(bone, dict):
            raise ValueError('rig 元素必须是对象')
        name, parent = bone.get('bone'), bone.get('parent')
        if (not isinstance(name, str) or not name.strip() or name.strip() != name or '\0' in name or
                name.casefold() in names or name.casefold() == 'none' or type(parent) is not int or
                not (0 <= parent < i if i else parent == -1)):
            raise ValueError('rig[{}] 骨名重复、无效或父索引不符合父先子后顺序'.format(i))
        names.add(name.casefold())
        for key in ('p', 'q', 's'):
            if key in bone:
                bone[key] = _track(bone[key], frames, key, name)
    return rig


def reference(data):
    return validate_rig(anim_asset.skeleton(data) if 'Exports' in data else data.get('rig'))


def _mannequin(tracks):
    # UE5 AnimDataModel contains skeleton indices, not parents. Use the published Mannequin
    # hierarchy only for known names; custom skeletons must supply their own reference rig.
    parents = {'root': None}

    def chain(parent, *bones):
        for name in bones:
            parents[name] = parent
            parent = name

    chain('root', 'pelvis', 'spine_01', 'spine_02', 'spine_03', 'spine_04', 'spine_05',
          'neck_01', 'neck_02', 'head')
    chain('root', 'ik_foot_root')
    chain('root', 'ik_hand_root', 'ik_hand_gun')
    chain('root', 'interaction')
    chain('root', 'center_of_mass')
    for suffix in ('_l', '_r'):
        chain('spine_05', 'clavicle'+suffix, 'upperarm'+suffix, 'lowerarm'+suffix, 'hand'+suffix)
        chain('pelvis', 'thigh'+suffix, 'calf'+suffix, 'foot'+suffix, 'ball'+suffix)
        chain('ik_foot_root', 'ik_foot'+suffix)
        chain('ik_hand_gun', 'ik_hand'+suffix)
        for segment in ('thigh', 'calf', 'upperarm', 'lowerarm'):
            for twist in ('_twist_01', '_twist_02'):
                chain(segment+suffix, segment+twist+suffix)
        for finger in FINGERS:
            parts = ['_01', '_02', '_03']
            if finger != 'thumb':
                parts.insert(0, '_metacarpal')
            chain('hand'+suffix, *(finger+part+suffix for part in parts))
    if tracks.keys() - parents.keys():
        raise ValueError('非 Mannequin 骨骼，请给出 --source-rig：' + ', '.join(sorted(tracks.keys() - parents.keys())))
    indices = {None: -1}
    rig = []
    for name, parent in parents.items():
        if name in tracks:
            if parent not in indices:
                raise ValueError('缺少父骨 {} 的参考姿势，请给出 --source-rig'.format(parent))
            indices[name] = len(rig)
            rig.append({'bone': name, 'parent': indices[parent]})
    return rig


def clip(source, rest):
    if isinstance(source, bytes):
        frames, fps, tracks = anim_asset.editor_tracks(source)
        rig = rest or _mannequin(tracks)
        unknown = tracks.keys() - {b['bone'] for b in rig}
        if unknown:
            raise ValueError('源骨架缺少：' + ', '.join(sorted(unknown)))
        rig = [dict(b, **tracks.get(b['bone'], {})) for b in rig]
    else:
        frames, fps, rig = source.get('frames'), source.get('fps'), source.get('rig')
    if type(frames) is not int or not 2 <= frames <= 65535 or not _number(fps) or fps <= 0:
        raise ValueError('源动画 frames 需要 2..65535，fps 必须为正')
    validate_rig(rig, frames)
    if not any('q' in b or 'p' in b for b in rig):
        raise ValueError('没有采样骨轨')
    if rest:
        if [(b['bone'], b['parent']) for b in rig] != [(b['bone'], b['parent']) for b in rest]:
            raise ValueError('源 JSON 与 --source-rig 的骨骼和层级不一致')
        rig = [dict(bind, **b) for bind, b in zip(rest, rig)]
    return {'frames': frames, 'fps': fps, 'rig': rig}


_DEFAULTS = {'q': IDENTITY, 'p': ZERO, 's': ONE}


def _sample(bone, key, frame):
    default = _DEFAULTS[key]
    values = bone.get(key, default)
    width = len(default)
    start = 0 if len(values) == width else frame * width
    return tuple(values[start:start+width])


def _rotations(rig, frame):
    rotations = []
    for bone in rig:
        i = bone['parent']
        q = _sample(bone, 'q', frame)
        rotations.append(_mul(rotations[i], q) if i != -1 else q)
    return rotations


def positions(rig, frame):
    rotations = _rotations(rig, frame)
    points, scales = [], []
    for bone in rig:
        i = bone['parent']
        p, s = _sample(bone, 'p', frame), _sample(bone, 's', frame)
        if i != -1:
            delta = _rotate(rotations[i], tuple(a*b for a, b in zip(p, scales[i])))
            p = tuple(a+b for a, b in zip(points[i], delta))
            s = tuple(a*b for a, b in zip(scales[i], s))
        points.append(p)
        scales.append(s)
    return points


def _dwarf():
    # Map cumulative spine and neck motion even where target and source chain lengths differ.
    bones = {'Dwarf_RootBone': 'root', 'Dwarf_Pelvis': 'pelvis', 'Dwarf_Spine1': 'spine_01',
             'Dwarf_Spine2': 'spine_02', 'Dwarf_Spine3': 'spine_03', 'Dwarf_Ribcage': 'spine_05',
             'Dwarf_Neck': 'neck_02', 'Dwarf_Head': 'head'}
    offsets = {}
    for side in ('L', 'R'):
        arm, leg = 'Dwarf_Arm'+side, 'Dwarf_Leg'+side
        suffix = '_' + side.lower()
        # Both target arms extend along local +X. Right Mannequin arm uses -X; left wrist
        # additionally needs a half turn about its long axis to keep the palm facing inward.
        fix = (1, 0, 0, 0) if side == 'L' else (0, 1, 0, 0)
        for dst, src in (('Shoulder', 'clavicle'), ('1', 'upperarm'), ('21', 'lowerarm'), ('Hand', 'hand')):
            bones[arm+dst] = src+suffix
            offsets[arm+dst] = fix
        for finger, first in zip(FINGERS, (1, 4, 8, 12, 16)):
            parts = ['_01', '_02', '_03']
            if finger != 'thumb':
                parts.insert(0, '_metacarpal')
            for num, part in enumerate(parts, first):
                name = arm + 'Digit0' + str(num)
                bones[name] = finger+part+suffix
                offsets[name] = fix
        # Thigh and shin axes are mirrored on the left; ball joints reverse the foot axis.
        for dst, src in (('1', 'thigh'), ('2', 'calf'), ('Heel', 'foot'), ('Toe', 'ball')):
            bones[leg+dst] = src+suffix
            offsets[leg+dst] = (0, 0, 1, 0) if (side == 'L') != (dst == 'Toe') else IDENTITY
    return bones, offsets


def _mapping(source, target, preset, config):
    if config.keys() - {'bones', 'offsets', 'scale'} or not all(
            isinstance(config.get(k, {}), dict) for k in ('bones', 'offsets')):
        raise ValueError('--map 允许 bones、offsets 两个对象以及数值 scale')
    if preset == 'auto':
        preset = ('mannequin-drg' if 'Dwarf_RootBone' in target and 'spine_05' in source else 'generic')
    if preset == 'mannequin-drg':
        bones, offsets = _dwarf()
        if not {'Dwarf_Pelvis', 'Dwarf_RootBone'} <= target.keys():
            raise ValueError('mannequin-drg 需要第三人称矮人骨架')
    else:
        bones, offsets = {name: name for name in target}, {}
    bones = {k: v for k, v in bones.items() if k in target and v in source}
    for name, origin in config.get('bones', {}).items():
        if name not in target or (origin is not None and (not isinstance(origin, str) or origin not in source)):
            raise ValueError('骨骼映射无效：{} ← {}'.format(name, origin))
        if origin is None:
            bones.pop(name, None)
        else:
            bones[name] = origin
    if not bones:
        raise ValueError('没有匹配的骨轨，请用 --map 提供 bones（目标名:源名）')
    for name, values in config.get('offsets', {}).items():
        if name not in bones:
            raise ValueError('offsets 指向未映射目标 ' + name)
        offsets[name] = _track(values, 1, 'q', name)
    return preset, bones, offsets


def _append(bone, key, value):
    keys = bone.setdefault(key, [])
    if key == 'q' and keys and sum(x*y for x, y in zip(keys[-4:], value)) < 0:
        value = [-x for x in value]
    keys.extend(round(x, 7) for x in value)


def _compress(bone):
    for key, width in [('q', 4), ('p', 3), ('s', 3)]:
        if key not in bone:
            continue
        values = bone[key]
        if all(x == values[i % width] for i, x in enumerate(values)):
            del values[width:]
        if key == 's' and values == list(ONE):
            del bone[key]


def retarget(animation, target, rest, preset, config):
    source = animation['rig']
    src = {b['bone']: i for i, b in enumerate(source)}
    dst = {b['bone']: i for i, b in enumerate(target)}
    preset, bones, offsets = _mapping(src, dst, preset, config)
    bind = rest or source
    initial = _rotations(bind, 0)
    reference_q = _rotations(target, 0)
    # Preserve target indices. Only mapped bones and their ancestors need transform tracks.
    mapped = {dst[k]: src[v] for k, v in bones.items()}
    active = set(mapped)
    for i in reversed(range(max(mapped) + 1)):
        if i in active and i:
            active.add(target[i]['parent'])
    active = sorted(active)
    rig = [{'bone': b['bone'], 'parent': b['parent']} for b in target]
    ratios = []
    corrections = {}
    for i, j in mapped.items():
        name = target[i]['bone']
        corrections[i] = offsets[name] if name in offsets else _mul(_inv(initial[j]), reference_q[i])
        # Scale by the ratio of bone lengths, not the actor's current root displacement.
        if i and j and (preset == 'generic' or name.endswith(('LegL2', 'LegR2', 'LegLHeel', 'LegRHeel'))):
            a, b = _length(_sample(target[i], 'p', 0)), _length(_sample(bind[j], 'p', 0))
            if min(a, b) > 1e-4:
                ratios.append((a, b))
    scale = config.get('scale', sum(a for a, b in ratios) / sum(b for a, b in ratios) if ratios else 1.0)
    if not _number(scale) or scale <= 0:
        raise ValueError('--map.scale 需要正数')
    for frame in range(animation['frames']):
        source_q = _rotations(source, frame)
        world = {}
        for i in active:
            out = rig[i]
            parent = out['parent']
            parent_q = world[parent] if parent != -1 else IDENTITY
            p, q, s = (_sample(target[i], key, 0) for key in ('p', 'q', 's'))
            if i in mapped:
                j = mapped[i]
                q = _unit(_mul(_inv(parent_q), _mul(source_q[j], corrections[i])))
                if preset == 'generic' or out['bone'] in ('Dwarf_RootBone', 'Dwarf_Pelvis'):
                    delta = tuple(a-b for a, b in zip(_sample(source[j], 'p', frame), _sample(bind[j], 'p', 0)))
                    if parent >= 0 and source[j]['parent'] >= 0:
                        basis = _mul(_inv(reference_q[parent]), initial[source[j]['parent']])
                        delta = _rotate(basis, delta)
                    p = tuple(x + scale*d for x, d in zip(p, delta))
                if preset == 'generic':
                    s = tuple(x*a/b for x, a, b in zip(s, _sample(source[j], 's', frame), _sample(bind[j], 's', 0)))
            world[i] = _mul(parent_q, q)
            _append(out, 'p', p)
            _append(out, 'q', q)
            _append(out, 's', s)
    for bone in rig:
        _compress(bone)
    validate_rig(rig, animation['frames'])
    return {'frames': animation['frames'], 'fps': animation['fps'], 'rig': rig, 'preset': preset, 'scale': scale}
