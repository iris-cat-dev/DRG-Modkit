"""Explicit terminal and gear-card overrides for the presentation generator."""
from pathlib import Path
import re

_CAMERA = 'Character/Vanity2/IconKeys/IKey_WeaponMedium'
_PREVIEW = re.compile(r'WeaponsNTools/(?:[A-Za-z0-9_+-]+/)+PRW_[A-Za-z0-9_+-]+')
_ICON = re.compile(r'UI/Art/Icons/Icons_Gear/GearIcon_[A-Za-z0-9_+-]+_(?:Full|Border)')
_KEY = re.compile(r'Character/Vanity2/IconKeys/IKey_[A-Za-z0-9_+-]+')


def _package(path, pattern):
    from core.mod import packages
    if not isinstance(path, str) or not pattern.fullmatch(path):
        return False
    try:
        packages([path])
    except ValueError:
        return False
    return len('/Game/' + path + '.' + path.rsplit('/', 1)[1] + '_C') < 1024


def is_override(path):
    # Also used when deciding which outputs a previous build was allowed to own.
    return _package(path, _PREVIEW) or _package(path, _ICON)


def _inspect(data):
    equipment = data.get('equipment', {})
    if not isinstance(equipment, dict):
        raise ValueError('equipment 必须是对象。')
    outputs, keys, imports = [], [], {}
    if 'preview' in equipment:
        item = equipment['preview']
        if not isinstance(item, dict) or item.keys() - {'path', 'camera', 'closeUp', 'location', 'rotation', 'scale'}:
            raise ValueError('equipment.preview 只支持 path、camera、closeUp、location、rotation 和 scale。')
        if not data.get('model') or not _package(item.get('path'), _PREVIEW):
            raise ValueError('终端预览需要 model 及 equipment.preview.path：WeaponsNTools/<目录>/PRW_<名称>。')
        for field in ('location', 'rotation', 'scale'):
            if field not in item:
                continue
            v = item[field]
            if (not isinstance(v, list) or len(v) != 3 or
                    not all(type(x) in (int, float) and abs(x) <= 1e6 for x in v) or
                    (field == 'scale' and min(v) <= 0)):
                raise ValueError('equipment.preview.' + field + ' 必须是三个数值（绝对值 ≤ 1000000，缩放为正）。')
        for field, default in [('camera', _CAMERA), ('closeUp', _CAMERA + '_CloseUp')]:
            key = item.get(field, default)
            if not _package(key, _KEY):
                raise ValueError('equipment.preview.' + field + ' 应为 Character/Vanity2/IconKeys/IKey_<名称>。')
            if key not in keys:
                keys.append(key)
        outputs.append(item['path'])
        imports[item['path']] = ['SM_Model', *keys]
        if 'material' in data:
            imports[item['path']].append('M_Surface')
    if 'icons' in equipment:
        item = equipment['icons']
        if not isinstance(item, dict) or item.keys() - {'full', 'border', 'source'}:
            raise ValueError('equipment.icons 只支持 full、border 和可选的 source。')
        full = item.get('full')
        if (not _package(full, _ICON) or not full.endswith('_Full') or
                item.get('border') != full[:-4] + 'Border' or not _package(item['border'], _ICON)):
            raise ValueError('equipment.icons 需配对的 UI/Art/Icons/Icons_Gear/GearIcon_<名称>_Full 和 _Border。')
        if 'source' in item:
            source = item['source']
            if not isinstance(source, str) or '\0' in source or Path(source).suffix.lower() != '.png':
                raise ValueError('equipment.icons.source 应为本地 PNG 遮罩。')
        elif not data.get('model'):
            raise ValueError('equipment.icons 未提供 PNG 时需要 model 以投影生成图标。')
        outputs.extend([full, item['border']])
    return outputs, keys, imports


def layout(data):
    _, keys, imports = _inspect(data)
    return [], keys, imports


def overrides(data):
    return _inspect(data)[0]
