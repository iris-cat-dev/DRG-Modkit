"""Inspect sampled animation and produce project-local retargeted pose JSON."""
import hashlib
import json
from pathlib import Path

from analysis import animation
from commands.history import local
from core.engine import ROOT
from core.mod import json_text


def register(commands):
    inspect = commands.add_parser('anim-inspect', help='检查 UE5 未 Cook 动画或本地采样 JSON 的帧率、骨轨和层级')
    inspect.add_argument('--out', type=Path, help='新建 JSON 报告；默认输出到终端')
    convert = commands.add_parser('anim-retarget', help='离线重定向到 UE4.27 analyze 骨架或自有参考姿势')
    convert.add_argument('--target', type=Path, required=True, help='Skeleton 的 asset.json 或含 rig 的参考姿势 JSON')
    convert.add_argument('--out', type=Path, required=True, help='在已有目录新建可供 presentation 导入的 JSON')
    convert.add_argument('--preset', default='auto', choices=('auto', 'generic', 'mannequin-drg'),
                         help='同名参考姿势差值或 UE5 Mannequin → 第三人称矮人；默认按骨名识别')
    convert.add_argument('--map', type=Path, help='JSON：bones 目标名到源名（null 关闭）、offsets 目标局部轴 XYZW、scale 位移倍率')
    for command in (inspect, convert):
        command.add_argument('source', type=Path, help='未 Cook UE5.0 (.uasset, 1004) 或 frames/fps/rig 原始采样 JSON')
        command.add_argument('--source-rig', type=Path, help='源参考骨架 JSON；默认以首帧为参考，非 Mannequin 的 uasset 必填')
        command.add_argument('--preview', type=Path, help='在已有目录新建正面、侧面关键帧 SVG')
        command.set_defaults(handler=_run)


def _load(path, hashes, key, suffix='.json'):
    data = local(ROOT / path, suffix).read_bytes()
    hashes[key] = hashlib.sha256(data).hexdigest()
    if suffix == '.uasset':
        return data
    obj = json.loads(data.decode('utf-8-sig'))
    if not isinstance(obj, dict):
        raise ValueError('JSON 根必须是对象：' + str(path))
    return obj


def _preview(clip):
    rig = clip['rig']
    frames = sorted({round(i*(clip['frames']-1)/4) for i in range(5)})
    poses = [animation.positions(rig, frame) for frame in frames]
    visible = [i for i, b in enumerate(rig) if ('p' in b or 'q' in b) and
               not b['bone'].startswith('ik_') and '_twist_' not in b['bone']]
    # One common scale across all frames/views; preserve travel rather than re-centering per frame.
    points = [pose[i] for pose in poses for i in visible]
    spans = [(min(v), max(v)) for v in zip(*points)]
    scale = 190 / max(1, *(hi-lo for lo, hi in spans))
    cx, cy, cz = [(lo+hi)/2 for lo, hi in spans]
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {} 500">'.format(220*len(frames)),
           '<rect width="100%" height="100%" fill="#11202b"/>']
    for axis, label in enumerate(('XZ', 'YZ')):
        for column, (frame, pose) in enumerate(zip(frames, poses)):
            x, y = column*220+110, axis*250+125
            svg.append('<text fill="white" x="{}" y="{}">{} · #{}</text>'.format(x-94, y-104, label, frame))
            xy = [(x+(p[axis]-(cx, cy)[axis])*scale, y-(p[2]-cz)*scale) for p in pose]
            for i in visible:
                parent = rig[i]['parent']
                if parent != -1:
                    svg.append('<path stroke="#70c8e5" stroke-width="2" d="M{:.2f} {:.2f} L{:.2f} {:.2f}"/>'.format(
                        *xy[parent], *xy[i]))
                svg.append('<circle fill="#ffa657" cx="{:.2f}" cy="{:.2f}" r="2"/>'.format(*xy[i]))
    return '\n'.join(svg + ['</svg>', ''])


def _run(args):
    out = local(ROOT / args.out, '.json', output=True) if args.out else None
    preview = local(ROOT / args.preview, '.svg', output=True) if args.preview else None
    hashes = {'source': args.source.name}
    suffix = args.source.suffix.lower()
    if suffix not in ('.uasset', '.json'):
        raise ValueError('源动画应为 .uasset 或 .json')
    source = _load(args.source, hashes, 'sha256', suffix)
    rest = animation.reference(_load(args.source_rig, hashes, 'sourceRigSha256')) if args.source_rig else None
    clip = animation.clip(source, rest)
    if args.task == 'anim-retarget':
        target = animation.reference(_load(args.target, hashes, 'targetSha256'))
        config = _load(args.map, hashes, 'mapSha256') if args.map else {}
        clip = animation.retarget(clip, target, rest, args.preset, config)
        text = json.dumps(dict(clip, **hashes), ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n'
    else:
        tracks = [{'bone': b['bone'], 'parent': b['parent'], 'positions': len(b.get('p', [])) // 3,
                   'rotations': len(b.get('q', [])) // 4, 'scales': len(b.get('s', [])) // 3} for b in clip['rig']]
        text = json_text(dict(hashes, frames=clip['frames'], fps=clip['fps'], bones=len(tracks), tracks=tracks))
    svg = _preview(clip) if preview else None
    if out:
        with out.open('x', encoding='utf-8') as f:
            f.write(text)
        print(out)
    else:
        print(text, end='')
    if preview:
        with preview.open('x', encoding='utf-8') as f:
            f.write(svg)
