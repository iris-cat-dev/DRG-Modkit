"""Offline animation conversion with tiny author-created rigs, no game or editor files."""
import base64
from hashlib import sha256
import json
import math
import struct

from core.mod import json_text
from tests import require


def _asset():
    """A tagged 1004 AnimDataModel with constant position and two quaternion samples."""
    names = []

    def pack(fmt, *values):
        return struct.pack('<' + fmt, *values)

    def fname(name):
        if name not in names:
            names.append(name)
        return pack('ii', names.index(name), 0)

    def string(text):
        return pack('i', len(text)+1) + text.encode('ascii') + b'\0'

    def tag(name, kind, value, info=b''):
        return fname(name) + fname(kind+'Property') + pack('ii', len(value), 0) + info + b'\0' + value

    def structure(name, kind, payload):
        return tag(name, 'Struct', payload, fname(kind) + bytes(16))

    def array(name, kind, size, payload):
        return tag(name, 'Array', pack('i', size) + structure(name, kind, payload), fname('StructProperty'))

    none = fname('None')
    raw = (array('PosKeys', 'Vector3f', 1, pack('3f', 0, 0, 0)) +
           array('RotKeys', 'Quat4f', 2, pack('8f', 0, 0, 0, 1, 0, 1, 0, 0)) +
           array('ScaleKeys', 'Vector3f', 1, pack('3f', 1, 1, 1)) + none)
    bone = (tag('Name', 'Name', fname('root')) + tag('BoneTreeIndex', 'Int', pack('i', 0)) +
            structure('InternalTrackData', 'RawAnimSequenceTrack', raw) + none)
    rate = tag('Numerator', 'Int', pack('i', 48)) + tag('Denominator', 'Int', pack('i', 2)) + none
    model = (tag('NumberOfKeys', 'Int', pack('i', 2)) + structure('FrameRate', 'FrameRate', rate) +
             array('BoneAnimationTracks', 'BoneAnimationTrack', 1, bone) +
             tag('NumberOfFrames', 'Int', pack('i', 1)) + none)
    imports = b''.join(fname('/Script/CoreUObject') + fname('Class') + bytes(4) + fname(name) + none + bytes(4)
                       for name in ('AnimSequence', 'AnimDataModel'))
    table = b''.join(string(name) + bytes(4) for name in names)
    import_start = 128 + len(table)
    export_start = import_start + len(imports)
    end = export_start + 216
    header = (pack('I7i', 0x9e2a83c1, -8, 864, 522, 1004, 0, 0, end) + string('None') +
              pack('3i', 0, len(names), 128) + string('id') + pack('6i', 0, 0, 2, export_start, 2, import_start))
    exports = pack('i', -1) + bytes(104) + pack('4i', -2, 0, 0, 1) + none + pack('Iqq', 0, len(model), end) + bytes(64)
    return header.ljust(128, b'\0') + table + imports + exports + model


def regression(sdk, run):
    folder = sdk / 'Saved/Modkit/QAAnimation'
    folder.mkdir(parents=True)

    def save(name, obj):
        path = folder / name
        path.write_text(json_text(obj), encoding='utf-8')
        return str(path)

    source = {'frames': 3, 'fps': 30, 'rig': [
        {'bone': 'Base', 'parent': -1, 'p': [0, 0, 0, 2, 0, 0, 4, 0, 0], 'q': [0, 0, 0, 1]},
        {'bone': 'Pivot', 'parent': 0, 'p': [4, 0, 0], 'q': [0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, -1]},
        {'bone': 'Tip', 'parent': 1, 'p': [4, 0, 0], 'q': [0, 0, 0, 1]}]}
    target = {'rig': [{'bone': 'Origin', 'parent': -1}, {'bone': 'Spacer', 'parent': 0, 'p': [1, 0, 0]},
                      {'bone': 'End', 'parent': 1, 'p': [2, 0, 0]}, {'bone': 'Socket', 'parent': 0}]}
    motion = save('motion.json', source)
    bind = save('bind.json', target)
    mapping = save('map.json', {'bones': {'Origin': 'Base', 'End': 'Tip'}})
    result, svg = folder / 'clip.json', folder / 'keys.svg'
    args = ('anim-retarget', motion, '--target', bind, '--map', mapping, '--out', str(result))
    run(*args, '--preview', str(svg))
    clip = json.loads(result.read_text(encoding='utf-8'))
    require(clip['rig'][0]['p'] == [0, 0, 0, 1, 0, 0, 2, 0, 0] and clip['rig'][2]['p'] == [2, 0, 0],
            '位移按骨长比缩放，保留目标参考骨长')
    require(abs(clip['rig'][2]['q'][6]) == 1 and 'q' not in clip['rig'][3] and
            '<path' in svg.read_text(encoding='utf-8'), '未映射源父级的旋转应传至映射末端，辅助骨仅声明')
    for key, name in [('sha256', 'motion.json'), ('targetSha256', 'bind.json'), ('mapSha256', 'map.json')]:
        require(clip[key] == sha256((folder / name).read_bytes()).hexdigest(), '输入指纹不符：' + key)
    run(*args, reject=True)
    run('anim-inspect', str(result))
    run('anim-retarget', motion, '--target', bind, '--out', str(folder / 'none.json'), reject=True)
    source['rig'][0]['q'] = [0, 0, 0, 0]
    run('anim-inspect', save('zero.json', source), reject=True)
    source['rig'][0]['q'] = [0, 0, 0, 1] * 2
    run('anim-inspect', save('partial.json', source), reject=True)
    target['rig'][2]['parent'] = 2
    run('anim-retarget', motion, '--target', save('cycle.json', target), '--map', mapping,
        '--out', str(folder / 'bad.json'), reject=True)

    raw = _asset()
    asset = folder / 'local.uasset'
    asset.write_bytes(raw)
    extra = struct.pack('<5i10f', 1, 0, 0, -1, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1)
    skeleton = save('asset.json', {'ObjectVersion': 'VER_UE4_CORRECT_LICENSEE_FLAG', 'ObjectVersionUE5': 'UNKNOWN',
                                   'NameMap': ['root'], 'Imports': [{'ClassName': 'Class', 'ObjectName': 'Skeleton'}],
                                   'Exports': [{'$type': 'UAssetAPI.ExportTypes.NormalExport, UAssetAPI',
                                                'ClassIndex': -1, 'Extras': base64.b64encode(extra).decode('ascii')}]})
    converted = folder / 'converted.json'
    run('anim-retarget', str(asset), '--target', skeleton, '--out', str(converted))
    data = json.loads(converted.read_text(encoding='utf-8'))
    require(data['frames'] == 2 and math.isclose(data['fps'], 24) and abs(data['rig'][0]['q'][5]) == 1,
            '标签骨轨、分数帧率或骨架 Extras 解码错误')
    asset.write_bytes(raw[:-1])
    run('anim-inspect', str(asset), reject=True)
    asset.write_bytes(raw[:16] + struct.pack('<i', 1005) + raw[20:])
    run('anim-inspect', str(asset), reject=True)

    # All identity local rotations: the asymmetric axis corrections are directly observable.
    src = [{'bone': 'root', 'parent': -1, 'q': [0, 0, 0, 1]}, {'bone': 'pelvis', 'parent': 0}]
    dst = [{'bone': 'Dwarf_RootBone', 'parent': -1}, {'bone': 'Dwarf_Pelvis', 'parent': 0}]
    for name, origin in [('ArmLHand', 'hand_l'), ('ArmRHand', 'hand_r'), ('LegLHeel', 'foot_l'),
                         ('LegRHeel', 'foot_r')]:
        src.append({'bone': origin, 'parent': 1, 'p': [6, 0, 0]})
        dst.append({'bone': 'Dwarf_' + name, 'parent': 1, 'p': [3, 0, 0]})
    axes = folder / 'axes.json'
    run('anim-retarget', save('sample.json', {'frames': 2, 'fps': 24, 'rig': src}), '--preset', 'mannequin-drg',
        '--target', save('rest.json', {'rig': dst}), '--out', str(axes))
    result = json.loads(axes.read_text(encoding='utf-8'))
    require(result['scale'] == 0.5 and [b['q'] for b in result['rig'][2:]] ==
            [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], '左右手脚方向或腿长比错误')
