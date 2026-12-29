"""Presentation effect assets, triggers and cooked package dependencies."""
from pathlib import Path


def _section(data, key, fields):
    value = data[key]
    if not isinstance(value, dict):
        raise ValueError(key + ' 必须是对象。')
    unknown = value.keys() - fields
    if unknown:
        raise ValueError('{} 不支持字段：{}'.format(key, ', '.join(sorted(unknown))))
    if 'color' in value:
        rgb = value['color']
        if not isinstance(rgb, list) or len(rgb) != 3 or any(
                type(v) not in (int, float) or not 0 <= v <= 1 for v in rgb):
            raise ValueError(key + '.color 需要三个 0 至 1 的线性 RGB 分量。')
    if 'trigger' in value:
        trigger = value['trigger']
        if trigger not in ('fire', 'action'):
            raise ValueError(key + '.trigger 必须是 fire 或 action。')
        if trigger == 'action' and 'equipment' in data and 'animation' not in data:
            raise ValueError(key + '.trigger=action 需要 animation。')
    return value


def _number(obj, field, low, high):
    key = field.split('.')[1]
    if key in obj and (type(obj[key]) not in (int, float) or not low <= obj[key] <= high):
        raise ValueError('{} 必须是 {} 至 {} 的数值。'.format(field, low, high))


def layout(data):
    assets, imports, runtime = [], {}, []
    if 'material' in data:
        material = _section(data, 'material', {'color', 'texture', 'emissive', 'opacity', 'pulse',
                                               'frequency', 'displacement'})
        _number(material, 'material.emissive', 0, 100)
        _number(material, 'material.opacity', 0, 1)
        _number(material, 'material.pulse', 0, 100)
        _number(material, 'material.frequency', 0.01, 60)
        _number(material, 'material.displacement', 0, 100)
        if 'texture' in material:
            source = material['texture']
            if not isinstance(source, str) or '\0' in source or Path(source).suffix.lower() != '.png':
                raise ValueError('material.texture 需要本地 PNG 文件。')
            assets.append('T_Surface')
            imports['M_Surface'] = ['T_Surface']
        assets.append('M_Surface')
    if 'sound' in data:
        sound = _section(data, 'sound', {'trigger', 'volume', 'pitch', 'pitchByAim'})
        if not data.get('audio'):
            raise ValueError('sound 需要 audio 提供本地 WAV 文件。')
        _number(sound, 'sound.volume', 0, 4)
        _number(sound, 'sound.pitch', 0.4, 2)
        _number(sound, 'sound.pitchByAim', -1.6, 1.6)
        runtime.append('SC_Audio')
    if 'particles' in data:
        particles = _section(data, 'particles', {'trigger', 'color', 'size', 'speed', 'lifetime', 'count'})
        _number(particles, 'particles.size', 0.01, 1000)
        _number(particles, 'particles.speed', 0, 10000)
        _number(particles, 'particles.lifetime', 0.01, 30)
        count = particles.get('count', 12)
        if type(count) is not int or not 1 <= count <= 512:
            raise ValueError('particles.count 必须是 1 至 512 的整数。')
        assets.extend(['M_Sprite', 'P_Burst'])
        imports['P_Burst'] = ['M_Sprite']
        runtime.append('P_Burst')
    if runtime and ('equipment' in data or 'animation' in data):
        imports['BP_Presentation'] = runtime
    return assets, [], imports
