"""One author recipe, one ordered set of generated packages and required hard references."""
from pathlib import Path

from core.engine import ROOT, read_json
from core.mod import MEDIA, json_text, media_assets, packages, write_recipe


FIELDS = {'generator', *MEDIA, 'equipment', 'animation', 'material', 'sound', 'particles'}


def layout(data):
    from commands import dressing, effects, pose
    if not isinstance(data, dict) or data.get('generator') != 'presentation':
        raise ValueError('需要 presentation 对象。')
    unknown = data.keys() - FIELDS
    if unknown:
        raise ValueError('表现配方包含多余字段：' + ', '.join(sorted(unknown)))
    assets = media_assets(data) if MEDIA.keys() & data.keys() else []
    declarations = []
    imports = {'SC_Audio': ['SW_Audio']} if 'audio' in data else {}
    for module in (pose, effects, dressing):
        own, external, links = module.layout(data)
        assets.extend(own)
        declarations.extend(external)
        for src, targets in links.items():
            refs = imports.setdefault(src, [])
            refs.extend(dst for dst in targets if dst not in refs)
    if not assets:
        raise ValueError('表现配方至少需要一种资源或动作。')
    return packages(assets), packages(declarations), packages(dressing.overrides(data)), imports


def _new(args):
    from commands.transfer import media_source
    from core.mod import source_fields
    data = read_json(args.config)
    if not isinstance(data, dict):
        raise ValueError('配置应为 JSON 对象。')
    data.setdefault('generator', 'presentation')
    assets, declarations, overrides, _ = layout(data)
    for obj, key in source_fields(data):
        media_source(ROOT, obj[key])
    print(json_text({'assets': assets, 'declarations': declarations, 'overrides': overrides}), end='')
    write_recipe(args.id, data)


def register(commands):
    sub = commands.add_parser('new-presentation', help='从 JSON 配方创建动画、双视角装备、终端、图标与动态表现')
    sub.add_argument('id')
    sub.add_argument('--config', type=Path, required=True, help='资源路径使用工程根相对或绝对路径')
    sub.set_defaults(handler=_new)
