"""Runtime presentation assets and equipment transforms; gallery owns package overrides."""
import re

from commands import gallery


def _view(value, name):
    fields = {'parent', 'socket', 'location', 'rotation', 'scale', 'hideOriginal', 'hideBone'}
    if not isinstance(value, dict) or value.keys() - fields:
        raise ValueError('equipment.{} 需要挂接对象，仅允许 {}。'.format(name, ', '.join(sorted(fields))))
    if value.get('parent', 'item') not in ('item', 'character'):
        raise ValueError('equipment.{}.parent 只能是 item 或 character。'.format(name))
    if not isinstance(value.get('hideOriginal', True), bool):
        raise ValueError('equipment.{}.hideOriginal 必须为布尔值。'.format(name))
    for key in ('socket', 'hideBone'):
        if key in value:
            text = value[key]
            if (not isinstance(text, str) or not text.strip() or not text.isprintable()
                    or text.strip() != text or len(text) > 255 or key == 'hideBone' and text.lower() == 'none'):
                raise ValueError('equipment.{}.{} 需要非空的骨骼或插槽名。'.format(name, key))
    for key in ('location', 'rotation', 'scale'):
        if key in value:
            xyz = value[key]
            if (not isinstance(xyz, list) or len(xyz) != 3
                    or any(type(v) not in (float, int) or not -3.4e38 <= v <= 3.4e38 for v in xyz)
                    or key == 'scale' and any(abs(v) < 1e-8 for v in xyz)):
                raise ValueError('equipment.{}.{} 需要三个有限数值，缩放分量不能为零。'.format(name, key))


def layout(data):
    if 'equipment' not in data and 'animation' not in data:
        return [], [], {}
    assets = ['InitCave', 'BP_Presentation']
    dependencies = ['A_Motion'] if 'animation' in data else []
    imports = {'InitCave': ['BP_Presentation'], 'BP_Presentation': dependencies}
    if 'equipment' not in data:
        return assets, [], imports

    equipment = data['equipment']
    if not isinstance(equipment, dict) or equipment.keys() - {'target', 'first', 'third', 'preview', 'icons'}:
        raise ValueError('equipment 仅允许 target、first、third、preview、icons。')
    if not data.get('model'):
        raise ValueError('equipment 需要根字段 model 指定自有模型。')
    target = equipment.get('target')
    # The generator resolves this in /Script/FSD and checks the actual class hierarchy.
    if not isinstance(target, str) or not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,127}', target):
        raise ValueError('equipment.target 需要 AnimatedItem 派生的 FSD 原生类短名。')
    for name in ('first', 'third'):
        _view(equipment.get(name), name)
    dependencies.append('SM_Model')
    if 'material' in data:
        dependencies.append('M_Surface')
    extra, declarations, references = gallery.layout(data)
    imports.update(references)
    return assets + extra, declarations, imports


def overrides(data):
    return gallery.overrides(data) if 'equipment' in data else []
