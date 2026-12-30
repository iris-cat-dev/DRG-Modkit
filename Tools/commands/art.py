"""Run the SDK's read-only inspector in a separate, optional Blender process."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

from commands.history import emit, local
from core.engine import SDK, read_json


def register(commands):
    sub = commands.add_parser('art-check', help='只读检查本地 .blend 的 UV、贴图、蒙皮和形态键')
    sub.add_argument('blend', type=Path, help='可信的本地 Blender 源文件')
    sub.add_argument('--blender', type=Path, help='Blender 可执行文件，默认 DRG_BLENDER、PATH 或 Windows 标准安装目录')
    sub.add_argument('--mesh', action='append', default=[], help='按对象名选网格，可重复；默认当前场景全部网格')
    sub.add_argument('--uv', help='指定 UV 层，默认渲染活动层')
    sub.add_argument('--texture', action='append', type=Path, default=[],
                     help='共用底色图集，可重复；首张普通版，后续为替代版。省略时按槽追直接连接的底色图')
    sub.add_argument('--limb', action='append', default=[], help='加查肢体顶点组，可重复，按准确名称匹配')
    sub.add_argument('--compare', action='store_true', help='按同拓扑变体对照多个网格，首个为基准')
    sub.add_argument('--out', type=Path, help='在已有目录新建 JSON，默认打印')
    sub.set_defaults(handler=art_check)


def blender_path(explicit=None):
    configured = explicit or os.environ.get('DRG_BLENDER')
    if configured:
        path = Path(configured)
        return path.resolve() if path.is_file() else None
    # Do not implicitly execute a blender.exe dropped into the author directory.
    for folder in os.get_exec_path():
        if folder and Path(folder).is_absolute():
            candidate = Path(folder) / ('blender.exe' if os.name == 'nt' else 'blender')
            if candidate.is_file() and os.access(str(candidate), os.X_OK):
                return candidate.resolve()
    if os.name == 'nt' and os.environ.get('ProgramFiles'):
        root = Path(os.environ['ProgramFiles']) / 'Blender Foundation'
        versions = {}
        for candidate in root.glob('Blender */blender.exe'):
            parts = candidate.parent.name.split()[-1].split('.')
            if all(part.isdigit() for part in parts) and candidate.is_file():
                versions[tuple(map(int, parts))] = candidate
        if versions:
            return versions[max(versions)].resolve()
    return None


def art_check(args):
    blender = blender_path(args.blender)
    if not blender:
        raise ValueError('美术资产未测：找不到 Blender。用 --blender 指定可执行文件，或设置 DRG_BLENDER。')
    blend = local(args.blend, '.blend')
    textures = []
    for path in args.texture:
        ext = path.suffix.lower()
        if ext not in ('.png', '.jpg', '.jpeg', '.tga', '.bmp', '.tif', '.tiff', '.exr', '.webp'):
            raise ValueError('需要本地底色图片：' + str(path))
        textures.append(str(local(path, ext)))
    for values in (textures, args.mesh, args.limb):
        if len(set(values)) != len(values):
            raise ValueError('请勿重复指定同一图片、网格或肢体组。')
    if args.out:
        local(args.out, '.json', output=True)
    request = dict(blend=str(blend), textures=textures, meshes=args.mesh, uv=args.uv,
                   limbs=args.limb, compare=args.compare)
    script = SDK / 'Tools/analysis/blender_art.py'
    with tempfile.TemporaryDirectory(prefix='DRG Art ') as tmp:
        directory = Path(tmp)
        config = directory / 'Input.json'
        config.write_text(json.dumps(request), encoding='utf-8')
        result = subprocess.run([str(blender), '--background', '--factory-startup', '--disable-autoexec',
                                 '--python-exit-code', '1', '--python', str(script), '--', str(config)],
                                cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding='utf-8', errors='replace')
        output = directory / 'Result.json'
        if result.returncode or not output.is_file():
            raise ValueError('Blender 未完成体检（退出 {}）：\n{}'.format(result.returncode, result.stdout[-2000:]))
        report = read_json(output)
    emit(args.out, report, 0)
    if report['status'] != 'clear':
        raise ValueError('体检结果 {}，请按报告定位错误、未测项和待复核项。'.format(report['status']))
